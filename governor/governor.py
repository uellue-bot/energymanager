"""The research governor (change research-governor; requirements S4a): puts the heat pump
into operating points the record lacks, one local day at a time, and keeps a record.

    python3 governor.py

- It chooses whether tomorrow is a test day and at which point: leaving water 28, 30 or
  32 °C, with or without an off window from 00:00, or 31, 33 or 34 °C with one (design decisions 8,
  16), the one with the fewest test days in tomorrow's band of outdoor temperature. It chooses when it
  starts, when it is selected, when tomorrow has no choice yet, and once more at 18:30 with
  the evening's forecasts; the newest choice counts (design decision 15).
- On a test day it holds the point through the shift and switches room heating off and on
  (design decisions 5, 6, 7). writer.py makes every write and checks the limits.
- Any failure, and any change it did not make, stops it until the principal selects it again;
  it notifies once and repairs nothing (spec "Failure stops the governor").

It writes only while Home Assistant's selector input_select.heat_pump_control is at the
research governor. Environment: EM_HA_URL, EM_HA_CAFILE, HA_TOKEN, EM_HA_DB, EM_ARCHIVE_DB,
EM_COLLECTOR_DB (read), EM_GOVERNOR_DB (its record), EM_GOVERNOR_DRY_RUN (1: record the writes,
make none).

The same service runs the money-saving governor (saving.py) while the selector is at it:
EM_SHADOW_DB (the shadow service's record with the plans, read), EM_MONEY_SAVING_DRY_RUN.
"""
import datetime as dt
import json
import os
import sqlite3
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "shadow"), str(Path(__file__).resolve().parent)]

import numpy as np  # noqa: E402

import saving  # noqa: E402
import writer  # noqa: E402

UTC = dt.timezone.utc
SELECTOR = "input_select.heat_pump_control"
UNIT, RESEARCH, SAVING = "Unit's own control", "Research governor", "Money-saving governor"
OUTDOOR = "sensor.altherma_climatecontrol_aussentemperatur"
LEAVING_WATER = "sensor.altherma_climatecontrol_austrittswasser_temperatur"
NOTIFY = ("notify", "energymanager")
BACK_ACTION = "EM_BACK_TO_UNIT"     # the notification's button; an automation runs the script

# Operating points in the order that breaks ties (design decisions 8, 16): (leaving water, off window).
# 34 °C only with an off window; the water may then reach about 38 °C before the unit stops (target +
# overshoot 4 K), which the principal accepts, trusting the unit's limits (2026-12-21).
# Points with an off window first, as the money-saving governor will run with off windows; 31 and
# 33 °C fill the grid once the others have a test day in the band, instead of repeats
# (principal, 2026-12-22).
POINTS = ((30.0, True), (28.0, True), (32.0, True), (34.0, True), (30.0, False), (28.0, False), (32.0, False),
          (31.0, True), (33.0, True))
# From 7 °C up 34 °C goes first, where the water is expected to settle below its stop limit
# (principal, 2026-12-22); one test day per point and band is enough.
POINTS_MILD = ((34.0, True),) + tuple(p for p in POINTS if p != (34.0, True))


def points_for(band_index):
    return POINTS if band_index == 0 else POINTS_MILD

OFF_LENGTHS_H = (6, 5, 4, 3)        # the longest the model allows, from 00:00
QUALIFY_C = (4.0, 12.0)             # the forecast daily mean outdoors; defrosts below about 3 °C (principal, 2026-12-21)
# Test days count per band of the forecast daily mean, so that each band gets each point (design decision 16).
BANDS_C = (7.0, 10.0)               # 4-7, 7-10, 10-12 °C


def band(mean_c):
    """The band of a forecast daily mean: 0 below 7 °C, 1 below 10 °C, 2 from 10 °C."""
    return sum(mean_c >= b for b in BANDS_C)
