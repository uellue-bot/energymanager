"""Refit of the house model and fit of the unit model with a minimum power (unit_model.py), on
the record from 2026-11-21 with the test days of 20-27 December (research note
design/research/house-unit-refit.md). Advice only: nothing here talks to a device.

    python refit.py DATA 2026-12-26

DATA holds grid.csv (extract_inputs.py), weather.csv (extract_weather.py), panel.csv (the
unit's panel figures, /srv/energymanager-data/unit/unit-panel-figures.csv on the host) and
extra.csv (extract_unit_extra.py); the second argument is the local day the house fit ends,
the free run follows. Writes DATA/refit.npz (series and states, for refit_replay.py),
DATA/refit.txt (the figures the research note quotes) and DATA/house_fit_refit.toml.
Keep DATA outside the repository: the record shows when the house was occupied.

Runs with jax, numpy and scipy (the image em-shadow-test), without diffrax.

Steps:
1. COP: the panel's daily heat H and electricity E, in whole kWh, are taken as true. The
   phase-power proxy gives the shape of the compressor's electricity over the day only. Then
   H = (E - aux x hours on - stops x stop_kwh) x the proxy-weighted mean COP of the day, which fits the
   COP model's parameters without the proxy's scale.
2. Heat: each step's heat = the day's panel heat x proxy x COP, normalised over the day. Days
   without a panel figure use the proxy x the mean scale x COP.
3. House: the two-zone model (house.py) on that heat, priors as fit_two_zone.py's, least
   squares on the thermometers up to the fit's end, a free run after.
4. Unit: unit_model.py's heat and leaving water on the house's floor temperature and the
   target, fitted to the hourly heat and leaving water from 2026-11-29 (each hour with its
   overshoot, 2 K before 2026-12-19 and 4 K after); the stops per hour likewise.
5. Check: unit and house model together on the recorded on/off, tank and target (closed
   loop), against the thermometers and the panel per day; the warm-ups hour by hour.
6. The too-warm edge from the warm votes and the evenings switched off as too warm.
"""
import csv
import datetime as dt
import sys
from zoneinfo import ZoneInfo

import jax
import jax.numpy as jnp
import numpy as np
from scipy.optimize import least_squares

import house
import unit
import unit_model as um
from inputs import derive

jax.config.update("jax_enable_x64", True)
TZ = ZoneInfo("Europe/Berlin")
STEP_H = unit.STEP_H
PER_HOUR = unit.PER_HOUR
ROUNDING_SD = 0.5 / np.sqrt(3)  # whole kWh on the panel: uniform error of +-0.5 kWh

# Priors as in fit_two_zone.py (which needs diffrax), from the construction, except the solar
# gain g: December's sun cannot identify it, so its prior is the early-December fit's value
# (house_fit.toml). Start state, and the times a thermometer did not read the room.
PRIOR = {"C_l": (12.0, 0.5), "C_u": (12.0, 0.5), "UA": (0.19, 0.3), "G_lu": (0.25, 0.7),
         "m0": (0.04, 0.7), "m1": (0.01, 1.0), "g": (0.05, 0.5)}
W_PRIOR = 1.5
# The floors' top layer, where it differs from house.FIXED: the whole screed with the pipes,
# 5 cm over about 51 m² per floor (1.4 kWh/K), not only its top 1.5 cm (0.45). With the larger
# store the model's heat in the hours after an off period comes closer to the panel's (unit
# fit's hourly heat error 0.62 against 0.76 kW; research note, second round).
TOP_LAYER = {"C_s": 1.4}
# K per hourly mean. The model's errors last a day or more, so the hourly values of a day are
# weighted like one independent reading of 0.3 K (0.3 x sqrt(24)). At 0.3 K per hour the
# 1250 hourly values outweighed the priors and the fit left the plausible range (g 3.3,
# C_u 61 kWh/K; research note, second look).
SIGMA_Y_HOUR = 1.5
START_STATE = (19.0, 18.5)
PLACED = {"dining": dt.datetime(2026, 11, 29, 15, tzinfo=TZ), "corridor": dt.datetime(2026, 11, 28, 17, tzinfo=TZ)}
NOT_THE_ROOM = {"dining": [(dt.datetime(2026, 12, 5, 3, 0, tzinfo=TZ), dt.datetime(2026, 12, 5, 6, 15, tzinfo=TZ))]}
# The overshoot [9-04] was raised from 2 to 4 K on 2026-12-19 (panel notes); the shift is
# recorded from then on, before it the unit ran its six-step schedule.
OVERSHOOT_FROM = dt.datetime(2026, 12, 19, 8, 0, tzinfo=TZ)
# Votes that were the agent's tests, not the principal's (requirements, comfort votes).
TEST_VOTES = [dt.datetime(2026, 11, 28, 15, 27, s, tzinfo=dt.timezone.utc).timestamp() for s in (16, 19)] + \
    [dt.datetime(2026, 11, 28, 15, 39, 0, tzinfo=dt.timezone.utc).timestamp()]

