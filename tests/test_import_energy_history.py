import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import import_energy_history as ie  # noqa: E402

OFFSET = 2 * 3600  # the inverter's clock at UTC+2, as in November 2026


def utc(*args):
    return int(datetime(*args, tzinfo=timezone.utc).timestamp())


class Collector:
    """A collector store with only the log_record table, filled with placeholder values."""

    def __init__(self, path):
        self.conn = sqlite3.connect(path)
        self.conn.execute("CREATE TABLE log_record (series TEXT, ts INTEGER, offset_s INTEGER, utc_ts INTEGER, "
                          "era INTEGER, value REAL, read_at TEXT)")

    def add(self, series, utc_ts, value):
        self.conn.execute("INSERT INTO log_record VALUES (?, ?, ?, ?, 8, ?, '')",
                          (f"logger.{series}_log_ts", utc_ts + OFFSET, OFFSET, utc_ts, value))

    def day(self, series, y, m, d, wh):
        """A day entry, stamped 23:59:59 of its date by the inverter's clock."""
        self.add(series, utc(y, m, d, 23, 59, 59) - OFFSET, wh)

    def minutes(self, series, start, end, watts):
        """5-minute entries with the same mean power, ending after start up to end."""
        for t in range(start + 300, end + 1, 300):
            self.add(series, t, watts)


class EventsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.col = Collector(str(Path(self.tmp.name) / "c.sqlite"))

    def tearDown(self):
        self.col.conn.close()
        self.tmp.cleanup()

    def test_day_log_until_the_day_the_5_minute_log_begins(self):
        """Days before and of the 5-minute log's first day come from the day log, at local noon;
        5-minute entries within that day are left out, later ones count in their hour."""
        for d, wh in ((1, 5000), (2, 7000), (3, 9000)):
            self.col.day("day_egrid_load", 2026, 8, d, wh)
        day2_end = utc(2026, 8, 2, 22)  # 23:59:59 + 1 s by the inverter's clock at UTC+2
        self.col.minutes("minutes_egrid_load", utc(2026, 8, 2, 12), utc(2026, 8, 3, 1), 1200)  # 100 Wh each
        events, cutover = ie.energy_events(self.col.conn, {"egrid_load": 1})
        self.assertEqual(cutover, day2_end)
        noon = lambda d: utc(2026, 8, d, 10)  # noqa: E731  local noon in summer time
        self.assertEqual(events[noon(1)], 5000)
        self.assertEqual(events[noon(2)], 7000)
        self.assertNotIn(noon(3), events)  # the day log's 3 August comes after the cutover
        self.assertEqual(events[utc(2026, 8, 2, 22)], 1200)  # 12 entries of 100 Wh
        self.assertNotIn(utc(2026, 8, 2, 21), events)
        self.assertEqual(sum(events.values()), 5000 + 7000 + 3 * 1200)

    def test_signs(self):
        """Feed-in is logged negative, the battery negative while charging."""
        hour = utc(2026, 9, 1, 10)
        self.col.minutes("minutes_egrid_feed", hour, hour + 3600, -600)
        self.col.minutes("minutes_ebat", hour, hour + 1800, -1200)  # charging
        self.col.minutes("minutes_ebat", hour + 1800, hour + 3600, 2400)  # discharging
        self.assertEqual(ie.energy_events(self.col.conn, {"egrid_feed": -1})[0], {hour: 600})
        self.assertEqual(ie.energy_events(self.col.conn, {"ebat": -1})[0], {hour: 600})
        self.assertEqual(ie.energy_events(self.col.conn, {"ebat": 1})[0], {hour: 1200})

    def test_winter_day_at_local_noon_and_placeholders_ignored(self):
        """A day in winter time lands at 11:00 UTC; the inverter's year-2000 entries count nowhere."""
        self.col.day("day_egrid_load", 2025, 1, 15, 8000)
        self.col.add("day_egrid_load", 946684799 - OFFSET, 123)  # 2000-01-01 23:59:59
        self.col.minutes("minutes_egrid_load", utc(2026, 9, 1, 0), utc(2026, 9, 1, 1), 1200)
        events, _ = ie.energy_events(self.col.conn, {"egrid_load": 1})
        self.assertEqual(events[utc(2025, 1, 15, 11)], 8000)
        self.assertEqual(sum(events.values()), 8000 + 1200)

    def test_solar_adds_both_inputs(self):
        hour = utc(2026, 9, 1, 10)
        self.col.minutes("minutes_ea", hour, hour + 3600, 1200)
        self.col.minutes("minutes_eb", hour, hour + 3600, 120)
        self.col.day("day_ea", 2026, 8, 30, 4000)
        self.col.day("day_eb", 2026, 8, 30, 50)
        events, _ = ie.energy_events(self.col.conn, {"ea": 1, "eb": 1})
        self.assertEqual(events[hour], 1320)
        self.assertEqual(events[utc(2026, 8, 30, 10)], 4050)