TOO_WARM_C = 23.0                   # on the model's dining-room value (principal, 2026-12-19)
CHOOSE_AT = dt.time(18, 30)         # after the evening's forecasts and the hour's headroom record
CHOOSE_RETRY = dt.timedelta(minutes=10)  # after a choice failed for a missing input
SCHEDULE_WINDOW = dt.timedelta(minutes=30)  # after a step of the unit's schedule its change may show
WRITES_PER_WINDOW = 2
HOLD_FOR = dt.timedelta(minutes=30)  # a new shift is written once it has been needed this long
# A change by someone else or by the unit is written back over, at most this often per entity;
# the governor holds its test until it is deselected (principal, 2026-12-21).
OVERWRITE_EVERY = dt.timedelta(minutes=15)
DASHBOARD = "/energy-manager/room-heating-plan"  # opened by tapping a notification
OUTDOOR_MEAN = dt.timedelta(hours=1)  # the shift follows the outdoor temperature's mean over this
INPUT_GRACE = dt.timedelta(hours=1)  # inputs missing this long during a test stop the governor (principal, 2026-12-20)
LOOP_S = 60
# Home Assistant stamps the time the research governor was last selected (governor.yaml);
# restored across restarts, unlike the selector's last_changed.
SELECTED_AT = "input_datetime.heat_pump_research_selected"
# The unit's own daily shift schedule (tools/house_model/unit.py UNIT_SHIFTS, checked by a test):
# local hour -> shift. Within the window after a step, the step's value is the schedule's.
SCHEDULE = {0: 0.0}

SCHEMA = """
CREATE TABLE IF NOT EXISTS selection (time TEXT NOT NULL, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS test (
    day TEXT NOT NULL,              -- local date of the test day; the newest choice counts (CURRENT)
    chosen_at TEXT NOT NULL,        -- UTC, ISO 8601
    leaving_water_c REAL NOT NULL,
    off_h INTEGER NOT NULL,         -- 0: no off window; else hours from 00:00
    forecast_mean_c REAL NOT NULL,
    plan TEXT NOT NULL,             -- JSON: hourly steps and the model's prediction
    dry_run INTEGER NOT NULL        -- 1: chosen in a dry run, nothing written
);
CREATE TABLE IF NOT EXISTS write (
    time TEXT NOT NULL, day TEXT NOT NULL, entity TEXT NOT NULL, value TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS event (
    time TEXT NOT NULL, day TEXT, kind TEXT NOT NULL, detail TEXT);
"""


# The tests that count: per day the newest row, unless a newer "no test" replaced it. The same
# query is in shadow.py (governor_tests, governor_steps).
CURRENT = ("SELECT * FROM test t WHERE rowid = (SELECT max(rowid) FROM test WHERE day = t.day) AND chosen_at >"
           " coalesce((SELECT max(time) FROM event WHERE kind = 'no test' AND day = t.day), '')")


