"""Cost terms of a room-heating plan (spec room-heating-plan; requirements S3).

All figures come from plan_costs.toml; every function works on hourly values (one per hour
of the plan), in euros. The terms over arrays (share, comfort, too_warm, floor_wear) take
the array module as xp: numpy by default, jax.numpy where the planner compiles them
(plan.py), so each term is written once. The rest needs the standard library only.
"""
import math
import tomllib
from datetime import datetime, time
from pathlib import Path

DEFAULT = Path(__file__).with_name("plan_costs.toml")
HOURS_PER_MONTH = 8766 / 12  # mean month, leap years included


def load(path=DEFAULT) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def energy(import_kwh: float, feed_in_kwh: float, cfg: dict) -> float:
    e = cfg["energy"]
    return import_kwh * e["import_eur_per_kwh"] - feed_in_kwh * e["feed_in_eur_per_kwh"]


def _clock(text: str) -> time:
    return time.fromisoformat(text)


def is_night(local: datetime, cfg: dict) -> bool:
    c = cfg["comfort"]
    start, end, now = _clock(c["night_start"]), _clock(c["night_end"]), local.time()
    return now >= start or now < end if start > end else start <= now < end


def edge(local: datetime, cfg: dict) -> float:
    c = cfg["comfort"]
    return c["edge_c"] - (c["night_offset_k"] if is_night(local, cfg) else 0.0)


def _module(xp):
    if xp is None:
        import numpy
        return numpy
    return xp


def share(kelvin_below, cfg: dict, xp=None):
    """Share of the rent for a shortfall (K, a number or an array), linear between the
    configured points; none up to the first point, the last point's share beyond it."""
    xp = _module(xp)
    pts = cfg["comfort"]["share_points"]
    below = xp.asarray(kelvin_below, dtype=float)
    between = xp.interp(below, xp.asarray([k for k, _ in pts], dtype=float), xp.asarray([s for _, s in pts], dtype=float))
    return xp.where(below <= pts[0][0], 0.0, between)


def usual_floor_gap(outdoor, cfg: dict, xp=None):
    """How far the ground floor's top layer is above the dining room value in regular
    operation at an outdoor temperature (K): a line, not below floor_gap_min_k."""
    xp = _module(xp)
    c = cfg["comfort"]
    return xp.maximum(c["floor_gap_at_0c_k"] + c["floor_gap_per_outdoor_k"] * xp.asarray(outdoor, dtype=float),
                      c["floor_gap_min_k"])


def felt(dining, floor, outdoor, cfg: dict, xp=None):
    """The temperature the comfort term judges: the dining room value, lowered by floor_weight
    for each kelvin by which the ground floor's top layer is less above it than in regular
    operation at that outdoor temperature (usual_floor_gap), and raised likewise where it is
    more. Without a weight it is the dining room value."""
    xp = _module(xp)
    dining = xp.asarray(dining, dtype=float)
    weight = cfg["comfort"].get("floor_weight", 0.0)
    if not weight:
        return dining
    return dining + weight * (xp.asarray(floor, dtype=float) - dining - usual_floor_gap(outdoor, cfg, xp))


def comfort(temps, edges, cfg: dict, xp=None):
    """Comfort cost of hourly temperatures (felt() of the model's dining room value) against
    the comfort edge of each hour (edge() at the hour's local start time)."""
    xp = _module(xp)
    rent_h = cfg["comfort"]["rent_eur_per_month"] / HOURS_PER_MONTH
    return xp.sum(share(xp.asarray(edges, dtype=float) - xp.asarray(temps, dtype=float), cfg, xp) * rent_h)


def too_warm(temps, cfg: dict, xp=None):
    """Cost of hourly temperatures above the threshold, with the square of the excess."""
    xp = _module(xp)
    w = cfg["too_warm"]
    k = w["anchor_eur_per_day"] / 24 / (w["anchor_c"] - w["threshold_c"]) ** 2
    return xp.sum(k * xp.maximum(0.0, xp.asarray(temps, dtype=float) - w["threshold_c"]) ** 2)


def wear_average(excess_history: list[float], cfg: dict) -> float:
    """The running average of the leaving water's excess over the threshold (K), from hourly
    excess values before the plan, oldest first."""
    a = 1 - math.exp(-1 / cfg["floor_wear"]["time_constant_h"])
    e = 0.0
    for x in excess_history:
        e += a * (x - e)
    return e


def floor_wear(leaving_water, start_average, cfg: dict, xp=None):
    """Floor wear cost of hourly leaving water (NaN or None while the heating is off counts as
    no excess), and the running average at the end. The average after hour n is the start's,
    faded n hours, plus each hour's excess up to n, faded by its age: as wear_average() steps
    it, written without a loop so that it can be compiled. For the hours of a plan: time and
    memory grow with the square of their number (for a long history, wear_average())."""
    xp = _module(xp)
    f = cfg["floor_wear"]
    keep = math.exp(-1 / f["time_constant_h"])
    k = f["anchor_eur_per_day"] / 24 / (f["anchor_c"] - f["threshold_c"]) ** 2
    lw = xp.asarray(leaving_water, dtype=float)
    if lw.shape[0] == 0:
        return 0.0, start_average
    excess = xp.where(xp.isnan(lw), 0.0, xp.maximum(0.0, lw - f["threshold_c"]))
    n = xp.arange(1, lw.shape[0] + 1)
    age = n[:, None] - n[None, :]
    faded = xp.where(age >= 0, keep ** xp.maximum(age, 0), 0.0)
    e = keep ** n * start_average + (1 - keep) * (faded @ excess)
    return k * xp.sum(e * e), e[-1]