# COP model: centre and sigma of the priors (log-normal for the positive ones). The
# electricity besides the compressor is set, not fitted: about 0.1 kW for pump and controls
# (an estimate; fitted freely it came out at 0.27 kW and stood in for the cost of the stops).
COP_PRIOR = {"eta": (0.5, 0.3), "approach": (10.0, 0.5), "defrost": (0.1, 1.0), "stop_kwh": (0.03, 1.0)}
AUX_KW = 0.10
# The panel's heat changed its level against the electricity when the unit was switched off
# and on on 2026-11-23 (requirements S2); the COP is fitted on the days after it.
COP_FROM = "2026-11-30"
STOP_BELOW_KW = 0.3  # the phase-power proxy below this, with room heating on: the compressor stopped
# Unit heat model: K, minimum and maximum heat, cycling level.
HEAT_PRIOR = {"K": (0.6, 0.7), "q_min": (4.5, 0.3), "q_min_slope": (0.17, 1.0), "q_max": (8.0, 0.3),
              "q_max_slope": (0.1, 1.5), "cycle_frac": (0.5, 1.0)}


def load(data):
    rows = list(csv.DictReader(open(f"{data}/grid.csv")))
    num = lambda x: float(x) if x else np.nan
    ts = np.array([dt.datetime.fromisoformat(r["utc"]).replace(tzinfo=dt.timezone.utc).timestamp() for r in rows])
    col = {k: np.array([num(r[k]) for r in rows]) for k in
           ("dining", "corridor", "leaving_water", "tank", "proxy_w", "pv_w", "load_w", "outdoor_onecta")}
    weather = list(csv.DictReader(open(f"{data}/weather.csv")))
    wt = np.array([dt.datetime.fromisoformat(r["utc_hour"]).replace(tzinfo=dt.timezone.utc).timestamp() for r in weather])
    hourly = lambda k: np.interp(ts, wt, np.array([float(r[k]) for r in weather]))
    d = derive(col, [r["heating"] for r in rows], hourly("temperature_2m"), hourly("wind_speed_10m_ms"))
    for name in ("dining", "corridor"):
        col[name][ts < PLACED[name].timestamp()] = np.nan
        for a, b in NOT_THE_ROOM.get(name, []):
            col[name][(ts >= a.timestamp()) & (ts < b.timestamp())] = np.nan
    d["t"], d["Y"] = ts, np.stack([col["dining"], col["corridor"]], axis=1)
    d["day"] = np.array([dt.datetime.fromtimestamp(t, TZ).date().isoformat() for t in ts])
    local = [dt.datetime.fromtimestamp(t, TZ) for t in ts]
    # the target: the unit's curve on its own outdoor sensor, plus the shift
    shift = np.array([unit.baseline_shift(h) for h in local])
    extra = list(csv.DictReader(open(f"{data}/extra.csv")))
    sh = [(dt.datetime.fromisoformat(r["utc"]).timestamp(), float(r["value"])) for r in extra if r["kind"] == "shift"]
    if sh:
        st, sv = np.array([a for a, _ in sh]), np.array([b for _, b in sh])
        idx = np.searchsorted(st, ts, side="right") - 1
        shift = np.where(idx >= 0, sv[np.clip(idx, 0, None)], shift)
    onecta = np.interp(np.arange(ts.size), np.flatnonzero(~np.isnan(col["outdoor_onecta"])),
                       col["outdoor_onecta"][~np.isnan(col["outdoor_onecta"])])
    d["target"] = np.clip(np.asarray(unit.curve(onecta)) + shift, 25.0, 37.0)
    d["overshoot"] = np.where(ts >= OVERSHOOT_FROM.timestamp(), 4.0, 2.0)
    d["votes"] = [(dt.datetime.fromisoformat(r["utc"]).timestamp(), int(r["value"])) for r in extra if r["kind"] == "vote"]
    panel = {}
    for r in csv.DictReader(open(f"{data}/panel.csv")):
        if r["resolution"] == "day" and "partial" not in r["note"]:
            panel[r["period_start"]] = (float(r["heating_produced_kwh"]), float(r["heating_consumed_kwh"]))
    d["panel"] = panel
    d["running"] = (d["space_heating"] > STOP_BELOW_KW) & (d["tank"] == 0)
    d["starts"] = unit.measured_starts(d["space_heating"]) * (d["tank"] == 0)
    # stops of the compressor with room heating on, at the grid's 5 minutes: defrosts and the
    # stops of cycling alike (shorter ones are not seen)
    run = d["running"] & (d["heating_on"] == 1)
    d["stops"] = np.zeros(run.size)
    d["stops"][1:] = run[:-1] & ~run[1:] & (d["heating_on"][1:] == 1) & (d["tank"][1:] == 0)
    return d


