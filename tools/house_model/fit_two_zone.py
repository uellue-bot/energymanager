"""Fit the two-zone house model to the recorded room temperatures, and run it freely after.

Runs on the development machine with the modelling stack agreed for the house model
(requirements S2: jax, diffrax, optimistix) and matplotlib for the plot:

    python fit_two_zone.py DATA/grid.csv DATA/weather.csv DATA/out 2026-12-07

Inputs come from extract_inputs.py and extract_weather.py. The last argument is the
local day at which fitting ends (or "all"); after it the model runs on the inputs alone,
and the error there is the test. Results go to DATA/out.npz and DATA/out.png; keep DATA
outside the repository (the grid shows when the house was empty). Method and results:
design/research/house-model-first-look.md.

Units: hours, kW, K; capacities in kWh/K, conductances in kW/K.

One zone per floor, each a top layer (pipes milled into the top of the screed, under the
covering) and a room with the building's mass:
- heat from the heat pump: electrical space-heating power (`proxy_w` outside tank
  heating) x COP, split by floor area; COP = ETA x Carnot COP with the condenser 5 K
  above the leaving water and the evaporator 5 K below outdoor temperature;
- conduction outdoors: UA, split by the design calculation between the floors;
- draught air (conductance m0 + m1 x wind speed) enters through the basement, where it
  takes up the heat lost through the basement ceiling, is warmed on the ground floor,
  rises and leaves upstairs;
- conduction between the floors: G_lu;
- gains: all household electricity other than the heat pump, and PEOPLE, on the ground
  floor; solar gain g x PV power, half per floor.
Observed: the dining room thermometer sees the floor's radiation, so it reads
w x top layer + (1 - w) x room; the upper corridor thermometer is shielded and reads
the room's air.

Free: C_l, C_u, UA, G_lu, m0, m1, g, w (log-normal priors from the design calculation
and the construction). Fixed: the values in FIXED, from the construction, the design
calculation and the unit's own figures.
"""
import csv
import datetime as dt
import sys
from zoneinfo import ZoneInfo

import diffrax
import jax
import jax.numpy as jnp
import matplotlib
import numpy as np
import optimistix as optx

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

jax.config.update("jax_enable_x64", True)
TZ = ZoneInfo("Europe/Berlin")
STEP_H = 5 / 60
SIGMA_Y = 0.5  # K per 5-minute residual: successive residuals hang together for hours

# Heated floor area per floor (heating design), and the design calculation's conduction
# (W/K): walls and windows by storey height, roof upstairs, basement ceiling downstairs.
SHARE_L = 50.4 / 102.9
UA_SHARE_L = 100 / 190
UA_SHARE_BASEMENT = 17 / 190
FIXED = {
    "C_s": 0.45,    # kWh/K per floor: 1.5 cm terrazzo or adhesive over half of 103 m²
    "G_s": 0.29,    # kW/K per floor, top layer to room through the covering (about 6 W/(m² K))
    "PEOPLE": 0.15,  # kW, people, on average
    "ETA": 0.403,   # fraction of the Carnot COP: space-heating COP 3.3 in November 2026 (unit's panel)
}
PRIOR = {  # centre, sigma of the log
    "C_l": (12.0, 0.5), "C_u": (12.0, 0.5),   # room with ceilings and walls, per floor
    "UA": (0.19, 0.3),                        # conduction outdoors (design calculation)
    "G_lu": (0.25, 0.7),                      # between floors: ceiling and stairwell
    "m0": (0.04, 0.7), "m1": (0.01, 1.0),     # draught air at no wind, and per m/s
    "g": (1.0, 1.0),                          # solar gain per kW of PV power
}
W_PRIOR = 1.5  # logit of w, normal around 0 (w = 0.5)
START_STATE = (19.0, 18.5)  # room temperatures at the grid's start: a guess, see BURN-IN

# Times when a thermometer did not read the room: placed (dining room 2026-11-29 14:00,
# corridor 2026-11-28 16:00), and the dining thermometer's reset on 2026-12-05.
PLACED = {"dining": dt.datetime(2026, 11, 29, 15, tzinfo=TZ), "corridor": dt.datetime(2026, 11, 28, 17, tzinfo=TZ)}
NOT_THE_ROOM = {"dining": [(dt.datetime(2026, 12, 5, 3, 0, tzinfo=TZ), dt.datetime(2026, 12, 5, 6, 15, tzinfo=TZ))]}


