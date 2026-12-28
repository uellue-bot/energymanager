"""Plans of 24-27 December on the refit (refit.py, unit_model.py): what the plan chooses from
each day's state with the forecasts as issued, its cost against the six-step schedule on the
same model, and how far its targets sit from 2 K below the model's settling point (research
note design/research/house-unit-refit.md). Advice only: nothing here talks to a device.

    python refit_replay.py DATA 2026-12-24T00:00 2026-12-25T00:00 ...

DATA holds refit.npz and house_fit_refit.toml from refit.py, and forecasts.csv from
extract_forecasts.py covering the planning starts given (UTC). Prints the report.
"""
import csv
import datetime as dt
import sys

import numpy as np

import costs
import house
import plan
import refit
import unit
import unit_model as um

TZ = plan.TZ
MARGIN_K = 2.0  # the check: targets about 2 K below the settling point (requirements S4b)
EDGE_MARGIN_K = 0.3  # a start given as edge:TIME begins this far above the comfort edge


def read_forecasts(path):
    """As replay.py's (which needs matplotlib): per planning start, rows of outdoor, PV, SoC."""
    by_start = {}
    for r in csv.DictReader(open(path)):
        start = dt.datetime.fromisoformat(r["issued_at"]).replace(tzinfo=dt.timezone.utc)
        num = lambda x: float(x) if x else np.nan
        by_start.setdefault(start, []).append((num(r["temperature_2m"]), num(r["pv_kwh"]), num(r["soc"])))
    return {s: np.array(v) for s, v in by_start.items()}


def describe(on, shift, hours):
    """Off periods and the shift profile in local time, compactly."""
    off, runs, k = [], [], 0
    while k < len(on):
        if on[k] == 0:
            j = k
            while j < len(on) and on[j] == 0:
                j += 1
            off.append(f"{hours[k]:%d. %H}-{(hours[j - 1] + dt.timedelta(hours=1)):%H} h")
            k = j
        else:
            k += 1
    k = 0
    while k < len(shift):
        j = k
        while j < len(shift) and shift[j] == shift[k]:
            j += 1
        runs.append(f"{hours[k]:%d. %H}h {shift[k]:+.0f}")
        k = j
    return off, runs


