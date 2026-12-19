"""The research governor (change research-governor; requirements S4a): puts the heat pump
into operating points the record lacks, one local day at a time, and keeps a record.

    python3 governor.py

- At 18:30 local it chooses whether tomorrow is a test day and at which point: leaving water
  28, 30 or 32 °C, with or without an off window from 00:00 (design decision 8).
- On a test day it holds the point through the shift and switches room heating off and on
  (design decisions 5, 6, 7). writer.py makes every write and checks the limits.
- Any failure, and any change it did not make, stops it until the principal selects it again;
  it notifies once and repairs nothing (spec "Failure stops the governor").

It writes only while Home Assistant's selector input_select.heat_pump_control is at the
research governor. Environment: EM_HA_URL, EM_HA_CAFILE, HA_TOKEN, EM_HA_DB, EM_ARCHIVE_DB,
EM_COLLECTOR_DB (read), EM_GOVERNOR_DB (its record), EM_GOVERNOR_DRY_RUN (1: record the writes,
make none).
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

import writer  # noqa: E402

UTC = dt.timezone.utc
SELECTOR = "input_select.heat_pump_control"
UNIT, RESEARCH, SAVING = "Unit's own control", "Research governor", "Money-saving governor"
OUTDOOR = "sensor.altherma_climatecontrol_aussentemperatur"
LEAVING_WATER = "sensor.altherma_climatecontrol_austrittswasser_temperatur"
NOTIFY = ("notify", "energymanager")
BACK_ACTION = "EM_BACK_TO_UNIT"     # the notification's button; an automation runs the script

# Operating points in the order that breaks ties (design decision 8): (leaving water, off window).
POINTS = ((30.0, True), (28.0, True), (32.0, True), (30.0, False), (28.0, False), (32.0, False))
OFF_LENGTHS_H = (6, 5, 4, 3)        # the longest the model allows, from 00:00
QUALIFY_C = (5.0, 12.0)             # the forecast daily mean outdoors
TOO_WARM_C = 23.0                   # on the model's dining-room value (principal, 2026-12-19)
CHOOSE_AT = dt.time(18, 30)         # after the evening's forecasts and the hour's headroom record
SCHEDULE_WINDOW = dt.timedelta(minutes=30)  # after a step of the unit's schedule its change may show
WRITES_PER_WINDOW = 2
HOLD_FOR = dt.timedelta(minutes=30)  # a new shift is written once it has been needed this long
INPUT_GRACE = dt.timedelta(minutes=15)  # an input missing for longer stops the governor
LOOP_S = 60

SCHEMA = """
CREATE TABLE IF NOT EXISTS selection (time TEXT NOT NULL, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS test (
    day TEXT PRIMARY KEY,           -- local date of the test day
    chosen_at TEXT NOT NULL,        -- UTC, ISO 8601
    leaving_water_c REAL NOT NULL,
    off_h INTEGER NOT NULL,         -- 0: no off window; else hours from 00:00
    forecast_mean_c REAL NOT NULL,
    plan TEXT NOT NULL              -- JSON: hourly steps and the model's prediction
);
CREATE TABLE IF NOT EXISTS write (
    time TEXT NOT NULL, day TEXT NOT NULL, entity TEXT NOT NULL, value TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS event (
    time TEXT NOT NULL, day TEXT, kind TEXT NOT NULL, detail TEXT);
"""


def iso(t):
    return t.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class Record:
    """The governor's record. Rows are added, never changed (design decision 10)."""

    def __init__(self, path, tz):
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)
        self.tz = tz

    def add(self, table, *values):
        with self.conn:
            self.conn.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(values))})", values)

    def event(self, now, kind, detail=None, day=None):
        self.add("event", iso(now), day, kind, None if detail is None else json.dumps(detail))

    def write(self, now, entity, value, result):
        self.add("write", iso(now), now.astimezone(self.tz).date().isoformat(), entity, str(value), result)

    def writes_on(self, day):
        return self.conn.execute("SELECT count(*) FROM write WHERE day = ?", (day.isoformat(),)).fetchone()[0]

    def last_write(self, day, entity):
        row = self.conn.execute("SELECT value FROM write WHERE day = ? AND entity = ? AND result IN ('done', 'dry run')"
                                " ORDER BY rowid DESC LIMIT 1", (day.isoformat(), entity)).fetchone()
        return None if row is None else row[0]

    def test(self, day):
        row = self.conn.execute("SELECT day, chosen_at, leaving_water_c, off_h, forecast_mean_c, plan FROM test"
                                " WHERE day = ?", (day.isoformat(),)).fetchone()
        if row is None:
            return None
        return {"day": row[0], "chosen_at": row[1], "leaving_water_c": row[2], "off_h": row[3],
                "forecast_mean_c": row[4], **json.loads(row[5])}

    def decided(self, day):
        """Whether the choice for day was made (a test, or a recorded reason for none)."""
        return self.test(day) is not None or self.conn.execute(
            "SELECT 1 FROM event WHERE kind = 'no test' AND day = ?", (day.isoformat(),)).fetchone() is not None

    def test_days(self):
        """Test days so far per operating point (leaving water, with off window)."""
        out = {}
        for lw, off in self.conn.execute("SELECT leaving_water_c, off_h FROM test"):
            out[(lw, off > 0)] = out.get((lw, off > 0), 0) + 1
        return out