def iso(t):
    return t.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class Record:
    """The governor's record. Rows are added, never changed (design decision 10)."""

    def __init__(self, path, tz):
        self.conn = sqlite3.connect(path)
        # A record from before design decision 15 has one test per day (day the primary key):
        # replaced while empty, refused otherwise.
        if any(col[1] == "day" and col[5] for col in self.conn.execute("PRAGMA table_info(test)")):
            if self.conn.execute("SELECT count(*) FROM test").fetchone()[0]:
                raise RuntimeError(f"{path}: table test has one row per day and holds tests; migrate it by hand")
            with self.conn:
                self.conn.execute("DROP TABLE test")
        self.conn.executescript(SCHEMA)
        self.conn.executescript(saving.SCHEMA)
        self.tz = tz

    def add(self, table, *values):
        with self.conn:
            self.conn.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(values))})", values)

    def event(self, now, kind, detail=None, day=None):
        self.add("event", iso(now), day, kind, None if detail is None else json.dumps(detail))

    def write(self, now, entity, value, result):
        self.add("write", iso(now), now.astimezone(self.tz).date().isoformat(), entity, str(value), result)

    def add_test(self, day, chosen_at, result, dry_run):
        self.add("test", day.isoformat(), iso(chosen_at), result["leaving_water_c"], result["off_h"],
                 result["forecast_mean_c"], json.dumps({"steps": result["steps"], "predicted": result["predicted"]}),
                 int(dry_run))

    def writes_on(self, day):
        return self.conn.execute("SELECT count(*) FROM write WHERE day = ?", (day.isoformat(),)).fetchone()[0]

    def last_write(self, day, entity, since=None):
        """The value last written to entity on day (dry runs included), from since on."""
        row = self.conn.execute("SELECT value FROM write WHERE day = ? AND entity = ? AND result IN ('done', 'dry run')"
                                " AND time >= ? ORDER BY rowid DESC LIMIT 1",
                                (day.isoformat(), entity, iso(since) if since else "")).fetchone()
        return None if row is None else row[0]

    def last_selection(self):
        """The selection last recorded, or None."""
        row = self.conn.execute("SELECT value FROM selection ORDER BY rowid DESC LIMIT 1").fetchone()
        return None if row is None else row[0]

    def last_stop(self):
        """The newest stop: (time, the selection stamp seen at the stop), or (None, None)."""
        row = self.conn.execute("SELECT time, detail FROM event WHERE kind = 'stopped' ORDER BY rowid DESC LIMIT 1"
                                ).fetchone()
        if row is None:
            return None, None
        return dt.datetime.fromisoformat(row[0].replace("Z", "+00:00")), json.loads(row[1] or "{}").get("stamp")

    def held(self, day, chosen_at):
        """Whether the test of day was held: written to on day, and no stop or cut short between
        its choice and the end of day."""
        end = iso(dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), self.tz))
        wrote = self.conn.execute("SELECT 1 FROM write WHERE day = ? AND result IN ('done', 'dry run')",
                                  (day.isoformat(),)).fetchone()
        broken = self.conn.execute("SELECT 1 FROM event WHERE kind IN ('stopped', 'cut short') AND time >= ? AND time < ?",
                                   (chosen_at, end)).fetchone()
        return bool(wrote) and not broken

    def test(self, day):
        """The test that counts for day (the newest choice), or None."""
        row = self.conn.execute("SELECT day, chosen_at, leaving_water_c, off_h, forecast_mean_c, plan, dry_run"
                                f" FROM ({CURRENT}) WHERE day = ?", (day.isoformat(),)).fetchone()
        if row is None:
            return None
        return {"day": row[0], "chosen_at": row[1], "leaving_water_c": row[2], "off_h": row[3],
                "forecast_mean_c": row[4], **json.loads(row[5]), "dry_run": bool(row[6])}

    def chosen_at(self, day):
        """When the newest choice for day (a test, or a recorded reason for none) was made, or None."""
        row = self.conn.execute("SELECT max(t) FROM (SELECT chosen_at AS t FROM test WHERE day = ?"
                                " UNION ALL SELECT time FROM event WHERE kind = 'no test' AND day = ?)",
                                (day.isoformat(), day.isoformat())).fetchone()
        return None if row[0] is None else dt.datetime.fromisoformat(row[0].replace("Z", "+00:00"))

    def test_days(self, running=None):
        """Finished test days so far per operating point and band of the forecast daily mean
        (leaving water, with off window, band); dry runs and tests stopped or cut short do not count.
        With running (a day), that day's live test counts too unless stopped or cut short so far,
        so that tomorrow's choice does not repeat it (principal, 2026-12-21)."""
        out = {}
        rows = self.conn.execute(
            f"SELECT leaving_water_c, off_h, forecast_mean_c FROM ({CURRENT}) WHERE dry_run = 0 AND day IN"
            " (SELECT day FROM event WHERE kind = 'finished')").fetchall()
        test = self.test(running) if running else None
        if test and not test["dry_run"] and not self.conn.execute(
                "SELECT 1 FROM event WHERE day = ? AND kind = 'finished'", (running.isoformat(),)).fetchone() \
                and not self.conn.execute("SELECT 1 FROM event WHERE kind IN ('stopped', 'cut short') AND time >= ?",
                                          (test["chosen_at"],)).fetchone():
            rows.append((test["leaving_water_c"], test["off_h"], test["forecast_mean_c"]))
        for lw, off, mean in rows:
            key = (lw, off > 0, band(mean))
            out[key] = out.get(key, 0) + 1
        return out


# --- choosing a test -------------------------------------------------------------------------

def schedule_shift(local):
    """The shift the unit's own schedule sets at this local time."""
    steps = sorted(SCHEDULE.items())
    shift = steps[-1][1]
    for hour, s in steps:
        if local.hour >= hour:
            shift = s
    return shift


def shift_for(leaving_water_c, outdoor_c, curve):  # for the plan; holding uses Governor.desired
    """The whole-degree shift that brings the curve's value to leaving_water_c, within range."""
    return int(np.clip(np.round(leaving_water_c - float(curve(outdoor_c))), *writer.SHIFT_RANGE))