def full_days(d):
    return [day for day in sorted(set(d["day"])) if (d["day"] == day).sum() == 24 * PER_HOUR]


# --- 1. COP ------------------------------------------------------------------------------

def unpack(theta, prior):
    return {k: jnp.exp(jnp.log(prior[k][0]) + theta[i] * prior[k][1]) for i, k in enumerate(prior)}


def cop_fit(d):
    """The COP model's parameters from the panel days. Returns the parameters, and per day
    (heat, electricity, the model's electricity and its rounding sd) for the report."""
    days = [day for day in full_days(d) if day in d["panel"] and day >= COP_FROM]
    rough_heat = d["space_heating"] * 1.08 * np.asarray(house.cop(house.FIXED["ETA"], d["leaving_water"], d["outdoor"]))
    masks = np.array([d["day"] == day for day in days])
    on_h = masks @ (d["heating_on"] * (1 - d["tank"])) * STEP_H
    n_stops = masks @ d["stops"]
    H = np.array([d["panel"][day][0] for day in days])
    E = np.array([d["panel"][day][1] for day in days])
    w = masks * d["space_heating"]

    def mean_cop(u):
        c = um.cop(u, d["leaving_water"], d["outdoor"], rough_heat)
        return (w @ c) / w.sum(axis=1)

    def residuals(theta):
        u = unpack(theta, COP_PRIOR)
        e_comp = E - AUX_KW * on_h - u["stop_kwh"] * n_stops
        mc = mean_cop(u)
        r = (H - e_comp * mc) / (ROUNDING_SD * jnp.sqrt(1 + mc ** 2))
        return jnp.concatenate([r, theta])

    sol = least_squares(lambda th: np.asarray(residuals(th)), np.zeros(len(COP_PRIOR)),
                        jac=lambda th: np.asarray(jax.jacfwd(residuals)(th)))
    u = {k: float(v) for k, v in unpack(sol.x, COP_PRIOR).items()}
    u["aux_kw"] = AUX_KW
    mc = np.asarray(mean_cop(u))
    model_e = H / mc + AUX_KW * on_h + u["stop_kwh"] * n_stops
    return u, list(zip(days, H, E, model_e, n_stops, on_h))


# --- 2. Heat -----------------------------------------------------------------------------

