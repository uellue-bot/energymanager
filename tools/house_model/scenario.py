"""Scenarios: what the plan would do in other seasons, on the house as fitted in December.

    python scenario.py DATA/fit.npz DATA/unit.json DATA/out SCENARIO.csv [SCENARIO.csv ...]

Each SCENARIO.csv comes from extract_scenario.py: hourly weather and PV of a past period.
These are not replays: the house's thermometers and the heat pump were not recorded then.
The household load (gains and the load the battery sees) is the hour-of-day profile of the
record in DATA/fit.npz; the forecasts are the weather as it came (perfect forecasts); the
baseline is the unit's curve and daily shift schedule with room heating always on, and no
tank heating. The first 3 days settle the house model from the fit's last state. Writes
DATA/out.md. Keep DATA outside the repository.
"""
import csv
import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np

import costs
import house
import plan
import replay
import unit

SETTLE_DAYS = 3


def build(path, fit):
    rows = list(csv.DictReader(open(path)))
    for r in rows:
        empty = [k for k in ("temperature_2m", "wind_speed_10m_ms", "pv_kwh") if not r[k]]
        if empty:
            raise ValueError(f"{path}: {', '.join(empty)} missing at {r['utc_hour']} UTC")
    hours = [dt.datetime.fromisoformat(r["utc_hour"]).replace(tzinfo=dt.timezone.utc) for r in rows]
    rep = lambda k: np.repeat(np.array([float(r[k]) for r in rows]), unit.PER_HOUR)
    t = np.array([h.timestamp() + 300 * j for h in hours for j in range(unit.PER_HOUR)])
    local_hour = np.array([dt.datetime.fromtimestamp(x, plan.TZ).hour for x in t])
    fit_hour = np.array([dt.datetime.fromtimestamp(x, plan.TZ).hour for x in fit["t"]])
    profile = lambda v: np.array([v[fit_hour == h].mean() for h in range(24)])[local_hour]
    n = t.size
    return {"t": t, "outdoor": rep("temperature_2m"), "wind": rep("wind_speed_10m_ms"), "pv": rep("pv_kwh"),
            "household": profile(fit["household"]),
            "total_load": profile(np.clip(fit["total_load"] - fit["space_heating"], 0, None)),
            "space_heating": np.zeros(n), "tank": np.zeros(n), "heating_on": np.ones(n),
            "leaving_water": np.full(n, np.nan)}, hours


def main(fit_path, unit_path, out, *paths):
    cfg = costs.load()
    p, dz = house.load_fit(fit_path)
    fit = {k: dz[k] for k in dz.files}
    k = json.load(open(unit_path))["K_kw_per_k"]
    rep = ["# Scenarios: the plan in other seasons (perfect forecasts, house as fitted in December)", "",
           f"Unit model K = {k:.3f} kW/K; ETA = {p['ETA']}; comfort edge {cfg['comfort']['edge_c']} °C.", ""]
    for path in paths:
        d, hours = build(path, fit)
        i0 = SETTLE_DAYS * 24 * unit.PER_HOUR
        local = [dt.datetime.fromtimestamp(x, plan.TZ) for x in d["t"][:i0]]
        settle = {"outdoor": d["outdoor"][:i0], "pv": d["pv"][:i0], "household": d["household"][:i0],
                  "wind": d["wind"][:i0], "on": d["heating_on"][:i0], "tank": d["tank"][:i0],
                  "target": unit.target(d["outdoor"][:i0], np.array([unit.baseline_shift(h) for h in local]),
                                        cfg["limits"])}
        xs, *_ = unit.simulate(p, k, fit["states"][-1], settle)
        d["states"] = np.zeros((d["t"].size, 4))
        d["states"][i0 - 1] = np.asarray(xs[-1])
        forecasts = {}
        for s in range(SETTLE_DAYS * 24, len(hours) - plan.HOURS + 1, replay.EVERY_H):
            every_hour = slice(s * unit.PER_HOUR, (s + plan.HOURS) * unit.PER_HOUR, unit.PER_HOUR)
            forecasts[hours[s]] = np.stack([d["outdoor"][every_hour], d["pv"][every_hour],
                                            np.full(plan.HOURS, 0.5)], axis=1)
        runs, plans, wear0, _, _ = replay.replay(d, p, k, forecasts, cfg, log=lambda *_: None)
        sp = replay.summary(replay.price_days(runs["plan"], wear0, cfg))
        sb = replay.summary(replay.price_days(runs["baseline"], wear0, cfg))
        name = Path(path).stem
        days = replay.price_days(runs["plan"], wear0, cfg)
        rep += [f"## {name}: {min(days)} to {max(days)}, {len(plans)} plans", "",
                replay.fmt_table([[x, f"{sp[x]:.2f}", f"{sb[x]:.2f}", f"{sp[x] - sb[x]:+.2f}"] for x in sp],
                                 ["figure", "plan", "baseline", "plan − baseline"]), "",
                f"Hours off in the plans' first 6 h: {sum(int((pl['on'][:replay.EVERY_H] == 0).sum()) for pl in plans)};"
                f" PV in the period"
                f" {d['pv'].sum() / unit.PER_HOUR:.0f} kWh, mean outdoor {d['outdoor'].mean():.1f} °C.", ""]
        n_h = len(runs["baseline"].hours)
        cmp = replay.compare_schedules(d, p, k, cfg, i0, n_h, wear0, 0.5, np.ones(n_h * unit.PER_HOUR),
                                       (runs["plan"], plan.heat_content(p, runs["plan"].state.x)))
        rep += ["Your settings, the curve alone and the best fixed daily schedule (chosen with hindsight over"
                " the period), all always on, against the optimizer:", "", replay.schedules_table(cmp), ""]
        print(f"{name}: plan {sp['total']:.2f} €, baseline {sb['total']:.2f} €", flush=True)
    open(out + ".md", "w").write("\n".join(rep) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:])
