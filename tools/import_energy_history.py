#!/usr/bin/env python3
"""Fill Home Assistant's energy statistics with the inverter's history from before
Home Assistant recorded it, from the logs the collector keeps.

    plan COLLECTOR_DB HA_DB OUT.json   compute the rows and print a report; reads only
    send OUT.json                      import them (run inside the Home Assistant
                                       container; needs aiohttp and HA_TOKEN)
    verify COLLECTOR_DB HA_DB [OUT.json]
                                       check the planned rows were written, and compare
                                       the statistics with the inverter's month log

Home Assistant keeps a counter's statistics as a running sum per hour; the Energy
dashboard shows differences of that sum. The imported rows lie before the first row
Home Assistant recorded and end exactly at its sum, so no difference it recorded
changes. Each row's state continues the counter's reading backwards.

The imported sums come out negative, and the dashboard counts a statistic's first
period from a sum of 0, so after `send` that period shows the whole history at once.
Shift each statistic so that it starts at 0, with Home Assistant's
`recorder/adjust_sum_statistics` from its first imported row on, by minus the sum just
before that row's energy (done on 2026-12-20; the differences stay the same).

Before the 5-minute log begins (27 Aug 2026) only the day log exists: one row per
day, at local noon, so a day of that time shows as one bar. The battery has no day
log. Planned again after an import, it finds nothing older than the first row; after a
`send` that failed for a statistic, send the same file again.
"""
import json
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Berlin")
HOUR = 3600
FIVE_MIN = 300

# The dashboard's statistic and how to get its energy (Wh, never negative) from one 5-minute
# value (mean power in W over the 5 minutes) and from one day value (Wh) of each series.
# Signs as logged: feed-in negative, battery negative while charging.
TARGETS = {
    "sensor.rct_power_storage_grid_energy_consumption_total": {"egrid_load": 1},
    "sensor.grid_feed_in_energy": {"egrid_feed": -1},
    "sensor.rct_power_storage_all_generators_energy_production_total": {"ea": 1, "eb": 1},
    "sensor.battery_at_rct_power_storage_battery_stored_energy": {"ebat": -1},
    "sensor.battery_at_rct_power_storage_battery_used_energy": {"ebat": 1},
}
NO_DAY_LOG = {"ebat"}


def log(conn, series):
    """(ts by the inverter's clock, utc_ts, value) of a log series, without the
    year-2000 entries the inverter keeps for days before it was set up."""
    return conn.execute("SELECT ts, utc_ts, value FROM log_record WHERE series = ? AND ts > 1000000000 "
                        "ORDER BY utc_ts", (f"logger.{series}_log_ts",)).fetchall()