def measured_heat(d, u):
    """Heat into the floors per step (kW): panel heat x the day's shape, and the electricity
    of the compressor likewise. Days without a panel figure (the cold burn-in days of late
    November) get house.py's COP, set to the panel's space-heating COP for November."""
    c = np.asarray(um.cop(u, d["leaving_water"], d["outdoor"], d["space_heating"] * 4.5))
    shape = d["space_heating"] * c
    heat = d["space_heating"] * np.asarray(house.cop(house.FIXED["ETA"], d["leaving_water"], d["outdoor"]))
    elec = d["space_heating"].copy()
    for day, (H, E) in d["panel"].items():
        m = d["day"] == day
        if m.sum() == 24 * PER_HOUR and shape[m].sum() > 0:
            heat[m] = H * shape[m] / (shape[m].sum() * STEP_H)
            elec[m] = E * d["space_heating"][m] / (d["space_heating"][m].sum() * STEP_H)
    return heat, elec


# --- 3. House ----------------------------------------------------------------------------

def house_run(p, d, heat):
    seq = jnp.stack([jnp.asarray(d[k]) for k in ("outdoor", "pv", "household", "wind")] + [jnp.asarray(heat)], 1)

    def step(x, v):
        to, pv, hh, wind, q = v
        f = lambda y: house.derivative(p, y, to, q, pv, hh, wind)
        k1 = f(x)
        k2 = f(x + 0.5 * STEP_H * k1)
        k3 = f(x + 0.5 * STEP_H * k2)
        k4 = f(x + STEP_H * k3)
        return x + STEP_H / 6 * (k1 + 2 * k2 + 2 * k3 + k4), x

    x0 = jnp.array([START_STATE[0] + 1, START_STATE[0], START_STATE[1] + 1, START_STATE[1]])
    _, xs = jax.lax.scan(step, x0, seq)  # xs[i]: the state at t[i]
    return xs


def house_unpack(theta):
    names = list(PRIOR)
    p = {k: jnp.exp(jnp.log(PRIOR[k][0]) + theta[i] * PRIOR[k][1]) for i, k in enumerate(names)}
    p["w"] = jax.nn.sigmoid(theta[len(names)] * W_PRIOR)
    return {**p, **house.FIXED, **TOP_LAYER}


def house_fit(d, heat, train, start=None):
    """Least squares on hourly means (residuals hang together for hours, so 5-minute ones would
    outweigh the priors twelvefold), from the parameters start (e.g. those of house_fit.toml)."""
    n = d["t"].size // PER_HOUR * PER_HOUR
    y = d["Y"][:n].reshape(-1, PER_HOUR, 2)
    ok = ~np.isnan(y).any(axis=1) & (train[:n].reshape(-1, PER_HOUR).all(axis=1)[:, None])
    yh = jnp.asarray(np.where(ok, np.nan_to_num(y).mean(axis=1), 0.0))
    mask = jnp.asarray(ok)

    def residuals(theta):
        p = house_unpack(theta)
        obs = house.observe(p, house_run(p, d, heat))[:n].reshape(-1, PER_HOUR, 2).mean(axis=1)
        return jnp.concatenate([jnp.where(mask, obs - yh, 0.0).ravel() / SIGMA_Y_HOUR, theta])

    names = list(PRIOR)
    theta0 = np.zeros(len(names) + 1)
    if start:
        theta0[:-1] = [(np.log(start[k]) - np.log(PRIOR[k][0])) / PRIOR[k][1] for k in names]
        theta0[-1] = np.log(start["w"] / (1 - start["w"])) / W_PRIOR
    jac = jax.jit(jax.jacfwd(residuals))
    res = jax.jit(residuals)
    sol = least_squares(lambda th: np.asarray(res(th)), theta0, jac=lambda th: np.asarray(jac(th)),
                        method="lm", max_nfev=500)
    p = {k: float(v) for k, v in house_unpack(sol.x).items()}
    return p, np.asarray(house_run(p, d, heat)), sol


def rmse(a, b, m):
    ok = m & ~np.isnan(b)
    return float(np.sqrt(np.mean((a[ok] - b[ok]) ** 2))) if ok.any() else float("nan")


# --- 4. Unit -----------------------------------------------------------------------------

def hourly(a):
    return unit.hourly(np.asarray(a))