def choose(shadow, sources, now, test_days, tz):
    """The test for the next local day, or (None, reason). Runs the house model from the
    current state over the points (design decisions 8, 16)."""
    import plan
    import unit
    import costs
    ha, archive, collector = sources
    start = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    day = (now.astimezone(tz) + dt.timedelta(days=1)).date()
    day_start = dt.datetime.combine(day, dt.time(), tz).astimezone(UTC)
    day_end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), tz).astimezone(UTC)
    h0, h1 = int((day_start - start) / dt.timedelta(hours=1)), int((day_end - start) / dt.timedelta(hours=1))
    if h0 < 1 or h1 > plan.HOURS:
        return None, f"the test day is not within the plan's {plan.HOURS} h from {iso(start)}"
    fc, state, *_ = shadow.prepare(ha, archive, collector, start, now)
    fc.check()
    mean = float(np.mean(fc.outdoor[h0:h1]))
    if not QUALIFY_C[0] <= mean <= QUALIFY_C[1]:
        return None, f"forecast daily mean {mean:.1f} °C, outside {QUALIFY_C[0]:.0f}..{QUALIFY_C[1]:.0f} °C"
    hours = [(start + dt.timedelta(hours=h)).astimezone(tz) for h in range(plan.HOURS)]
    regular = np.array([schedule_shift(h) for h in hours])  # what the unit runs before the test day
    cands, keys = [], []
    for lw, window in POINTS:
        shift = regular.copy()
        for h in range(h0, h1):
            shift[h] = shift_for(lw, fc.outdoor[h], unit.curve)
        for n in (OFF_LENGTHS_H if window else (0,)):
            on = np.ones(plan.HOURS)
            on[h0:h0 + n] = 0
            cands.append((on, shift))
            keys.append((lw, n))
    on_all = np.array([c[0] for c in cands])
    shift_all = np.array([c[1] for c in cands])
    _, details = shadow.planner.evaluate(fc, state, on_all, shift_all)
    passing = {}
    for (lw, n), det in zip(keys, details):
        dining = np.asarray(det["dining"][h0:h1])
        felt = np.asarray(det["felt"][h0:h1])  # what the comfort term judges: lower while the floor is cool
        edge = np.array([costs.edge(hours[h], shadow.cfg) for h in range(h0, h1)])
        ok = bool((felt >= edge).all() and (dining <= TOO_WARM_C).all())
        point = (lw, n > 0)
        if ok and (point not in passing or n > passing[point][0]):
            passing[point] = (n, det)
    if not passing:
        return None, "the house model predicts every point outside the comfort limits"
    # banded as recorded, so that the record counts the day in the band it was chosen for
    b = band(round(mean, 2))
    point = min(passing, key=lambda p: (test_days.get((*p, b), 0), points_for(b).index(p)))
    n, det = passing[point]
    i = keys.index((point[0], n))
    # the leaving water asked for each hour, with the screed's limit after the off window
    drive = shadow.planner.drive(fc, on_all[i], shift_all[i])
    import jax.numpy as jnp
    _, _, _, tgt, _ = shadow.planner._run(jnp.asarray(state.x), tuple(jnp.asarray(c) for c in state.carry), drive)
    tgt_h = unit.hourly(np.asarray(tgt))
    free = np.asarray(unit.target(fc.outdoor, shift_all[i], shadow.cfg["limits"]))
    # the point's leaving water, lower only in the hours the screed's limit holds it down
    hold = lambda h: point[0] if tgt_h[h] > free[h] - 0.05 else round(float(tgt_h[h]), 1)
    steps = [{"start": iso(start + dt.timedelta(hours=h)), "on": int(on_all[i][h]),
              "leaving_water_c": None if not on_all[i][h] else hold(h),
              "outdoor_forecast_c": round(float(fc.outdoor[h]), 2),
              "dining_c": round(float(det["dining"][h]), 2)} for h in range(h0, h1)]
    return {"day": day, "leaving_water_c": point[0], "off_h": n, "forecast_mean_c": round(mean, 2),
            "steps": steps, "predicted": {"below_edge_h": int(det["below_edge_h"]),
                                          "dining_min_c": round(float(np.min(det["dining"][h0:h1])), 2),
                                          "dining_max_c": round(float(np.max(det["dining"][h0:h1])), 2),
                                          "hp_kwh": round(float(np.sum(det["hp_kwh"][h0:h1])), 2)}}, None


# --- holding a test --------------------------------------------------------------------------

SCHEDULE_STEPS = tuple(SCHEDULE)  # the unit's own shift schedule, local hours


