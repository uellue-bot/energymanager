"""Replay recorded days: plan every 6 h on the forecasts as issued, run each plan's first
6 h on what actually happened, and compare with the heating as it ran (spec
room-heating-plan: replay; design decision 7). Advice only: no device is contacted.

    python replay.py DATA/fit.npz DATA/unit.json DATA/forecasts.csv DATA/replay [--sensitivity]

DATA/fit.npz from fit_two_zone.py (fitted over the whole record), DATA/unit.json from
unit.py, DATA/forecasts.csv from extract_forecasts.py; the first and last planning starts
are those in the forecasts. Writes DATA/replay.md (the report) and DATA/replay.png. Keep
DATA outside the repository: the record shows when the house was empty.

Both runs, the plans' and the baseline's, use the same unit and house model on the measured
weather, PV, household load and tank heating, from the same start state, so the model's
errors largely cancel in the comparison; the report gives those errors against the
thermometers and the measured electricity next to it. The baseline runs the recorded on/off
state with the unit's curve and daily shift schedule; the plan's run carries its own state
from one plan to the next.
"""
import copy
import csv
import datetime as dt
import json
import sys
from types import SimpleNamespace

import matplotlib
import numpy as np

import costs
import house
import plan
import unit

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

TZ = plan.TZ
EVERY_H = 6
HISTORY_DAYS = 7  # household load profile for the plan: the mean by hour of day before the start


def read_forecasts(path):
    by_start = {}
    for r in csv.DictReader(open(path)):
        start = dt.datetime.fromisoformat(r["issued_at"]).replace(tzinfo=dt.timezone.utc)
        num = lambda x: float(x) if x else np.nan
        by_start.setdefault(start, []).append((num(r["temperature_2m"]), num(r["pv_kwh"]), num(r["soc"])))
    return {s: np.array(v) for s, v in by_start.items()}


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


class Run:
    """One trajectory (plan or baseline): hourly records, and its state carried along."""

    def __init__(self, state):
        self.state = state
        self.hours, self.dining, self.corridor, self.lw = [], [], [], []
        self.hp, self.imp, self.feed, self.on = [], [], [], []

    def add(self, hours, xs, q, tgt, e, on5, measured, p):
        obs = unit.hourly(np.asarray(house.observe(p, xs)))
        lw = np.where(q > 0, tgt, np.nan).reshape(-1, unit.PER_HOUR)
        hp = unit.hourly(e)
        imp, feed, soc = plan.battery(measured.pv_kw, measured.other_load_kw + hp, self.state.soc)
        self.hours += hours
        self.dining += list(obs[:, 0])
        self.corridor += list(obs[:, 1])
        self.lw += [np.nanmean(r) if np.isfinite(r).any() else np.nan for r in lw]
        self.hp += list(hp)
        self.imp += list(imp)
        self.feed += list(feed)
        self.on += list(on5)
        self.state.soc = soc


def price_days(run, wear0, cfg):
    """Per local day: the cost terms and counts of a run, with the figures of cfg."""
    days, e = {}, wear0
    for day in sorted({h.date() for h in run.hours}):
        idx = [i for i, h in enumerate(run.hours) if h.date() == day]
        hrs = [run.hours[i] for i in idx]
        din = [run.dining[i] for i in idx]
        wear, e = costs.floor_wear([run.lw[i] for i in idx], e, cfg)
        imp, feed = sum(run.imp[i] for i in idx), sum(run.feed[i] for i in idx)
        on = np.array(run.on[idx[0] * unit.PER_HOUR:(idx[-1] + 1) * unit.PER_HOUR]) > 0.5
        prev = run.on[idx[0] * unit.PER_HOUR - 1] > 0.5 if idx[0] else True
        restarts = int(np.sum(on[1:] & ~on[:-1]) + (on[0] and not prev))
        terms = {"energy": costs.energy(imp, feed, cfg), "comfort": costs.comfort(din, hrs, cfg),
                 "too_warm": costs.too_warm(din, cfg), "floor_wear": wear}
        terms["total"] = sum(terms.values())
        lw = np.array([run.lw[i] for i in idx], float)
        days[day] = terms | {"hours": len(idx), "below_edge_h": sum(t < costs.edge(h, cfg) for t, h in zip(din, hrs)),
                             "above_warm_h": sum(t > cfg["too_warm"]["threshold_c"] for t in din),
                             "restarts": restarts, "hp_kwh": sum(run.hp[i] for i in idx), "import_kwh": imp,
                             "feed_in_kwh": feed, "lw_max": float(np.nanmax(lw)) if np.isfinite(lw).any() else np.nan}
    return days