def unit_fit(d, states, heat, cop_u):
    """Heat parameters of unit_model on the hours with room heating on and no tank heating
    throughout, from the dining thermometer's placing (2026-11-29): hourly heat and mean
    leaving water, each hour with the overshoot set then (2 K before OVERSHOOT_FROM, 4 K
    after) and, before the shift was recorded, the target of the six-step schedule."""
    floor = np.asarray(house.floor_temperature(states))
    clean = hourly(((d["heating_on"] == 1) & (d["tank"] == 0)).astype(float)) == 1
    use = clean & (hourly(d["t"]) >= PLACED["dining"].timestamp())
    hq, hlw = hourly(heat)[use], hourly(d["leaving_water"])[use]
    args = [jnp.asarray(hourly(a)[use]) for a in (d["outdoor"], floor, d["target"], d["overshoot"])]

    def residuals(theta):
        u = unpack(theta, HEAT_PRIOR)
        q, lw = um.heat(u, *args)
        return jnp.concatenate([(q - hq) / 0.5, (lw - hlw) / 1.0, theta])

    sol = least_squares(lambda th: np.asarray(residuals(th)), np.zeros(len(HEAT_PRIOR)),
                        jac=lambda th: np.asarray(jax.jacfwd(residuals)(th)))
    u = {k: float(v) for k, v in unpack(sol.x, HEAT_PRIOR).items()}
    q, lw = um.heat(u, *args)
    # stops per hour against the load missing below the minimum heat (um.stops_per_hour),
    # on the hours without defrosts: least squares through the origin
    out, ov = np.asarray(args[0]), np.asarray(args[3])
    x = np.asarray(um.missing_load(hq / np.asarray(um.q_min(u, out)))) * 2.0 / ov
    stops = hourly(d["stops"])[use] * PER_HOUR
    mild = out > um.DEFROST_C + 1
    u["stop_c"] = float(np.sum(x[mild] * stops[mild]) / max(np.sum(x[mild] ** 2), 1e-9))
    return u, {"hours": int(use.sum()), "heat_rmse": float(np.sqrt(np.mean((np.asarray(q) - hq) ** 2))),
               "lw_rmse": float(np.sqrt(np.mean((np.asarray(lw) - hlw) ** 2)))}


def closed_loop(p, u, d, x0, i0=0, i1=None):
    """Unit and house model together on the recorded on/off, tank heating and target."""
    sl = slice(i0, i1)
    drive = {k: d[k][sl] for k in ("outdoor", "pv", "household", "wind", "tank", "target")}
    drive["on"] = d["heating_on"][sl]
    # the overshoot changed once: up to the change with 2 K, from there with 4 K
    old = d["overshoot"][sl] < 3
    if not old.any() or old.all():
        xs, q, e, lw, _ = um.simulate(p, u, x0, drive, overshoot=2.0 if old.all() else 4.0)
    else:
        k = int(np.argmin(old))
        xs_a, q_a, e_a, lw_a, carry = um.simulate(p, u, x0, {n: v[:k] for n, v in drive.items()}, overshoot=2.0)
        xs_b, q_b, e_b, lw_b, _ = um.simulate(p, u, xs_a[-1], {n: v[k:] for n, v in drive.items()}, overshoot=4.0,
                                              carry0=tuple(carry[1:]))
        xs, q, e, lw = (np.concatenate([a, b]) for a, b in ((xs_a, xs_b), (q_a, q_b), (e_a, e_b), (lw_a, lw_b)))
    xs = np.concatenate([np.asarray(x0)[None], np.asarray(xs)[:-1]])  # the state at each step's time
    return xs, np.asarray(q), np.asarray(e), np.asarray(lw)


# --- 5./6. Report --------------------------------------------------------------------------

def switch_ons(d):
    on = d["heating_on"]
    return [i for i in range(1, on.size) if on[i] == 1 and on[i - 1] == 0]


def warmups(d, first_day="2026-12-20"):
    """Indices where room heating came back on after at least 3 h off, from first_day."""
    t0 = dt.datetime.fromisoformat(first_day).replace(tzinfo=TZ).timestamp()
    out = []
    for i in switch_ons(d):
        off = 0
        while i - off - 1 >= 0 and d["heating_on"][i - off - 1] == 0:
            off += 1
        if d["t"][i] >= t0 and off * STEP_H >= 3:
            out.append((i, off * STEP_H))
    return out


