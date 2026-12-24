"""The heat pump as the plan sees it: from a leaving-water target to heat and electricity,
coupled to the house model (spec room-heating-plan; design decision 1).

    python unit.py DATA/fit.npz DATA/unit

DATA/fit.npz comes from fit_two_zone.py. Fits the unit model on it, replays the recorded
operation (heating curve and daily shift schedule, the recorded on/off state and tank
heating) through unit and house model together, and prints the errors against what was
measured (E3). Writes DATA/unit.json (the unit's fitted figures), DATA/unit.toml (house and
unit figures for the shadow run, to copy to house_fit.toml) and DATA/unit.png.

The leaving water follows target = curve(outdoor) + shift, within the unit's limits. Heat
into the floors = K x (target - the floors' top-layer temperature) while room heating is on
and the tank is not heating; electricity = heat / COP(target, outdoor).

Starts: in the record (2026-11-21 to 12-08) the unit started after tank heating and after
room heating came back on, and did not cycle in between (dips shorter than 20 minutes are
defrost or the proxy). Tank heating stays on the unit's schedule, so a plan's own starts are
its restarts after off windows.
"""
import datetime as dt
import json
import sys
from zoneinfo import ZoneInfo

import jax
import jax.numpy as jnp
import numpy as np

import house

jax.config.update("jax_enable_x64", True)
TZ = ZoneInfo("Europe/Berlin")
STEP_H = 5 / 60
PER_HOUR = 12

# The unit's weather-dependent curve ([1-00]..[1-03], read 2026-11-23): 37 °C leaving water
# at -6 °C outdoors, 25 °C at +10 °C, flat beyond.
CURVE = ((-6.0, 37.0), (10.0, 25.0))
# The daily shift schedule as it ran until 2026-12-23 (requirements, today's operation): local start, shift.
# It stays the benchmark the optimizer is compared against (principal, 2026-12-24).
BASELINE_SHIFTS = ((0, -2.0), (10, 0.0), (11, 3.0), (15, 1.0), (18, 0.0), (22, -1.0))
# The unit's own schedule from 2026-12-24: one step, shift 0 at 00:00 (principal, 2026-12-24). The other
# steps interrupted the governor's tests; this one still resets the shift once a day as the fallback.
UNIT_SHIFTS = ((0, 0.0),)


def curve(outdoor):
    (t0, w0), (t1, w1) = CURVE
    return jnp.clip(w0 + (w1 - w0) * (outdoor - t0) / (t1 - t0), min(w0, w1), max(w0, w1))


def baseline_shift(local: dt.datetime) -> float:
    shift = BASELINE_SHIFTS[-1][1]
    for hour, s in BASELINE_SHIFTS:
        if local.hour >= hour:
            shift = s
    return shift


def target(outdoor, shift, limits):
    return jnp.clip(curve(outdoor) + shift, limits["leaving_water_min_c"], limits["leaving_water_max_c"])


def floor_heat(k, on, tank, target_c, x):
    return on * (1 - tank) * jnp.maximum(0.0, k * (target_c - house.floor_temperature(x)))


