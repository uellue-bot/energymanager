"""A 48 h plan for room heating: on or off and the leaving-water shift for each hour, chosen
by expected cost (spec room-heating-plan; design decisions 3 to 5). Advice only: nothing
here talks to a device.

Used by replay.py; the building blocks:
- Forecast: the 48 hourly inputs a plan is made on; Missing when one is absent.
- evaluate(): simulate candidate plans with unit and house model, battery and costs, in one
  compiled function. The cost terms (costs.py) and the battery step (archive/headroom.py)
  are written once, for an array module passed in, and compiled here with jax.numpy.
- make(): search a small family of plans (coordinate descent over 3-hour shift blocks, then
  up to two off windows of 1 to 6 hours) and return the cheapest.
"""
import datetime as dt
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

import jax
import jax.numpy as jnp
import numpy as np

import costs
import house
import unit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "archive"))
import headroom  # noqa: E402  (the battery simulation the headroom forecast uses)

TZ = ZoneInfo("Europe/Berlin")
HOURS = 48
BLOCK_H = 3
SHIFTS = np.arange(-5.0, 6.0)
MAX_OFF_WINDOWS = 2
OFF_LENGTHS = range(1, 7)
SWEEPS = 3
# A family limited only by the unit's range and whole hours (principal, 2026-12-28): any
# target from 25 to 37 °C that a shift the unit takes can give (-10 to +10 K around the
# curve, clipped to the unit's limits; change money-saving-governor, design decision 3:
# every plan can be written as it is), chosen for 6 h, then 3 h, then single hours; off windows of 1 to 24 h,
# added until none pays or there are 8 (adjacent ones join, so room heating may stay off for
# the whole plan). The plan's shift is given as the one in effect: the clipped target minus
# the curve. Planner(..., **WIDE). One plan takes a few seconds on a desktop processor, the
# first in a process a few seconds more for compiling.
WIDE = {"shifts": np.arange(-10.0, 11.0), "blocks": (6, 3, 1), "max_off_windows": 8, "off_lengths": range(1, 25),
        "effective_shift": True}


class Missing(Exception):
    """A forecast the plan needs is missing."""


@dataclass
class Forecast:
    """Hourly inputs for the 48 h from start (UTC, on the full hour)."""
    start: dt.datetime
    outdoor: np.ndarray      # °C, the temperature forecast as issued
    pv_kw: np.ndarray        # kW mean over the hour, the headroom's PV forecast as issued
    gains_kw: np.ndarray     # household electricity other than the heat pump (heat in the house)
    other_load_kw: np.ndarray  # all electricity other than room heating (the battery sees it)
    wind: np.ndarray         # m/s

    def check(self, hours=HOURS):
        for name in ("outdoor", "pv_kw", "gains_kw", "other_load_kw", "wind"):
            a = getattr(self, name)
            bad = [k for k in range(hours) if k >= a.size or not np.isfinite(a[k])]
            if bad:
                first = self.start + dt.timedelta(hours=bad[0])
                raise Missing(f"{name}: {len(bad)} of {hours} hours missing, the first {first:%Y-%m-%d %H:%M} UTC")


@dataclass
class State:
    """Where a plan starts: the house model's state, the floor wear average, the battery's
    state of charge, and the room heating's state for the restart limit."""
    x: np.ndarray
    wear: float
    soc: float
    carry: tuple = (1.0, 0.0, 1e9)


@jax.jit
def battery(pv_kw, load_kw, soc):
    """Grid import and feed-in per hour (kWh) and the state of charge after the last hour,
    with the headroom's battery step (headroom.battery_step) in 15-minute steps."""
    steps = int(round(1 / headroom.DT_H))

    def step(e, pv_load):
        e, imported, fed_in = headroom.battery_step(e, *pv_load, xp=jnp)
        return e, (imported, fed_in)

    quarters = lambda kw: jnp.repeat(jnp.asarray(kw, dtype=float), steps) * headroom.DT_H
    e, (imported, fed_in) = jax.lax.scan(step, soc * headroom.BATTERY_KWH, (quarters(pv_kw), quarters(load_kw)))
    return imported.reshape(-1, steps).sum(axis=1), fed_in.reshape(-1, steps).sum(axis=1), e / headroom.BATTERY_KWH


TERMS = ("energy", "comfort", "too_warm", "floor_wear", "stored_heat", "battery_end", "switching")
HISTORY_DAYS = 7  # household load profile for the plan: the mean by hour of day before the start


