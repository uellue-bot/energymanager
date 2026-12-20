"""Collect what the inverter and the heat pump hold beyond Home Assistant's entities
(change collect-device-details; design/research/rct-onecta-data.md).

- Every minute: the inverter's battery and inverter state objects, its MPP
  target and last global rescan on input A, and the battery's state of charge,
  raw (E10, E14, S5).
- Every 10 s, one query of the inverter's own logs, alternating between a walk
  back to the oldest entry it returns and, every hour for each series, a fill
  from the present back to the newest stored entry, so gaps of any length are
  filled (E11).
- Once a day after 03:00 local time: yesterday's twelve 2-hour periods of the
  heat pump's electrical energy, from the Daikin Onecta integration's
  diagnostics in Home Assistant (E12). No call to the Daikin cloud.

Values go to an append-only SQLite database. A read-only HTTP endpoint on
127.0.0.1 serves the latest values to Home Assistant. Settings come from
environment variables only (see .env.example).

The only write this program may send to a device is a log query: a timestamp
written to a `logger.*` object of the inverter (requirements 2.3).
`log_query_frame` enforces that; nothing else builds a write frame.
"""

import json
import math
import os
import socket
import sqlite3
import ssl
import struct
import threading
import time
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from zoneinfo import ZoneInfo

from rctclient.exceptions import RctClientException
from rctclient.frame import ReceiveFrame, make_frame
from rctclient.registry import REGISTRY
from rctclient.types import Command, DataType, ObjectGroup
from rctclient.utils import decode_value, encode_value

CORE_STATE_OBJECTS = (
    "power_mng.state",
    "battery.bat_status",
    "battery.status",
    "battery.status2",
    "prim_sm.state",
)
# The MPP tracker of input A and its global rescans (E14), to tell a rescan from shading. Whether
# the inverter answers them at night is not known: a NaN is a gap, not a failure, and these objects
# do not count for the state's last success, which the "state not read" alert watches.
MPP_OBJECTS = (
    "dc_conv.last_rescan",
    "dc_conv.dc_conv_struct[0].rescan_correction",
    "dc_conv.dc_conv_struct[0].u_target",
)
# The battery's state of charge (a fraction), live, for the solar headroom (requirements S5): the
# inverter's 5-minute log of it reaches the store only with the hourly catch-up. Not core either.
LIVE_OBJECTS = ("battery.soc",)
STATE_OBJECTS = CORE_STATE_OBJECTS + MPP_OBJECTS + LIVE_OBJECTS
# Time series this inverter never answers. logger.year_log_ts gives no quantity, unlike its year_*
# siblings, and rctclient gives it no description; from 2026-11-25 to 27 every one of about 2,200
# queries timed out or came back garbled. Its walk could never end, so the collector queried it every
# 70 s, which loaded the inverter for nothing (design/research/rct-onecta-data.md).
UNANSWERED_SERIES = ("logger.year_log_ts",)
LOG_SERIES = tuple(sorted(o.name for o in REGISTRY.all()
                          if o.group == ObjectGroup.LOGGER and o.response_data_type == DataType.TIMESERIES
                          and o.name not in UNANSWERED_SERIES))
TIMEOUT_S = 5
RETRY_PAUSE_S = 2
LOG_INTERVAL_S = 10
EMPTY_CONFIRMATIONS = 2
HOUSEHOLD_LOAD = "sensor.rct_power_storage_consumer_power"
# Offsets of the inverter's clock from UTC within one era differ by its drift only; a change of a
# quarter of an hour or more starts a new era (change inverter-clock-utc, design 2).
ERA_S = 900
# A clock reading further from UTC than any time zone is a glitch, not a clock change; it is not
# used to place entries (review of inverter-clock-utc).
MAX_OFFSET_S = 14 * 3600 + 900
# An answer over the overlap of a jump back with this many entries, all of the newer clock, may
# have passed over older ones; it is recorded as a failure (answers hold up to 60).
OVERLAP_FULL = 50
# Clock changes before the collector recorded the clock (2026-11-22): (inverter timestamp from which
# the later offset applies, by the later clock; offset before; offset after, s). The clock ran at
# UTC+3 until the end of summer time on 2026-10-25 and at UTC+2 after, inferred from the
# production-weighted mean hour of PV (design/research/pv-forecast-first-look.md), not recorded;
# the hour assumed is the legal change, 01:00 UTC, which is 03:00 by the later clock. The second: the principal set the clock from UTC+2 (2 h 6 min fast) to UTC on 2026-11-29; the
# first entry logged by the new clock is stamped 12:28:34 (a query of the inverter's log that day,
# change inverter-clock-utc, design open question 1). The clock was then read only hourly, so the
# readings alone bound the change to 47 minutes.
KNOWN_CLOCK_CHANGES = ((int(datetime(2026, 10, 25, 3, tzinfo=timezone.utc).timestamp()), 10800, 7200),
                       (1795955314, 7585, -3))

