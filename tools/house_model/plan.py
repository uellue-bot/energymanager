"""A 48 h plan for room heating: on or off and the leaving-water shift for each hour, chosen
by expected cost (spec room-heating-plan; design decisions 3 to 5). Advice only: nothing
here talks to a device.

Used by replay.py; the building blocks:
- Forecast: the 48 hourly inputs a plan is made on; Missing when one is absent.
- evaluate(): simulate candidate plans with unit and house model, battery and costs.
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
# the curve. Planner(..., **WIDE). One plan takes about 0.5 to 1.5 minutes on a desktop
# processor against about 10 s for the default family.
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

    def check(self):
        for name in ("outdoor", "pv_kw", "gains_kw", "other_load_kw", "wind"):
            a = getattr(self, name)
            bad = [k for k in range(HOURS) if k >= a.size or not np.isfinite(a[k])]
            if bad:
                first = self.start + dt.timedelta(hours=bad[0])
                raise Missing(f"{name}: {len(bad)} of {HOURS} hours missing, the first {first:%Y-%m-%d %H:%M} UTC")


@dataclass
class State:
    """Where a plan starts: the house model's state, the floor wear average, the battery's
    state of charge, and the room heating's state for the restart limit."""
    x: np.ndarray
    wear: float
    soc: float
    carry: tuple = (1.0, 0.0, 1e9)