def hour_profile(values, local_hours, end, plan_hours):
    """Mean by local hour of day over the HISTORY_DAYS before index end, for the local hours
    of the plan (so a change to or from summer time keeps the clock)."""
    lo = max(0, end - HISTORY_DAYS * 24 * unit.PER_HOUR)
    v, h = values[lo:end], local_hours[lo:end]
    means = np.array([v[h == k].mean() if (h == k).any() else np.nan for k in range(24)])
    return means[[x.hour for x in plan_hours]]


def wear_history(d, end, cfg):
    """The floor wear average from the recorded leaving water before index end, measured as
    the plans measure it: per hour, the mean leaving water while heating the floor."""
    running = (d["space_heating"][:end] > 0.3) & (d["tank"][:end] == 0)
    n = end - end % unit.PER_HOUR
    lw = np.where(running, d["leaving_water"][:end], np.nan)[:n].reshape(-1, unit.PER_HOUR)
    threshold = cfg["floor_wear"]["threshold_c"]
    return costs.wear_average([max(0.0, float(np.nanmean(r)) - threshold) if np.isfinite(r).any() else 0.0 for r in lw], cfg)


def heat_content(p, x):
    """kWh of heat in the house model's state above 0 °C (only differences matter)."""
    return p.get("C_s", house.FIXED["C_s"]) * (x[0] + x[2]) + p["C_l"] * x[1] + p["C_u"] * x[3]


