"""The heat pump with a minimum power and a settling point, coupled to the house model: the
unit model of the refit (design/research/house-unit-refit.md). An alternative to unit.py's
K x (target - floor), which has neither. The shadow run plans with this model; the research
governor keeps unit.py.

Units: hours, kW, K, °C. The parameters u are a dict (fitted by refit.py, saved in
house_fit_refit.toml):
- K: conductance from the leaving water to the floors' top layer (kW/K);
- q_min, q_min_slope: heat at the compressor's minimum, at 7 °C outdoors, and per K outdoors;
- q_max, q_max_slope: the most heat the unit gives, likewise;
- cycle_frac: where the water sits on average, as a share of the overshoot above the target,
  while the unit stops and starts because its minimum is more than the floor takes;
- eta, approach: COP = eta x Carnot COP between the condensing temperature (leaving water
  - 0.2 x delta T + approach / 2) and the evaporating temperature (outdoor - approach / 2);
- defrost: the share of heat lost to defrosting well below DEFROST_C;
- aux_kw: electricity while room heating is on, besides the compressor (pump, controls); set,
  not fitted;
- stop_kwh: electricity lost per stop of the compressor (the restart that follows it);
- stop_c: stops per hour per unit of missing load at an overshoot of 2 K (stops_per_hour).

Cycling costs through the stops (principal, 2026-12-28: "when it is cycling, COP drops
significantly ... the best COP is achieved when the unit runs for long stretches ...
uninterrupted"). A cost per hour switched on fits the panel's days as well and would favour
short runs instead; the data cannot tell the two apart (research note, second look).

What the unit does at a target (principal, 2026-12-24): at its minimum power the compressor
gives q_min. The water settles where the floor takes exactly that,
T_settle = T_floor + q_min / K. Target above it: the unit runs faster to reach the target,
up to q_max. Target below it, settling point within the overshoot: the water stays at the
settling point. Settling point further above: the unit stops and starts; the water averages
target + cycle_frac x overshoot, which is also where the modelled water leaves the settling
point (below the unit's own stop at target + overshoot, since it is an hourly mean).
Stops are charged from the heat alone: as soon as the floor takes less than q_min
(stops_per_hour); cycling() only reports the regime. All switches are smoothed (SMOOTH_K)
so the plan's gradients exist.
"""
import tomllib
from pathlib import Path

import jax
import jax.numpy as jnp

import house

FIGURES = Path(__file__).with_name("house_fit_refit.toml")

STEP_H = 5 / 60
FLOW_KW_PER_K = 0.94   # 13.5 l/min of water: kW per K of delta T
OVERSHOOT_K = 4.0      # [9-04] since 2026-12-19; 2 before
DEFROST_C = 3.0        # defrosts happen below about 3 °C outdoors
SMOOTH_K = 0.5         # K, width of the smoothed min and max


def smax(a, b, s=SMOOTH_K):
    return 0.5 * (a + b + jnp.sqrt((a - b) ** 2 + s ** 2))


def smin(a, b, s=SMOOTH_K):
    return 0.5 * (a + b - jnp.sqrt((a - b) ** 2 + s ** 2))


def q_min(u, outdoor):
    return u["q_min"] + u["q_min_slope"] * (outdoor - 7.0)


def q_max(u, outdoor):
    return u["q_max"] + u["q_max_slope"] * (outdoor - 7.0)


def settling_point(u, outdoor, floor_c):
    """The leaving water at which the floor takes the compressor's minimum heat."""
    return floor_c + q_min(u, outdoor) / u["K"]


def cycling(u, outdoor, floor_c, target_c, overshoot=OVERSHOOT_K):
    """0 to 1: how far the unit is in the stop-and-start regime (settling point above
    target + overshoot), smoothed over SMOOTH_K."""
    return jax.nn.sigmoid((settling_point(u, outdoor, floor_c) - target_c - overshoot) / SMOOTH_K)


def leaving_water(u, outdoor, floor_c, target_c, overshoot=OVERSHOOT_K):
    """The leaving water the unit holds (hourly mean, °C) for a target and the floor's state."""
    reach = smin(target_c, floor_c + q_max(u, outdoor) / u["K"])
    settle = smin(settling_point(u, outdoor, floor_c), target_c + u["cycle_frac"] * overshoot)
    return smax(reach, settle)


def heat(u, outdoor, floor_c, target_c, overshoot=OVERSHOOT_K):
    """Heat into the floors (kW) while room heating is on, and the leaving water."""
    lw = leaving_water(u, outdoor, floor_c, target_c, overshoot)
    return jnp.maximum(u["K"] * (lw - floor_c), 0.0), lw


def cop(u, leaving_water_c, outdoor, heat_kw):
    """Steady COP for a leaving water, outdoor temperature and heat (defrost included)."""
    t_cond = leaving_water_c - 0.2 * heat_kw / FLOW_KW_PER_K + 0.5 * u["approach"] + 273.15
    t_evap = outdoor - 0.5 * u["approach"] + 273.15
    defrost = u["defrost"] * jax.nn.sigmoid((DEFROST_C - outdoor) / 1.5)
    return u["eta"] * t_cond / jnp.maximum(t_cond - t_evap, 5.0) * (1 - defrost)