def load(grid_path, weather_path):
    rows = list(csv.DictReader(open(grid_path)))
    num = lambda x: float(x) if x else np.nan
    ts = np.array([dt.datetime.fromisoformat(r["utc"]).replace(tzinfo=dt.timezone.utc).timestamp() for r in rows])
    col = {k: np.array([num(r[k]) for r in rows]) for k in
           ("dining", "corridor", "leaving_water", "tank", "proxy_w", "pv_w", "load_w")}
    n = ts.size
    # Tank heating: leaving water at 40 °C or more, or the tank warming by 1 K within 30 minutes.
    # While the tank heats, no heat goes to the floor. The look-ahead (the tank's temperature
    # arrives about every 30 minutes) can take up to 30 minutes of space heating before a tank
    # cycle for tank heating; the daily totals still match the unit's counters (research note).
    tank = np.zeros(n, bool)
    for i in range(n):
        ahead = col["tank"][i:i + 7]
        ahead = ahead[~np.isnan(ahead)]
        tank[i] = col["leaving_water"][i] >= 40 or bool(
            ahead.size and not np.isnan(col["tank"][i]) and ahead.max() - col["tank"][i] >= 1)
    weather = list(csv.DictReader(open(weather_path)))
    wt = np.array([dt.datetime.fromisoformat(r["utc_hour"]).replace(tzinfo=dt.timezone.utc).timestamp()
                   for r in weather])
    hourly = lambda k: np.interp(ts, wt, np.array([float(r[k]) for r in weather]))
    def bridged(x):
        """Interpolated across missing steps: a gap in the inverter's record is not "heating off"."""
        ok = ~np.isnan(x)
        return np.interp(np.arange(n), np.flatnonzero(ok), x[ok])

    proxy, load = bridged(col["proxy_w"]), bridged(col["load_w"])
    inputs = {
        "outdoor": hourly("temperature_2m"),
        "space_heating": np.where(tank, 0.0, np.clip(proxy, 0, None)) / 1000,
        # PV is missing at night (no row while it stays at 0), so missing means 0 here
        "pv": np.clip(np.nan_to_num(col["pv_w"]), 0, None) / 1000,
        "household": np.clip(load - proxy, 0, None) / 1000,
        "wind": hourly("wind_speed_10m_ms"),
        "leaving_water": bridged(col["leaving_water"]),
    }
    for name in ("dining", "corridor"):
        col[name][ts < PLACED[name].timestamp()] = np.nan
        for a, b in NOT_THE_ROOM.get(name, []):
            col[name][(ts >= a.timestamp()) & (ts < b.timestamp())] = np.nan
    return ts, inputs, np.stack([col["dining"], col["corridor"]], axis=1)