def energy_events(collector, terms):
    """{UTC hour start: Wh} for one statistic. Days of the day log come first, each at local
    noon of its date, up to and including the day in which the 5-minute log begins;
    the 5-minute entries after that day's end follow, each in the hour it ends in."""
    minutes = {s: log(collector, f"minutes_{s}") for s in terms}
    first_minute = min(r[1] for rows in minutes.values() for r in rows) - FIVE_MIN
    cutover = None
    events = defaultdict(float)
    if not NO_DAY_LOG & set(terms):
        days = defaultdict(float)
        ends = {}
        for s, sign in terms.items():
            one = {}  # a date once per series, the later entry winning
            for ts, utc, value in log(collector, f"day_{s}"):
                day = datetime.fromtimestamp(ts, timezone.utc).date()  # stamped 23:59:59 of its day
                one[day] = sign * value
                ends[day] = utc + 1
            for day, wh in one.items():
                days[day] += wh
        ending_later = [ends[d] for d in ends if ends[d] > first_minute]
        cutover = min(ending_later) if ending_later else (first_minute if ends else None)
        for day, wh in days.items():
            if ends[day] <= cutover:
                noon = datetime(day.year, day.month, day.day, 12, tzinfo=TZ).astimezone(timezone.utc)
                events[int(noon.timestamp())] += max(wh, 0.0)
    for s, sign in terms.items():
        for _ts, utc, value in minutes[s]:
            if cutover is None or utc - FIVE_MIN >= cutover:
                events[(utc - 1) // HOUR * HOUR] += max(sign * value, 0.0) / 12
    return dict(events), cutover


def first_row(ha, statistic_id):
    """(start_ts, state, sum) of the oldest statistics row, or None."""
    return ha.execute("SELECT s.start_ts, s.state, s.sum FROM statistics s JOIN statistics_meta m "
                      "ON s.metadata_id = m.id WHERE m.statistic_id = ? ORDER BY s.start_ts LIMIT 1",
                      (statistic_id,)).fetchone()


def coverage(collector, terms, hour):
    """Number of 5-minute entries of each series ending within the hour."""
    return min(len([r for r in log(collector, f"minutes_{s}") if hour < r[1] <= hour + HOUR]) for s in terms)


def rows_before(events, anchor):
    """Statistics rows for every event hour before the anchor (start_ts, state, sum): the
    anchor hour's energy comes from the log, so the anchor row shows its whole hour."""
    start, state, total = anchor
    running = total - events.get(start, 0.0)
    rows = []
    for hour in sorted((h for h in events if h < start), reverse=True):
        rows.append({"start": datetime.fromtimestamp(hour, timezone.utc).isoformat(),
                     "sum": round(running, 3), "state": round(state - (total - running), 3)})
        running -= events[hour]
    return rows[::-1]


def plan(collector_path, ha_path, out_path):
    collector = sqlite3.connect(f"file:{collector_path}?mode=ro", uri=True)
    ha = sqlite3.connect(f"file:{ha_path}?mode=ro", uri=True)
    result = {}
    for statistic_id, terms in TARGETS.items():
        anchor = first_row(ha, statistic_id)
        if anchor is None:
            sys.exit(f"{statistic_id}: no statistics yet; wait for Home Assistant's hourly compile")
        anchor = (int(anchor[0]), anchor[1], anchor[2])
        events, cutover = energy_events(collector, terms)
        if not any(h < anchor[0] for h in events):
            print(f"{statistic_id}: nothing older than the first row; already imported?")
            result[statistic_id] = []
            continue
        if anchor[0] not in events or coverage(collector, terms, anchor[0]) < 12:
            sys.exit(f"{statistic_id}: the 5-minute log does not cover the hour of the first row "
                     f"({datetime.fromtimestamp(anchor[0], timezone.utc):%Y-%m-%d %H:%M} UTC)")
        rows = rows_before(events, anchor)
        result[statistic_id] = rows
        fmt = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M")  # noqa: E731
        print(f"{statistic_id}: {len(rows)} rows from {rows[0]['start'][:16] if rows else '-'} "
              f"to before {fmt(anchor[0])} UTC, {sum(events[h] for h in events if h < anchor[0]) / 1000:.1f} kWh"
              + (f"; day log until {fmt(cutover)} UTC" if cutover else ""))
        # Gaps in the 5-minute log lose their energy; say how much of it is missing.
        start = cutover if cutover is not None else min(r[1] for r in log(collector, f"minutes_{next(iter(terms))}"))
        for s in terms:
            have = sum(1 for _ts, utc, _v in log(collector, f"minutes_{s}") if start < utc <= anchor[0])
            expected = (anchor[0] - start) // FIVE_MIN
            print(f"    5-minute log {s}: {have} of {expected} entries before the first row ({have / expected:.2%})")
        # The check of the mapping: what Home Assistant recorded against the log, same hours.
        last = ha.execute("SELECT s.start_ts, s.sum FROM statistics s JOIN statistics_meta m ON s.metadata_id = m.id "
                          "WHERE m.statistic_id = ? ORDER BY s.start_ts DESC LIMIT 1", (statistic_id,)).fetchone()
        logged = sum(wh for h, wh in events.items() if anchor[0] < h <= last[0])
        recorded = last[1] - anchor[2]
        print(f"    since then: recorded {recorded / 1000:.1f} kWh, log {logged / 1000:.1f} kWh"
              + (f" ({logged / recorded - 1:+.1%})" if recorded else ""))
    with open(out_path, "w") as f:
        json.dump(result, f)


def send(in_path):
    import asyncio
    import os

    import aiohttp

    with open(in_path) as f:
        result = json.load(f)

    async def run():
        async with aiohttp.ClientSession() as s, s.ws_connect(os.environ.get(
                "HA_WS", "wss://localhost:8123/api/websocket"), ssl=False, max_msg_size=0) as ws:
            await ws.receive_json()
            await ws.send_json({"type": "auth", "access_token": os.environ["HA_TOKEN"]})
            if (await ws.receive_json())["type"] != "auth_ok":
                sys.exit("authentication failed")
            for i, (statistic_id, rows) in enumerate(result.items(), start=1):
                if not rows:
                    continue
                await ws.send_json({"id": i, "type": "recorder/import_statistics", "stats": rows, "metadata": {
                    "statistic_id": statistic_id, "source": "recorder", "name": None, "has_sum": True,
                    "mean_type": 0, "unit_class": "energy", "unit_of_measurement": "Wh"}})
                reply = await ws.receive_json()
                while reply.get("id") != i:
                    reply = await ws.receive_json()
                # Success means queued; the recorder writes afterwards: `verify` reads what it wrote.
                print(statistic_id, len(rows), "rows:", "queued" if reply.get("success") else reply)
                if not reply.get("success"):
                    failed.append(statistic_id)
    failed = []
    asyncio.run(run())
    if failed:
        sys.exit(f"not imported: {', '.join(failed)}; send the same file again once fixed")


def verify(collector_path, ha_path, plan_path=None):
    """Every planned row as written, if the plan is given; then per month the change of the
    grid, feed-in and solar statistics against the inverter's month log, which counts by
    its own clock (one to three hours off local time)."""
    collector = sqlite3.connect(f"file:{collector_path}?mode=ro", uri=True)
    ha = sqlite3.connect(f"file:{ha_path}?mode=ro", uri=True)
    if plan_path:
        with open(plan_path) as f:
            planned = json.load(f)
        for statistic_id, rows in planned.items():
            stored = dict(ha.execute(
                "SELECT s.start_ts, s.sum FROM statistics s JOIN statistics_meta m ON s.metadata_id = m.id "
                "WHERE m.statistic_id = ?", (statistic_id,)).fetchall())
            wrong = [r["start"] for r in rows
                     if abs(stored.get(datetime.fromisoformat(r["start"]).timestamp(), float("nan")) - r["sum"]) > 0.01
                     or datetime.fromisoformat(r["start"]).timestamp() not in stored]
            print(f"{statistic_id}: {len(rows) - len(wrong)} of {len(rows)} planned rows written"
                  + (f"; first missing or different: {wrong[0]}" if wrong else ""))
    worst = 0.0
    for statistic_id, terms in TARGETS.items():
        if NO_DAY_LOG & set(terms):
            continue
        month = defaultdict(float)
        for s, sign in terms.items():
            for ts, _utc, value in log(collector, f"month_{s}"):
                month[datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m")] += sign * value
        rows = ha.execute("SELECT s.start_ts, s.sum FROM statistics s JOIN statistics_meta m ON s.metadata_id = m.id "
                          "WHERE m.statistic_id = ? ORDER BY s.start_ts", (statistic_id,)).fetchall()
        by_month = defaultdict(float)
        for (_a, prev), (start, total) in zip(rows, rows[1:]):
            by_month[datetime.fromtimestamp(start, TZ).strftime("%Y-%m")] += total - prev
        first = datetime.fromtimestamp(rows[0][0], TZ).strftime("%Y-%m") if rows else None
        for m in sorted(month):
            if m == first or m >= "2026-11":  # partial: the first month, and the months the log was read in
                continue
            diff = by_month.get(m, 0.0) - month[m]
            share = abs(diff) / max(month[m], 1000.0)
            worst = max(worst, share)
            flag = "  <-- more than 1 %" if share > 0.01 else ""
            print(f"{statistic_id[7:47]:40} {m} statistics {by_month.get(m, 0) / 1000:8.1f} kWh, "
                  f"month log {month[m] / 1000:8.1f} kWh{flag}")
    print(f"largest difference: {worst:.2%}")


if __name__ == "__main__":
    command, *args = sys.argv[1:] or ["help"]
    if command == "plan" and len(args) == 3:
        plan(*args)
    elif command == "send" and len(args) == 1:
        send(*args)
    elif command == "verify" and len(args) in (2, 3):
        verify(*args)
    else:
        sys.exit(__doc__)
