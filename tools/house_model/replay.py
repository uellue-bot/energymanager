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


def hour_profile(values, local_hours, end, start_hour):
    """Mean by local hour of day over the HISTORY_DAYS before index end, for 48 hours from
    start_hour."""
    lo = max(0, end - HISTORY_DAYS * 24 * unit.PER_HOUR)
    v, h = values[lo:end], local_hours[lo:end]
    means = np.array([v[h == k].mean() if (h == k).any() else np.nan for k in range(24)])
    return means[(start_hour + np.arange(plan.HOURS)) % 24]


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
    i0 = int(np.searchsorted(t, starts[0].timestamp()))
    # floor wear before the first start: the recorded leaving water while heating the floor
    running = (d["space_heating"] > 0.3) & (d["tank"] == 0)
    excess = np.where(running, np.maximum(0.0, d["leaving_water"] - cfg["floor_wear"]["threshold_c"]), 0.0)
    wear0 = costs.wear_average(list(unit.hourly(excess[:i0 - i0 % unit.PER_HOUR])), cfg)
    soc0 = float(forecasts[starts[0]][0, 2])
    x0 = d["states"][i0 - 1]
    carry0 = (float(d["heating_on"][i0 - 1]), 0.0, 1e9)
    runs = {"plan": Run(plan.State(x0, wear0, soc0, carry0)), "baseline": Run(plan.State(x0, wear0, soc0, carry0))}
    plans = []
    for start in starts:
        i = int(np.searchsorted(t, start.timestamp()))
        n = EVERY_H * unit.PER_HOUR
        if i + n > t.size or abs(t[i] - start.timestamp()) > 1:
            log(f"  {start:%Y-%m-%d %H:%M} UTC: the record does not cover the next {EVERY_H} h; replay ends")
            break
        f = forecasts[start]
        fc = plan.Forecast(start, f[:, 0], f[:, 1], hour_profile(d["household"], local_hour, i, local[i].hour),
                           hour_profile(other, local_hour, i, local[i].hour),
                           np.full(plan.HOURS, d["wind"][max(0, i - 24 * unit.PER_HOUR):i].mean()))
        pl = planner.make(fc, runs["plan"].state,[unit.baseline_shift((start + dt.timedelta(hours=h)).astimezone(TZ))
                                   for h in range(plan.HOURS)])
        plans.append(pl)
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
        log(f"  {start:%Y-%m-%d %H:%M} UTC planned: expected {pl['cost']['total']:.2f} € over 48 h,"
            f" off {int(plan.HOURS - pl['on'].sum())} h, shifts {pl['shift'][:EVERY_H].astype(int).tolist()} first 6 h")
    return runs, plans, wear0, i0


CALIBRATE_OFFSETS = np.arange(-2.0, 2.01, 0.5)
CALIBRATE_EDGES = np.arange(17.5, 19.51, 0.25)


def calibrate(d, p, k, cfg, i0, n_hours, wear0, soc0):
    """The comfort edge at which the unit's own settings are cheapest within their own freedom
    (principal, 2026-12-09: the curve and schedule were tuned by hand, so they should sit near
    a minimum): the baseline run with its whole shift schedule moved by each offset, priced
    with each edge; returns, per edge, the offset of least cost (parabola through the least
    three) and the cost by offset."""
    sl = slice(i0, i0 + n_hours * unit.PER_HOUR)
    local = [dt.datetime.fromtimestamp(x, TZ) for x in d["t"][sl]]
    other = np.clip(d["total_load"] - d["space_heating"], 0, None)[sl]
    measured = SimpleNamespace(pv_kw=unit.hourly(d["pv"][sl]), other_load_kw=unit.hourly(other))
    base_shift = np.array([unit.baseline_shift(h) for h in local])
    runs = []
    for off in CALIBRATE_OFFSETS:
        drive = {"outdoor": d["outdoor"][sl], "pv": d["pv"][sl], "household": d["household"][sl],
                 "wind": d["wind"][sl], "on": d["heating_on"][sl], "tank": d["tank"][sl],
                 "target": unit.target(d["outdoor"][sl], base_shift + off, cfg["limits"])}
        xs, q, e, tgt, _ = unit.simulate(p, k, d["states"][i0 - 1], drive, None, 2.0,
                                         (float(d["heating_on"][i0 - 1]), 0.0, 1e9))
        r = Run(plan.State(d["states"][i0 - 1], wear0, soc0))
        r.add(local[::unit.PER_HOUR], np.asarray(xs), np.asarray(q), np.asarray(tgt), np.asarray(e),
              list(d["heating_on"][sl]), measured, p)
        runs.append((r, plan.heat_content(p, np.asarray(xs[-1]))))
    out = {}
    ref_heat = runs[list(CALIBRATE_OFFSETS).index(0.0)][1]
    for edge in CALIBRATE_EDGES:
        c2 = copy.deepcopy(cfg)
        c2["comfort"]["edge_c"] = float(edge)
        totals = []
        for r, heat in runs:
            s = summary(price_days(r, wear0, c2))
            # heat left in the house at the end, against no offset, at a COP of 3.5
            totals.append(s["total"] - (heat - ref_heat) * cfg["energy"]["import_eur_per_kwh"] / 3.5)
        totals = np.array(totals)
        j = int(np.clip(totals.argmin(), 1, len(totals) - 2))
        a, b, _ = np.polyfit(CALIBRATE_OFFSETS[j - 1:j + 2], totals[j - 1:j + 2], 2)
        best = float(np.clip(-b / (2 * a), CALIBRATE_OFFSETS[0], CALIBRATE_OFFSETS[-1])) if a > 0 else float(CALIBRATE_OFFSETS[totals.argmin()])
        out[float(edge)] = (best, totals)
    return out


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
    runs, plans, wear0, i0 = replay(d, p, k, forecasts, cfg)
    days = {name: price_days(r, wear0, cfg) for name, r in runs.items()}
    err = model_error(d, runs, i0)
    rep = [f"# Replay of room-heating plans, {min(days['plan'])} to {max(days['plan'])}", "",
           f"Unit model K = {k:.3f} kW/K; ETA = {p['ETA']}; {len(plans)} plans, one every {EVERY_H} h.", "",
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
    if "--calibrate" in flags:
        cal = calibrate(d, p, k, cfg, i0, len(runs["baseline"].hours), wear0, float(forecasts[min(forecasts)][0, 2]))
        rep += ["", "## Calibration: the comfort edge at which the unit's own settings are cheapest", "",
                "The baseline with its whole shift schedule moved by an offset (the recorded on/off state kept);"
                " for each edge, the offset of least total cost. The edge where that offset is 0 is the one the"
                " hand-tuned settings imply, on the model's dining room value.", "",
                fmt_table([[f"{e:.2f}", f"{b:+.2f}"] + [f"{t:.2f}" for t in tot] for e, (b, tot) in cal.items()],
                          ["edge °C", "best offset K"] + [f"€ at {o:+.1f}" for o in CALIBRATE_OFFSETS])]
    if "--sensitivity" in flags:
        rep += ["", "## Sensitivity: each figure halved and doubled", "",
                "Totals of the plan's run; euros at the starting figures, so that the rows compare.", ""]
        rows = []
        for section, key in SENSITIVE:
            for factor in (0.5, 2.0):
                c2 = copy.deepcopy(cfg)
                c2[section][key] *= factor
                r2, _, _, _ = replay(d, p, k, forecasts, c2, log=lambda *_: None)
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