def replay(d, p, k, forecasts, cfg, log=print):
    planner = plan.Planner(p, k, cfg)
    t = d["t"]
    local = [dt.datetime.fromtimestamp(x, TZ) for x in t]
    local_hour = np.array([h.hour for h in local])
    other = np.clip(d["total_load"] - d["space_heating"], 0, None)
    starts = sorted(forecasts)
    gaps = {b - a for a, b in zip(starts, starts[1:])}
    if gaps - {dt.timedelta(hours=EVERY_H)}:
        raise ValueError(f"planning starts must be {EVERY_H} h apart without gaps; found steps {sorted(gaps)}")
    i0 = int(np.searchsorted(t, starts[0].timestamp()))
    wear0 = wear_history(d, i0, cfg)
    soc0 = float(forecasts[starts[0]][0, 2])
    if not np.isfinite(soc0):
        raise plan.Missing(f"state of charge before {starts[0]:%Y-%m-%d %H:%M} UTC")
    x0 = d["states"][i0 - 1]
    carry0 = (float(d["heating_on"][i0 - 1]), 0.0, 1e9)
    runs = {"plan": Run(plan.State(x0, wear0, soc0, carry0)), "baseline": Run(plan.State(x0, wear0, soc0, carry0))}
    plans, refused, last = [], [], None
    for start in starts:
        i = int(np.searchsorted(t, start.timestamp()))
        n = EVERY_H * unit.PER_HOUR
        if i + n > t.size or abs(t[i] - start.timestamp()) > 1:
            log(f"  {start:%Y-%m-%d %H:%M} UTC: the record does not cover the next {EVERY_H} h; replay ends")
            break
        f = forecasts[start]
        plan_hours = [(start + dt.timedelta(hours=h)).astimezone(TZ) for h in range(plan.HOURS)]
        fc = plan.Forecast(start, f[:, 0], f[:, 1], hour_profile(d["household"], local_hour, i, plan_hours),
                           hour_profile(other, local_hour, i, plan_hours),
                           np.full(plan.HOURS, d["wind"][max(0, i - 24 * unit.PER_HOUR):i].mean()))
        try:
            pl = planner.make(fc, runs["plan"].state, [unit.baseline_shift(h) for h in plan_hours])
            plans.append(pl)
        except plan.Missing as why:
            # spec: no plan on invented values; the previous plan's next hours run on, as a
            # controller would keep its last plan, or the unit's own settings without one
            refused.append(f"{start:%Y-%m-%d %H:%M} UTC: {why}")
            log(f"  {start:%Y-%m-%d %H:%M} UTC: no plan ({why})")
            if last is None:
                pl = {"on": np.ones(plan.HOURS), "shift": np.array([unit.baseline_shift(h) for h in plan_hours])}
            else:
                pl = {"on": np.r_[last["on"][EVERY_H:], np.ones(EVERY_H)],
                      "shift": np.r_[last["shift"][EVERY_H:], last["shift"][-EVERY_H:]], "cost": last.get("cost")}
        last = pl
        sl = slice(i, i + n)
        hours = [local[j] for j in range(i, i + n, unit.PER_HOUR)]
        measured = SimpleNamespace(pv_kw=unit.hourly(d["pv"][sl]), other_load_kw=unit.hourly(other[sl]))
        shifts_base = np.array([unit.baseline_shift(h) for h in local[sl]])
        for name, on5, shift5, rise in (
                ("plan", np.repeat(pl["on"][:EVERY_H], unit.PER_HOUR), np.repeat(pl["shift"][:EVERY_H], unit.PER_HOUR),
                 planner.rise),
                ("baseline", d["heating_on"][sl], shifts_base, None)):
            r = runs[name]
            drive = {"outdoor": d["outdoor"][sl], "pv": d["pv"][sl], "household": d["household"][sl],
                     "wind": d["wind"][sl], "on": on5, "tank": d["tank"][sl],
                     "target": unit.target(d["outdoor"][sl], shift5, cfg["limits"])}
            xs, q, e, tgt, carry = unit.simulate(p, k, r.state.x, drive, rise, planner.window, r.state.carry)
            r.add(hours, np.asarray(xs), np.asarray(q), np.asarray(tgt), np.asarray(e), list(on5), measured, p)
            r.state.x = np.asarray(xs[-1])
            r.state.carry = tuple(float(c) for c in carry[1:])
            _, r.state.wear = costs.floor_wear(r.lw[-EVERY_H:], r.state.wear, cfg)
        if plans and pl is plans[-1]:
            log(f"  {start:%Y-%m-%d %H:%M} UTC planned: expected {pl['cost']['total']:.2f} € over 48 h,"
                f" off {int(plan.HOURS - pl['on'].sum())} h, shifts {pl['shift'][:EVERY_H].astype(int).tolist()} first 6 h")
    return runs, plans, wear0, i0, refused


