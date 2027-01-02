"""The two-zone house model's physics, shared by the fit (fit_two_zone.py) and the plan
(unit.py, plan.py). Method: design/research/house-model-first-look.md.

Units: hours, kW, K; capacities in kWh/K, conductances in kW/K. State x = (top layer and
room of the ground floor, top layer and room of the upper floor). The top layer is the
floor the heating water warms (C_s). The "room" is everything behind it that the
thermometer follows: the air with the walls, furniture and concrete slabs (C_l, C_u); the
model has no separate node for them, so a large fitted C_u is the building's mass, not air.
"""
import tomllib
from pathlib import Path

import jax.numpy as jnp
import numpy as np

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


def cop(eta, leaving_water, outdoor):
    """ETA x Carnot COP, condenser 5 K above the leaving water, evaporator 5 K below outdoors."""
    t_hot = leaving_water + 5.0 + 273.15
    return eta * t_hot / jnp.maximum(t_hot - (outdoor - 5.0 + 273.15), 10.0)


def derivative(p, x, outdoor, heat, pv, household, wind):
    """dx/dt for parameters p (fitted and FIXED), state x and the inputs at one time; heat is
    the heat the heat pump puts into the floors (kW), split by floor area. A value of FIXED
    that p carries too is taken from p (the refit tries other top layers)."""
    p = {**FIXED, **p}
    ts_l, tr_l, ts_u, tr_u = x
    ua_l, ua_u = p["UA"] * UA_SHARE_L, p["UA"] * (1 - UA_SHARE_L)
    ua_b = p["UA"] * UA_SHARE_BASEMENT
    m = p["m0"] + p["m1"] * wind
    q_l, q_u = p["G_s"] * (ts_l - tr_l), p["G_s"] * (ts_u - tr_u)
    q_lu = p["G_lu"] * (tr_l - tr_u)
    # basement ceiling and incoming air together: the air takes up the ceiling's loss
    # as far as its flow allows, so the two lose max(ua_b, m) together, not their sum
    loss_l = (ua_l - ua_b) * (tr_l - outdoor) + jnp.maximum(ua_b, m) * (tr_l - outdoor)
    d_room_l = (q_l - loss_l - q_lu + household + p["PEOPLE"] + 0.5 * p["g"] * pv) / p["C_l"]
    d_room_u = (q_u - ua_u * (tr_u - outdoor) - m * (tr_u - tr_l) + q_lu + 0.5 * p["g"] * pv) / p["C_u"]
    return jnp.stack([(heat * SHARE_L - q_l) / p["C_s"], d_room_l,
                      (heat * (1 - SHARE_L) - q_u) / p["C_s"], d_room_u])


def flows(p, x, outdoor, heat, pv, household, wind):
    """The heat flows behind derivative(), in kW, for showing them (the dashboard's house
    model view); x may carry leading axes, the inputs then have their shape. The store_..._kw
    entries are what each node's mass takes up, its flows in minus its flows out: over the
    node's capacity (capacities()) that is its rate of change
    (tests/test_house_flows.py holds this against derivative())."""
    p = {**FIXED, **p}
    ts_l, tr_l, ts_u, tr_u = x[..., 0], x[..., 1], x[..., 2], x[..., 3]
    ua_l, ua_u = p["UA"] * UA_SHARE_L, p["UA"] * (1 - UA_SHARE_L)
    ua_b = p["UA"] * UA_SHARE_BASEMENT
    m = p["m0"] + p["m1"] * wind
    f = {
        "heat_ground_kw": heat * SHARE_L,               # heat pump to the ground floor's top layer
        "heat_upper_kw": heat * (1 - SHARE_L),          # and to the upper floor's
        "floor_room_ground_kw": p["G_s"] * (ts_l - tr_l),  # top layer to room
        "floor_room_upper_kw": p["G_s"] * (ts_u - tr_u),
        "ceiling_kw": p["G_lu"] * (tr_l - tr_u),        # ground floor room to upper floor room
        "air_up_kw": m * (tr_l - tr_u),                 # what the air rising from below brings the upper room
        # walls, windows, and the basement ceiling with the incoming air
        "loss_ground_kw": (ua_l - ua_b) * (tr_l - outdoor) + jnp.maximum(ua_b, m) * (tr_l - outdoor),
        "loss_upper_kw": ua_u * (tr_u - outdoor),       # walls, windows, roof
        "household_kw": household + p["PEOPLE"],        # appliances and people, ground floor
        "sun_ground_kw": 0.5 * p["g"] * pv,             # sun through the windows, by the PV's power
        "sun_upper_kw": 0.5 * p["g"] * pv,
    }
    # what each node's mass takes up (gives off when negative): its flows in minus its flows out
    f["store_floor_ground_kw"] = f["heat_ground_kw"] - f["floor_room_ground_kw"]
    f["store_room_ground_kw"] = (f["floor_room_ground_kw"] + f["household_kw"] + f["sun_ground_kw"]
                                 - f["loss_ground_kw"] - f["ceiling_kw"])
    f["store_floor_upper_kw"] = f["heat_upper_kw"] - f["floor_room_upper_kw"]
    f["store_room_upper_kw"] = (f["floor_room_upper_kw"] + f["sun_upper_kw"] + f["ceiling_kw"] + f["air_up_kw"]
                                - f["loss_upper_kw"])
    return f


def capacities(p):
    """The heat capacity of each node of the state x, in kWh/K."""
    p = {**FIXED, **p}
    return p["C_s"], p["C_l"], p["C_s"], p["C_u"]


def observe(p, x):
    """What the thermometers read: dining room (sees the floor's radiation), upper corridor."""
    return jnp.stack([p["w"] * x[..., 0] + (1 - p["w"]) * x[..., 1], x[..., 3]], axis=-1)


def floor_temperature(x):
    """The top layers' mean, weighted by floor area: what the floor water meets."""
    return SHARE_L * x[..., 0] + (1 - SHARE_L) * x[..., 2]


FIT_FIGURES = Path(__file__).with_name("house_fit.toml")


def load_figures(path=FIT_FIGURES):
    """Parameters (fitted and fixed), the unit model's K and the wind from house_fit.toml."""
    with open(path, "rb") as f:
        t = tomllib.load(f)
    return {**t["house"], **FIXED}, t["unit"]["K_kw_per_k"], t["inputs"]["wind_ms"]


def write_figures(path, p, k, wind_ms, comment):
    """house_fit.toml from a fit's parameters p (fixed ones are left out), K and the wind."""
    lines = [f"# {line}" for line in comment.splitlines()] + ["", "[house]"]
    lines += [f"{name} = {p[name]:.6g}" for name in p if name not in FIXED]
    lines += ["", "[unit]", f"K_kw_per_k = {k:.6g}", "", "[inputs]",
              "# Wind is not archived yet (change record-wind): the fit period's mean.", f"wind_ms = {wind_ms:.3g}"]
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


def load_fit(path):
    """Parameters (fitted and fixed) and the states of a fit saved by fit_two_zone.py."""
    d = np.load(path, allow_pickle=True)
    p = {str(k): float(v) for k, v in zip(d["param_names"], d["param_values"])}
    p.update({str(k): float(v) for k, v in zip(d["fixed_names"], d["fixed_values"])})
    return p, d