def battery(pv_kw, load_kw, soc):
    """Grid import and feed-in per hour (kWh) and the state of charge after the last hour,
    with the headroom's battery simulation in 15-minute steps."""
    steps = int(round(1 / headroom.DT_H))
    pv = [v * headroom.DT_H for v in np.repeat(pv_kw, steps)]
    load = [v * headroom.DT_H for v in np.repeat(load_kw, steps)]
    _, socs = headroom.simulate(pv, load, soc)
    imp, feed = np.zeros(len(pv_kw)), np.zeros(len(pv_kw))
    e = soc * headroom.BATTERY_KWH
    for i, (p, l) in enumerate(zip(pv, load)):
        e_new = socs[i] * headroom.BATTERY_KWH
        if p >= l:
            feed[i // steps] += p - l - (e_new - e) / headroom.ETA
        else:
            imp[i // steps] += l - p - (e - e_new) * headroom.ETA
        e = e_new
    return imp, np.clip(feed, 0, None), socs[-1]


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
    hourly_lw = [np.nanmean(r) if np.isfinite(r).any() else None for r in lw]
    _, e = costs.floor_wear(hourly_lw, 0.0, cfg)
    return e


def heat_content(p, x):
    """kWh of heat in the house model's state above 0 °C (only differences matter)."""
    return p.get("C_s", house.FIXED["C_s"]) * (x[0] + x[2]) + p["C_l"] * x[1] + p["C_u"] * x[3]


class Planner:
    def __init__(self, p, k, cfg, simulate=unit.simulate, stored_heat_cop=None, shifts=SHIFTS,
                 blocks=(BLOCK_H,), max_off_windows=MAX_OFF_WINDOWS, off_lengths=OFF_LENGTHS,
                 effective_shift=False):
        """k: unit.py's K, or the parameters of another unit model whose simulate() takes the
        same arguments (unit_model.simulate); stored_heat_cop(outdoor) values the stored heat,
        by default with house.cop at 30 °C leaving water. The plan family: the shifts tried,
        the block lengths the shift is chosen in (hours, one pass of sweeps each, in the order
        given), the number of off windows added at most and their lengths. WIDE holds a
        family limited only by the unit's range and whole hours."""
        self.p, self.k, self.cfg = p, k, cfg
        self.shifts, self.blocks = np.asarray(shifts, float), tuple(blocks)
        self.max_off_windows, self.off_lengths = max_off_windows, off_lengths
        self.effective_shift = effective_shift
        self.stored_heat_cop = stored_heat_cop or (lambda outdoor: float(house.cop(p["ETA"], 30.0, outdoor)))
        lim = cfg["limits"]
        self.rise, self.window = lim["restart_rise_max_k"], lim["restart_window_h"]

        def run(x0, carry0, drive):
            xs, q, e, tgt, carry = simulate(p, k, x0, drive, self.rise, self.window, carry0)
            return xs, q, e, tgt, carry

        self._run = jax.jit(run)
        self._batch = jax.jit(jax.vmap(run, in_axes=(None, None, {"outdoor": None, "pv": None, "household": None,
                                                                  "wind": None, "on": 0, "tank": None, "target": 0})))

    def drive(self, fc, on, shift, tank=None):
        """5-minute inputs from hourly ones; on and shift may carry a leading candidate axis."""
        rep = lambda a: np.repeat(np.asarray(a, float), unit.PER_HOUR, axis=-1)
        target = unit.target(rep(fc.outdoor)[None] if np.ndim(shift) > 1 else rep(fc.outdoor),
                             rep(shift), self.cfg["limits"])
        return {"outdoor": rep(fc.outdoor), "pv": rep(fc.pv_kw), "household": rep(fc.gains_kw),
                "wind": rep(fc.wind), "on": rep(on), "tank": rep(np.zeros(HOURS)) if tank is None else tank,
                "target": target}

    def evaluate(self, fc, state, on, shift):
        """Simulate candidates (on, shift: arrays of shape (n, 48)) and price them. Returns the
        total cost per candidate and the details of each."""
        n = on.shape[0]
        if self.effective_shift and n > 1:
            # the wide family's batches come in many sizes, and each size is compiled anew:
            # fill up to the next power of two with copies of the first candidate
            fill = (1 << (n - 1).bit_length()) - n
            on = np.concatenate([on, np.repeat(on[:1], fill, axis=0)])
            shift = np.concatenate([shift, np.repeat(shift[:1], fill, axis=0)])
        xs, q, e, tgt, _ = self._batch(jnp.asarray(state.x), tuple(jnp.asarray(c) for c in state.carry),
                                       self.drive(fc, on, shift))
        xs, q, e, tgt = (np.asarray(a)[:n] for a in (xs, q, e, tgt))
        on = on[:n]
        hours = [(fc.start + dt.timedelta(hours=h)).astimezone(TZ) for h in range(HOURS)]
        out = []
        per_restart = self.cfg.get("switching", {}).get("eur_per_restart", 0.0)
        for c in range(on.shape[0]):
            o = self.price(hours, xs[c], q[c], e[c], tgt[c], fc, state)
            # each start of room heating in the plan, the first one counted against the state
            # before the plan (plan_costs.toml, [switching])
            o["cost"]["switching"] = per_restart * unit.restarts(np.r_[float(state.carry[0]), on[c]])
            o["cost"]["total"] += o["cost"]["switching"]
            out.append(o)
        return np.array([o["cost"]["total"] for o in out]), out

    def price(self, hours, xs, q, e, tgt, fc, state, recorded_e=None):
        """Hourly results and the cost terms of one simulated run (5-minute arrays)."""
        cfg = self.cfg
        obs = unit.hourly(np.asarray(house.observe(self.p, xs)))
        running = q > 0
        lw = np.where(running, tgt, np.nan).reshape(-1, unit.PER_HOUR)
        lw_h = np.array([np.nanmean(r) if np.isfinite(r).any() else np.nan for r in lw])
        hp_kwh = unit.hourly(e if recorded_e is None else recorded_e)
        imp, feed, soc = battery(fc.pv_kw, fc.other_load_kw + hp_kwh, state.soc)
        wear, wear_end = costs.floor_wear(list(lw_h), state.wear, cfg)
        dining = list(obs[:, 0])
        terms = {"energy": costs.energy(imp.sum(), feed.sum(), cfg), "comfort": costs.comfort(dining, hours, cfg),
                 "too_warm": costs.too_warm(dining, cfg), "floor_wear": wear,
                 "stored_heat": self.stored_heat_cost(state.x, xs[-1], fc),
                 "battery_end": self.battery_end_cost(state.soc, soc)}
        terms["total"] = sum(terms.values())
        return {"cost": terms, "dining": obs[:, 0], "corridor": obs[:, 1], "leaving_water": lw_h,
                "hp_kwh": hp_kwh, "import_kwh": imp, "feed_in_kwh": feed, "soc_end": soc, "wear_end": wear_end,
                "below_edge_h": sum(t < costs.edge(h, cfg) for t, h in zip(dining, hours)),
                "above_warm_h": sum(t > cfg["too_warm"]["threshold_c"] for t in dining)}

    def stored_heat_cost(self, x_start, x_end, fc):
        """What buying back the heat the house lost over the plan would cost: without this
        term, switching off in the plan's last hours looks free (an end-of-horizon effect)."""
        lost = heat_content(self.p, x_start) - heat_content(self.p, x_end)
        c = self.stored_heat_cop(float(np.mean(fc.outdoor[-24:])))
        return lost * self.cfg["energy"]["import_eur_per_kwh"] / c

    def battery_end_cost(self, soc_start, soc_end):
        """The battery's charge at the plan's end, valued like the stored heat (principal,
        2026-12-10): energy it lacks at the end is bought later at the import price, energy it
        holds more saves that, both through one direction's loss."""
        return (soc_start - soc_end) * headroom.BATTERY_KWH * headroom.ETA * self.cfg["energy"]["import_eur_per_kwh"]

    def make(self, fc, state, baseline_shift, previous=None):
        """The cheapest plan of the family; baseline_shift: the unit's own hourly shifts.
        previous: the plan made before, as (on, shift) for these 48 hours (shifts the unit
        takes). The search then starts from it too, before the other starts, so the new plan
        never costs more than the previous one carried on and is a different one only if
        that is cheaper. Off windows are added to those the previous plan has."""
        fc.check()
        if not np.isfinite(state.soc):
            raise Missing(f"battery state of charge at {fc.start:%Y-%m-%d %H:%M} UTC")
        starts = [(np.ones(HOURS), np.asarray(baseline_shift, float)), (np.ones(HOURS), np.zeros(HOURS))]
        if previous is not None:
            starts.insert(0, tuple(np.asarray(a, float) for a in previous))
        best_cost, best = math.inf, None
        for on, shift in starts:
            cost, on, shift = self._descend(fc, state, on.copy(), shift.copy())
            for _ in range(self.max_off_windows):
                cand_on = [on]
                for s in range(HOURS):
                    for n in self.off_lengths:
                        if s + n <= HOURS and on[s:s + n].all():
                            c = on.copy()
                            c[s:s + n] = 0
                            cand_on.append(c)
                cand_on = np.array(cand_on)
                totals, _ = self.evaluate(fc, state, cand_on, np.repeat(shift[None], len(cand_on), 0))
                if totals.argmin() == 0:
                    break
                on = cand_on[totals.argmin()]
                cost, on, shift = self._descend(fc, state, on, shift)
            if cost < best_cost:
                best_cost, best = cost, (on, shift)
        on, shift = best
        if self.effective_shift:
            # a shift beyond the unit's limits does what the clipped one does: give that one
            curve = np.asarray(unit.curve(fc.outdoor))
            shift = np.asarray(unit.target(fc.outdoor, shift, self.cfg["limits"])) - curve
        _, details = self.evaluate(fc, state, on[None], shift[None])
        return {"start": fc.start, "on": on, "shift": shift, **details[0]}

    def _descend(self, fc, state, on, shift):
        cost = self.evaluate(fc, state, on[None], shift[None])[0][0]
        shifts = self.shifts
        for block in self.blocks:
            for _ in range(SWEEPS):
                improved = False
                for b in range(0, HOURS, block):
                    if not on[b:b + block].any():
                        continue  # the shift does nothing while room heating is off
                    cand = np.repeat(shift[None], shifts.size, 0)
                    cand[:, b:b + block] = shifts[:, None]
                    totals, _ = self.evaluate(fc, state, np.repeat(on[None], shifts.size, 0), cand)
                    if totals.min() < cost - 1e-6:
                        cost, shift, improved = totals.min(), cand[totals.argmin()], True
                if not improved:
                    break
        return cost, on, shift