CALIBRATE_OFFSETS = np.arange(-2.0, 2.01, 0.5)
CALIBRATE_EDGES = np.arange(18.0, 19.51, 0.1)
CALIBRATE_STEEPNESS = (0.25, 0.5, 1.0, 2.0, 4.0)  # factors on the comfort shares


def least(offsets, totals):
    """The offset of least cost: a parabola through the least three."""
    j = int(np.clip(totals.argmin(), 1, len(totals) - 2))
    a, b, _ = np.polyfit(offsets[j - 1:j + 2], totals[j - 1:j + 2], 2)
    return float(np.clip(-b / (2 * a), offsets[0], offsets[-1])) if a > 0 else float(offsets[totals.argmin()])


def calibrate(d, p, k, cfg, i0, n_hours, wear0, soc0):
    """The comfort edge and steepness at which the unit's own settings are cheapest within
    their own freedom (principal, 2026-12-09: the curve and schedule were tuned by hand, so
    they should sit near a minimum). The baseline run moved along its two degrees of freedom:
    the level (the whole shift schedule) and day against night (day hours up, the comfort
    cost's night hours down by the same amount). For each edge and factor on the comfort
    shares: the least-cost move along each. Returns {(edge, factor): (level, day_night)}."""
    sl = slice(i0, i0 + n_hours * unit.PER_HOUR)
    local = [dt.datetime.fromtimestamp(x, TZ) for x in d["t"][sl]]
    other = np.clip(d["total_load"] - d["space_heating"], 0, None)[sl]
    measured = SimpleNamespace(pv_kw=unit.hourly(d["pv"][sl]), other_load_kw=unit.hourly(other))
    base_shift = np.array([unit.baseline_shift(h) for h in local])
    day = np.array([0.0 if costs.is_night(h, cfg) else 1.0 for h in local]) * 2 - 1
    runs = {}
    for direction, along in (("level", np.ones_like(day)), ("day_night", day)):
        for off in CALIBRATE_OFFSETS:
            drive = {"outdoor": d["outdoor"][sl], "pv": d["pv"][sl], "household": d["household"][sl],
                     "wind": d["wind"][sl], "on": d["heating_on"][sl], "tank": d["tank"][sl],
                     "target": unit.target(d["outdoor"][sl], base_shift + off * along, cfg["limits"])}
            xs, q, e, tgt, _ = unit.simulate(p, k, d["states"][i0 - 1], drive, None, 2.0,
                                             (float(d["heating_on"][i0 - 1]), 0.0, 1e9))
            r = Run(plan.State(d["states"][i0 - 1], wear0, soc0))
            r.add(local[::unit.PER_HOUR], np.asarray(xs), np.asarray(q), np.asarray(tgt), np.asarray(e),
                  list(d["heating_on"][sl]), measured, p)
            runs[direction, float(off)] = (r, plan.heat_content(p, np.asarray(xs[-1])))
    out = {}
    for edge in CALIBRATE_EDGES:
        for factor in CALIBRATE_STEEPNESS:
            c2 = copy.deepcopy(cfg)
            c2["comfort"]["edge_c"] = float(edge)
            c2["comfort"]["share_points"] = [[kb, s * factor] for kb, s in cfg["comfort"]["share_points"]]
            best = []
            for direction in ("level", "day_night"):
                ref = runs[direction, 0.0][1]
                # heat left in the house at the end, against no move, bought back at a COP of 3.5
                totals = np.array([summary(price_days(runs[direction, float(o)][0], wear0, c2))["total"]
                                   - (runs[direction, float(o)][1] - ref) * cfg["energy"]["import_eur_per_kwh"] / 3.5
                                   for o in CALIBRATE_OFFSETS])
                best.append(least(CALIBRATE_OFFSETS, totals))
            out[round(float(edge), 2), factor] = tuple(best)
    return out


