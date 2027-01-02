"""The shadow run: every hour a plan for room heating from the live state of the house (made
for SERVED_PLAN_HOURS, of which the first 48 are served), kept and served for the dashboard
(change shadow-room-heating-plan). Advice only: it reads Home Assistant's recorder, the forecast archive and the collector's store, all read-only, and
writes nothing to any device.

    python3 shadow.py

Environment: EM_HA_DB, EM_ARCHIVE_DB, EM_COLLECTOR_DB, EM_UNIT_FIGURES, EM_GOVERNOR_DB (read),
EM_KWP (the PV's peak power, for the PV forecast of the plan's hours past 48),
EM_SHADOW_DB (its own record), EM_SHADOW_PORT (default 8767, on 127.0.0.1). Serves GET
/room-heating-plan and /heat-pump-efficiency, both with the research governor's test days.
"""
import datetime as dt
import json
import math
import os
import sqlite3
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools" / "house_model"), str(ROOT / "archive")]

import jax  # noqa: E402
import jax.numpy as jnp  # noqa: E402
import numpy as np  # noqa: E402

import costs  # noqa: E402
import extract_inputs  # noqa: E402
import house  # noqa: E402
import inputs  # noqa: E402
import plan  # noqa: E402
import unit  # noqa: E402
import unit_model  # noqa: E402

UTC = dt.timezone.utc
TZ = plan.TZ
STEP = extract_inputs.STEP
RECORD_DAYS = plan.HISTORY_DAYS   # read from the recorder: the load profile's days
ESTIMATE_DAYS = 3                 # the house model's state: run over the last days
GAIN = 1 / 12                     # per 5-minute step towards the thermometers: one hour's time constant
RUN_AT_MIN = 50                   # the plan for an hour is made this far into the hour before it (design 7)
LEAD = dt.timedelta(minutes=60 - RUN_AT_MIN)
MAX_AGE = {"temperature forecast": dt.timedelta(hours=3), "state of charge": dt.timedelta(minutes=45)}
# The newest report each recorded input must have before a plan is made (Home Assistant's
# last_reported_ts, which moves on also when the value stays the same). Limits above the
# longest gaps seen 2026-12-07 to 12-10: dining room 75 min, inverter 2 min, leaving water
# 140 min. The upper corridor's thermometer reports up to 5 h apart and is not required.
MAX_REPORT_AGE = {"sensor.dining_room_temperature": ("dining room thermometer", dt.timedelta(hours=2)),
                  "sensor.rct_power_storage_consumer_power": ("household load", dt.timedelta(minutes=30)),
                  "sensor.rct_power_storage_consumer_power_p1": ("phase power", dt.timedelta(minutes=30)),
                  "sensor.altherma_climatecontrol_austrittswasser_temperatur": ("leaving water", dt.timedelta(hours=6))}
PAST_HOURS = 24
# The served plan is made for 60 h and shown for 48 (principal, 2026-12-30): a plan lets the
# house cool in its last hours, since it does not see that the house must come up again after
# them; with 12 h more, those hours are not among the 48 shown.
SERVED_PLAN_HOURS = 60
RETRY = dt.timedelta(minutes=5)   # after a failure other than a missing input
STORE_FAILURE_AFTER = dt.timedelta(minutes=20)  # this far into the plan's first hour such a failure is stored as the hour's reason
CURRENT_FOR = dt.timedelta(hours=1, minutes=30)  # a plan is served as current until its start + this

SCHEMA = """
CREATE TABLE IF NOT EXISTS plan (
    start TEXT PRIMARY KEY,   -- UTC, ISO 8601, the plan's first hour
    made_at TEXT NOT NULL,    -- UTC, ISO 8601
    missing TEXT,             -- why no plan was made, else NULL
    payload TEXT              -- the plan as JSON (see payload()), NULL without a plan
);
-- the comfort votes with what was measured and estimated at their time (votes()), for the
-- comfort map; a row once written is never changed
CREATE TABLE IF NOT EXISTS vote (
    voted_at TEXT PRIMARY KEY,  -- UTC, ISO 8601
    vote INTEGER NOT NULL,      -- -2 cool to +2 warm
    dining_c REAL NOT NULL,     -- the dining room thermometer
    floor_c REAL NOT NULL,      -- the ground floor's top layer, estimated with the house model
    outdoor_c REAL NOT NULL
);
-- the house model's nodes and heat flows of the newest plan (Shadow.house_hourly()), for the
-- view "House model": one row, replaced with each plan
CREATE TABLE IF NOT EXISTS house (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    start TEXT NOT NULL,      -- the start of the plan it belongs to
    payload TEXT NOT NULL     -- JSON: {"past": [...], "steps": [...]}
);
"""