SCHEMA = """
CREATE TABLE IF NOT EXISTS state (
    read_at TEXT NOT NULL,      -- UTC, ISO 8601
    object TEXT NOT NULL,       -- inverter object name, e.g. power_mng.state
    value REAL NOT NULL         -- raw value as decoded
);
CREATE INDEX IF NOT EXISTS state_object_time ON state (object, read_at);
CREATE TABLE IF NOT EXISTS log_entry (
    series TEXT NOT NULL,       -- logger object, e.g. logger.minutes_soc_log_ts
    ts INTEGER NOT NULL,        -- the entry's time by the inverter's clock (see table clock)
    value REAL NOT NULL,
    read_at TEXT NOT NULL,      -- UTC, ISO 8601
    UNIQUE (series, ts)
);
CREATE TABLE IF NOT EXISTS clock (
    read_at TEXT NOT NULL,      -- UTC, ISO 8601, this host's clock
    inverter_ts INTEGER NOT NULL -- the inverter's clock (flash_rtc.time_stamp) at that moment; log
                                 -- entries carry this clock, which need not be UTC (2026-11-22: UTC+2)
);
-- The log entries since change inverter-clock-utc; log_entry holds those read before, unchanged.
CREATE TABLE IF NOT EXISTS log_record (
    series TEXT NOT NULL,       -- logger object, e.g. logger.minutes_soc_log_ts
    ts INTEGER NOT NULL,        -- the entry's time by the inverter's clock when it was logged, unchanged
    offset_s INTEGER NOT NULL,  -- that clock minus UTC then, in seconds
    utc_ts INTEGER NOT NULL,    -- ts - offset_s: when the entry was logged, UTC
    era INTEGER NOT NULL,       -- round(offset_s / 900): a clock change of a quarter of an hour or more
    value REAL NOT NULL,
    read_at TEXT NOT NULL,      -- UTC, ISO 8601
    UNIQUE (series, ts, era)
);
CREATE INDEX IF NOT EXISTS log_record_utc ON log_record (series, utc_ts);
-- The overlap after a jump of the clock back, read through for a series (design 5).
CREATE TABLE IF NOT EXISTS log_overlap_done (
    series TEXT NOT NULL,
    run_first TEXT NOT NULL,    -- read_at of the first clock reading after the jump
    at TEXT NOT NULL,
    UNIQUE (series, run_first)
);
CREATE TRIGGER IF NOT EXISTS log_overlap_done_no_update BEFORE UPDATE ON log_overlap_done
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE TRIGGER IF NOT EXISTS log_overlap_done_no_delete BEFORE DELETE ON log_overlap_done
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE INDEX IF NOT EXISTS log_record_read_at ON log_record (read_at);
CREATE TRIGGER IF NOT EXISTS log_record_no_update BEFORE UPDATE ON log_record
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE TRIGGER IF NOT EXISTS log_record_no_delete BEFORE DELETE ON log_record
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE TABLE IF NOT EXISTS log_walk_floor (
    series TEXT NOT NULL,       -- the oldest entry time an answer of the backwards walk contained, so the
    ts INTEGER NOT NULL,        -- walk moves on even when no entry of that answer could be stored (NaN)
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS log_entry_read_at ON log_entry (read_at);
CREATE TABLE IF NOT EXISTS log_walk_done (
    series TEXT PRIMARY KEY,    -- the backwards walk of this series reached its oldest entry
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS energy_period (
    day TEXT NOT NULL,              -- local date the period belongs to
    period_start_local TEXT NOT NULL,
    period_start_utc TEXT NOT NULL,
    management_point TEXT NOT NULL, -- as Daikin names it, e.g. climateControl, domesticHotWaterTank
    mode TEXT NOT NULL,             -- heating or cooling
    kwh REAL NOT NULL,              -- as Daikin reports it (whole kWh)
    read_at TEXT NOT NULL,
    UNIQUE (day, period_start_local, management_point, mode)
);
CREATE TABLE IF NOT EXISTS failure (
    at TEXT NOT NULL,           -- UTC, ISO 8601
    part TEXT NOT NULL,         -- state, log or energy
    error TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS state_no_update BEFORE UPDATE ON state
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE TRIGGER IF NOT EXISTS state_no_delete BEFORE DELETE ON state
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE TRIGGER IF NOT EXISTS log_entry_no_update BEFORE UPDATE ON log_entry
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE TRIGGER IF NOT EXISTS log_entry_no_delete BEFORE DELETE ON log_entry
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE TRIGGER IF NOT EXISTS clock_no_update BEFORE UPDATE ON clock
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE TRIGGER IF NOT EXISTS clock_no_delete BEFORE DELETE ON clock
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE TRIGGER IF NOT EXISTS energy_period_no_update BEFORE UPDATE ON energy_period
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE TRIGGER IF NOT EXISTS energy_period_no_delete BEFORE DELETE ON energy_period
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE TRIGGER IF NOT EXISTS failure_no_update BEFORE UPDATE ON failure
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
CREATE TRIGGER IF NOT EXISTS failure_no_delete BEFORE DELETE ON failure
    BEGIN SELECT RAISE(ABORT, 'the collector database is append-only'); END;
"""


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")  # the endpoint reads while the loop writes
    conn.executescript(SCHEMA)
    return conn