# --- choosing a test -------------------------------------------------------------------------

def shift_for(leaving_water_c, outdoor_c, curve):
    """The whole-degree shift that brings the curve's value to leaving_water_c, within range."""
    return int(np.clip(np.round(leaving_water_c - float(curve(outdoor_c))), *writer.SHIFT_RANGE))


def choose(shadow, sources, now, test_days, tz):
    """The test for the next local day, or (None, reason). Runs the house model from the
    current state over the six points (design decision 8)."""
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
    regular = np.array([unit.baseline_shift(h) for h in hours])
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
        edge = np.array([costs.edge(hours[h], shadow.cfg) for h in range(h0, h1)])
        ok = bool((dining >= edge).all() and (dining <= TOO_WARM_C).all())
        point = (lw, n > 0)
        if ok and (point not in passing or n > passing[point][0]):
            passing[point] = (n, det)
    if not passing:
        return None, "the house model predicts every point outside the comfort limits"
    point = min(passing, key=lambda p: (test_days.get(p, 0), POINTS.index(p)))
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

SCHEDULE_STEPS = (0, 10, 11, 15, 18, 22)  # the unit's own shift schedule, local hours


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
    def __init__(self, ha, record, tz, curve, dry_run=False, sleep=time.sleep, clock=time.monotonic):
        self.ha, self.record, self.tz, self.curve = ha, record, tz, curve
        self.now = None
        self.writer = writer.Writer(ha, lambda e, v, r: record.write(self.now, e, v, r),
                                    lambda: record.writes_on(self.now.astimezone(tz).date()), dry_run, sleep, clock)
        self.dry_run = dry_run
        self.stopped_at = None          # a Stop: nothing is written until the selector is set again
        self.selection = None
        self.missing_since = None
        self.pending = None             # (shift, since) a needed shift not written yet
        self.window_writes = {}         # schedule step -> writes in its window
        self.finished = set()

    # notifications are tried once; their failure is recorded, nothing else
    def notify(self, message, title="Heat pump governor"):
        data = {"message": message, "title": title,
                "data": {"actions": [{"action": BACK_ACTION, "title": "Back to the unit"}]}}
        try:
            self.ha.call(*NOTIFY, data)
        except Exception as e:
            self.record.event(self.now, "notification failed", {"message": message, "error": f"{type(e).__name__}: {e}"})

    def stop(self, why, day=None):
        self.stopped_at = self.now
        self.pending = None
        self.record.event(self.now, "stopped", {"why": why}, day)
        self.notify(f"Stopped: {why}. It writes nothing until it is selected again.")

    def tick(self, now, choose_fn):
        """One pass of the loop: selector, choice for tomorrow, holding today's test."""
        self.now = now
        try:
            sel = self.ha.state(SELECTOR)
            outdoor = self.ha.state(OUTDOOR)
            shift_now = self.ha.state(writer.SHIFT)
            heating = self.ha.state(writer.HEATING)
            float(outdoor["state"])  # unavailable or unknown: a missing input
            if writer._number(shift_now["state"]) is None or heating["state"] not in ("off", "heat", "cool", "heat_cool"):
                raise ValueError(f"shift {shift_now['state']}, room heating {heating['state']}")
            self.missing_since = None
        except Exception as e:
            self.missing_since = self.missing_since or now
            if now - self.missing_since >= INPUT_GRACE and self.selection == RESEARCH and not self.stopped_at:
                self.stop(f"Home Assistant unreadable for {INPUT_GRACE.seconds // 60} min ({type(e).__name__}: {e})")
            return
        value = sel["state"]
        changed = dt.datetime.fromisoformat(sel["last_changed"])
        local = now.astimezone(self.tz)
        today = local.date()
        test = self.record.test(today)
        if value != self.selection:
            self.record.add("selection", iso(now), value)
            if self.selection == RESEARCH and test and not self.stopped_at:
                self.record.event(now, "cut short", {"by": f"selection: {value}"}, today.isoformat())
            if value == SAVING:
                self.notify("The money-saving governor is not available yet; nothing is written.")
            self.selection = value
        if value != RESEARCH:
            return
        if self.stopped_at:
            if changed <= self.stopped_at:
                return
            self.stopped_at = None  # selected again after the stop
        try:
            if local.time() >= CHOOSE_AT:
                day = today + dt.timedelta(days=1)
                if not self.record.decided(day):
                    self.decide(day, choose_fn)
            if test:
                self.hold(test, local, outdoor, shift_now, heating)
            self.finish_yesterday(today)
        except writer.Stop as e:
            self.stop(str(e), today.isoformat())

    def decide(self, day, choose_fn):
        try:
            result, reason = choose_fn(self.now, self.record.test_days())
        except Exception as e:  # a missing forecast or input: no test that day
            result, reason = None, f"no choice possible: {type(e).__name__}: {e}"
        if result is None:
            self.record.event(self.now, "no test", {"reason": reason}, day.isoformat())
            return
        self.record.add("test", day.isoformat(), iso(self.now), result["leaving_water_c"], result["off_h"],
                        result["forecast_mean_c"], json.dumps({"steps": result["steps"], "predicted": result["predicted"]}))
        window = f" with room heating off from 00:00 for {result['off_h']} h" if result["off_h"] else ""
        self.notify(f"Test on {day:%a %d %b}: leaving water {result['leaving_water_c']:.0f} °C{window}"
                    f" (forecast {result['forecast_mean_c']:.1f} °C).")

    def hold(self, test, local, outdoor, shift_now, heating):
        now = self.now
        day = local.date()
        step, prev = step_at(test, now)
        if step is None:
            return
        want_on = bool(step["on"])
        is_on = heating["state"] != "off"
        planned_heating = self.record.last_write(day, writer.HEATING)
        last = self.record.last_write(day, writer.SHIFT)
        current = writer._number(shift_now["state"])
        if self.dry_run:  # nothing was written: act as if the dry run's writes had been made
            is_on = is_on if planned_heating is None else planned_heating == "heat"
            current = current if last is None else float(last)
        transition = prev is None or bool(prev["on"]) != want_on
        if want_on != is_on:
            if transition and planned_heating != ("heat" if want_on else "off"):
                if want_on:  # the ramp's first shift, then heating back on
                    self.write_shift(step, outdoor)
                self.writer.set_heating(want_on)
                return
            raise writer.Stop(f"room heating is {heating['state']}, the test needs it "
                              f"{'on' if want_on else 'off'}: changed by someone else")
        if not want_on:
            return  # while off the shift has no effect; the schedule may change it
        desired = shift_for(step["leaving_water_c"], float(outdoor["state"]), self.curve)
        win = in_schedule_window(local)
        if current == desired:
            self.pending = None
            return
        if win is not None:
            n = self.window_writes.get(win, 0)
            if n < WRITES_PER_WINDOW:
                self.window_writes[win] = n + 1
                self.write_shift(step, outdoor)
            return
        if last is not None and current != float(last):
            raise writer.Stop(f"the shift is {current:+.0f}, the governor wrote {float(last):+.0f}: changed by someone else")
        new_hour = prev is None or prev["leaving_water_c"] != step["leaving_water_c"]
        if last is None or new_hour:
            self.write_shift(step, outdoor)
            return
        if self.pending is None or self.pending[0] != desired:
            self.pending = (desired, now)
        elif now - self.pending[1] >= HOLD_FOR:
            self.write_shift(step, outdoor)

    def write_shift(self, step, outdoor):
        curve_c = float(self.curve(float(outdoor["state"])))
        shift = shift_for(step["leaving_water_c"], float(outdoor["state"]), self.curve)
        self.writer.set_shift(shift, curve_c + shift)
        self.pending = None

    def finish_yesterday(self, today):
        """Record yesterday's test as finished, once (unless it was stopped or cut short)."""
        y = today - dt.timedelta(days=1)
        if y.isoformat() in self.finished:
            return
        self.finished.add(y.isoformat())
        if self.record.test(y) is None:
            return
        ended = self.record.conn.execute("SELECT 1 FROM event WHERE day = ? AND kind IN ('stopped', 'cut short', 'finished')",
                                         (y.isoformat(),)).fetchone()
        if not ended:
            self.record.event(self.now, "finished", {"writes": self.record.writes_on(y)}, y.isoformat())


def main():
    import shadow
    import unit
    env = {"EM_HA_DB": "/ha/home-assistant_v2.db", "EM_ARCHIVE_DB": "/forecasts/forecasts.sqlite",
           "EM_COLLECTOR_DB": "/collector/collector.sqlite", "EM_GOVERNOR_DB": "/data/governor.sqlite",
           "EM_HA_URL": "http://localhost:8123"} | {k: v for k, v in os.environ.items() if k.startswith("EM_")}
    dry = env.get("EM_GOVERNOR_DRY_RUN", "0") == "1"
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

    gov = Governor(ha, record, shadow.TZ, curve, dry_run=dry)
    print(f"governor: started{' (dry run)' if dry else ''}", flush=True)
    while True:
        now = dt.datetime.now(UTC)
        try:
            gov.tick(now, choose_fn)
        except Exception:
            print(f"{iso(now)} failed:\n{traceback.format_exc()}", flush=True)
            if gov.selection == RESEARCH and not gov.stopped_at:
                gov.now = now
                gov.stop("an unexpected error, see the service's log")
        time.sleep(LOOP_S)


if __name__ == "__main__":
    main()