def iso(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc(text):
    t = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


def ro(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


# --- inputs ------------------------------------------------------------------------------

def check_reports(ha, start):
    """Raise plan.Missing when an input in MAX_REPORT_AGE has not reported within its limit
    before start (for a plan made before its first hour: before the time it is made): the
    grid holds a last value for hours, which must not pass as current."""
    for entity, (name, limit) in MAX_REPORT_AGE.items():
        row = ha.execute("SELECT max(coalesce(s.last_reported_ts, s.last_updated_ts)) FROM states s"
                         " JOIN states_meta m ON s.metadata_id = m.metadata_id WHERE m.entity_id = ?"
                         " AND s.last_updated_ts < ? AND s.state NOT IN ('unavailable', 'unknown')",
                         (entity, start.timestamp())).fetchone()
        if row[0] is None or start.timestamp() - row[0] > limit.total_seconds():
            raise plan.Missing(f"{name}: no report since {iso(start - limit)}")


def outdoor_hourly(archive, t0, t1):
    """Outdoor temperature per UTC hour from t0 to t1: each hour's value in the latest
    Open-Meteo forecast fetched before t1 that covers it (for past hours an analysis)."""
    temps = {}
    for fetched, body in archive.execute(
            "SELECT fetched_at, body FROM fetch WHERE service = 'open-meteo' AND http_status = 200"
            " AND fetched_at >= ? AND fetched_at < ? ORDER BY fetched_at",
            (iso(t0 - dt.timedelta(days=4)), iso(t1))):
        f = utc(fetched)
        hourly = json.loads(body)["hourly"]
        for t, v in zip(hourly["time"], hourly["temperature_2m"]):
            h = utc(t)
            if v is not None and t0 - dt.timedelta(hours=1) <= h < t1 and h <= f:
                temps[h] = v
    return temps


def forecast(archive, collector, start, now, hours=plan.HOURS, kwp=None):
    """Outdoor temperature (°C) and PV (kWh) for the hours from start, as issued before now
    (the headroom forecast made in the hour of start or, for a plan made before its first
    hour, in the hour of now), and the state of charge at start, or the newest before it.
    Hours past the headroom forecast's 48 h take their PV
    from the source it is made of (headroom.hourly_pv; needs the PV's peak power kwp).
    Raises plan.Missing with the reason."""
    row = archive.execute("SELECT fetched_at, body FROM fetch WHERE service = 'open-meteo' AND http_status = 200"
                          " AND fetched_at < ? ORDER BY fetched_at DESC LIMIT 1", (iso(now),)).fetchone()
    if row is None or now - utc(row[0]) > MAX_AGE["temperature forecast"]:
        raise plan.Missing(f"temperature forecast: none since {iso(now - MAX_AGE['temperature forecast'])}")
    hourly = json.loads(row[1])["hourly"]
    temps = {utc(t): v for t, v in zip(hourly["time"], hourly["temperature_2m"]) if v is not None}
    made = archive.execute("SELECT max(made_at) FROM headroom_forecast WHERE made_at < ?", (iso(now),)).fetchone()[0]
    newest = min(start, now.replace(minute=0, second=0, microsecond=0))
    if made is None or utc(made) < newest:
        raise plan.Missing(f"headroom forecast (PV): none made since {iso(newest)}")
    pv, quarters = {}, {}
    for step, kwh in archive.execute("SELECT step_start, pv_kwh FROM headroom_forecast WHERE made_at = ?", (made,)):
        hour = utc(step).replace(minute=0, second=0)
        pv[hour] = pv.get(hour, 0.0) + kwh
        quarters[hour] = quarters.get(hour, 0) + 1
    oldest = min(start, now) - MAX_AGE["state of charge"]  # a plan made before its first hour: its age at now
    soc = collector.execute("SELECT value FROM state WHERE object = 'battery.soc' AND read_at <= ? AND read_at >= ?"
                            " ORDER BY read_at DESC LIMIT 1", (iso(start), iso(oldest))).fetchone()
    if soc is None:
        raise plan.Missing(f"state of charge: none between {iso(oldest)} and {iso(start)}")
    hours = [start + dt.timedelta(hours=h) for h in range(hours)]
    if kwp is not None and any(h not in quarters for h in hours):
        try:
            later = plan.headroom.hourly_pv(archive, collector, now, kwp)
        except plan.headroom.Missing as why:
            raise plan.Missing(f"PV forecast past the headroom forecast: {why}")
        last = max(later, default=start)
        for h in hours:
            if h not in quarters and (h in later or h < last):  # a night hour the forecast omits: 0
                pv[h], quarters[h] = later.get(h, 0.0) / 1000, 4
    outdoor = np.array([temps.get(h, np.nan) for h in hours])
    pv_kwh = np.array([pv[h] if quarters.get(h) == 4 else np.nan for h in hours])  # a partial hour is missing
    return outdoor, pv_kwh, float(soc[0])


def record(ha, archive, start, wind, now=None):
    """The house model's inputs on the 5-minute grid over the RECORD_DAYS before start, and the
    thermometers' readings (dining room, upper corridor). For a plan made at now, before
    start: the steps not yet measured through hold the last values, the powers their last
    full 5-minute mean."""
    t1 = int(start.timestamp())
    t0 = t1 - RECORD_DAYS * 86400
    times, cols = extract_inputs.grid(ha, t0, t1)
    t = np.array(times, float)
    arr = lambda k: np.array([np.nan if v is None else v for v in cols[k]], float)
    temps = outdoor_hourly(archive, dt.datetime.fromtimestamp(t0, UTC), start)
    if len(temps) < 2 or max(temps) < start - dt.timedelta(hours=2):
        raise plan.Missing(f"outdoor temperature: none for the hours since {iso(start - dt.timedelta(hours=2))}")
    th = sorted(temps)
    outdoor = np.interp(t, [h.timestamp() for h in th], [temps[h] for h in th])
    col = {k: arr(k) for k in ("leaving_water", "tank", "proxy_w", "pv_w", "load_w")}
    if now is not None:
        # a step's power is the mean of the readings so far: one reading of a cycling
        # compressor is not the step's mean, so these steps are bridged from the last full one
        partial = t + STEP > now.timestamp()
        col["proxy_w"][partial] = col["load_w"][partial] = np.nan
    try:
        d = inputs.derive(col, cols["heating"], outdoor, np.full(t.size, wind))
    except ValueError:
        raise plan.Missing("heat pump power, household load or leaving water: no reading in the last days")
    d["t"] = t
    d["heat_pump"] = np.clip(inputs.bridged(col["proxy_w"]), 0, None) / 1000  # tank heating included
    return d, np.stack([arr("dining"), arr("corridor")], axis=1)


def hourly_mean(values):
    """The mean of each whole hour of 5-minute values; None for an hour without a value."""
    rows = np.asarray(values, float).reshape(-1, unit.PER_HOUR)
    return [float(np.mean(r[np.isfinite(r)])) if np.isfinite(r).any() else None for r in rows]


def recent(d, y, xs, cfg, start):
    """What was measured in each of the PAST_HOURS hours before start, for the charts
    (principal, 2027-01-02): the heat pump's power for room heating and for tank heating
    (kW), and the felt temperature: the dining room's reading with the estimated floor, as
    the comfort term takes the plan's (costs.felt). A plan is made ten minutes before start:
    the newest hour's last power steps then hold the last full one, and the next plan has
    the hour whole."""
    n = PAST_HOURS * unit.PER_HOUR
    felt = costs.felt(y[-n:, 0], xs[-n:, 0], d["outdoor"][-n:], cfg)
    room, all_of_it = d["space_heating"][-n:], d["heat_pump"][-n:]
    cols = [hourly_mean(v) for v in (room, all_of_it - room, felt)]
    first = start - dt.timedelta(hours=n // unit.PER_HOUR)
    return [{"start": iso(first + dt.timedelta(hours=h)), "room_kw": r2(cols[0][h]), "tank_kw": r2(cols[1][h]),
             "felt_c": r2(cols[2][h])} for h in range(n // unit.PER_HOUR)]


VOTE = "sensor.comfort_vote"


def votes(ha, d, y, xs):
    """The comfort votes within the hours the estimate xs covers, each with the dining room's
    last reading of the hour before it, the estimated floor and the outdoor temperature at
    its time: (voted at, vote, dining room °C, floor °C, outdoor °C)."""
    first = d["t"].size - xs.shape[0]
    rows = ha.execute("SELECT s.state, a.shared_attrs FROM states s JOIN states_meta m ON s.metadata_id = m.metadata_id"
                      " LEFT JOIN state_attributes a ON s.attributes_id = a.attributes_id"
                      " WHERE m.entity_id = ? AND s.last_updated_ts >= ? ORDER BY s.last_updated_ts",
                      (VOTE, float(d["t"][first]))).fetchall()
    out = {}
    for state, attrs in rows:
        try:
            at = dt.datetime.fromisoformat(json.loads(attrs or "{}")["voted_at"]).astimezone(UTC)
            vote = int(state)
        except (KeyError, TypeError, ValueError):  # unknown, unavailable, or no time of the tap
            continue
        i = int((at.timestamp() - d["t"][0]) // STEP)
        if not first <= i < d["t"].size:
            continue
        read = np.flatnonzero(np.isfinite(y[max(first, i - unit.PER_HOUR):i + 1, 0]))
        if read.size:
            dining = float(y[max(first, i - unit.PER_HOUR) + read[-1], 0])
            out[iso(at)] = (iso(at), vote, round(dining, 2), round(float(xs[i - first, 0]), 2),
                            round(float(d["outdoor"][i]), 2))
    return list(out.values())


# --- state estimate ------------------------------------------------------------------------

NODES = ("floor_ground_c", "room_ground_c", "floor_upper_c", "room_upper_c")  # house.py's state x


def house_rows(p, xs, outdoor, heat, pv, household, wind, first):
    """The house model's nodes and heat flows for the dashboard's view "House model"
    (principal, 2027-01-02): one row per whole hour from first with the hour's mean of each
    node's temperature (°C), the outdoor temperature, house.flows' heat flows (kW, with what
    each node's mass takes up) and each node's rate of change by the model (K/h). xs:
    the states after each 5-minute step; the other arguments are those steps' inputs."""
    xs = np.asarray(xs, float)
    cols = dict(zip(NODES, xs.T)) | {"outdoor_c": np.asarray(outdoor, float)}
    cols |= {k: np.broadcast_to(np.asarray(v, float), xs.shape[:1])
             for k, v in house.flows(p, xs, *(np.asarray(a, float) for a in (outdoor, heat, pv, household, wind))).items()}
    # each node's rate of change by the model (K/h): what its mass takes up over its capacity
    cols |= {f"{node[:-2]}_k_per_h": cols[f"store_{node[:-2]}_kw"] / c for node, c in zip(NODES, house.capacities(p))}
    cols = {k: hourly_mean(v) for k, v in cols.items()}
    # the rates to three decimals: the rooms' mass is large, and 0.3 kW moves the upper rooms by 0.003 K/h
    digits = lambda k, v: v if v is None else round(v, 3) + 0.0 if k.endswith("_k_per_h") else r2(v)
    return [{"start": iso(first + dt.timedelta(hours=h))} | {k: digits(k, v[h]) for k, v in cols.items()}
            for h in range(xs.shape[0] // unit.PER_HOUR)]


def estimate(p, d, y, first, heat=None):
    """The house model's states from index first to the end of the record: the model on the
    measured heat (by default the electricity x house.py's COP), each step pulled GAIN of the
    way towards the thermometers (design 3).
    Returns the states after each step (the last is the state at the record's end)."""
    if heat is None:
        heat = np.asarray(house.cop(p["ETA"], d["leaving_water"], d["outdoor"])) * d["space_heating"]
    y_after = np.vstack([y[first + 1:], y[-1:]])  # the reading at the end of each step
    seq = jnp.asarray(np.column_stack([d["outdoor"][first:], heat[first:], d["pv"][first:], d["household"][first:],
                                       d["wind"][first:], y_after]))
    y0 = np.where(np.isfinite(y[first]), y[first], 20.0)
    x0 = jnp.array([y0[0] + 1.0, y0[0], y0[1] + 1.0, y0[1]])

    def step(x, u):
        to, q, pv, hh, wind, yd, yc = u
        f = lambda z: house.derivative(p, z, to, q, pv, hh, wind)
        k1 = f(x)
        k2 = f(x + 0.5 * unit.STEP_H * k1)
        k3 = f(x + 0.5 * unit.STEP_H * k2)
        k4 = f(x + unit.STEP_H * k3)
        x = x + unit.STEP_H / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        obs = house.observe(p, x)
        x = x.at[1].add(jnp.where(jnp.isnan(yd), 0.0, GAIN * (yd - obs[0])))
        x = x.at[3].add(jnp.where(jnp.isnan(yc), 0.0, GAIN * (yc - obs[1])))
        return x, x

    _, xs = jax.lax.scan(step, x0, seq)
    return np.asarray(xs)


def restart_carry(heating_on, xs, window_h):
    """The restart limit's state at the record's end: (on, floor temperature at the last restart,
    hours since it), as unit.simulate takes it."""
    on = np.asarray(heating_on)
    n = xs.shape[0]
    tail = on[-n:]
    ups = np.flatnonzero((tail[1:] > 0.5) & (tail[:-1] < 0.5)) + 1
    if ups.size:
        since = (n - ups[-1]) * unit.STEP_H
        if since < window_h:
            return float(on[-1]), float(house.floor_temperature(xs[ups[-1] - 1])), float(since)
    return float(on[-1]), 0.0, 1e9


# --- the plan ------------------------------------------------------------------------------

def config(cfg=None):
    """The cost figures with the shadow run's comfort edge: the plan starts at the thermometers'
    values, so the edge is on their scale (shadow_edge_c in plan_costs.toml)."""
    cfg = cfg or costs.load()
    cfg["comfort"]["edge_c"] = cfg["comfort"].get("shadow_edge_c", cfg["comfort"]["edge_c"])
    return cfg


class Shadow:
    def __init__(self, cfg=None, figures=house.FIT_FIGURES, refit_figures=None, hours=plan.HOURS, kwp=None):
        """By default the house model and unit.py with house_fit.toml, as the research governor
        uses them. With refit_figures (unit_model.FIGURES): the refitted house, unit_model.py
        and the wide plan family, as the served shadow plan uses them. hours: the length of
        the plans; beyond 48 h they need kwp, the PV's peak power (forecast())."""
        self.cfg = config(cfg)
        self.hours, self.kwp = hours, kwp
        self.u = None
        if refit_figures is None:
            self.p, self.k, self.wind = house.load_figures(figures)
            self.planner = plan.Planner(self.p, self.k, self.cfg, hours=hours)
        else:
            self.p, self.u, self.wind = unit_model.load(refit_figures)
            u = self.k = self.u
            self.planner = plan.Planner(self.p, u, self.cfg, simulate=unit_model.simulate, **plan.WIDE, hours=hours,
                                        stored_heat_cop=lambda t: float(unit_model.cop(u, 30.0, t, u["q_min"])))

    def measured_heat(self, d):
        """The heat for the state estimate with the refitted model; None for house.py's COP."""
        if self.u is None:
            return None
        return np.asarray(unit_model.measured_heat(self.u, d["space_heating"], d["leaving_water"], d["outdoor"],
                                                   d["heating_on"]))

    def prepare(self, ha, archive, collector, start, now):
        """The forecast and the house's estimated state for a plan of the hours from start, made
        at now; also the recorded inputs, the thermometers' readings and the estimated states
        (the research governor uses the same). Raises plan.Missing."""
        outdoor, pv_kwh, soc = forecast(archive, collector, start, now, self.hours, self.kwp)
        check_reports(ha, min(start, now))  # a plan made before its first hour: the reports' age at now
        d, y = record(ha, archive, start, self.wind, now)
        first = y.shape[0] - ESTIMATE_DAYS * 24 * unit.PER_HOUR
        xs = estimate(self.p, d, y, first, self.measured_heat(d))
        local_hour = np.array([dt.datetime.fromtimestamp(x, TZ).hour for x in d["t"]])
        plan_hours = [(start + dt.timedelta(hours=h)).astimezone(TZ) for h in range(self.hours)]
        end = d["t"].size
        other = np.clip(d["total_load"] - d["space_heating"], 0, None)
        fc = plan.Forecast(start, outdoor, pv_kwh, plan.hour_profile(d["household"], local_hour, end, plan_hours),
                           plan.hour_profile(other, local_hour, end, plan_hours), np.full(self.hours, self.wind))
        state = plan.State(xs[-1], plan.wear_history(d, end, self.cfg), soc,
                           restart_carry(d["heating_on"], xs, self.planner.window))
        return fc, state, d, y, xs

    def make(self, ha, archive, collector, start, now, previous=None):
        """A plan for the hours from start, made at now, as the payload stored.
        previous: the payload of the plan made before; the search starts from it."""
        fc, state, d, y, xs = self.prepare(ha, archive, collector, start, now)
        last_dining = np.flatnonzero(np.isfinite(y[:, 0]))
        plan_hours = [(start + dt.timedelta(hours=h)).astimezone(TZ) for h in range(self.hours)]
        regular_shift = np.array([unit.baseline_shift(h) for h in plan_hours])
        pl = self.planner.make(fc, state, regular_shift, carried_on(previous, start, regular_shift))
        _, (reg,) = self.planner.evaluate(fc, state, np.ones((1, self.hours)), regular_shift[None])
        obs = np.asarray(house.observe(self.p, xs[-1]))
        # with the refitted unit model both curves are the modelled water, else the targets
        regular_lw = (self.target_hourly(fc, state, {"on": np.ones(self.hours), "shift": regular_shift})
                      if self.u else None)
        try:  # for the charts only: a failure here must not cost the plan
            measured = recent(d, y, xs, self.cfg, start)
            # the votes of the whole record, so that the map starts with a week of them: the
            # estimate run from the record's start, without its first day (it starts from a guess)
            voted = votes(ha, d, y, estimate(self.p, d, y, 0, self.measured_heat(d))[24 * unit.PER_HOUR:])
        except Exception:
            print(f"{iso(now)} the measured hours and votes for the charts failed:\n{traceback.format_exc()}", flush=True)
            measured, voted = [], []
        try:  # for the view "House model" only
            nodes = self.house_hourly(fc, state, pl, d, xs, start)
        except Exception:
            print(f"{iso(now)} the house model's nodes and heat flows for the charts failed:\n{traceback.format_exc()}", flush=True)
            nodes = None
        return payload(start, now, fc, pl, reg, regular_shift, self.target_hourly(fc, state, pl), self.cfg,
                       {"floor_c": float(house.floor_temperature(xs[-1])),  # for the governor's limit at the write
                        "dining_model_c": float(obs[0]), "dining_measured_c": float(y[last_dining[-1], 0]),
                        "corridor_model_c": float(obs[1]),
                        "corridor_measured_c": float(y[np.flatnonzero(np.isfinite(y[:, 1]))[-1], 1])
                        if np.isfinite(y[:, 1]).any() else None}, on_before=state.carry[0], regular_lw=regular_lw,
                       recent=measured, votes=voted) | {"house": nodes}

    def house_hourly(self, fc, state, pl, d, xs, start):
        """The house model's nodes and heat flows per hour (house_rows()): "past", the
        PAST_HOURS hours before start as estimated from the measurements, and "steps", the
        plan's hours as the plan expects them. The estimate is pulled towards the
        thermometers at each step, so the past's flows need not add up to the change of its
        temperatures."""
        n = PAST_HOURS * unit.PER_HOUR
        heat = self.measured_heat(d)
        if heat is None:
            heat = np.asarray(house.cop(self.p["ETA"], d["leaving_water"], d["outdoor"])) * d["space_heating"]
        past = house_rows(self.p, xs[-n:], *(a[-n:] for a in (d["outdoor"], heat, d["pv"], d["household"], d["wind"])),
                          start - dt.timedelta(hours=PAST_HOURS))
        drive = self.planner.drive(fc, pl["on"], pl["shift"])
        planned, q, _, _, _ = self.planner._run(jnp.asarray(state.x), tuple(jnp.asarray(c) for c in state.carry), drive)
        steps = house_rows(self.p, planned, drive["outdoor"], np.asarray(q), drive["pv"], drive["household"],
                           drive["wind"], start)
        return {"past": past, "steps": steps}

    def target_hourly(self, fc, state, pl):
        """The plan's leaving water per hour (None while off): the target with the restart limit,
        or with the refitted unit model the water it holds for that target."""
        drive = self.planner.drive(fc, pl["on"], pl["shift"])
        _, _, _, tgt, _ = self.planner._run(jnp.asarray(state.x), tuple(jnp.asarray(c) for c in state.carry), drive)
        return [float(v) if on else None for v, on in zip(unit.hourly(np.asarray(tgt)), pl["on"])]


def carried_on(previous, start, regular_shift):
    """The plan made before (its payload) as (on, shift) for the hours from start (as many as
    regular_shift has): its steps
    from start on, then regular operation for the hours it did not reach. None without a
    previous plan or when none of its hours are left. A stored shift that is not a whole
    number was cut at the unit's limit (the plan gives the shift in effect): the next whole
    one beyond it does the same on that plan's forecast, and the unit takes it. Also None
    for a payload that cannot be used: it must not stop the plans after it."""
    try:
        by_hour = {s["start"]: (float(bool(s["on"])), float(s["shift_k"])) for s in previous["steps"]
                   if s.get("on") is not None and s.get("shift_k") is not None}
    except (TypeError, KeyError, ValueError, AttributeError):
        if previous is not None:
            print(f"the plan before {iso(start)} cannot be used, searching without it", flush=True)
        return None
    shift = np.asarray(regular_shift, float).copy()
    on = np.ones(shift.size)
    found = False
    for h in range(shift.size):
        s = by_hour.get(iso(start + dt.timedelta(hours=h)))
        if s and math.isfinite(s[1]):
            found = True
            on[h] = s[0]
            shift[h] = math.copysign(math.ceil(abs(s[1]) - 1e-6), s[1])
    return (on, shift) if found else None


def previous_plan(conn, start):
    """The payload of the newest plan stored for an hour before start, or None."""
    row = conn.execute("SELECT payload FROM plan WHERE start < ? AND payload IS NOT NULL ORDER BY start DESC LIMIT 1",
                       (iso(start),)).fetchone()
    try:
        return json.loads(row[0]) if row else None
    except ValueError:  # a stored plan that cannot be read must not stop the plans after it
        print(f"the plan before {iso(start)} cannot be read, searching without it", flush=True)
        return None


def r2(v):
    return None if v is None or not np.isfinite(v) else round(float(v), 2) + 0.0  # + 0.0: no "-0.0"


STEP_KEYS = ("outdoor_c", "pv_kw", "on", "shift_k", "regular_shift_k", "leaving_water_c", "regular_leaving_water_c",
             "dining_c", "regular_dining_c", "felt_c", "edge_c", "hp_kwh", "regular_hp_kwh", "import_kwh", "regular_import_kwh",
             "target_c")


def payload(start, now, fc, pl, reg, regular_shift, planned_lw, cfg, estimate_now, on_before=1.0,
            regular_lw=None, recent=(), votes=()):
    """The stored plan: its hourly steps, and the cost of plan and regular operation over all
    of them (hours says how many; served() shows the first 48). recent: the measured hours
    before it (recent()); votes: the comfort votes of the last days (votes()), which
    run_once() moves to their own table."""
    if regular_lw is None:
        regular_lw = np.asarray(unit.target(fc.outdoor, regular_shift, cfg["limits"]))
    # the target the unit is given: the heating curve with the plan's shift, within the unit's limits
    target = np.asarray(unit.target(np.asarray(fc.outdoor), np.asarray(pl["shift"]), cfg["limits"]))
    steps, hours = [], len(pl["on"])
    for h in range(hours):
        hour = start + dt.timedelta(hours=h)
        steps.append({"start": iso(hour), "outdoor_c": r2(fc.outdoor[h]), "pv_kw": r2(fc.pv_kw[h]),
                      "on": int(pl["on"][h]), "shift_k": r2(pl["shift"][h]), "regular_shift_k": r2(regular_shift[h]),
                      "leaving_water_c": r2(planned_lw[h]), "regular_leaving_water_c": r2(regular_lw[h]),
                      "target_c": r2(target[h]) if pl["on"][h] else None,
                      "dining_c": r2(pl["dining"][h]), "regular_dining_c": r2(reg["dining"][h]),
                      "felt_c": r2(pl["felt"][h]),  # what the comfort term compares with the edge
                      "edge_c": r2(costs.edge(hour.astimezone(TZ), cfg)),
                      "hp_kwh": r2(pl["hp_kwh"][h]), "regular_hp_kwh": r2(reg["hp_kwh"][h]),
                      "import_kwh": r2(pl["import_kwh"][h]), "regular_import_kwh": r2(reg["import_kwh"][h])})
    total = lambda r: {"cost_eur": {k: r2(v) for k, v in r["cost"].items()},
                       "import_kwh": r2(r["import_kwh"].sum()), "feed_in_kwh": r2(r["feed_in_kwh"].sum()),
                       "hp_kwh": r2(r["hp_kwh"].sum()), "below_edge_h": int(r["below_edge_h"]),
                       "above_warm_h": int(r["above_warm_h"])}
    return {"start": iso(start), "made_at": iso(now), "hours": hours, "steps": steps,
            "plan": total(pl) | {"restarts": unit.restarts(np.r_[on_before, pl["on"]]), "off_h": int(hours - pl["on"].sum())},
            "regular": total(reg), "estimate": {k: r2(v) for k, v in estimate_now.items()},
            "recent": list(recent), "votes": [list(v) for v in votes]}


# --- record and endpoint -----------------------------------------------------------------------

def connect(path):
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    return conn


def store(conn, start, now, result=None, missing=None):
    """One row per plan start; a row once written is never changed."""
    with conn:
        conn.execute("INSERT OR IGNORE INTO plan VALUES (?, ?, ?, ?)",
                     (iso(start), iso(now), missing, None if result is None else json.dumps(result)))


def served(conn, now):
    """The latest plan with the first hour of each plan of the last PAST_HOURS hours."""
    row = conn.execute("SELECT start, made_at, missing, payload FROM plan ORDER BY start DESC LIMIT 1").fetchone()
    if row is None:
        return {"missing": "no plan made yet", "steps": [], "past": []}
    start, made_at, missing, body = row
    if now - utc(start) > CURRENT_FOR:
        return {"missing": f"no plan since {start}", "steps": [], "past": []}
    out = json.loads(body) if body else {"start": start, "made_at": made_at, "missing": missing, "steps": []}
    # a plan may be made for more hours, so that it sees what follows the 48 shown; its last
    # hours do not see what follows them
    out["steps"] = out["steps"][:plan.HOURS]
    rows = dict(conn.execute("SELECT start, payload FROM plan WHERE start >= ? AND start <= ?",
                             (iso(utc(start) - dt.timedelta(hours=PAST_HOURS)), start)))
    past, cfg = [], config()
    for h in range(PAST_HOURS, -1, -1):  # an hour without a plan: nulls, a gap in the charts,
        hour = utc(start) - dt.timedelta(hours=h)  # but the comfort edge, which needs no plan
        s = iso(hour)
        past.append(json.loads(rows[s])["steps"][0] if rows.get(s) else
                    {"start": s, **{k: None for k in STEP_KEYS}, "edge_c": costs.edge(hour.astimezone(TZ), cfg)})
    # what was measured in the hours before the plan (recent()), next to each hour's plan
    measured = {r["start"]: r for r in out.pop("recent", None) or []}
    for step in past:
        r = measured.get(step["start"], {})
        step.update(room_kw_measured=r.get("room_kw"), tank_kw_measured=r.get("tank_kw"),
                    felt_measured_c=r.get("felt_c"))
    out["past"] = past
    try:  # the house model's nodes and heat flows, if they belong to this plan
        row = conn.execute("SELECT payload FROM house WHERE start = ?", (start,)).fetchone()
        out["house"] = json.loads(row[0]) if row else None
        if out["house"]:
            out["house"]["steps"] = out["house"]["steps"][:plan.HOURS]
    except Exception:  # a record from before the table, or a broken row: the view says so
        out["house"] = None
    try:
        out.update(comfort_map(conn, cfg))
    except Exception as e:  # the map must not cost the plan's charts
        out.update(votes=[], comfort=None, votes_missing=f"{type(e).__name__}: {e}")
    return out


def comfort_map(conn, cfg):
    """The comfort votes for the map (principal, 2027-01-02): each with the dining room's
    reading, how much warmer the floor was than usual for the weather, and the felt
    temperature and comfort edge as the comfort term has them today; and the figures of the
    line on which the felt temperature is at the edge."""
    c = cfg["comfort"]
    try:
        rows = conn.execute("SELECT voted_at, vote, dining_c, floor_c, outdoor_c FROM vote WHERE dining_c IS NOT NULL"
                            " AND floor_c IS NOT NULL AND outdoor_c IS NOT NULL ORDER BY voted_at").fetchall()
    except sqlite3.OperationalError:  # a record from before the table, opened read-only
        rows = []
    return {"votes": [{"at": at, "vote": vote, "dining_c": dining,
                       "floor_rel_k": r2(floor - dining - float(costs.usual_floor_gap(outdoor, cfg))),
                       "felt_c": r2(float(costs.felt(dining, floor, outdoor, cfg))),
                       "edge_c": costs.edge(utc(at).astimezone(TZ), cfg)}
                      for at, vote, dining, floor, outdoor in rows],
            "comfort": {"floor_weight": c.get("floor_weight", 0.0), "edge_c": c["edge_c"],
                        "night_edge_c": c["edge_c"] - c["night_offset_k"]}}


def writes_today(path, day):
    """How often the governor wrote to the unit on the local day, from its record; None
    without a record."""
    if not path or not Path(path).exists():
        return None
    conn = ro(path)
    try:
        return conn.execute("SELECT count(*) FROM write WHERE day = ?", (day.isoformat(),)).fetchone()[0]
    finally:
        conn.close()


def governor_tests(path):
    """The research governor's test days from its record, read-only (change research-governor):
    {local date: "30 °C, 4 h off" and how it ended}. Empty without a record."""
    if not path or not Path(path).exists():
        return {}
    conn = ro(path)
    try:
        ends = {day: kind for day, kind in conn.execute(
            "SELECT day, kind FROM event WHERE kind IN ('finished', 'stopped', 'cut short') ORDER BY rowid")}
        out = {day: f"{lw:.0f} °C" + (f", {off} h off" if off else "") + (" (dry run)" if dry else "") +
                    ("" if ends.get(day) == "finished" else f" ({ends.get(day, 'planned or running')})")
               for day, lw, off, dry in conn.execute(f"SELECT day, leaving_water_c, off_h, dry_run FROM ({GOVERNOR_CURRENT})")}
        for day, label in saving_days(conn).items():
            out[day] = f"{out[day]}; {label}" if day in out else label
        return out
    finally:
        conn.close()


def saving_days(conn):
    """The local days on which the money-saving governor carried out the plan (change
    money-saving-governor): {local date: "money-saving governor, 14 h"}, " (dry run)" if no
    hour of the day was live. Empty for a record from before it."""
    try:
        rows = conn.execute("SELECT step, min(dry_run) FROM hour GROUP BY step").fetchall()
    except sqlite3.OperationalError:
        return {}
    days = {}
    for step, dry in rows:
        day = utc(step).astimezone(TZ).date().isoformat()
        n, d = days.get(day, (0, 1))
        days[day] = (n + 1, min(d, dry))
    return {day: f"money-saving governor, {n} h" + (" (dry run)" if dry else "") for day, (n, dry) in sorted(days.items())}


# The tests that count: per day the newest choice, unless a newer "no test" replaced it
# (the same query as CURRENT in governor/governor.py).
GOVERNOR_CURRENT = ("SELECT * FROM test t WHERE rowid = (SELECT max(rowid) FROM test WHERE day = t.day) AND chosen_at >"
                    " coalesce((SELECT max(time) FROM event WHERE kind = 'no test' AND day = t.day), '')")


def governor_steps(path, first, last):
    """The hourly steps of the research governor's tests from local date first to last:
    [{"start", "leaving_water_c", "dining_c"}], leaving_water_c None while room heating is off,
    dining_c as the house model predicted it at the choice. Empty without a record."""
    if not path or not Path(path).exists():
        return []
    conn = ro(path)
    try:
        out = []
        for (body,) in conn.execute(f"SELECT plan FROM ({GOVERNOR_CURRENT}) WHERE day >= ? AND day <= ? ORDER BY day",
                                    (first.isoformat(), last.isoformat())):
            out += [{"start": s["start"], "leaving_water_c": s["leaving_water_c"], "dining_c": s.get("dining_c")}
                    for s in json.loads(body)["steps"]]
        return out
    finally:
        conn.close()


OVERSHOOT = "[9-04]"  # the unit's field setting for the overshoot, in unit-settings-changes.tsv


def control_by_day(settings_path, governor_db, dates):
    """What controlled the unit on each local date (principal, 2026-12-20): the overshoot
    setting from the settings change log, and whether the research governor wrote that day.
    {date: {"control": "overshoot 2→4 + research governor", "overshoot": 4 (at the day's end),
    "overshoot_changed": bool, "governor": bool}}; the overshoot is None without a log."""
    changes = []
    if settings_path and Path(settings_path).exists():
        import csv
        with open(settings_path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f, dialect="excel-tab"):
                if row.get("setting") == OVERSHOOT:
                    changes.append((dt.datetime.fromisoformat(row["time"]), row["old"], row["new"]))
        changes.sort()
    written = set()
    if governor_db and Path(governor_db).exists():
        conn = ro(governor_db)
        try:
            written = {d for (d,) in conn.execute("SELECT DISTINCT day FROM write WHERE result = 'done'")}
        finally:
            conn.close()
    out = {}
    for date in dates:
        start = dt.datetime.combine(dt.date.fromisoformat(date), dt.time(), TZ)
        end = start + dt.timedelta(days=1)
        before = [c for c in changes if c[0] < start]
        first = before[-1][2] if before else (changes[0][1] if changes else None)
        values = [first] + [c[2] for c in changes if start <= c[0] < end]
        label = ("overshoot " + "→".join(values)) if first is not None else "unit's own control"
        out[date] = {"control": label + (" + research governor" if date in written else ""),
                     "overshoot": None if first is None else float(values[-1]),
                     "overshoot_changed": len(values) > 1, "governor": date in written}
    return out


def newest_panel_day(path):
    """The newest complete day in the unit's panel figures, or None."""
    days = load_efficiency().panel_days(path)
    return max(days).isoformat() if days else None


def make_handler(db_path, clock=lambda: dt.datetime.now(UTC), unit_figures=None, governor_db=None,
                 unit_settings=None):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/heat-pump-efficiency":
                try:
                    with open(Path(db_path).with_name(EFFICIENCY_FILE), "rb") as f:
                        out = json.loads(f.read())
                except (OSError, ValueError):
                    out = {"missing": "not computed yet", "days": []}
                # read at each request: the panel figures and tests change during the day
                try:
                    out["panel_newest_day"] = newest_panel_day(unit_figures)
                except Exception as e:
                    out["panel_missing"] = f"{type(e).__name__}: {e}"
                try:
                    tests = governor_tests(governor_db)
                    for d in out.get("days", []):
                        d["test"] = tests.get(d["date"])
                except Exception as e:
                    out["tests_missing"] = f"{type(e).__name__}: {e}"
                try:
                    control = control_by_day(unit_settings, governor_db, [d["date"] for d in out.get("days", [])])
                    for d in out.get("days", []):
                        d.update(control[d["date"]])
                except Exception as e:
                    out["control_missing"] = f"{type(e).__name__}: {e}"
                self.reply(json.dumps(out).encode())
                return
            if path != "/room-heating-plan":
                self.send_error(404)
                return
            try:
                conn = ro(db_path)
                try:
                    out = served(conn, clock())
                finally:
                    conn.close()
                try:
                    today = clock().astimezone(TZ).date()
                    out["governor_tests"] = {d: t for d, t in governor_tests(governor_db).items()
                                             if today - dt.timedelta(days=1) <= dt.date.fromisoformat(d) <= today + dt.timedelta(days=1)}
                    out["governor_steps"] = governor_steps(governor_db, today - dt.timedelta(days=1),
                                                           today + dt.timedelta(days=2))
                except Exception as e:
                    out["governor_tests"] = {"unreadable": f"{type(e).__name__}: {e}"}
                    out["governor_steps"] = []
                try:
                    out["writes_today"] = writes_today(governor_db, clock().astimezone(TZ).date())
                except Exception:
                    out["writes_today"] = None
                body = json.dumps(out).encode()
            except Exception as e:  # the sensor shows the reason instead of turning unavailable
                body = json.dumps({"missing": f"the shadow record cannot be read: {type(e).__name__}: {e}",
                                   "steps": [], "past": []}).encode()
            self.reply(body)

        def reply(self, body):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return Handler


def plan_start(now):
    """The first hour of the plan to make at now: the hour that starts within LEAD, so that
    the plan is there when its first hour begins (principal, 2026-12-31); else the current
    hour, for a plan that failed before or a service started within the hour."""
    return (now + LEAD).replace(minute=0, second=0, microsecond=0)


def run_once(shadow, env, now):
    """Make and store the plan for plan_start(now) unless stored already. Returns whether that
    hour is settled; a missing input or a failure (for example a store that cannot be opened
    while Home Assistant restarts) is retried, and stored as the hour's reason once the hour
    is STORE_FAILURE_AFTER old."""
    start = plan_start(now)
    conn = connect(env["EM_SHADOW_DB"])
    try:
        if conn.execute("SELECT 1 FROM plan WHERE start = ?", (iso(start),)).fetchone():
            return True
        t = time.monotonic()
        sources = []
        try:
            sources = [ro(env[k]) for k in ("EM_HA_DB", "EM_ARCHIVE_DB", "EM_COLLECTOR_DB")]
            result = shadow.make(*sources, start, now, previous=previous_plan(conn, start))
            voted = result.pop("votes", None) or []  # they go to their own table, not into every plan
            nodes = result.pop("house", None)  # only the newest plan's are kept, in their own table
            store(conn, start, now, result=result)
            try:  # after the plan is stored: for the comfort map only
                with conn:
                    conn.executemany("INSERT OR IGNORE INTO vote VALUES (?, ?, ?, ?, ?)", voted)
            except Exception:
                print(f"{iso(now)} the comfort votes were not stored:\n{traceback.format_exc()}", flush=True)
            try:  # for the view "House model" only
                if nodes:
                    with conn:
                        conn.execute("INSERT OR REPLACE INTO house VALUES (1, ?, ?)", (iso(start), json.dumps(nodes)))
            except Exception:
                print(f"{iso(now)} the house model's nodes and heat flows were not stored:\n{traceback.format_exc()}", flush=True)
            s = result["plan"]["cost_eur"]["total"] - result["regular"]["cost_eur"]["total"]
            print(f"{iso(now)} plan for {iso(start)}: {result['plan']['cost_eur']['total']:.2f} € over {result.get('hours', plan.HOURS)} h,"
                  f" regular {result['regular']['cost_eur']['total']:.2f} € ({s:+.2f}), {time.monotonic() - t:.0f} s",
                  flush=True)
        except plan.Missing as why:
            print(f"{iso(now)} no plan for {iso(start)}: {why}", flush=True)
            # an input may be late for a moment (the hour's headroom forecast is made a few
            # minutes past the hour): tried again like any failure
            if now < start + STORE_FAILURE_AFTER:
                return False
            store(conn, start, now, missing=str(why))
        except Exception as e:
            print(f"{iso(now)} no plan for {iso(start)}, failed:\n{traceback.format_exc()}", flush=True)
            if now < start + STORE_FAILURE_AFTER:
                return False
            store(conn, start, now, missing=f"failed: {type(e).__name__}: {e}")
        finally:
            for s in sources:
                s.close()
        return True
    finally:
        conn.close()


EFFICIENCY_FILE = "efficiency.json"
EFFICIENCY_QUICK_RETRIES = 3            # retried after RETRY (5 minutes) this often
EFFICIENCY_RETRY = dt.timedelta(hours=1)  # then hourly
_efficiency_tried = None  # the time of the last attempt
_efficiency_failures = 0  # attempts in a row without a result
_service_started = dt.datetime.now(UTC)


def load_efficiency():
    """Import efficiency.py, which imports this module. Run as a script under -I, this module
    is __main__ and its folder is not on the path."""
    sys.modules.setdefault("shadow", sys.modules[__name__])
    folder = str(Path(__file__).resolve().parent)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import efficiency
    return efficiency


def efficiency_once(shadow, env, now):
    """Compute the heat pump's efficiency for the days before today, once per local day and
    once after each start of the service; a
    failure is retried after 5 minutes (Home Assistant restarting with a deploy), from the
    fourth failure in a row on only hourly. Returns whether it is done for today."""
    global _efficiency_tried, _efficiency_failures
    path = Path(env["EM_SHADOW_DB"]).with_name(EFFICIENCY_FILE)
    today = now.astimezone(TZ).date()
    if path.exists():
        written = dt.datetime.fromtimestamp(path.stat().st_mtime, TZ)
        # today's, and by this run of the service: a deploy brings its result at once
        if written.date() == today and written >= _service_started:
            return True
    wait = RETRY if _efficiency_failures < EFFICIENCY_QUICK_RETRIES else EFFICIENCY_RETRY
    if _efficiency_tried and now - _efficiency_tried < wait:
        return False
    _efficiency_tried = now
    _efficiency_failures += 1  # reset below on success
    efficiency = load_efficiency()
    sources = [ro(env[k]) for k in ("EM_HA_DB", "EM_ARCHIVE_DB")]
    try:
        t = time.monotonic()
        # each hour's plan against the measurement: from this record and, where there is one, the governor's
        sources.append(ro(env["EM_SHADOW_DB"]))
        governor = env.get("EM_GOVERNOR_DB")
        if governor and Path(governor).exists():
            sources.append(ro(governor))
        result = efficiency.compute(*sources[:2], env.get("EM_UNIT_FIGURES"), now, shadow.p, shadow.k, shadow.wind,
                                    plans=sources[2], governor=sources[3] if len(sources) > 3 else None)
    finally:
        for s in sources:
            s.close()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result))
    tmp.replace(path)
    _efficiency_failures = 0
    print(f"{iso(now)} efficiency: {len(result['days'])} days, {result['room_starts']} starts of room heating,"
          f" {time.monotonic() - t:.0f} s", flush=True)
    return True


def main():
    env = {"EM_HA_DB": "/ha/home-assistant_v2.db", "EM_ARCHIVE_DB": "/forecasts/forecasts.sqlite",
           "EM_COLLECTOR_DB": "/collector/collector.sqlite", "EM_SHADOW_DB": "/data/shadow.sqlite",
           "EM_SHADOW_PORT": "8767"} | {k: v for k, v in os.environ.items() if k.startswith("EM_")}
    connect(env["EM_SHADOW_DB"]).close()
    server = ThreadingHTTPServer(("127.0.0.1", int(env["EM_SHADOW_PORT"])),
                                 make_handler(env["EM_SHADOW_DB"], unit_figures=env.get("EM_UNIT_FIGURES"),
                                              governor_db=env.get("EM_GOVERNOR_DB"),
                                              unit_settings=env.get("EM_UNIT_SETTINGS")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"shadow: serving http://127.0.0.1:{env['EM_SHADOW_PORT']}/room-heating-plan", flush=True)
    shadow = Shadow(refit_figures=unit_model.FIGURES, hours=SERVED_PLAN_HOURS, kwp=float(env["EM_KWP"]))
    efficiency_figures = Shadow()  # the efficiency view's estimate stays on house_fit.toml and unit.py's K
    while True:
        now = started = dt.datetime.now(UTC)
        settled = False
        try:  # a failure must not stop the hourly runs
            settled = run_once(shadow, env, now)
        except Exception:
            print(f"{iso(now)} failed:\n{traceback.format_exc()}", flush=True)
        now = dt.datetime.now(UTC)
        next_run = now.replace(minute=RUN_AT_MIN, second=0, microsecond=0)
        if next_run <= now:
            next_run += dt.timedelta(hours=1)
        if not settled:
            next_run = min(next_run, now + RETRY)
        elif plan_start(now) != plan_start(started):
            next_run = now  # the run went past RUN_AT_MIN: the next hour's plan is due
        try:  # once a day, after the hour's plan (change heat-pump-efficiency)
            done = efficiency_once(efficiency_figures, env, now)
        except Exception:
            done = False
            print(f"{iso(now)} efficiency failed:\n{traceback.format_exc()}", flush=True)
        if not done:  # efficiency_once itself spaces the attempts
            next_run = min(next_run, now + RETRY)
        now = dt.datetime.now(UTC)
        time.sleep(max(0.0, (next_run - now).total_seconds()))


if __name__ == "__main__":
    main()