BLOCK_STARTS = range(0, 24, 3)  # a fixed daily schedule: one shift per 3 hours of local time


def fixed_run(d, p, k, cfg, i0, n_hours, wear0, soc0, shift5, on5, rise=None):
    """Unit and house model over a whole period with a fixed shift per 5-minute step and the
    given on/off state (with rise, the restart limit applies); returns the run and the
    house's heat content at the end."""
    sl = slice(i0, i0 + n_hours * unit.PER_HOUR)
    local = [dt.datetime.fromtimestamp(x, TZ) for x in d["t"][sl]]
    other = np.clip(d["total_load"] - d["space_heating"], 0, None)[sl]
    measured = SimpleNamespace(pv_kw=unit.hourly(d["pv"][sl]), other_load_kw=unit.hourly(other))
    drive = {"outdoor": d["outdoor"][sl], "pv": d["pv"][sl], "household": d["household"][sl],
             "wind": d["wind"][sl], "on": on5, "tank": d["tank"][sl],
             "target": unit.target(d["outdoor"][sl], shift5, cfg["limits"])}
    xs, q, e, tgt, _ = unit.simulate(p, k, d["states"][i0 - 1], drive, rise, cfg["limits"]["restart_window_h"],
                                     (float(d["heating_on"][i0 - 1]), 0.0, 1e9))
    r = Run(plan.State(d["states"][i0 - 1], wear0, soc0))
    r.add(local[::unit.PER_HOUR], np.asarray(xs), np.asarray(q), np.asarray(tgt), np.asarray(e), list(on5), measured, p)
    return r, plan.heat_content(p, np.asarray(xs[-1]))