def main(data, *starts):
    cfg = costs.load()
    # The refit's dining value is fitted to the thermometer without an offset, so the comfort
    # edge is the one on the thermometer's scale, as in the shadow run (plan_costs.toml).
    cfg["comfort"]["edge_c"] = cfg["comfort"]["shadow_edge_c"]
    p, u, wind = refit.load_refit(f"{data}/house_fit_refit.toml")
    z = np.load(f"{data}/refit.npz")
    d = {k: z[k] for k in z.files}
    forecasts = read_forecasts(f"{data}/forecasts.csv")
    cop_at = lambda outdoor: float(um.cop(u, 30.0, outdoor, u["q_min"]))
    planner = plan.Planner(p, u, cfg, simulate=um.simulate, stored_heat_cop=cop_at, **plan.WIDE)
    local_hour = np.array([dt.datetime.fromtimestamp(x, TZ).hour for x in d["t"]])
    other = np.clip(d["total_load"] - d["space_heating"], 0, None)
    print(f"cost figures: plan_costs.toml (edge {cfg['comfort']['edge_c']} °C, too warm above "
          f"{cfg['too_warm']['threshold_c']} °C); limits {cfg['limits']}")
    for s in starts:
        at_edge = s.startswith("edge:")
        start = dt.datetime.fromisoformat(s.removeprefix("edge:")).replace(tzinfo=dt.timezone.utc)
        i = int(np.searchsorted(d["t"], start.timestamp()))
        f = forecasts[start]
        hours = [(start + dt.timedelta(hours=h)).astimezone(TZ) for h in range(plan.HOURS)]
        fc = plan.Forecast(start, f[:, 0], f[:, 1], plan.hour_profile(d["household"], local_hour, i, hours),
                           plan.hour_profile(other, local_hour, i, hours),
                           np.full(plan.HOURS, d["wind"][max(0, i - 24 * unit.PER_HOUR):i].mean()))
        x0 = np.array(d["states"][i])
        if at_edge:
            # the same house, cooled evenly until the dining value sits EDGE_MARGIN_K above the
            # day's comfort edge: what the plan does when it has to heat
            x0 = x0 + (cfg["comfort"]["edge_c"] + EDGE_MARGIN_K - float(house.observe(p, x0)[0]))
        state = plan.State(x0, plan.wear_history(d, i, cfg), float(f[0, 2]),
                           (float(d["heating_on"][i - 1]), 0.0, 1e9))
        six = np.array([unit.baseline_shift(h) for h in hours])
        pl = planner.make(fc, state, six)
        base_cost, base = planner.evaluate(fc, state, np.ones((1, plan.HOURS)), six[None])
        one_cost, _ = planner.evaluate(fc, state, np.ones((1, plan.HOURS)), np.zeros((1, plan.HOURS)))
        off, runs = describe(pl["on"], pl["shift"], hours)
        print(f"\nplan from {hours[0]:%Y-%m-%d %H:%M} local{' (house cooled to the comfort edge)' if at_edge else ''}, outdoor forecast mean {fc.outdoor.mean():.1f} °C"
              f" (first 24 h {fc.outdoor[:24].mean():.1f}); start: floor {float(house.floor_temperature(state.x)):.1f} °C,"
              f" dining (model) {float(house.observe(p, state.x)[0]):.1f} °C")
        print(f"  off: {', '.join(off) or 'none'}; on {int(pl['on'].sum())} of {plan.HOURS} h")
        print(f"  shift: {'; '.join(runs)}")
        print(f"  cost {pl['cost']['total']:.2f} € against {base_cost[0]:.2f} € for the six-step schedule"
              f" and {one_cost[0]:.2f} € for shift 0 all day; terms " +
              ", ".join(f"{k} {v:.2f}" for k, v in pl["cost"].items() if k != "total"))
        print(f"  six-step terms: " + ", ".join(f"{k} {v:.2f}" for k, v in base[0]["cost"].items() if k != "total"))
        print(f"  heat pump {pl['hp_kwh'].sum():.1f} kWh against {base[0]['hp_kwh'].sum():.1f}; hours below the edge"
              f" {pl['below_edge_h']}, above {cfg['too_warm']['threshold_c']:.0f} °C {pl['above_warm_h']} (six-step {base[0]['below_edge_h']}, {base[0]['above_warm_h']})")
        # the settling point along the plan's own run, and the targets against it
        drive = planner.drive(fc, pl["on"], pl["shift"])
        xs, q, e, lw, _ = um.simulate(p, u, state.x, drive, planner.rise, planner.window, state.carry)
        xs = np.concatenate([state.x[None], np.asarray(xs)[:-1]])
        settle = unit.hourly(np.asarray(um.settling_point(u, drive["outdoor"], house.floor_temperature(xs))))
        tgt = unit.hourly(np.asarray(drive["target"]))
        on = pl["on"] == 1
        for day in sorted({h.date() for h in hours}):
            m = np.array([h.date() == day for h in hours]) & on
            if m.any():
                gap = tgt[m] - (settle[m] - MARGIN_K)
                print(f"  {day}: target - (settling point - {MARGIN_K:.0f} K): mean {gap.mean():+.1f} K, from"
                      f" {gap.min():+.1f} to {gap.max():+.1f}; targets {tgt[m].min():.1f}-{tgt[m].max():.1f} °C,"
                      f" settling point {settle[m].min():.1f}-{settle[m].max():.1f} °C ({m.sum()} h on)")
        lw_h, q_h, e_h = unit.hourly(np.asarray(lw)), unit.hourly(np.asarray(q)), unit.hourly(np.asarray(e))
        din = unit.hourly(np.asarray(house.observe(p, xs)))[:, 0]
        print("  hour: target / leaving water / heat kW / COP / dining; '-' while off")
        for k in range(plan.HOURS):
            if on[k]:
                print(f"    {hours[k]:%d. %H}h {tgt[k]:4.0f} {lw_h[k]:5.1f} {q_h[k]:4.1f} {q_h[k] / max(e_h[k], 1e-6):4.1f} {din[k]:5.1f}"
                      f"  outdoor {fc.outdoor[k]:4.1f}")
            else:
                print(f"    {hours[k]:%d. %H}h    -     -    -    - {din[k]:5.1f}  outdoor {fc.outdoor[k]:4.1f}")


if __name__ == "__main__":
    main(*sys.argv[1:])