def simulate(p, k, x0, drive, rise_max=None, window_h=2.0, carry0=None):
    """Run unit and house model in 5-minute steps (classical Runge-Kutta, inputs held over a
    step). drive: arrays of equal length for outdoor, pv, household, wind, on, tank, target.
    With rise_max, the target is held at most rise_max above the floor temperature at the
    restart for window_h after room heating comes back on (the screed's limit); carry0 =
    (on before the first step, floor temperature at the last restart, hours since it).
    Returns the states after each step, the heat and electricity of each step (kW), the
    target in effect, and the carry at the end."""
    names = ("outdoor", "pv", "household", "wind", "on", "tank", "target")
    seq = jnp.stack([jnp.asarray(drive[n], dtype=float) for n in names], axis=1)
    cap = jnp.inf if rise_max is None else rise_max
    if carry0 is None:
        carry0 = (1.0, 0.0, 1e9)

    def step(c, u):
        x, prev_on, ref, since = c
        to, pv, hh, wind, on, tank, tgt = u
        restart = (on > 0.5) & (prev_on < 0.5)
        ref = jnp.where(restart, house.floor_temperature(x), ref)
        since = jnp.where(restart, 0.0, since)
        tgt = jnp.where(since < window_h, jnp.minimum(tgt, ref + cap), tgt)
        f = lambda y: house.derivative(p, y, to, floor_heat(k, on, tank, tgt, y), pv, hh, wind)
        k1 = f(x)
        k2 = f(x + 0.5 * STEP_H * k1)
        k3 = f(x + 0.5 * STEP_H * k2)
        k4 = f(x + STEP_H * k3)
        q = floor_heat(k, on, tank, tgt, x)
        x_new = x + STEP_H / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        return (x_new, on, ref, since + STEP_H), (x_new, q, q / house.cop(p["ETA"], tgt, to), tgt)

    c0 = (jnp.asarray(x0, dtype=float),) + tuple(jnp.asarray(v, dtype=float) for v in carry0)
    carry, (xs, q, e, tgt) = jax.lax.scan(step, c0, seq)
    return xs, q, e, tgt, carry


def hourly(a):
    n = a.shape[0] // PER_HOUR * PER_HOUR
    return a[:n].reshape(-1, PER_HOUR, *a.shape[1:]).mean(axis=1)


MIN_PAUSE_STEPS = 4  # a start follows at least 20 minutes off; shorter dips are defrost or the proxy


def measured_starts(power_kw):
    """Starts counted from the phase power: running after at least MIN_PAUSE_STEPS off."""
    on = np.asarray(power_kw) > 0.3
    starts = np.zeros(on.size)
    off_run = MIN_PAUSE_STEPS  # the record's start counts as after a pause
    for i, running in enumerate(on):
        if running:
            starts[i] = float(off_run >= MIN_PAUSE_STEPS)
            off_run = 0
        else:
            off_run += 1
    return starts


def fit(p, d, limits):
    """K from the recorded hours with room heating on and no tank heating: least squares of
    the heat (measured electricity x COP) on target - the model's floor temperature."""
    local = [dt.datetime.fromtimestamp(x, TZ) for x in d["t"]]
    shifts = np.array([baseline_shift(t) for t in local])
    tgt = np.asarray(target(d["outdoor"], shifts, limits))
    heat = np.asarray(house.cop(p["ETA"], d["leaving_water"], d["outdoor"])) * d["space_heating"]
    ts = np.asarray(house.floor_temperature(d["states"]))
    clean = (d["heating_on"] == 1) & (d["tank"] == 0)
    hq, hd, hc = hourly(heat), hourly(tgt - ts), hourly(clean.astype(float)) == 1
    return {"K_kw_per_k": float(np.sum(hq[hc] * hd[hc]) / np.sum(hd[hc] ** 2)), "hours_used": int(hc.sum())}


def restarts(on):
    """Starts of room heating: off to on, in a sequence of on states."""
    on = np.asarray(on) > 0.5
    return int(np.sum(on[1:] & ~on[:-1]))