def warm_edge(d, obs, switch_offs):
    """Model dining value at each vote and at the switch-offs for being too warm; the edge is
    where the warm votes begin: the logistic fit's 50 % point of 'warm' (+1, +2 or switched off)
    against the rest."""
    pts = []
    for t, v in d["votes"]:
        if any(abs(t - x) < 1 for x in TEST_VOTES):
            continue
        i = int(np.searchsorted(d["t"], t)) - 1
        if 0 <= i < obs.shape[0]:
            pts.append((obs[i, 0], d["Y"][i, 0], v, "vote"))
    for t in switch_offs:
        i = int(np.searchsorted(d["t"], t)) - 1
        pts.append((obs[i, 0], d["Y"][i, 0], 2, "switched off"))
    x = np.array([a for a, _, _, _ in pts])
    y = np.array([v >= 1 for _, _, v, _ in pts], float)

    def nll(th):
        z = th[1] * (x - th[0])
        return np.sum(np.logaddexp(0, z) - y * z)

    from scipy.optimize import minimize
    th = minimize(nll, [21.0, 2.0], method="Nelder-Mead").x
    return pts, float(th[0]), float(th[1])


def write_toml(path, p, u, wind, comment):
    lines = [f"# {line}" for line in comment.splitlines()] + ["", "[house]"]
    lines += [f"{k} = {p[k]:.6g}" for k in p if k not in house.FIXED or k in TOP_LAYER]
    lines += ["", "[unit_model]", "# unit_model.py's parameters"] + [f"{k} = {v:.6g}" for k, v in u.items()]
    lines += ["", "[inputs]", "# The fit period's mean wind.", f"wind_ms = {wind:.3g}"]
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


def load_refit(path):
    """House parameters (fitted and fixed) and the unit model's from house_fit_refit.toml."""
    import tomllib
    with open(path, "rb") as f:
        t = tomllib.load(f)
    return {**house.FIXED, **t["house"]}, t["unit_model"], t["inputs"]["wind_ms"]


