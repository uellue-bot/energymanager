"""The house model's inputs from the recorded columns of extract_inputs.py (numpy only), shared
by the fit (fit_two_zone.py) and the shadow run (shadow/shadow.py). Method:
design/research/house-model-first-look.md. Powers in kW.
"""
import numpy as np


def held_on(states):
    """1.0 while room heating is switched on, 0.0 while off; a missing state holds the last."""
    out, last = [], 1.0
    for s in states:
        last = {"heat": 1.0, "off": 0.0}.get(s, last)
        out.append(last)
    return np.array(out)


def tank_heating(leaving_water, tank):
    """Tank heating: leaving water at 40 °C or more, or the tank warming by 1 K within 30 minutes.
    While the tank heats, no heat goes to the floor. The look-ahead (the tank's temperature
    arrives about every 30 minutes) can take up to 30 minutes of space heating before a tank
    cycle for tank heating; the daily totals still match the unit's counters (research note)."""
    n = leaving_water.size
    out = np.zeros(n, bool)
    for i in range(n):
        ahead = tank[i:i + 7]
        ahead = ahead[~np.isnan(ahead)]
        out[i] = leaving_water[i] >= 40 or bool(ahead.size and not np.isnan(tank[i]) and ahead.max() - tank[i] >= 1)
    return out


def bridged(x):
    """Interpolated across missing steps: a gap in the inverter's record is not "heating off"."""
    ok = ~np.isnan(x)
    if not ok.any():
        raise ValueError("no value at all")
    return np.interp(np.arange(x.size), np.flatnonzero(ok), x[ok])


def derive(col, heating_states, outdoor, wind):
    """col: arrays (NaN where missing) of leaving_water, tank, proxy_w, pv_w, load_w on the grid;
    heating_states: the climate entity's state per step; outdoor, wind on the same grid."""
    tank = tank_heating(col["leaving_water"], col["tank"])
    proxy, load = bridged(col["proxy_w"]), bridged(col["load_w"])
    return {
        "outdoor": outdoor,
        "space_heating": np.where(tank, 0.0, np.clip(proxy, 0, None)) / 1000,
        # PV is missing at night (no row while it stays at 0), so missing means 0 here
        "pv": np.clip(np.nan_to_num(col["pv_w"]), 0, None) / 1000,
        "household": np.clip(load - proxy, 0, None) / 1000,
        "wind": wind,
        "leaving_water": bridged(col["leaving_water"]),
        # for unit.py: tank heating, and room heating switched on (last known state held)
        "tank": tank.astype(float),
        "heating_on": held_on(heating_states),
        "total_load": np.clip(load, 0, None) / 1000,  # for the battery: all the house draws
    }
