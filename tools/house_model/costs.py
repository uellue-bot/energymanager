"""Cost terms of a room-heating plan (spec room-heating-plan; requirements S3).

Standard library only. All figures come from plan_costs.toml; every function works on
hourly values (one per hour of the plan), in euros.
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


def share(kelvin_below: float, cfg: dict) -> float:
    """Share of the rent for a shortfall, linear between the configured points."""
    pts = cfg["comfort"]["share_points"]
    if kelvin_below <= pts[0][0]:
        return 0.0
    for (k0, s0), (k1, s1) in zip(pts, pts[1:]):
        if kelvin_below <= k1:
            return s0 + (s1 - s0) * (kelvin_below - k0) / (k1 - k0)
    return pts[-1][1]


def comfort(temps: list[float], hours: list[datetime], cfg: dict) -> float:
    """Comfort cost of hourly temperatures (the model's dining room value), with the local
    start time of each hour."""
    rent_h = cfg["comfort"]["rent_eur_per_month"] / HOURS_PER_MONTH
    return sum(share(edge(h, cfg) - t, cfg) * rent_h for t, h in zip(temps, hours))


def too_warm(temps: list[float], cfg: dict) -> float:
    w = cfg["too_warm"]
    k = w["anchor_eur_per_day"] / 24 / (w["anchor_c"] - w["threshold_c"]) ** 2
    return sum(k * max(0.0, t - w["threshold_c"]) ** 2 for t in temps)


def wear_average(excess_history: list[float], cfg: dict) -> float:
    """The running average of the leaving water's excess over the threshold (K), from hourly
    excess values before the plan, oldest first."""
    a = 1 - math.exp(-1 / cfg["floor_wear"]["time_constant_h"])
    e = 0.0
    for x in excess_history:
        e += a * (x - e)
    return e


def floor_wear(leaving_water: list[float], start_average: float, cfg: dict) -> tuple[float, float]:
    """Floor wear cost of hourly leaving water (NaN or None while the heating is off counts as
    no excess), and the running average at the end."""
    f = cfg["floor_wear"]
    a = 1 - math.exp(-1 / f["time_constant_h"])
    k = f["anchor_eur_per_day"] / 24 / (f["anchor_c"] - f["threshold_c"]) ** 2
    e, cost = start_average, 0.0
    for lw in leaving_water:
        x = 0.0 if lw is None or lw != lw else max(0.0, lw - f["threshold_c"])
        e += a * (x - e)
        cost += k * e * e
    return cost, e