class RowsTest(unittest.TestCase):
    def test_rows_end_at_the_first_recorded_sum(self):
        """The anchor row then shows its whole hour from the log, each imported row its own
        energy, and the states continue the counter backwards."""
        h = lambda n: utc(2026, 11, 21, n)  # noqa: E731
        events = {h(6): 100.0, h(7): 0.0, h(8): 300.0, h(9): 50.0, h(10): 999.0}
        anchor = (h(9), 10_000.0, 20.0)  # Home Assistant's first row: state, sum (part of the hour)
        rows = ie.rows_before(events, anchor)
        self.assertEqual([r["start"] for r in rows], [datetime.fromtimestamp(h(n), timezone.utc).isoformat()
                                                      for n in (6, 7, 8)])
        sums = [r["sum"] for r in rows] + [anchor[2]]
        self.assertEqual([b - a for a, b in zip(sums, sums[1:])], [0.0, 300.0, 50.0])
        self.assertEqual([r["state"] for r in rows], [9650.0, 9650.0, 9950.0])

    def test_nothing_before_the_anchor(self):
        self.assertEqual(ie.rows_before({utc(2026, 11, 21, 9): 5.0}, (utc(2026, 11, 21, 9), 1.0, 0.0)), [])


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.col_path, self.ha_path, self.out = str(d / "c.sqlite"), str(d / "ha.db"), str(d / "out.json")
        col = Collector(self.col_path)
        start, end = utc(2026, 11, 20, 0), utc(2026, 11, 21, 12)
        for series, watts in (("egrid_load", 600), ("egrid_feed", -60), ("ea", 240), ("eb", 0), ("ebat", 120)):
            col.minutes(f"minutes_{series}", start, end, watts)
        col.conn.commit()
        col.conn.close()
        ha = sqlite3.connect(self.ha_path)
        ha.execute("CREATE TABLE statistics_meta (id INTEGER PRIMARY KEY, statistic_id TEXT)")
        ha.execute("CREATE TABLE statistics (metadata_id INTEGER, start_ts REAL, state REAL, sum REAL)")
        for i, statistic_id in enumerate(ie.TARGETS, start=1):
            ha.execute("INSERT INTO statistics_meta VALUES (?, ?)", (i, statistic_id))
            ha.execute("INSERT INTO statistics VALUES (?, ?, 1000, 0)", (i, utc(2026, 11, 21, 9)))
            ha.execute("INSERT INTO statistics VALUES (?, ?, 1100, 100)", (i, utc(2026, 11, 21, 10)))
        ha.commit()
        ha.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_plan_writes_rows_for_every_statistic(self):
        ie.plan(self.col_path, self.ha_path, self.out)
        with open(self.out) as f:
            result = json.load(f)
        self.assertEqual(set(result), set(ie.TARGETS))
        grid = result["sensor.rct_power_storage_grid_energy_consumption_total"]
        self.assertEqual(len(grid), 33)  # 20 Nov 00:00 to 21 Nov 08:00 UTC
        self.assertEqual(grid[-1]["sum"], -600.0)  # the anchor hour's 600 Wh from the log
        self.assertEqual(grid[-1]["sum"] - grid[-2]["sum"], 600.0)
        self.assertEqual(result["sensor.battery_at_rct_power_storage_battery_stored_energy"][-1]["sum"], 0.0)

    def test_planned_again_after_the_import_finds_nothing(self):
        ha = sqlite3.connect(self.ha_path)
        ha.execute("INSERT INTO statistics SELECT id, ?, 0, -5000 FROM statistics_meta", (utc(2026, 11, 19, 0),))
        ha.commit()
        ha.close()
        ie.plan(self.col_path, self.ha_path, self.out)
        with open(self.out) as f:
            self.assertEqual(set(map(len, json.load(f).values())), {0})

    def test_refuses_when_the_first_rows_hour_is_not_logged_whole(self):
        col = sqlite3.connect(self.col_path)
        col.execute("DELETE FROM log_record WHERE series = 'logger.minutes_ea_log_ts' AND utc_ts = ?",
                    (utc(2026, 11, 21, 9, 30),))
        col.commit()
        col.close()
        with self.assertRaises(SystemExit):
            ie.plan(self.col_path, self.ha_path, self.out)

    def test_refuses_without_a_recorded_row(self):
        ha = sqlite3.connect(self.ha_path)
        ha.execute("DELETE FROM statistics WHERE metadata_id = 2")
        ha.commit()
        ha.close()
        with self.assertRaises(SystemExit):
            ie.plan(self.col_path, self.ha_path, self.out)


if __name__ == "__main__":
    unittest.main()