def compare_schedules(d, p, k, cfg, i0, n_hours, wear0, soc0, on5, optimizer):
    """The unit's own settings, the curve without the daily shift schedule, the best fixed
    daily schedule (one shift per 3 hours, the same every day, chosen by coordinate descent
    over the whole period, so with hindsight) and the optimizer's run (optimizer: (Run, heat
    at the end)). Totals are evened out for the heat left in the house against the settings'
    run, at a COP of 3.5. Returns {name: (summary, evened total, schedule or None)}."""
    sl = slice(i0, i0 + n_hours * unit.PER_HOUR)
    local = [dt.datetime.fromtimestamp(x, TZ) for x in d["t"][sl]]
    block = np.array([h.hour // 3 for h in local])
    settings = np.array([unit.baseline_shift(h) for h in local])
    price = cfg["energy"]["import_eur_per_kwh"] / 3.5
    ref = fixed_run(d, p, k, cfg, i0, n_hours, wear0, soc0, settings, on5)
    evened = lambda run, heat: summary(price_days(run, wear0, cfg))["total"] - (heat - ref[1]) * price
    rise = cfg["limits"]["restart_rise_max_k"]
    hour = np.array([h.hour for h in local])

    def cost(shifts, on):
        return evened(*fixed_run(d, p, k, cfg, i0, n_hours, wear0, soc0, shifts[block], on, rise))

    def descend(best, on, sweeps):
        best_cost = cost(best, on)
        for _ in range(sweeps):
            improved = False
            for b in range(len(BLOCK_STARTS)):
                for v in plan.SHIFTS:
                    cand = best.copy()
                    cand[b] = v
                    c = cost(cand, on)
                    if c < best_cost - 1e-6:
                        best, best_cost, improved = cand, c, True
            if not improved:
                break
        return best, best_cost

    best, best_cost = descend(np.array([unit.baseline_shift(local[0].replace(hour=b, minute=0))
                                        for b in BLOCK_STARTS]), on5, 3)
    # a daily off window on top: start on the hour, 1 to 8 hours, the same every day
    window, win_best, win_cost = None, best, best_cost
    for s in range(24):
        for n in range(1, 9):
            on = on5 * ~np.isin(hour, [(s + j) % 24 for j in range(n)])
            c = cost(best, on)
            if c < win_cost - 1e-6:
                window, win_cost = (s, n), c
    on_win = on5 if window is None else on5 * ~np.isin(hour, [(window[0] + j) % 24 for j in range(window[1])])
    if window is not None:
        win_best, win_cost = descend(best, on_win, 2)
    out = {}
    for name, run, sched in (
            ("your settings", ref, None),
            ("curve only", fixed_run(d, p, k, cfg, i0, n_hours, wear0, soc0, np.zeros(len(local)), on5), None),
            ("best fixed schedule", fixed_run(d, p, k, cfg, i0, n_hours, wear0, soc0, best[block], on5, rise), best),
            ("best fixed schedule and off window",
             fixed_run(d, p, k, cfg, i0, n_hours, wear0, soc0, win_best[block], on_win, rise),
             win_best if window is None else (win_best, window)),
            ("optimizer", optimizer, None)):
        out[name] = (summary(price_days(run[0], wear0, cfg)), evened(*run), sched)
    return out


def describe(sched):
    """A fixed schedule as text: shifts per 3-hour block, and the daily off window if any."""
    if sched is None:
        return ""
    shifts, window = sched if isinstance(sched, tuple) else (sched, None)
    text = " ".join(f"{h:02d}h {v:+.0f}" for h, v in zip(BLOCK_STARTS, shifts))
    return text if window is None else f"{text}; off {window[0]:02d}:00 for {window[1]} h"


def schedules_table(cmp):
    rows = [[name, f"{tot:.2f}", f"{s['energy']:.2f}", f"{s['comfort']:.2f}", f"{s['hp_kwh']:.1f}", f"{s['import_kwh']:.1f}",
             f"{s['below_edge_h']:.0f}", f"{s['above_warm_h']:.0f}", f"{s['restarts']:.0f}",
             describe(sched)] for name, (s, tot, sched) in cmp.items()]
    return fmt_table(rows, ["", "total € (evened)", "energy €", "comfort €", "heat pump kWh", "import kWh",
                            "h below edge", "h above 21 °C", "restarts", "schedule (local start: shift K)"])


def summary(days):
    keys = ("total", "energy", "comfort", "too_warm", "floor_wear", "below_edge_h", "above_warm_h", "restarts",
            "hp_kwh", "import_kwh", "feed_in_kwh")
    return {k: sum(v[k] for v in days.values()) for k in keys}


def model_error(d, runs, i0):
    """The baseline run against what was measured, per day: dining and corridor thermometers,
    heat pump electricity for room heating, leaving water while heating the floor."""
    base = runs["baseline"]
    n = len(base.hours) * unit.PER_HOUR
    sl = slice(i0, i0 + n)
    Y = d["Y"][sl]
    measured_hp = unit.hourly(d["space_heating"][sl])
    lw_meas = unit.hourly(np.where((d["space_heating"][sl] > 0.3) & (d["tank"][sl] == 0), d["leaving_water"][sl], np.nan))
    out = {}
    for day in sorted({h.date() for h in base.hours}):
        idx = np.array([i for i, h in enumerate(base.hours) if h.date() == day])
        err = lambda m, y: float(np.sqrt(np.nanmean((m - y) ** 2))) if np.isfinite(y).any() else np.nan
        dy = np.array([base.dining[i] for i in idx]) - unit.hourly(Y[:, 0][:n])[idx]
        out[day] = {"dining_bias": float(np.nanmean(dy)), "dining_rmse": err(np.array(base.dining)[idx], unit.hourly(Y[:, 0][:n])[idx]),
                    "corridor_rmse": err(np.array(base.corridor)[idx], unit.hourly(Y[:, 1][:n])[idx]),
                    "hp_model": float(np.array(base.hp)[idx].sum()), "hp_measured": float(measured_hp[idx].sum()),
                    "lw_rmse": err(np.array(base.lw)[idx], lw_meas[idx])}
    return out


SENSITIVE = [("energy", "import_eur_per_kwh"), ("energy", "feed_in_eur_per_kwh"), ("comfort", "rent_eur_per_month"),
             ("comfort", "night_offset_k"), ("too_warm", "anchor_eur_per_day"), ("floor_wear", "anchor_eur_per_day"),
             ("floor_wear", "time_constant_h")]


def fmt_table(rows, header):
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def main(fit_path, unit_path, forecast_path, out, *flags):
    cfg = costs.load()
    p, dz = house.load_fit(fit_path)
    d = {k: dz[k] for k in dz.files}
    k = json.load(open(unit_path))["K_kw_per_k"]
    forecasts = read_forecasts(forecast_path)
    runs, plans, wear0, i0, refused = replay(d, p, k, forecasts, cfg)
    days = {name: price_days(r, wear0, cfg) for name, r in runs.items()}
    err = model_error(d, runs, i0)
    rep = [f"# Replay of room-heating plans, {min(days['plan'])} to {max(days['plan'])}", "",
           f"Unit model K = {k:.3f} kW/K; ETA = {p['ETA']}; {len(plans)} plans, one every {EVERY_H} h.", "",
           f"Starts without a plan (the previous plan ran on): {len(refused)}"
           + "".join(f"\n- {r}" for r in refused), "",
           "## Cost figures used", "", "```", json.dumps(cfg, indent=1), "```", "",
           "## Per day: plan against baseline (both on the model)", ""]
    rows = []
    for day in days["plan"]:
        a, b = days["plan"][day], days["baseline"][day]
        rows.append([str(day), f"{a['hours']}"] + [f"{a[x]:.2f} / {b[x]:.2f}" for x in
                    ("total", "energy", "comfort", "too_warm", "floor_wear")]
                    + [f"{a[x]:.0f} / {b[x]:.0f}" for x in ("below_edge_h", "above_warm_h", "restarts")]
                    + [f"{a['hp_kwh']:.1f} / {b['hp_kwh']:.1f}", f"{a['import_kwh']:.1f} / {b['import_kwh']:.1f}",
                       f"{a['lw_max']:.1f} / {b['lw_max']:.1f}"])
    rep.append(fmt_table(rows, ["day", "hours", "total €", "energy €", "comfort €", "too warm €", "floor wear €",
                                "h below edge", "h above 21 °C", "restarts", "heat pump kWh", "import kWh",
                                "max leaving water °C"]))
    sp, sb = summary(days["plan"]), summary(days["baseline"])
    stored = plan.heat_content(p, runs["plan"].state.x) - plan.heat_content(p, runs["baseline"].state.x)
    rep += ["", "## Totals (plan / baseline)", "",
            fmt_table([[x, f"{sp[x]:.2f}", f"{sb[x]:.2f}", f"{sp[x] - sb[x]:+.2f}"] for x in sp],
                      ["figure", "plan", "baseline", "plan − baseline"]),
            "", f"At the end the plan's house holds {stored:+.1f} kWh of heat against the baseline's"
            f" ({-stored * cfg['energy']['import_eur_per_kwh'] / 3.5:+.2f} € to even out at a COP of 3.5), not in the totals.",
            "", "## The model against what was measured (baseline run)", "",
            fmt_table([[str(dd), f"{v['dining_bias']:+.2f}", f"{v['dining_rmse']:.2f}", f"{v['corridor_rmse']:.2f}",
                        f"{v['hp_model']:.1f}", f"{v['hp_measured']:.1f}", f"{v['lw_rmse']:.2f}"] for dd, v in err.items()],
                      ["day", "dining bias K", "dining RMSE K", "corridor RMSE K", "heat pump kWh model",
                       "measured", "leaving water RMSE K"])]
    if "--schedules" in flags:
        n_h = len(runs["baseline"].hours)
        cmp = compare_schedules(d, p, k, cfg, i0, n_h, wear0, float(forecasts[min(forecasts)][0, 2]),
                                d["heating_on"][i0:i0 + n_h * unit.PER_HOUR],
                                (runs["plan"], plan.heat_content(p, runs["plan"].state.x)))
        rep += ["", "## Your settings, the curve alone, the best fixed daily schedule and the optimizer", "",
                "All with the recorded on/off state except the optimizer, which plans its own. The best fixed"
                " schedule is chosen with hindsight over the whole period; the optimizer plans on the forecasts"
                " as issued.", "", schedules_table(cmp)]
    if "--calibrate" in flags:
        cal = calibrate(d, p, k, cfg, i0, len(runs["baseline"].hours), wear0, float(forecasts[min(forecasts)][0, 2]))
        rep += ["", "## Calibration: the comfort figures at which the unit's own settings are cheapest", "",
                "The baseline (recorded on/off state kept) moved along its two degrees of freedom: the level of the"
                " whole shift schedule, and day against night. Each cell: the least-cost move along each, in K"
                " (level / day against night), for an edge on the model's dining room value and a factor on the"
                " comfort shares. Where both are near 0, the hand-tuned settings agree with the cost figures.", "",
                fmt_table([[f"{e:.1f}"] + [f"{cal[e, f][0]:+.2f} / {cal[e, f][1]:+.2f}" for f in CALIBRATE_STEEPNESS]
                           for e in sorted({e for e, _ in cal})],
                          ["edge °C"] + [f"shares × {f}" for f in CALIBRATE_STEEPNESS])]
    if "--sensitivity" in flags:
        rep += ["", "## Sensitivity: each figure halved and doubled", "",
                "Totals of the plan's run; euros at the starting figures, so that the rows compare.", ""]
        rows = []
        for section, key in SENSITIVE:
            for factor in (0.5, 2.0):
                c2 = copy.deepcopy(cfg)
                c2[section][key] *= factor
                r2, _, _, _, _ = replay(d, p, k, forecasts, c2, log=lambda *_: None)
                s2 = summary(price_days(r2["plan"], wear0, cfg))
                rows.append([f"{section}.{key} × {factor}", f"{s2['total'] - sp['total']:+.2f}",
                             f"{s2['energy'] - sp['energy']:+.2f}", f"{s2['below_edge_h'] - sp['below_edge_h']:+.0f}",
                             f"{s2['above_warm_h'] - sp['above_warm_h']:+.0f}", f"{s2['floor_wear'] - sp['floor_wear']:+.2f}",
                             f"{s2['restarts'] - sp['restarts']:+.0f}", f"{s2['hp_kwh'] - sp['hp_kwh']:+.1f}"])
                print(f"  sensitivity {section}.{key} x {factor}: done")
        rep.append(fmt_table(rows, ["figure", "total €", "energy €", "h below edge", "h above 21 °C", "floor wear €",
                                    "restarts", "heat pump kWh"]))
    open(out + ".md", "w").write("\n".join(rep) + "\n")
    print("\n".join(rep[rep.index("## Totals (plan / baseline)"):]))

    hrs = runs["plan"].hours
    pv_h = unit.hourly(d["pv"][i0:i0 + len(hrs) * unit.PER_HOUR])
    with open(out + "_hourly.csv", "w") as f:  # by hour, for a closer look at single days (E4)
        f.write("local_hour,pv_kwh,plan_hp_kwh,baseline_hp_kwh,plan_import_kwh,baseline_import_kwh,"
                "plan_dining,baseline_dining\n")
        a, b = runs["plan"], runs["baseline"]
        for j, h in enumerate(hrs):
            f.write(f"{h:%Y-%m-%dT%H:%M},{pv_h[j]:.3f},{a.hp[j]:.3f},{b.hp[j]:.3f},{a.imp[j]:.3f},{b.imp[j]:.3f},"
                    f"{a.dining[j]:.2f},{b.dining[j]:.2f}\n")
    fig, axes = plt.subplots(3, 1, figsize=(13, 9), sharex=True, constrained_layout=True)
    for name, c in (("plan", "C1"), ("baseline", "C0")):
        r = runs[name]
        axes[0].plot(hrs, r.dining, c, label=f"{name}: dining room (model)")
        axes[1].plot(hrs, r.lw, c, lw=0.8, label=f"{name}: leaving water while heating the floor")
        axes[2].plot(hrs, r.hp, c, lw=0.8, label=f"{name}: heat pump kWh per hour")
    axes[0].plot(hrs, [costs.edge(h, cfg) for h in hrs], "k:", lw=0.8, label="comfort edge")
    axes[2].plot(hrs, unit.hourly(d["pv"][i0:i0 + len(hrs) * unit.PER_HOUR]), "C2", lw=0.6, label="PV kW (measured)")
    for ax in axes:
        ax.legend(fontsize=7)
    fig.savefig(out + ".png", dpi=85)


if __name__ == "__main__":
    main(*sys.argv[1:])