def era(offset_s: int) -> int:
    return round(offset_s / ERA_S)


def epoch(read_at: str) -> int:
    return int(datetime.fromisoformat(read_at).timestamp())


class Run:
    """Consecutive clock readings in one era: its latest offset, first and last reading (UTC epoch)."""

    def __init__(self, offset_s: int, first: int):
        self.offset_s, self.first, self.last = offset_s, first, first


_RUNS: dict = {}  # id(conn) -> (rowid of the last clock row seen, that row, [Run])


def clock_runs(conn: sqlite3.Connection) -> list:
    """The clock readings as runs of one era each, oldest first (design 4). Kept per connection
    and extended with the rows added since, so the growing table is read once."""
    seen, last_row, runs = _RUNS.get(id(conn), (0, None, []))
    if seen and conn.execute("SELECT read_at, inverter_ts FROM clock WHERE rowid = ?",
                             (seen,)).fetchone() != last_row:  # another store behind a reused id
        seen, last_row, runs = 0, None, []
    for rowid, read_at, inverter_ts in conn.execute(
            "SELECT rowid, read_at, inverter_ts FROM clock WHERE rowid > ? ORDER BY rowid", (seen,)):
        seen, last_row = rowid, (read_at, inverter_ts)
        t = epoch(read_at)
        offset = inverter_ts - t
        if abs(offset) > MAX_OFFSET_S:
            continue  # a glitch, e.g. a cut answer read as 0
        if runs and era(runs[-1].offset_s) == era(offset):
            runs[-1].offset_s, runs[-1].last = offset, t
        else:
            runs.append(Run(offset, t))
    _RUNS[id(conn)] = (seen, last_row, runs)
    return runs


def known_offset(ts: int, offset_s: int) -> int:
    """The offset, corrected for the clock changes before the clock was recorded."""
    for change_ts, before, after in reversed(KNOWN_CLOCK_CHANGES):  # newest first, each on the last
        if ts < change_ts and era(offset_s) == era(after):
            offset_s += before - after  # keeps the drift of the reading
    return offset_s


def place(entries: list, runs: list, newest: int | None = None, state: dict | None = None) -> tuple:
    """The offset of each entry of one answer, given in the inverter's order (newest logged first).

    Each answer starts in run `newest` (default: the latest), since it lists the entries logged
    last first. A rise of the timestamp from one entry to the next marks a jump of the clock back:
    the entries after it belong to the previous run. Once a walk has seen that rise, an entry
    stamped before the earliest entry of the newer run belongs to the previous run too. An entry
    that would lie before the previous run ended belongs to that run (a jump forward). `state`
    carries what the walk has seen from answer to answer. Returns ([(ts, value, offset_s)], state).
    """
    if not runs:
        raise ValueError("no clock reading recorded")
    newest = len(runs) - 1 if newest is None else newest
    state = dict(state or {"floor": None, "rise": False})
    i, out, previous = newest, [], None
    for ts, value in entries:
        if previous is not None and ts > previous and i > 0:
            i -= 1
            state["rise"] = state["rise"] or i == newest - 1
        if i == newest and i > 0 and state["rise"] and ts < state["floor"]:
            i -= 1
        while i > 0 and ts - runs[i].offset_s < runs[i - 1].last:
            i -= 1
        if i == newest:
            state["floor"] = ts if state["floor"] is None else min(state["floor"], ts)
        out.append((ts, value, known_offset(ts, runs[i].offset_s)))
        previous = ts
    return out, state


def jumps_back(runs: list) -> list:
    """Indexes of the runs that began with the clock set back."""
    return [k for k in range(1, len(runs)) if era(runs[k].offset_s) < era(runs[k - 1].offset_s)]