def stops_per_hour(u, outdoor, heat_kw, overshoot=OVERSHOOT_K):
    """Stops of the compressor per hour while room heating is on: none at or above the minimum
    heat, more the further the heat the floor takes lies below it, and half as many at twice
    the overshoot. In the record: about 3.7 an hour at 45 % of the minimum heat and 2 K.
    Towards no heat at all the stops fall to none (IDLE_SHARE): a compressor that does not
    start does not stop; the record has no hours below 30 % of the minimum heat."""
    return u["stop_c"] * missing_load(heat_kw / q_min(u, outdoor)) * 2.0 / overshoot


IDLE_SHARE = 0.2  # of the minimum heat: below about this the stops fade out


def missing_load(share):
    """The stops' measure of load: 1 - share of the minimum heat, none from a share of 1 up,
    fading to none towards a share of 0. Shared with the fit of stop_c (refit.unit_fit)."""
    return smax(1.0 - share, 0.0, 0.05) * jnp.tanh(share / IDLE_SHARE)


def electricity(u, heat_kw, leaving_water_c, outdoor, on, stops_h):
    """Electricity (kW) for the heat, with the auxiliaries while on and the stops per hour."""
    return heat_kw / cop(u, leaving_water_c, outdoor, heat_kw) + on * (u["aux_kw"] + stops_h * u["stop_kwh"])


def load(path=FIGURES):
    """House parameters (fitted and fixed), this unit model's and the wind from
    house_fit_refit.toml."""
    with open(path, "rb") as f:
        t = tomllib.load(f)
    return {**house.FIXED, **t["house"]}, t["unit_model"], t["inputs"]["wind_ms"]


def measured_heat(u, electricity_kw, leaving_water_c, outdoor, on):
    """Heat into the floors (kW) from the measured electricity of room heating: what is left
    after the auxiliaries, times the COP, while room heating is on. Over the panel's days from
    2026-11-30 its daily sum is 1.05 x the panel's heat, standard deviation 0.12."""
    c = cop(u, leaving_water_c, outdoor, electricity_kw * 4.5)
    return on * jnp.clip(electricity_kw - u["aux_kw"], 0.0, None) * c


def simulate(p, u, x0, drive, rise_max=None, window_h=2.0, carry0=None, overshoot=OVERSHOOT_K):
    """Unit and house model in 5-minute steps, as unit.simulate (same drive and carry), with
    this module's unit. The restart limit holds for the water: for window_h after a restart
    the target is held cycle_frac x overshoot below the floor temperature at the restart +
    rise_max, since the water can settle that far above a target (principal, 2026-12-28).
    Returns the states after each step, the heat
    and electricity of each step (kW), the leaving water the unit would hold (given also for
    steps with room heating off or the tank heating, where no water flows to the floor), and
    the carry at the end."""
    names = ("outdoor", "pv", "household", "wind", "on", "tank", "target")
    seq = jnp.stack([jnp.asarray(drive[n], dtype=float) for n in names], axis=1)
    cap = jnp.inf if rise_max is None else rise_max
    if carry0 is None:
        carry0 = (1.0, 0.0, 1e9)

    def step(c, inp):
        x, prev_on, ref, since = c
        to, pv, hh, wind, on, tank, tgt = inp
        restart = (on > 0.5) & (prev_on < 0.5)
        ref = jnp.where(restart, house.floor_temperature(x), ref)
        since = jnp.where(restart, 0.0, since)
        tgt = jnp.where(since < window_h, jnp.minimum(tgt, ref + cap - u["cycle_frac"] * overshoot), tgt)
        gate = on * (1 - tank)

        def f(y):
            q, _ = heat(u, to, house.floor_temperature(y), tgt, overshoot)
            return house.derivative(p, y, to, gate * q, pv, hh, wind)

        k1 = f(x)
        k2 = f(x + 0.5 * STEP_H * k1)
        k3 = f(x + 0.5 * STEP_H * k2)
        k4 = f(x + STEP_H * k3)
        fl = house.floor_temperature(x)
        q, lw = heat(u, to, fl, tgt, overshoot)
        q = gate * q
        # a restart after an off period is one more stop, also when the tank heats first
        e = electricity(u, q, lw, to, gate, stops_per_hour(u, to, q, overshoot)) + restart * u["stop_kwh"] / STEP_H
        x_new = x + STEP_H / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        return (x_new, on, ref, since + STEP_H), (x_new, q, e, lw)

    c0 = (jnp.asarray(x0, dtype=float),) + tuple(jnp.asarray(v, dtype=float) for v in carry0)
    carry, (xs, q, e, lw) = jax.lax.scan(step, c0, seq)
    return xs, q, e, lw, carry