def in_schedule_window(local):
    for h in SCHEDULE_STEPS:
        step = local.replace(hour=h, minute=0, second=0, microsecond=0)
        if step <= local < step + SCHEDULE_WINDOW:
            return step
    return None


def step_at(test, now):
    """The test's hourly step that contains now, and the one before it."""
    prev = None
    for s in test["steps"]:
        t = dt.datetime.fromisoformat(s["start"].replace("Z", "+00:00"))
        if t <= now < t + dt.timedelta(hours=1):
            return s, prev
        prev = s
    return None, None


class Governor:
    def __init__(self, ha, record, tz, curve, dry_run=False, sleep=time.sleep, clock=time.monotonic, wall=None):
        self.ha, self.record, self.tz, self.curve = ha, record, tz, curve
        self.now = None
        # the time now, for records made after waiting for a write's confirmation
        self.wall = wall or (lambda: self.now)
        self.writer = writer.Writer(ha, lambda e, v, r: record.write(self.wall(), e, v, r),
                                    lambda: record.writes_on(self.wall().astimezone(tz).date()), dry_run, sleep,
                                    clock, allowed=self.still_selected)
        self.dry_run = dry_run
        # A stop holds, also across restarts, until Home Assistant's selection stamp
        # (SELECTED_AT) differs from the one seen at the stop: whatever the stamp's first value.
        self.stopped_at, self.stop_stamp = record.last_stop()
        self.stamp = None               # the stamp as last read
        self.resumed_at = None          # when the research governor was last selected
        self.just_resumed = False       # the first pass after a new selection
        # the last selection seen, also from before a restart: a restart during an outage
        # must not forget that the research governor is selected
        self.selection = record.last_selection()
        self.missing_since = None
        self.pending = None             # (shift, since) a needed shift not written yet
        self.window_writes = {}         # schedule step -> writes in its window
        self.overwritten = {}           # entity -> when the governor last wrote back over a change
        self.outdoor = []               # (time, °C) over the last OUTDOOR_MEAN
        self.finished = set()
        self.choose_now = True          # choose for tomorrow: at the start and at each selection
        self.choose_after = None        # a failed choice is tried again from then

    def still_selected(self):
        """Read just before each write: is the research governor still selected? A failed read
        is a failure (Stop), not a deselection."""
        try:
            return self.ha.state(SELECTOR)["state"] == RESEARCH
        except Exception as e:
            raise writer.Stop(f"the selector could not be read before a write ({type(e).__name__}: {e})") from e

    # notifications are tried once; their failure is recorded, nothing else
    def notify(self, message, title="Heat pump governor"):
        if self.dry_run:
            message = "(Dry run, nothing written.) " + message
        data = {"message": message, "title": title,
                "data": {"actions": [{"action": BACK_ACTION, "title": "Back to the unit"}],
                         "clickAction": DASHBOARD, "url": DASHBOARD}}
        try:
            self.ha.call(*NOTIFY, data)
        except Exception as e:
            self.record.event(self.wall(), "notification failed",
                              {"message": message, "error": f"{type(e).__name__}: {e}"})

    def stop(self, why):
        t = self.wall()
        day = t.astimezone(self.tz).date()
        self.stopped_at, self.stop_stamp = t, self.stamp
        self.pending = None
        self.record.event(t, "stopped", {"why": why, "stamp": self.stamp}, day.isoformat())
        off = self.record.last_write(day, writer.HEATING, self.resumed_at) == "off"
        self.notify(f"Stopped: {why}. It writes nothing until it is selected again (select another"
                    f" option first, then Research governor)."
                    + (" Room heating is OFF and stays off until you switch it on in the Onecta app"
                       " or tap Back to the unit." if off else ""))

    def tick(self, now, choose_fn):
        """One pass of the loop: selector, choice for tomorrow, holding today's test."""
        self.now = now
        try:
            sel = self.ha.state(SELECTOR)
            stamp = self.ha.state(SELECTED_AT)
            outdoor = self.ha.state(OUTDOOR)
            shift_now = self.ha.state(writer.SHIFT)
            heating = self.ha.state(writer.HEATING)
            selected_at = dt.datetime.fromisoformat(stamp["state"]).replace(tzinfo=self.tz)
            self.stamp = stamp["state"]
            outdoor_c = float(outdoor["state"])  # unavailable or unknown: a missing input
            if writer._number(shift_now["state"]) is None or heating["state"] not in ("off", "heat", "cool", "heat_cool"):
                raise ValueError(f"shift {shift_now['state']}, room heating {heating['state']}")
            self.missing_since = None
        except Exception as e:
            # Only a running test needs the inputs: outside one the governor waits (the Onecta
            # cloud drops out for half an hour now and then, 2026-12-19). Counted from the test
            # day's start at the earliest.
            self.missing_since = self.missing_since or now
            today = now.astimezone(self.tz).date()
            test = self.record.test(today)
            since = max(self.missing_since, dt.datetime.combine(today, dt.time(), self.tz))
            if test and test["dry_run"] == self.dry_run and now - since >= INPUT_GRACE \
                    and self.selection == RESEARCH and not self.stopped_at:
                self.stop(f"Home Assistant or the unit unreadable for {INPUT_GRACE.seconds // 60} min during a test"
                          f" ({type(e).__name__}: {e})")
            return
        self.outdoor = [(t, v) for t, v in self.outdoor if now - t < OUTDOOR_MEAN] + [(now, outdoor_c)]
        value = sel["state"]
        local = now.astimezone(self.tz)
        today = local.date()
        test = self.record.test(today)
        if value != self.selection:
            self.record.add("selection", iso(now), value)
            if self.selection == RESEARCH and test and not self.stopped_at:
                self.record.event(now, "cut short", {"by": f"selection: {value}"}, today.isoformat())
            tomorrow = today + dt.timedelta(days=1)
            if self.selection == RESEARCH and self.record.test(tomorrow):
                # Tomorrow's test is dropped with the selection: otherwise another governor's
                # writes on that day would make it count as held. A new selection chooses anew.
                self.record.event(now, "no test", {"reason": f"selection: {value}"}, tomorrow.isoformat())
            self.selection = value  # the money-saving governor has its own pass (saving.py)
        if value != RESEARCH:
            return
        if self.stopped_at:
            if self.stamp == self.stop_stamp or selected_at <= self.stopped_at:
                return
            self.stopped_at = self.stop_stamp = None
            self.just_resumed = self.choose_now = True
            self.record.event(now, "resumed", {"selected_at": iso(selected_at)}, today.isoformat())
        if self.resumed_at is not None and self.resumed_at != selected_at:
            # selected anew while running; not after a start of the service
            self.just_resumed = self.choose_now = True
        self.resumed_at = selected_at
        try:
            # today's test first: at 00:00 its switch must not wait for the choice's model run
            if test and test["dry_run"] == self.dry_run:  # a test is held in the mode it was chosen in
                self.hold(test, local, shift_now, heating)
            elif test and self.dry_run and self.record.conn.execute(
                    "SELECT value FROM write WHERE day = ? AND entity = ? AND result = 'done'"
                    " ORDER BY rowid DESC LIMIT 1", (today.isoformat(), writer.HEATING)).fetchone() == ("off",):
                # a live test left room heating off, and the service now runs as a dry run
                raise writer.Stop("the service runs as a dry run now, and today's live test switched room heating off")
            self.just_resumed = False
            self.finish_yesterday(today)  # before the choice, which counts it
            day = today + dt.timedelta(days=1)
            chosen = self.record.chosen_at(day)
            evening = dt.datetime.combine(today, CHOOSE_AT, self.tz)
            if (self.choose_now or chosen is None or (local >= evening and chosen < evening)) \
                    and (self.choose_after is None or now >= self.choose_after):
                self.decide(day, choose_fn)
        except writer.Deselected:
            pass  # the selector changed just before a write: the next pass records it
        except writer.Stop as e:
            self.stop(str(e))

    def decide(self, day, choose_fn):
        """Choose for day; the new choice replaces an earlier one. Notifies only when the test
        changes. A choice that fails (a missing forecast or input) is tried again after
        CHOOSE_RETRY and records no decision."""
        try:
            # today's live test counts only where this service holds it, not in a dry run
            running = None if self.dry_run else day - dt.timedelta(days=1)
            result, reason = choose_fn(self.now, self.record.test_days(running=running))
        except Exception as e:
            self.record.event(self.now, "choice failed", {"error": f"{type(e).__name__}: {e}"}, day.isoformat())
            self.choose_after = self.now + CHOOSE_RETRY
            return
        self.choose_now, self.choose_after = False, None
        before = self.record.test(day)
        if result is None:
            self.record.event(self.now, "no test", {"reason": reason}, day.isoformat())
            if before:
                self.notify(f"No test on {day:%a %d %b} after all: {reason}.")
            return
        self.record.add_test(day, self.now, result, self.dry_run)
        if before and (before["leaving_water_c"], before["off_h"], before["dry_run"]) == \
                (result["leaving_water_c"], result["off_h"], self.dry_run):  # from dry run to live is news
            return
        window = f" with room heating off from 00:00 for {result['off_h']} h" if result["off_h"] else ""
        self.notify(f"Test on {day:%a %d %b}: leaving water {result['leaving_water_c']:.0f} °C{window}"
                    f" (forecast {result['forecast_mean_c']:.1f} °C).")

    def outdoor_mean(self):
        return float(np.mean([v for _, v in self.outdoor]))

    def desired(self, test, step):
        """The shift for the step at the last hour's mean outdoor temperature; in a ramp hour
        rounded down, so that it never asks above the screed's limit."""
        lw = step["leaving_water_c"]
        exact = lw - float(self.curve(self.outdoor_mean()))
        shift = np.floor(exact) if lw < test["leaving_water_c"] else np.round(exact)
        return int(np.clip(shift, *writer.SHIFT_RANGE))

    def hold(self, test, local, shift_now, heating):
        now = self.now
        day = local.date()
        step, prev = step_at(test, now)
        if step is None:
            return
        since = self.resumed_at  # after a new selection, only its own writes count
        want_on = bool(step["on"])
        is_on = heating["state"] != "off"
        planned_heating = self.record.last_write(day, writer.HEATING, since)
        last = self.record.last_write(day, writer.SHIFT, since)
        current = writer._number(shift_now["state"])
        if self.dry_run:  # nothing was written: act as if the dry run's writes had been made
            is_on = is_on if planned_heating is None else planned_heating == "heat"
            current = current if last is None else float(last)
        step_start = dt.datetime.fromisoformat(step["start"].replace("Z", "+00:00"))
        in_step = max(step_start, since) if since else step_start
        if want_on != is_on:
            # The governor switches only where its plan switches (an off window's start and end;
            # off from the test's first step), or on the first pass after a new selection, and
            # only once; any other difference is someone else's.
            planned_switch = (not want_on) if prev is None else bool(prev["on"]) != want_on
            if (planned_switch or self.just_resumed) and planned_heating != ("heat" if want_on else "off"):
                if want_on and self.record.last_write(day, writer.SHIFT, in_step) is None:
                    self.write_shift(test, step)  # the ramp's first shift, then heating back on
                self.writer.set_heating(want_on)
                return
            # someone else's change, or the unit's: switched back, not a stop
            if self.may_overwrite(day, writer.HEATING, f"room heating is {heating['state']},"
                                  f" the test needs it {'on' if want_on else 'off'}"):
                self.writer.set_heating(want_on)  # the shift is held as before
            return
        if not want_on:
            return  # while off the shift has no effect; the schedule may change it
        desired = self.desired(test, step)
        win = in_schedule_window(local)
        if current == desired:
            self.pending = None
            return
        if win is not None:
            # the schedule's own value is expected here; any other is written over in the same way
            n = self.window_writes.get(win, 0)
            if n < WRITES_PER_WINDOW:
                self.window_writes[win] = n + 1
                self.write_shift(test, step)
            return
        if last is not None and current != float(last):
            if self.may_overwrite(day, writer.SHIFT, f"the shift is {current:+.0f}, the governor wrote {float(last):+.0f}"):
                self.write_shift(test, step)
            return
        new_step = (prev is None or prev["leaving_water_c"] != step["leaving_water_c"]) and \
            self.record.last_write(day, writer.SHIFT, in_step) is None
        if last is None or new_step:  # the first write of the test or of a new leaving water, at once
            self.write_shift(test, step)
            return
        if self.pending is None or self.pending[0] != desired:
            self.pending = (desired, now)
        elif now - self.pending[1] >= HOLD_FOR:
            self.write_shift(test, step)

    def may_overwrite(self, day, entity, why):
        """Whether to write back over a change by someone else or by the unit now; recorded when so."""
        prev = self.overwritten.get(entity)
        if prev is not None and self.now - prev < OVERWRITE_EVERY:
            return False
        self.overwritten[entity] = self.now
        self.record.event(self.now, "overwritten", {"why": why}, day.isoformat())
        return True

    def write_shift(self, test, step):
        shift = self.desired(test, step)
        self.writer.set_shift(shift, float(self.curve(self.outdoor_mean())) + shift)
        self.pending = None

    def finish_yesterday(self, today):
        """Record yesterday's test as finished, once, if it was held (Record.held)."""
        y = today - dt.timedelta(days=1)
        if y.isoformat() in self.finished:
            return
        self.finished.add(y.isoformat())
        test = self.record.test(y)
        if test is None:
            return
        done = self.record.conn.execute("SELECT 1 FROM event WHERE day = ? AND kind = 'finished'",
                                        (y.isoformat(),)).fetchone()
        if not done and self.record.held(y, test["chosen_at"]):
            self.record.event(self.now, "finished", {"writes": self.record.writes_on(y)}, y.isoformat())