class Planner:
    def __init__(self, p, k, cfg, simulate=unit.simulate, stored_heat_cop=None, shifts=SHIFTS,
                 blocks=(BLOCK_H,), max_off_windows=MAX_OFF_WINDOWS, off_lengths=OFF_LENGTHS,
                 effective_shift=False, hours=HOURS):
        """hours: the length of the plans; forecasts and candidates cover that many hours.
        k: unit.py's K, or the parameters of another unit model whose simulate() takes the
        same arguments (unit_model.simulate); stored_heat_cop(outdoor) values the stored heat,
        by default with house.cop at 30 °C leaving water. The plan family: the shifts tried,
        the block lengths the shift is chosen in (hours, one pass of sweeps each, in the order
        given), the number of off windows added at most and their lengths. WIDE holds a
        family limited only by the unit's range and whole hours. The figures of cfg are
        compiled in at first use: for other figures, make a new Planner."""
        self.p, self.k, self.cfg = p, k, cfg
        self.shifts, self.blocks = np.asarray(shifts, float), tuple(blocks)
        self.max_off_windows, self.off_lengths = max_off_windows, off_lengths
        self.effective_shift, self.hours = effective_shift, hours
        self.stored_heat_cop = stored_heat_cop or (lambda outdoor: float(house.cop(p["ETA"], 30.0, outdoor)))
        lim = cfg["limits"]
        self.rise, self.window = lim["restart_rise_max_k"], lim["restart_window_h"]

        def run(x0, carry0, drive):
            xs, q, e, tgt, carry = simulate(p, k, x0, drive, self.rise, self.window, carry0)
            return xs, q, e, tgt, carry

        self._run = jax.jit(run)

        def priced(x0, carry0, soc, wear0, stored_cop, edges, fc, on, shift):
            """One candidate (hourly on and shift) simulated and priced: the cost terms in
            TERMS' order, and the hourly results."""
            rep = lambda a: jnp.repeat(a, unit.PER_HOUR)
            outdoor = rep(fc["outdoor"])
            drive = {"outdoor": outdoor, "pv": rep(fc["pv_kw"]), "household": rep(fc["gains_kw"]),
                     "wind": rep(fc["wind"]), "on": rep(on), "tank": jnp.zeros_like(outdoor),
                     "target": unit.target(outdoor, rep(shift), lim)}
            xs, q, e, tgt, _ = simulate(p, k, x0, drive, self.rise, self.window, carry0)
            obs = unit.hourly(house.observe(p, xs))
            dining = obs[:, 0]
            # x[0]: the ground floor's top layer
            felt = costs.felt(dining, unit.hourly(xs[:, 0]), fc["outdoor"], cfg, jnp)
            # the leaving water of an hour: its mean while heating the floor, NaN if it never ran
            running = (q > 0).reshape(-1, unit.PER_HOUR)
            ran = running.sum(axis=1)
            lw = jnp.where(ran > 0, jnp.where(running, tgt.reshape(-1, unit.PER_HOUR), 0.0).sum(axis=1)
                           / jnp.maximum(ran, 1), jnp.nan)
            hp_kwh = unit.hourly(e)
            imported, fed_in, soc_end = battery(fc["pv_kw"], fc["other_load_kw"] + hp_kwh, soc)
            wear, wear_end = costs.floor_wear(lw, wear0, cfg, jnp)
            # each start of room heating, the first one counted against the state before the
            # plan (plan_costs.toml, [switching])
            is_on = jnp.concatenate([carry0[0][None], on]) > 0.5
            starts = jnp.sum(is_on[1:] & ~is_on[:-1])
            terms = jnp.stack([costs.energy(imported.sum(), fed_in.sum(), cfg), costs.comfort(felt, edges, cfg, jnp),
                               costs.too_warm(dining, cfg, jnp), wear, self.stored_heat_cost(x0, xs[-1], stored_cop),
                               self.battery_end_cost(soc, soc_end),
                               cfg.get("switching", {}).get("eur_per_restart", 0.0) * starts])
            return terms, {"dining": dining, "felt": felt, "corridor": obs[:, 1], "leaving_water": lw, "hp_kwh": hp_kwh,
                           "import_kwh": imported, "feed_in_kwh": fed_in, "soc_end": soc_end, "wear_end": wear_end,
                           "below_edge_h": jnp.sum(felt < edges),
                           "above_warm_h": jnp.sum(dining > cfg["too_warm"]["threshold_c"])}

        # compiled once per planner; the search prices tens of thousands of candidates per
        # plan and needs only the terms
        axes = (None,) * 7 + (0, 0)
        self._terms = jax.jit(jax.vmap(lambda *a: priced(*a)[0], in_axes=axes))
        self._priced = jax.jit(jax.vmap(priced, in_axes=axes))

    def drive(self, fc, on, shift, tank=None):
        """5-minute inputs from hourly ones; on and shift may carry a leading candidate axis."""
        rep = lambda a: np.repeat(np.asarray(a, float), unit.PER_HOUR, axis=-1)
        target = unit.target(rep(fc.outdoor)[None] if np.ndim(shift) > 1 else rep(fc.outdoor),
                             rep(shift), self.cfg["limits"])
        return {"outdoor": rep(fc.outdoor), "pv": rep(fc.pv_kw), "household": rep(fc.gains_kw),
                "wind": rep(fc.wind), "on": rep(on), "tank": rep(np.zeros(self.hours)) if tank is None else tank,
                "target": target}

    def _compiled(self, priced, fc, state):
        """A function (on, shift) -> the result of a compiled pricing for candidates (arrays of
        shape (n, hours)); what does not change between a plan's candidates is converted once."""
        n = self.hours
        hours = [(fc.start + dt.timedelta(hours=h)).astimezone(TZ) for h in range(n)]
        fixed = (jnp.asarray(state.x, dtype=float), tuple(jnp.asarray(c, dtype=float) for c in state.carry),
                 jnp.asarray(state.soc, dtype=float), jnp.asarray(state.wear, dtype=float),
                 jnp.asarray(self.stored_heat_cop(float(np.mean(fc.outdoor[n - 24:n]))), dtype=float),
                 jnp.asarray([costs.edge(h, self.cfg) for h in hours]),
                 {name: jnp.asarray(getattr(fc, name)[:n], dtype=float)
                  for name in ("outdoor", "pv_kw", "gains_kw", "other_load_kw", "wind")})

        def run(on, shift):
            n = on.shape[0]
            if n > 1 and n != self.shifts.size:
                # the off windows' batches come in many sizes, and each size is compiled anew:
                # fill up with copies of the first candidate, to the size of the shifts' batch
                # or beyond it to the next power of two
                fill = (self.shifts.size if n < self.shifts.size else 1 << (n - 1).bit_length()) - n
                on = np.concatenate([on, np.repeat(on[:1], fill, axis=0)])
                shift = np.concatenate([shift, np.repeat(shift[:1], fill, axis=0)])
            return jax.tree.map(lambda a: np.asarray(a)[:n], priced(*fixed, on, shift))

        return run

    def pricing(self, fc, state):
        """A function (on, shift) -> the cost terms of candidates (arrays of shape (n, hours))
        as an array (n, len(TERMS)), in one compiled call: what the search uses."""
        return self._compiled(self._terms, fc, state)

    def evaluate(self, fc, state, on, shift):
        """Simulate candidates (on, shift: arrays of shape (n, hours)) and price them. Returns
        the total cost per candidate and the details of each."""
        terms, results = self._compiled(self._priced, fc, state)(np.asarray(on, float), np.asarray(shift, float))
        out = []
        for c in range(terms.shape[0]):
            cost = dict(zip(TERMS, (float(v) for v in terms[c])))
            cost["total"] = sum(cost.values())
            out.append({"cost": cost} | {name: a[c] for name, a in results.items()})
        return np.array([o["cost"]["total"] for o in out]), out

    def stored_heat_cost(self, x_start, x_end, cop):
        """What buying back the heat the house lost over the plan would cost at the given COP
        (stored_heat_cop at the last day's mean outdoor temperature): without this term,
        switching off in the plan's last hours looks free (an end-of-horizon effect)."""
        lost = heat_content(self.p, x_start) - heat_content(self.p, x_end)
        return lost * self.cfg["energy"]["import_eur_per_kwh"] / cop

    def battery_end_cost(self, soc_start, soc_end):
        """The battery's charge at the plan's end, valued like the stored heat (principal,
        2026-12-10): energy it lacks at the end is bought later at the import price, energy it
        holds more saves that, both through one direction's loss."""
        return (soc_start - soc_end) * headroom.BATTERY_KWH * headroom.ETA * self.cfg["energy"]["import_eur_per_kwh"]

    def make(self, fc, state, baseline_shift, previous=None):
        """The cheapest plan of the family; baseline_shift: the unit's own hourly shifts.
        previous: the plan made before, as (on, shift) for these hours (shifts the unit
        takes). The search then starts from it too, before the other starts, so the new plan
        never costs more than the previous one carried on and is a different one only if
        that is cheaper. Off windows are added to those the previous plan has."""
        hours = self.hours
        fc.check(hours)
        if not np.isfinite(state.soc):
            raise Missing(f"battery state of charge at {fc.start:%Y-%m-%d %H:%M} UTC")
        starts = [(np.ones(hours), np.asarray(baseline_shift, float)), (np.ones(hours), np.zeros(hours))]
        if previous is not None:
            starts.insert(0, tuple(np.asarray(a, float) for a in previous))
        terms = self.pricing(fc, state)
        totals_of = lambda on, shift: terms(on, shift).sum(axis=1)
        best_cost, best = math.inf, None
        for on, shift in starts:
            cost, on, shift = self._descend(totals_of, on.copy(), shift.copy())
            for _ in range(self.max_off_windows):
                cand_on = [on]
                for s in range(hours):
                    for n in self.off_lengths:
                        if s + n <= hours and on[s:s + n].all():
                            c = on.copy()
                            c[s:s + n] = 0
                            cand_on.append(c)
                cand_on = np.array(cand_on)
                totals = totals_of(cand_on, np.repeat(shift[None], len(cand_on), 0))
                if totals.argmin() == 0:
                    break
                on = cand_on[totals.argmin()]
                cost, on, shift = self._descend(totals_of, on, shift)
            if cost < best_cost:
                best_cost, best = cost, (on, shift)
        on, shift = best
        if self.effective_shift:
            # a shift beyond the unit's limits does what the clipped one does: give that one
            curve = np.asarray(unit.curve(fc.outdoor))
            shift = np.asarray(unit.target(fc.outdoor, shift, self.cfg["limits"])) - curve
        _, details = self.evaluate(fc, state, on[None], shift[None])
        return {"start": fc.start, "on": on, "shift": shift, **details[0]}

    def _descend(self, totals_of, on, shift):
        cost = totals_of(on[None], shift[None])[0]
        shifts = self.shifts
        for block in self.blocks:
            for _ in range(SWEEPS):
                improved = False
                for b in range(0, self.hours, block):
                    if not on[b:b + block].any():
                        continue  # the shift does nothing while room heating is off
                    cand = np.repeat(shift[None], shifts.size, 0)
                    cand[:, b:b + block] = shifts[:, None]
                    totals = totals_of(np.repeat(on[None], shifts.size, 0), cand)
                    if totals.min() < cost - 1e-6:
                        cost, shift, improved = totals.min(), cand[totals.argmin()], True
                if not improved:
                    break
        return cost, on, shift