def main(fit_path, out):
    import costs
    cfg = costs.load()
    p, d = house.load_fit(fit_path)
    d = {k: d[k] for k in d.files}
    u = fit(p, d, cfg["limits"])
    local = [dt.datetime.fromtimestamp(x, TZ) for x in d["t"]]
    shifts = np.array([baseline_shift(t) for t in local])
    drive = {"outdoor": d["outdoor"], "pv": d["pv"], "household": d["household"], "wind": d["wind"],
             "on": d["heating_on"], "tank": d["tank"], "target": target(d["outdoor"], shifts, cfg["limits"])}
    xs, q, e, _, _ = simulate(p, u["K_kw_per_k"], d["states"][0], drive)
    xs, q, e = np.asarray(xs), np.asarray(q), np.asarray(e)
    # xs[i] is the state after step i, at t[i + 1]; line the states up with t[i] for the comparison
    xs = np.concatenate([d["states"][:1], xs[:-1]])
    obs = np.asarray(house.observe(p, xs))
    Y = d["Y"]
    print(f"unit model: K = {u['K_kw_per_k']:.3f} kW/K ({u['hours_used']} hours with heating on and no tank heating)")
    measured_e = d["space_heating"]
    he, hm = hourly(e), hourly(measured_e)
    print(f"  electricity per hour: RMSE {np.sqrt(np.mean((he - hm) ** 2)):.3f} kWh, mean {he.mean():.3f}"
          f" against {hm.mean():.3f} kWh measured")
    days = sorted({t.date() for t in local})
    daily = []
    for day in days:
        m = np.array([t.date() == day for t in local])
        if m.sum() == 288:
            daily.append((day, e[m].sum() * STEP_H, measured_e[m].sum() * STEP_H))
    de = np.array([(a, b) for _, a, b in daily])
    print(f"  electricity per day ({len(daily)} full days): RMSE {np.sqrt(np.mean((de[:, 0] - de[:, 1]) ** 2)):.2f} kWh,"
          f" total {de[:, 0].sum():.0f} against {de[:, 1].sum():.0f} kWh measured")
    for day, a, b in daily:
        print(f"    {day}: model {a:5.1f}  measured {b:5.1f} kWh")
    running = (d["heating_on"] == 1) & (d["tank"] == 0) & (measured_e > 0.3)
    lw_err = np.asarray(drive["target"])[running] - d["leaving_water"][running]
    print(f"  leaving water while running: target - measured {lw_err.mean():+.2f} K mean, RMSE {np.sqrt(np.mean(lw_err ** 2)):.2f} K")
    for j, name in enumerate(("dining room", "upper corridor")):
        ok = ~np.isnan(Y[:, j])
        print(f"  {name}: RMSE {np.sqrt(np.mean((obs[ok, j] - Y[ok, j]) ** 2)):.3f} K against the thermometer"
              f" (house model on measured heat: {np.sqrt(np.mean((d['pred'][ok, j] - Y[ok, j]) ** 2)):.3f} K)")
    tank_before = np.concatenate([[0.0], d["tank"][:-1]]) == 1
    sm = measured_starts(measured_e)
    print(f"  starts counted from the phase power: {sm.sum():.0f}, of which {sm[tank_before].sum():.0f} right after"
          f" tank heating; restarts of room heating in the schedule: {restarts(d['heating_on'])}")
    with open(out + ".json", "w") as f:
        json.dump(u | {"fit": fit_path}, f, indent=1)
    house.write_figures(out + ".toml", p, u["K_kw_per_k"], float(np.mean(d["wind"])),
                        f"The house and unit model's fitted figures, for the shadow run (shadow/shadow.py).\n"
                        f"Written by unit.py; copy to tools/house_model/house_fit.toml. The fixed figures (ETA among\n"
                        f"them) stay in house.py. Fit over {local[0]:%Y-%m-%d} to {local[-1]:%Y-%m-%d}.")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(3, 1, figsize=(13, 9), sharex=True, constrained_layout=True)
    for j, (ax, name) in enumerate(zip(axes, ("Dining room", "Upper corridor"))):
        ax.plot(local, Y[:, j], "k", lw=0.8, label="measured")
        ax.plot(local, obs[:, j], "C1", lw=1.2, label="unit + house model, recorded schedule")
        ax.set_title(name, fontsize=10)
        ax.legend(fontsize=8)
    hl = local[::PER_HOUR][:he.size]
    axes[2].plot(hl, hm, "k", lw=0.6, label="space heating electricity, measured (kW, hourly)")
    axes[2].plot(hl, he, "C2", lw=0.8, label="unit model")
    axes[2].legend(fontsize=8)
    fig.savefig(out + ".png", dpi=85)


if __name__ == "__main__":
    main(*sys.argv[1:3])