def dry_run_from(env, name="EM_GOVERNOR_DRY_RUN"):
    """Live writes only when the switch is exactly 0; anything else, or nothing, is a dry run.
    The research governor's switch is EM_GOVERNOR_DRY_RUN, the money-saving governor's
    EM_MONEY_SAVING_DRY_RUN; neither affects the other."""
    return env.get(name, "1").strip() != "0"


def main():
    import shadow
    import unit
    import unit_model
    env = {"EM_HA_DB": "/ha/home-assistant_v2.db", "EM_ARCHIVE_DB": "/forecasts/forecasts.sqlite",
           "EM_COLLECTOR_DB": "/collector/collector.sqlite", "EM_GOVERNOR_DB": "/data/governor.sqlite",
           "EM_SHADOW_DB": "/shadow/shadow.sqlite",
           "EM_HA_URL": "http://localhost:8123"} | {k: v for k, v in os.environ.items() if k.startswith("EM_")}
    dry = dry_run_from(env)
    saving_dry = dry_run_from(env, "EM_MONEY_SAVING_DRY_RUN")
    ha = writer.HomeAssistant(env["EM_HA_URL"], os.environ["HA_TOKEN"], env.get("EM_HA_CAFILE") or None)
    record = Record(env["EM_GOVERNOR_DB"], shadow.TZ)
    sh = shadow.Shadow()
    curve = lambda t: float(unit.curve(t))

    def choose_fn(now, test_days):
        sources = [shadow.ro(env[k]) for k in ("EM_HA_DB", "EM_ARCHIVE_DB", "EM_COLLECTOR_DB")]
        try:
            return choose(sh, sources, now, test_days, shadow.TZ)
        finally:
            for s in sources:
                s.close()

    gov = Governor(ha, record, shadow.TZ, curve, dry_run=dry, wall=lambda: dt.datetime.now(UTC))
    # the money-saving governor: the margin by which the water settles above a target is the
    # unit model's, as in the plan (unit_model.simulate)
    u = unit_model.load()[1]

    def history(entity, since, now):
        conn = shadow.ro(env["EM_HA_DB"])
        try:
            return saving.recorded(conn, entity, since, now)
        finally:
            conn.close()

    saver = saving.Saver(ha, record, lambda: shadow.ro(env["EM_SHADOW_DB"]), shadow.TZ, curve,
                         u["cycle_frac"] * unit_model.OVERSHOOT_K, dry_run=saving_dry,
                         wall=lambda: dt.datetime.now(UTC), history=history)
    print(f"governor: started{' (dry run)' if dry else ''}"
          f"{', stopped since ' + iso(gov.stopped_at) if gov.stopped_at else ''}"
          f"; money-saving governor{' (dry run)' if saving_dry else ''}", flush=True)
    while True:
        now = dt.datetime.now(UTC)
        try:
            gov.tick(now, choose_fn)
        except Exception:
            print(f"{iso(now)} failed:\n{traceback.format_exc()}", flush=True)
            if gov.selection == RESEARCH and not gov.stopped_at:
                gov.now = now
                gov.stop("an unexpected error, see the service's log")
        try:
            saver.tick(now)
        except Exception:
            # nothing more is written this pass and no sign of life is given: Home Assistant
            # puts the unit into its safe state if this lasts 30 minutes
            print(f"{iso(now)} money-saving governor failed:\n{traceback.format_exc()}", flush=True)
        time.sleep(LOOP_S)


if __name__ == "__main__":
    main()