def main(data, fit_end, switch_offs_utc=()):
    out = open(f"{data}/refit.txt", "w")
    log = lambda *a: (print(*a), print(*a, file=out))
    d = load(data)
    cop_u, cop_days = cop_fit(d)
    log("COP fit:", ", ".join(f"{k}={v:.4g}" for k, v in cop_u.items()))
    for day, H, E, me, ns, oh in cop_days:
        log(f"  {day}: panel {H:.0f}/{E:.0f} kWh, model electricity {me:5.1f}, stops {ns:.0f}, on {oh:4.1f} h")
    heat, elec = measured_heat(d, cop_u)
    end = dt.datetime.fromisoformat(fit_end).replace(tzinfo=TZ).timestamp()
    train = d["t"] < end
    p, states, sol = house_fit(d, heat, train, house.load_figures()[0])
    obs = np.asarray(house.observe(p, states))
    log(f"house fit to {fit_end}: status {sol.status}, cost {sol.cost:.1f}, nfev {sol.nfev}")
    log("  " + ", ".join(f"{k}={v:.4g}" for k, v in p.items() if k not in house.FIXED))
    for j, name in enumerate(("dining", "corridor")):
        log(f"  {name}: RMSE fitted {rmse(obs[:, j], d['Y'][:, j], train):.3f} K, free run {rmse(obs[:, j], d['Y'][:, j], ~train):.3f} K")
    hu, hstat = unit_fit(d, states, heat, cop_u)
    u = {**hu, **cop_u}
    log("unit heat fit:", ", ".join(f"{k}={v:.4g}" for k, v in hu.items()), hstat)
    xs, q, e, lw = closed_loop(p, u, d, states[0])
    cobs = np.asarray(house.observe(p, xs))
    for j, name in enumerate(("dining", "corridor")):
        log(f"  closed loop {name}: RMSE {rmse(cobs[:, j], d['Y'][:, j], train):.3f} K up to {fit_end},"
            f" {rmse(cobs[:, j], d['Y'][:, j], ~train):.3f} K after")
    log("per day: panel heat/electricity, model on measured operation (closed loop), proxy shape scaled")
    for day in full_days(d):
        m = d["day"] == day
        H, E = d["panel"].get(day, (np.nan, np.nan))
        log(f"  {day}: panel {H:3.0f}/{E:3.0f}  closed loop {q[m].sum() * STEP_H:5.1f}/{e[m].sum() * STEP_H:5.1f}"
            f"  outdoor {d['outdoor'][m].mean():4.1f}")
    np.savez(f"{data}/refit.npz", states=states, heat=heat, elec=elec, cl_states=xs, cl_q=q, cl_e=e, cl_lw=lw,
             **{k: d[k] for k in ("t", "Y", "outdoor", "pv", "household", "wind", "tank", "heating_on", "target",
                                  "leaving_water", "space_heating", "total_load", "overshoot", "starts", "stops")})
    # the warm-ups hour by hour
    floor = np.asarray(house.floor_temperature(states))
    for i, off_h in warmups(d):
        day = d["day"][i]
        H, E = d["panel"].get(day, (np.nan, np.nan))
        when = dt.datetime.fromtimestamp(d["t"][i], TZ)
        log(f"warm-up {day} after {off_h:.1f} h off; outdoor {d['outdoor'][i:i + 6 * PER_HOUR].mean():.1f};"
            f" floor at the start {floor[i]:.1f} °C; panel day {H:.0f}/{E:.0f}")
        # model from the fitted house state at the switch-on (open loop on the unit, closed on the house)
        n = 6 * PER_HOUR
        drive = {k: d[k][i:i + n] for k in ("outdoor", "pv", "household", "wind", "tank", "target")}
        drive["on"] = d["heating_on"][i:i + n]
        # on the recorded target: the tests did not hold the restart limit on the target
        mx, mq, me, mlw, _ = um.simulate(p, u, states[i], drive)
        mq, me, mlw = (np.asarray(a) for a in (mq, me, mlw))
        sh = heat[i:i + n]
        se = elec[i:i + n]
        for h in range(6):
            s = slice(h * PER_HOUR, (h + 1) * PER_HOUR)
            if d["heating_on"][i + h * PER_HOUR:i + (h + 1) * PER_HOUR].mean() < 1:
                break
            mh, eh = sh[s].mean(), se[s].mean()
            # rounding: +-0.5 kWh on the day's totals, carried proportionally to the hour
            uq = mh * 0.5 / H if H == H else np.nan
            ue = eh * 0.5 / E if E == E else np.nan
            log(f"  h{h + 1}: data heat {mh:4.2f}±{uq:.2f} kW, elec {eh:4.2f}±{ue:.2f}, COP {mh / max(eh, 1e-6):4.1f}"
                f" (range {(mh - uq) / (eh + ue):.1f}-{(mh + uq) / max(eh - ue, 1e-6):.1f}), lw {d['leaving_water'][i:i + n][s].mean():4.1f};"
                f"  model heat {mq[s].mean():4.2f}, elec {me[s].mean():4.2f}, COP {mq[s].mean() / max(me[s].mean(), 1e-6):4.1f},"
                f" lw {mlw[s].mean():4.1f}, target {d['target'][i:i + n][s].mean():4.1f}")
    pts, edge, slope = warm_edge(d, obs, switch_offs_utc)
    log(f"too-warm edge (model dining value): {edge:.2f} °C, logistic slope {slope:.2f} per K, {len(pts)} points")
    for a, b, v, kind in sorted(pts):
        if v >= 0:
            log(f"  model {a:5.2f}  thermometer {b:5.2f}  {v:+d} {kind}")
    write_toml(f"{data}/house_fit_refit.toml", p, u, float(np.mean(d["wind"])),
               f"Refit of the house model and the unit model with a minimum power (refit.py), over the record\n"
               f"from 2026-11-21, house fitted to {fit_end}. Not adopted: house_fit.toml stays the shadow run's.\n"
               f"Method and figures: design/research/house-unit-refit.md.")
    out.close()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], [dt.datetime.fromisoformat(s).timestamp() for s in sys.argv[3:]])