def main(grid_path, weather_path, out, fit_end):
    ts, inputs, Y = load(grid_path, weather_path)
    t = np.arange(ts.size) * STEP_H
    end = None if fit_end == "all" else dt.datetime.fromisoformat(fit_end).replace(tzinfo=TZ).timestamp()
    train = ts < end if end else np.ones(ts.size, bool)
    keys = ("outdoor", "space_heating", "pv", "household", "wind", "leaving_water")
    interp = diffrax.LinearInterpolation(ts=jnp.asarray(t), ys=jnp.stack([jnp.asarray(inputs[k]) for k in keys], 1))
    names = list(PRIOR)
    centre = jnp.log(jnp.array([PRIOR[k][0] for k in names]))
    sigma = jnp.array([PRIOR[k][1] for k in names])

    def unpack(theta):
        p = {k: jnp.exp(theta[i]) for i, k in enumerate(names)}
        p["w"] = jax.nn.sigmoid(theta[len(names)])
        return p

    def simulate(theta):
        p = unpack(theta)
        ua_l, ua_u = p["UA"] * UA_SHARE_L, p["UA"] * (1 - UA_SHARE_L)
        ua_b = p["UA"] * UA_SHARE_BASEMENT

        def rhs(_, x, args):
            to, power, pv, household, wind, lw = interp.evaluate(_)
            ts_l, tr_l, ts_u, tr_u = x
            t_hot = lw + 5.0 + 273.15
            heat = FIXED["ETA"] * t_hot / jnp.maximum(t_hot - (to - 5.0 + 273.15), 10.0) * power
            m = p["m0"] + p["m1"] * wind
            q_l, q_u = FIXED["G_s"] * (ts_l - tr_l), FIXED["G_s"] * (ts_u - tr_u)
            q_lu = p["G_lu"] * (tr_l - tr_u)
            # basement ceiling and incoming air together: the air takes up the ceiling's loss
            # as far as its flow allows, so the two lose max(ua_b, m) together, not their sum
            loss_l = (ua_l - ua_b) * (tr_l - to) + jnp.maximum(ua_b, m) * (tr_l - to)
            d_room_l = (q_l - loss_l - q_lu + household + FIXED["PEOPLE"] + 0.5 * p["g"] * pv) / p["C_l"]
            d_room_u = (q_u - ua_u * (tr_u - to) - m * (tr_u - tr_l) + q_lu + 0.5 * p["g"] * pv) / p["C_u"]
            return jnp.stack([(heat * SHARE_L - q_l) / FIXED["C_s"], d_room_l,
                              (heat * (1 - SHARE_L) - q_u) / FIXED["C_s"], d_room_u])

        x0 = jnp.array([START_STATE[0] + 1, START_STATE[0], START_STATE[1] + 1, START_STATE[1]])
        sol = diffrax.diffeqsolve(diffrax.ODETerm(rhs), diffrax.Tsit5(), t0=0.0, t1=float(t[-1]), dt0=STEP_H,
                                  y0=x0, saveat=diffrax.SaveAt(ts=jnp.asarray(t)),
                                  stepsize_controller=diffrax.ConstantStepSize(), max_steps=t.size + 10,
                                  adjoint=diffrax.ForwardMode())
        x = sol.ys
        return jnp.stack([p["w"] * x[:, 0] + (1 - p["w"]) * x[:, 1], x[:, 3]], axis=1), x

    mask = jnp.asarray(train[:, None] & ~np.isnan(Y))
    yy = jnp.asarray(np.nan_to_num(Y))

    def residuals(theta, _):
        data = jnp.where(mask, simulate(theta)[0] - yy, 0.0).ravel() / SIGMA_Y
        return jnp.concatenate([data, (theta[:len(names)] - centre) / sigma, theta[len(names):] / W_PRIOR])

    theta0 = jnp.concatenate([centre, jnp.zeros(1)])
    sol = optx.least_squares(residuals, optx.LevenbergMarquardt(rtol=1e-8, atol=1e-8), theta0,
                             max_steps=3000, throw=False)
    pred, states = (np.asarray(a) for a in simulate(sol.value))
    p = {k: float(v) for k, v in unpack(sol.value).items()}

    print(f"fit up to {fit_end}: {'converged' if sol.result == optx.RESULTS.successful else 'NOT CONVERGED'};"
          f" {len(names) + 1} free parameters")
    for j, name in enumerate(("dining room", "upper corridor")):
        ok = ~np.isnan(Y[:, j])
        rmse = lambda m: float(np.sqrt(np.mean((pred[m, j] - Y[m, j]) ** 2))) if m.any() else float("nan")
        print(f"  {name}: RMSE fitted {rmse(ok & train):.3f} K, free run after {rmse(ok & ~train):.3f} K")
    print("  " + ", ".join(f"{k}={v:.3g}" for k, v in p.items()))
    # for report.py: the states (top layer and room, ground floor then upper floor) and the parameters
    np.savez(out + ".npz", t=ts, Y=Y, pred=pred, states=states, train=train, fit_end=fit_end,
             param_names=np.array(list(p)), param_values=np.array(list(p.values())),
             fixed_names=np.array(list(FIXED)), fixed_values=np.array(list(FIXED.values())), **inputs)

    when = [dt.datetime.fromtimestamp(x, TZ) for x in ts]
    fig, axes = plt.subplots(3, 1, figsize=(13, 9), sharex=True, constrained_layout=True, height_ratios=[2, 2, 1])
    for j, (ax, name) in enumerate(zip(axes, ("Dining room, ground floor (sees the floor's radiation)",
                                               "Upper corridor (air, shielded)"))):
        ax.plot(when, Y[:, j], color="k", lw=0.8, label="measured")
        ax.plot(when, pred[:, j], color="C1", lw=1.2, label="model")
        if end:
            ax.axvline(dt.datetime.fromtimestamp(end, TZ), color="C3", ls=":", label="fitted before, free run after")
        ax.set_title(name, fontsize=10)
        ax.set_ylabel("°C")
        ax.legend(fontsize=8, loc="lower right")
    axes[2].plot(when, inputs["outdoor"], color="C4", label="outdoor °C (Open-Meteo)")
    axes[2].plot(when, inputs["wind"], color="C9", label="wind m/s (Open-Meteo)")
    axes[2].plot(when, inputs["space_heating"] * 5, color="C2", lw=0.4, alpha=0.6, label="space heating, electrical kW × 5")
    axes[2].legend(fontsize=7, ncol=3, loc="upper right")
    axes[2].xaxis.set_major_formatter(mdates.DateFormatter("%d.%m.", tz=TZ))
    fig.savefig(out + ".png", dpi=85)


if __name__ == "__main__":
    main(*sys.argv[1:5])