def copy_log_entries(conn: sqlite3.Connection) -> int:
    """Copy log_entry into log_record once, when log_record is still empty (design 3); log_entry
    stays as it is. Rows read after a jump back whose timestamps both clock settings cover are left
    to the catch-up, which reads them again from the inverter. Returns the number of rows copied."""
    if conn.execute("SELECT 1 FROM log_record LIMIT 1").fetchone():
        return 0
    runs = clock_runs(conn)
    offsets = dict(conn.execute("SELECT read_at, inverter_ts - CAST(strftime('%s', read_at) AS INTEGER) FROM clock"))
    # Per jump back: rows read from the first reading after it, with timestamps between the new
    # clock at the last reading before it and the old clock at the first reading after it.
    windows = [(b.first, a.last + b.offset_s, b.first + a.offset_s)
               for a, b in zip(runs, runs[1:]) if era(b.offset_s) < era(a.offset_s)]
    rows = []
    for series, ts, value, read_at in conn.execute("SELECT series, ts, value, read_at FROM log_entry"):
        offset = offsets.get(read_at)
        if offset is None or abs(offset) > MAX_OFFSET_S:
            continue  # no usable clock reading of that query; cannot be placed
        t = epoch(read_at)
        if any(t >= read_from and lo <= ts <= hi for read_from, lo, hi in windows):
            continue
        offset = known_offset(ts, offset)
        rows.append((series, ts, offset, ts - offset, era(offset), value, read_at))
    with conn:
        conn.executemany("INSERT OR IGNORE INTO log_record (series, ts, offset_s, utc_ts, era, value, read_at)"
                         " VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    return len(rows)


class InverterError(Exception):
    """The inverter did not answer, or answered with a broken frame."""


class _Unreachable(Exception):
    """No connection to the inverter, also on the retry: the minute's round ends."""


def log_query_frame(name: str, before: int) -> bytes:
    """The one write frame this program builds: a log query to a `logger.*` object.

    Refuses every other object before a frame exists (design C6).
    """
    if name not in LOG_SERIES:
        raise PermissionError(f"refusing to write to {name}: only the logger.* time series may be queried")
    oinfo = REGISTRY.get_by_name(name)
    return make_frame(command=Command.WRITE, id=oinfo.object_id,
                      payload=encode_value(DataType.INT32, before))


class Inverter:
    """One short TCP connection to the inverter; use as a context manager."""

    def __init__(self, host: str, port: int, timeout: float = TIMEOUT_S):
        self.host, self.port, self.timeout = host, port, timeout
        self.sock = None

    def __enter__(self):
        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as e:
            raise InverterError(f"connect: {e}") from e
        return self

    def __exit__(self, *exc):
        self.sock.close()

    def _exchange(self, request: bytes, object_id: int) -> bytes:
        """Send a request and return the payload of the response to `object_id`."""
        try:
            self.sock.sendall(request)
            deadline = time.monotonic() + self.timeout
            frame, buffer = ReceiveFrame(), b""
            while True:
                if not buffer:
                    if time.monotonic() > deadline:
                        raise InverterError("timeout")
                    buffer = self.sock.recv(1024)
                    if not buffer:
                        raise InverterError("connection closed")
                used = frame.consume(buffer)
                buffer = buffer[used:]
                if frame.complete():
                    if frame.id == object_id and frame.command in (Command.RESPONSE, Command.LONG_RESPONSE):
                        return frame.data
                    frame = ReceiveFrame()  # an answer to another client's request
        except (OSError, RctClientException) as e:
            raise InverterError(f"{type(e).__name__}: {e}") from e

    def query_log(self, name: str, before: int) -> list:
        """Entries of a log series with a timestamp before `before` (the inverter's clock), as
        (ts, value) in the inverter's order: newest logged first. After the clock was set back,
        a timestamp can occur twice, once per clock setting (change inverter-clock-utc), so the
        answer is neither sorted nor merged by timestamp, as rctclient's decoder would."""
        request = log_query_frame(name, before)  # refuses anything but logger.*
        oinfo = REGISTRY.get_by_name(name)
        payload = self._exchange(request, oinfo.object_id)
        if len(payload) % 8 != 4:  # a start timestamp, then pairs of timestamp and value
            raise InverterError(f"decode {name}: {len(payload)} bytes")
        return [struct.unpack(">If", payload[k:k + 8]) for k in range(4, len(payload), 8)]

    def read(self, name: str):
        oinfo = REGISTRY.get_by_name(name)
        payload = self._exchange(make_frame(command=Command.READ, id=oinfo.object_id), oinfo.object_id)
        try:
            return decode_value(oinfo.response_data_type, payload)
        except Exception as e:  # a cut payload with a matching checksum (rctclient docs)
            raise InverterError(f"decode {name}: {e}") from e


def record_failure(conn: sqlite3.Connection, now: datetime, part: str, error: str) -> None:
    with conn:
        conn.execute("INSERT INTO failure (at, part, error) VALUES (?, ?, ?)", (iso(now), part, error))


def read_state(conn: sqlite3.Connection, inverter: Callable[[], Inverter], now: datetime,
               pause: Callable[[float], None] = time.sleep) -> dict:
    """Read the state objects once, over one connection where possible (design C4).

    A failed read is retried once, after a pause, over a new connection: a cut
    answer leaves the old one unusable. Returns what was stored.
    """
    stored, inv = {}, None
    try:
        for name in STATE_OBJECTS:
            for attempt in (1, 2):
                try:
                    if inv is None:
                        try:
                            inv = inverter().__enter__()
                        except InverterError as e:
                            if attempt == 1:
                                pause(RETRY_PAUSE_S)
                                continue
                            raise _Unreachable(str(e)) from e
                    value = float(inv.read(name))
                    if math.isnan(value):  # a float object may answer NaN, which SQLite cannot store
                        if name not in MPP_OBJECTS:
                            record_failure(conn, now, "state", f"{name}: value is NaN")
                    else:
                        stored[name] = value
                    break
                except InverterError as e:
                    if inv is not None:
                        inv.__exit__(None, None, None)
                        inv = None
                    if attempt == 2:
                        record_failure(conn, now, "state", f"{name}: {e}")
                    else:
                        pause(RETRY_PAUSE_S)
        # The clock as well, so that a change of it is bounded to a minute (inverter-clock-utc).
        clock_ts = None
        if inv is not None:
            try:
                clock_ts = int(inv.read("flash_rtc.time_stamp"))
            except (InverterError, TypeError, ValueError):
                pass
    except _Unreachable as e:
        record_failure(conn, now, "state", str(e))
        clock_ts = None
    finally:
        if inv is not None:
            inv.__exit__(None, None, None)
    with conn:
        conn.executemany("INSERT INTO state (read_at, object, value) VALUES (?, ?, ?)",
                         [(iso(now), name, value) for name, value in stored.items()])
        if clock_ts is not None:
            conn.execute("INSERT INTO clock (read_at, inverter_ts) VALUES (?, ?)", (iso(now), clock_ts))
    return stored


def walk_pending(conn: sqlite3.Connection) -> list:
    done = {r[0] for r in conn.execute("SELECT series FROM log_walk_done")}
    return [s for s in LOG_SERIES if s not in done]


def _query(conn: sqlite3.Connection, inverter: Callable[[], Inverter], series: str, now: datetime,
           before_from_clock: Callable[[int], int], confirm_empty: bool,
           pause: Callable[[float], None]) -> tuple:
    """Read the inverter's clock (stored), then query `series` before the time `before_from_clock` gives.

    A cut answer can arrive empty with a valid checksum (rctclient docs), so with
    `confirm_empty`, "nothing older" counts only when two more queries agree.
    Returns (before, entries older than before).
    """
    try:
        with inverter() as inv:
            inverter_now = int(inv.read("flash_rtc.time_stamp"))
            with conn:
                conn.execute("INSERT INTO clock (read_at, inverter_ts) VALUES (?, ?)", (iso(now), inverter_now))
            before = before_from_clock(inverter_now)
            entries = inv.query_log(series, before)
            for _ in range(EMPTY_CONFIRMATIONS if confirm_empty else 0):
                if any(ts < before for ts, _v in entries):
                    break
                pause(RETRY_PAUSE_S)
                entries = inv.query_log(series, before)
    except InverterError as e:
        record_failure(conn, now, "log", f"{series}: {e}")
        raise
    return before, [(ts, v) for ts, v in entries if ts < before], inverter_now


def _store(conn: sqlite3.Connection, series: str, placed: list, now: datetime) -> int:
    """Store (ts, value, offset_s) entries; returns how many were new."""
    rows = [(series, ts, off, ts - off, era(off), v, iso(now)) for ts, v, off in placed if math.isfinite(v)]
    before_count = conn.total_changes
    conn.executemany("INSERT OR IGNORE INTO log_record (series, ts, offset_s, utc_ts, era, value, read_at)"
                     " VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    return conn.total_changes - before_count


def walk_step(conn: sqlite3.Connection, inverter: Callable[[], Inverter], series: str, now: datetime,
              pause: Callable[[float], None] = time.sleep) -> int:
    """One query of the backwards walk (design C5); returns the number of new entries stored.

    Queries before the oldest time reached so far and marks the walk done when
    nothing older comes back. Timestamps follow the inverter's clock.
    """
    floor = conn.execute("SELECT min(m) FROM (SELECT min(ts) AS m FROM log_record WHERE series = ? "
                         "UNION ALL SELECT min(ts) FROM log_walk_floor WHERE series = ?)",
                         (series, series)).fetchone()[0]
    before, older, _clock = _query(conn, inverter, series, now,
                                   lambda clock: floor if floor is not None else clock + 60, True, pause)
    with conn:
        if not older:
            conn.execute("INSERT OR IGNORE INTO log_walk_done (series, at) VALUES (?, ?)", (series, iso(now)))
            return 0
        conn.execute("INSERT INTO log_walk_floor (series, ts, at) VALUES (?, ?, ?)",
                     (series, min(ts for ts, _v in older), iso(now)))
        placed, _ = place(older, clock_runs(conn))
        return _store(conn, series, placed, now)


def catch_up_step(conn: sqlite3.Connection, inverter: Callable[[], Inverter], series: str, now: datetime,
                  cursor: dict, pause: Callable[[float], None] = time.sleep) -> bool:
    """One query of the forward fill: from the inverter's present back to entries already stored.

    Fills gaps of any length (host or collector down, inverter unreachable, the clock set back):
    it reads on until an answer adds nothing and reaches the newest stored entry by UTC time
    (change inverter-clock-utc, design 5). `cursor` keeps the position and the clock run between
    calls; returns True when the series is caught up.
    """
    if series not in cursor:
        # A walk from the present, then one over the overlap of each jump back not yet read through.
        runs = clock_runs(conn)
        done = {r[0] for r in conn.execute("SELECT run_first FROM log_overlap_done WHERE series = ?", (series,))}
        cursor[series] = {
            "target": conn.execute("SELECT max(utc_ts) FROM log_record WHERE series = ?", (series,)).fetchone()[0],
            "walks": [None] + [k for k in jumps_back(runs) if iso(datetime.fromtimestamp(runs[k].first, timezone.utc))
                               not in done],
            "before": None, "state": None}
    position = cursor[series]
    walk = position["walks"][0]
    runs = clock_runs(conn)
    if walk is None:
        start = None
    else:  # just above where the old clock can have got before it was set back
        start = runs[walk].first + runs[walk - 1].offset_s + 60
    _before, older, clock = _query(conn, inverter, series, now,
                                   lambda c: position["before"] or (start if start is not None else c + 60),
                                   False, pause)
    placed, state = place(older, clock_runs(conn), walk, position["state"]) if older else ([], None)
    with conn:
        added = _store(conn, series, placed, now)
    if walk is not None and len(placed) >= OVERLAP_FULL and all(off == runs[walk].offset_s for _t, _v, off in placed):
        # Only entries of the newer clock: older ones in the overlap may have been passed over.
        record_failure(conn, now, "log", f"{series}: overlap answer without entries of the older clock")
    finished = not placed or position["target"] is None
    if not finished:
        ts, _v, offset = placed[-1]  # the oldest logged entry of the answer
        finished = added == 0 and (walk is not None or ts - offset <= position["target"])
    if finished:
        if walk is not None and clock >= start:  # the new clock has passed the overlap: all of it was there
            with conn:
                conn.execute("INSERT OR IGNORE INTO log_overlap_done (series, run_first, at) VALUES (?, ?, ?)",
                             (series, iso(datetime.fromtimestamp(runs[walk].first, timezone.utc)), iso(now)))
        position["walks"].pop(0)
        position["before"] = position["state"] = None
        if not position["walks"]:
            del cursor[series]
            return True
        return False
    # From the present, on below the oldest timestamp; over an overlap, on from the entry logged
    # first, so that both clocks' entries of the overlap come in the order they were logged.
    position["before"] = min(e[0] for e in placed) if walk is None else placed[-1][0]
    position["state"] = state
    return False


class NotReady(Exception):
    """Yesterday's periods are not all published yet; try again later."""


class FormatChanged(Exception):
    """The diagnostics do not hold the values where they were found before (design C7)."""


def yesterday_periods(diagnostics: dict, today: date, tz: ZoneInfo) -> list:
    """(management_point, mode, [12 kWh values or None]) for the day before `today`.

    Daikin's `day` arrays hold 12 two-hour periods of yesterday, then 12 of
    today, counted from the last time Daikin delivered data; that time must lie
    in `today`, or the arrays refer to an older day. A period without a value
    is final once a later period of the same array has one (the unit was off or
    offline, 2026-11-23); otherwise it may still come, and nothing is returned.
    """
    try:
        data = diagnostics["data"]
        # daikin_onecta v6 (2026-12-19) moved the devices from json_data to devices; the
        # devices themselves kept their format.
        devices = data["json_data"] if "json_data" in data else data["devices"]
        result = []
        for device in devices:
            delivered = datetime.fromisoformat(device["timestamp"].replace("Z", "+00:00")).astimezone(tz).date()
            for point in device["management_points"]:
                if "consumption_data" not in point:
                    continue
                if delivered != today:
                    raise NotReady(f"Daikin last delivered on {delivered}")
                for mode, periods in point["consumption_data"]["value"]["electrical"].items():
                    if not isinstance(periods, dict):
                        continue  # e.g. "unit": "kWh"
                    day = periods["day"]
                    if len(day) != 24:
                        raise FormatChanged(f"day has {len(day)} values, expected 24")
                    if any(v is None and all(w is None for w in day[i + 1:]) for i, v in enumerate(day[:12])):
                        raise NotReady(f"{point['management_point_type']} {mode}: not all periods published")
                    result.append((point["management_point_type"], mode,
                                   [None if v is None else float(v) for v in day[:12]]))
    except (NotReady, FormatChanged):
        raise
    except Exception as e:  # any other shape than the one observed (design C7)
        raise FormatChanged(f"{type(e).__name__}: {e}") from e
    if not result:
        raise FormatChanged("no consumption data found")
    return result


def store_periods(conn: sqlite3.Connection, periods: list, day: date, tz: ZoneInfo, now: datetime) -> int:
    rows, missing = [], []
    for point, mode, values in periods:
        for i, kwh in enumerate(values):
            start = datetime.combine(day, dtime(2 * i), tzinfo=tz)
            if kwh is None:
                missing.append(f"{point} {mode} {start.strftime('%H:%M')}")
                continue
            rows.append((day.isoformat(), start.strftime("%Y-%m-%dT%H:%M"), iso(start), point, mode, kwh, iso(now)))
    if not rows:  # nothing to store would leave the day unstored and read again every 15 minutes
        raise NotReady(f"no period of {day.isoformat()} has a value")
    with conn:  # the periods and the gap in one transaction: the day is not read again
        before = conn.total_changes
        conn.executemany("INSERT OR IGNORE INTO energy_period (day, period_start_local, period_start_utc, "
                         "management_point, mode, kwh, read_at) VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        stored = conn.total_changes - before
        if missing:
            conn.execute("INSERT INTO failure (at, part, error) VALUES (?, ?, ?)", (iso(now), "energy",
                         f"Daikin published no value for {day.isoformat()}: {', '.join(missing)}"))
        return stored


def energy_step(conn: sqlite3.Connection, fetch: Callable[[], dict], now: datetime, tz: ZoneInfo) -> bool:
    """Store yesterday's periods if not stored yet; True when they are stored (design C7)."""
    today = now.astimezone(tz).date()
    yesterday = today - timedelta(days=1)
    if conn.execute("SELECT 1 FROM energy_period WHERE day = ? LIMIT 1", (yesterday.isoformat(),)).fetchone():
        return True
    try:
        store_periods(conn, yesterday_periods(fetch(), today, tz), yesterday, tz, now)
        return True
    except NotReady:
        return False
    except Exception as e:  # format changed, Home Assistant unreachable or answering oddly
        record_failure(conn, now, "energy", f"{type(e).__name__}: {e}")
        return False


def status(conn: sqlite3.Connection) -> dict:
    """The latest value of each state object and the time of the last stored read."""
    latest = {}
    for name in STATE_OBJECTS:
        row = conn.execute("SELECT read_at, value FROM state WHERE object = ? "
                           "ORDER BY read_at DESC LIMIT 1", (name,)).fetchone()
        if row:
            latest[name] = {"read_at": row[0], "value": row[1]}
    # The state counts as read only when every core object was: the oldest of their latest reads.
    core = [latest[n]["read_at"] for n in CORE_STATE_OBJECTS if n in latest]
    last = min(core) if len(core) == len(CORE_STATE_OBJECTS) else None
    last_log = conn.execute("SELECT max(read_at) FROM log_record").fetchone()[0]
    oldest = conn.execute("SELECT min(utc_ts) FROM log_record WHERE series LIKE 'logger.minutes_%'").fetchone()[0]
    latest_day = conn.execute("SELECT max(day) FROM energy_period").fetchone()[0]
    return {"state": latest,
            "last_success": {"state": last, "log": last_log, "energy_day": latest_day},
            "log": {"series": len(LOG_SERIES), "walk_pending": len(walk_pending(conn)),
                    "oldest_minutes_entry": oldest}}


def make_handler(db_path: str):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/status":
                self.send_error(404)
                return
            conn = connect(db_path)
            try:
                payload = json.dumps(status(conn)).encode()
            finally:
                conn.close()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    return Handler


class HomeAssistant:
    """Read-only access to Home Assistant's REST API with a long-lived token."""

    def __init__(self, url: str, token: str, cafile: str | None):
        self.url, self.token = url.rstrip("/"), token
        self.ctx = ssl.create_default_context(cafile=cafile) if url.startswith("https") else None

    def get(self, path: str):
        req = urllib.request.Request(self.url + path, headers={"Authorization": f"Bearer {self.token}"})
        with urllib.request.urlopen(req, timeout=20, context=self.ctx) as r:
            return json.load(r)

    def diagnostics(self, domain: str) -> dict:
        entries = self.get(f"/api/config/config_entries/entry?domain={domain}")
        if len(entries) != 1:
            raise ValueError(f"{len(entries)} config entries for {domain}, expected 1")
        return self.get(f"/api/diagnostics/config_entry/{entries[0]['entry_id']}")

    def inverter_values_fresh(self, now: datetime, max_age_s: float = 90) -> tuple:
        """(fresh, problem): whether the integration's household load was reported recently
        (spec: gentle on the inverter), and why not if Home Assistant could not be asked."""
        try:
            s = self.get("/api/states/" + HOUSEHOLD_LOAD)
            reported = datetime.fromisoformat(s.get("last_reported") or s["last_updated"])
            fresh = s["state"] not in ("unavailable", "unknown") and (now - reported).total_seconds() <= max_age_s
            return fresh, None
        except Exception as e:  # unreachable, wrong token or URL, TLS, odd answer
            return False, f"{type(e).__name__}: {e}"


def main():
    db_path = os.environ.get("EM_COLLECTOR_DB", "/data/collector.sqlite")
    bind = os.environ.get("EM_COLLECTOR_BIND", "127.0.0.1")
    port = int(os.environ.get("EM_COLLECTOR_PORT", "8766"))
    host = os.environ["EM_RCT_HOST"]
    rct_port = int(os.environ.get("EM_RCT_PORT", "8899"))
    ha = HomeAssistant(os.environ.get("EM_HA_URL", "http://localhost:8123"), os.environ["HA_TOKEN"],
                       os.environ.get("EM_HA_CAFILE") or None)
    conn = connect(db_path)
    copied = copy_log_entries(conn)
    if copied:
        print(f"collector: copied {copied} log entries into log_record", flush=True)
    server = ThreadingHTTPServer((bind, port), make_handler(db_path))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"collector: {db_path}, endpoint http://{bind}:{port}/status", flush=True)
    tz = ZoneInfo(os.environ.get("TZ", "Europe/Berlin"))
    inverter = lambda: Inverter(host, rct_port)  # noqa: E731
    next_state = next_log = next_energy = next_catch_up_round = last_ha_failure = 0.0
    catch_up, cursor, turn = [], {}, 0
    while True:
        clock = time.time()
        now = datetime.now(timezone.utc)
        try:
            if clock >= next_state:
                next_state = clock - clock % 60 + 60
                stored = read_state(conn, inverter, now)
                if any(n not in stored for n in CORE_STATE_OBJECTS):
                    print(f"{iso(now)} state: {len(stored)} of {len(STATE_OBJECTS)} read", flush=True)
            elif clock >= next_energy:
                next_energy = clock + 900
                if now.astimezone(tz).hour >= 3:
                    energy_step(conn, lambda: ha.diagnostics("daikin_onecta"), now, tz)
            elif clock >= next_log:
                next_log = clock + LOG_INTERVAL_S
                if clock >= next_catch_up_round:  # every hour, every series that has entries
                    started = {r[0] for r in conn.execute("SELECT DISTINCT series FROM log_record")}
                    catch_up, next_catch_up_round = [s for s in LOG_SERIES if s in started], clock + 3600
                pending = walk_pending(conn)
                use_catch_up = bool(catch_up) and (turn % 2 == 0 or not pending)
                if use_catch_up or pending:
                    fresh, problem = ha.inverter_values_fresh(now)
                    if problem and clock - last_ha_failure > 600:
                        record_failure(conn, now, "log", f"Home Assistant not asked: {problem}")
                        last_ha_failure = clock
                    if fresh:
                        turn += 1
                        try:
                            if use_catch_up:
                                if catch_up_step(conn, inverter, catch_up[0], now, cursor):
                                    catch_up.pop(0)
                            else:
                                walk_step(conn, inverter, pending[0], now)
                        except InverterError:
                            next_log = clock + 60
        except Exception as e:  # keep running; the failure is recorded and the alerts see it
            print(f"{iso(now)} {type(e).__name__}: {e}", flush=True)
            try:
                record_failure(conn, now, "collector", f"{type(e).__name__}: {e}")
            except Exception:
                pass
            time.sleep(30)
        time.sleep(max(0.5, min(next_state, next_log, next_energy) - time.time()))


if __name__ == "__main__":
    main()
