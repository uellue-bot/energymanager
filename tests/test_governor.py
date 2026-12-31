"""Tests for governor/governor.py (spec heat-pump-governor): the selector (E37), back to the
unit (E33), choosing a test (E32), holding it with the unit's schedule, someone else's change
stops it, failures stop it (E34). A stub stands in for Home Assistant. Needs numpy; the tests
of the choice need jax too: skipped without them, as in the repository's own test run (they run
in the shadow image)."""

import datetime as dt
import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
HAVE_NUMPY = importlib.util.find_spec("numpy") is not None
HAVE_JAX = HAVE_NUMPY and importlib.util.find_spec("jax") is not None
if HAVE_NUMPY:
    sys.path.insert(0, str(ROOT / "governor"))
    import numpy as np

    import governor as g
    import writer

UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Berlin")
DAY = dt.date(2026, 12, 21)
DAY_START = dt.datetime(2026, 12, 21, tzinfo=TZ).astimezone(UTC)


def curve(t):
    return min(37.0, max(25.0, 37.0 + (25.0 - 37.0) * (t + 6.0) / 16.0))


def at(hour, minute=0, day=DAY):
    return dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ).astimezone(UTC)


class StubHA:
    def __init__(self, selection="Research governor", selected_at=at(0, 0, DAY - dt.timedelta(days=2))):
        self.states = {g.SELECTOR: {"state": selection, "last_changed": selected_at.isoformat()},
                       g.SELECTED_AT: {"state": selected_at.astimezone(TZ).strftime("%Y-%m-%d %H:%M:%S")},
                       g.OUTDOOR: {"state": "10.0"}, writer.SHIFT: {"state": "-2.0"},
                       writer.HEATING: {"state": "heat"}}
        self.calls, self.notes = [], []

    def state(self, entity):
        return self.states[entity]

    def call(self, domain, service, data):
        if domain == "notify":
            self.notes.append(data["message"])
            return
        self.calls.append((service, data.get("value", data.get("hvac_mode"))))
        key = "value" if "value" in data else "hvac_mode"
        self.states[data["entity_id"]] = {"state": str(float(data[key])) if key == "value" else data[key]}

    def select(self, value, when):
        """As the person and Home Assistant's automations do it (governor.yaml)."""
        self.states[g.SELECTOR] = {"state": value, "last_changed": when.isoformat()}
        if value == g.RESEARCH:
            self.states[g.SELECTED_AT] = {"state": when.astimezone(TZ).strftime("%Y-%m-%d %H:%M:%S")}

    def restart(self, when):
        """Home Assistant restarted: the selector's last_changed moves, the stamp stays."""
        self.states[g.SELECTOR] = dict(self.states[g.SELECTOR], last_changed=when.isoformat())


def a_test(lw=30.0, off_h=0, ramp=None):
    steps = []
    for h in range(24):
        on = int(h >= off_h)
        target = None if not on else (ramp if ramp and h == off_h else lw)
        steps.append({"start": g.iso(DAY_START + dt.timedelta(hours=h)), "on": on, "leaving_water_c": target})
    return {"day": DAY, "leaving_water_c": lw, "off_h": off_h, "forecast_mean_c": 10.0, "steps": steps,
            "predicted": {}}


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class TestGovernor(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.record = g.Record(str(Path(self.dir.name) / "governor.sqlite"), TZ)
        self.ha = StubHA()
        self.gov = g.Governor(self.ha, self.record, TZ, curve, sleep=lambda s: None, clock=lambda: 0.0)

    def tearDown(self):
        self.record.conn.close()
        self.dir.cleanup()

    def put(self, test, dry_run=False):
        self.record.add_test(test["day"], at(18, 30, DAY - dt.timedelta(days=1)), test, dry_run)

    def run_minutes(self, start, minutes, choose=lambda now, days: (None, "stub")):
        for m in range(minutes):
            self.gov.tick(start + dt.timedelta(minutes=m), choose)

    def events(self, kind):
        return [json.loads(r[0]) for r in self.record.conn.execute("SELECT detail FROM event WHERE kind = ?", (kind,))]

    def test_holds_the_point_from_midnight(self):  # E32
        self.put(a_test(30.0))
        self.run_minutes(at(0, 0), 3)
        self.assertEqual(self.ha.calls, [("set_value", 5)])  # 30 - curve(10 °C) = 5

    def test_unit_selected_writes_nothing(self):  # E37
        self.ha.select(g.UNIT, at(0, 0, DAY - dt.timedelta(days=2)))
        self.put(a_test(30.0, off_h=4))
        self.run_minutes(at(0, 0), 10)
        self.assertEqual(self.ha.calls, [])

    def test_off_window_and_ramp(self):
        self.put(a_test(32.0, off_h=4, ramp=29.0))
        self.run_minutes(at(0, 0), 2)
        self.assertEqual(self.ha.calls, [("set_hvac_mode", "off")])
        self.run_minutes(at(4, 0), 2)
        self.assertEqual(self.ha.calls[1:], [("set_value", 4), ("set_hvac_mode", "heat")])  # 29 - 25, then on
        self.run_minutes(at(5, 0), 2)
        self.assertEqual(self.ha.calls[3:], [("set_value", 7)])  # the point after the ramp hour

    def test_a_changed_shift_is_written_back(self):  # design decision 6, principal 2026-12-21
        self.put(a_test(30.0))
        self.run_minutes(at(12, 0), 1)
        self.ha.states[writer.SHIFT] = {"state": "1.0"}  # as the unit did at 16:40 on 2026-12-21
        self.run_minutes(at(13, 0), 3)
        self.assertEqual(self.ha.calls, [("set_value", 5), ("set_value", 5)])
        self.assertEqual(self.events("stopped"), [])
        self.assertEqual(len(self.events("overwritten")), 1)

    def test_written_back_at_most_every_15_minutes(self):
        self.put(a_test(30.0))
        self.run_minutes(at(12, 0), 1)
        for m in range(30):  # changed again every minute
            self.ha.states[writer.SHIFT] = {"state": "1.0"}
            self.run_minutes(at(13, 0) + dt.timedelta(minutes=m), 1)
        self.assertEqual(self.ha.calls, [("set_value", 5)] * 3)  # 13:00, 13:15 and the first
        self.assertEqual(self.events("stopped"), [])

    def test_a_change_at_15_written_back_once(self):
        self.put(a_test(30.0))
        self.run_minutes(at(12, 0), 1)
        self.ha.states[writer.SHIFT] = {"state": "1.0"}  # the unit or someone, outside a schedule step
        self.run_minutes(at(15, 1), 40)
        self.assertEqual(self.ha.calls, [("set_value", 5), ("set_value", 5)])
        self.assertEqual(self.events("stopped"), [])
        self.assertEqual(len(self.events("overwritten")), 1)

    def test_heating_switched_on_in_the_window_is_switched_off_again(self):
        self.put(a_test(30.0, off_h=4))
        self.run_minutes(at(0, 0), 2)
        self.ha.states[writer.HEATING] = {"state": "heat"}  # someone, in the Onecta app
        self.run_minutes(at(1, 0), 2)
        self.assertEqual(self.ha.calls, [("set_hvac_mode", "off"), ("set_hvac_mode", "off")])
        self.assertEqual(self.events("stopped"), [])

    def test_back_to_the_unit(self):  # E33: the script runs in Home Assistant
        self.put(a_test(30.0))
        self.run_minutes(at(12, 0), 1)
        self.ha.select(g.UNIT, at(14, 0))
        self.ha.states[writer.SHIFT] = {"state": "0.0"}
        self.run_minutes(at(14, 0), 30)
        self.assertEqual(self.ha.calls, [("set_value", 5)])
        self.assertEqual(self.events("cut short"), [{"by": "selection: Unit's own control"}])

    def test_stopped_until_selected_again(self):  # E34
        self.put(a_test(30.0))
        self.run_minutes(at(11, 59), 1)
        self.ha.states[g.OUTDOOR] = {"state": "unavailable"}
        self.run_minutes(at(12, 0), 50)
        self.assertEqual(self.events("stopped"), [])  # under an hour: it waits
        self.run_minutes(at(12, 50), 15)
        self.assertEqual(len(self.events("stopped")), 1)
        self.ha.states[g.OUTDOOR] = {"state": "6.0"}  # needs shift 2 from now on
        self.run_minutes(at(13, 30), 5)
        self.assertEqual(self.ha.calls, [("set_value", 5)])
        self.ha.select(g.RESEARCH, at(13, 40))
        self.run_minutes(at(13, 40), 31)
        self.assertEqual(self.ha.calls, [("set_value", 5), ("set_value", 2)])

    def test_41st_write_stops(self):  # E36
        self.put(a_test(30.0))
        for _ in range(40):
            self.record.write(at(1, 0), writer.SHIFT, 5.0, "done")
        self.ha.states[writer.SHIFT] = {"state": "5.0"}
        self.ha.states[g.OUTDOOR] = {"state": "6.0"}  # needs shift 2
        self.run_minutes(at(12, 0), 40)
        self.assertEqual(self.ha.calls, [])
        self.assertEqual(len(self.events("stopped")), 1)

    def test_dry_run_holds_without_calls(self):
        self.gov = g.Governor(self.ha, self.record, TZ, curve, dry_run=True, sleep=lambda s: None, clock=lambda: 0.0)
        self.put(a_test(30.0, off_h=3), dry_run=True)
        self.run_minutes(at(0, 0), 2)
        self.run_minutes(at(3, 0), 2)
        self.assertEqual(self.ha.calls, [])
        rows = self.record.conn.execute("SELECT entity, value, result FROM write").fetchall()
        self.assertEqual(rows, [(writer.HEATING, "off", "dry run"), (writer.SHIFT, "5.0", "dry run"),
                                (writer.HEATING, "heat", "dry run")])
        self.assertEqual(self.events("stopped"), [])

    def test_research_governor_writes_nothing_while_the_saving_governor_is_selected(self):
        self.ha.select(g.SAVING, at(9, 0))
        self.put(a_test(30.0))
        self.run_minutes(at(9, 0), 5)
        self.assertEqual(self.ha.calls, [])
        self.assertEqual(self.ha.notes, [])
        self.assertEqual(self.record.last_selection(), g.SAVING)

    def test_tomorrows_test_is_dropped_when_the_selection_leaves_the_research_governor(self):  # review, 2026-12-28
        tomorrow = DAY + dt.timedelta(days=1)
        test = dict(a_test(30.0), day=tomorrow)
        self.record.add_test(tomorrow, at(8, 0), test, False)
        self.run_minutes(at(9, 0), 2, choose=lambda now, days: (test, None))
        self.ha.select(g.SAVING, at(9, 2))
        self.run_minutes(at(9, 2), 2)
        self.assertIsNone(self.record.test(tomorrow))

    def test_choice_recorded_and_announced(self):
        chosen = a_test(28.0, off_h=5)
        self.run_minutes(at(18, 29, DAY - dt.timedelta(days=1)), 3, choose=lambda now, days: (chosen, None))
        self.assertEqual(self.record.test(DAY)["off_h"], 5)
        self.assertEqual(len(self.ha.notes), 1)

    def test_no_test_recorded_once(self):
        calls = []
        self.run_minutes(at(18, 30, DAY - dt.timedelta(days=1)), 5,
                         choose=lambda now, days: calls.append(now) or (None, "forecast 2.0 °C"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.events("no test"), [{"reason": "forecast 2.0 °C"}])

    # --- choosing at once (design decision 15, principal 2026-12-19) -------------------------

    def test_chooses_at_start_and_again_at_1830(self):
        calls, chosen = [], a_test(28.0, off_h=5)
        choose = lambda now, days: calls.append(now) or (chosen, None)
        self.run_minutes(at(10, 0, DAY - dt.timedelta(days=1)), 3, choose=choose)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.record.test(DAY)["off_h"], 5)
        self.run_minutes(at(18, 29, DAY - dt.timedelta(days=1)), 3, choose=choose)
        self.assertEqual(len(calls), 2)  # once more with the evening's forecasts
        self.assertEqual(len(self.ha.notes), 1)  # the same test: announced once

    def test_newer_choice_replaces_and_is_announced(self):
        self.run_minutes(at(10, 0, DAY - dt.timedelta(days=1)), 1, choose=lambda now, days: (a_test(28.0), None))
        self.run_minutes(at(18, 30, DAY - dt.timedelta(days=1)), 1,
                         choose=lambda now, days: (a_test(32.0, off_h=3), None))
        self.assertEqual((self.record.test(DAY)["leaving_water_c"], self.record.test(DAY)["off_h"]), (32.0, 3))
        self.assertEqual(len(self.ha.notes), 2)

    def test_no_test_replaces_a_test(self):
        self.run_minutes(at(10, 0, DAY - dt.timedelta(days=1)), 1, choose=lambda now, days: (a_test(28.0), None))
        self.run_minutes(at(18, 30, DAY - dt.timedelta(days=1)), 1, choose=lambda now, days: (None, "forecast 2.0 °C"))
        self.assertIsNone(self.record.test(DAY))
        self.assertIn("after all", self.ha.notes[-1])

    def test_failed_choice_retried_after_10_min(self):
        calls = []

        def choose(now, days):
            calls.append(now)
            if len(calls) == 1:
                raise FileNotFoundError("forecast archive")
            return a_test(30.0), None
        self.run_minutes(at(10, 0, DAY - dt.timedelta(days=1)), 12, choose=choose)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1] - calls[0], g.CHOOSE_RETRY)
        self.assertEqual(self.events("no test"), [])
        self.assertEqual(len(self.events("choice failed")), 1)
        self.assertIsNotNone(self.record.test(DAY))

    def test_selection_chooses_again(self):
        calls = []
        choose = lambda now, days: calls.append(now) or (None, "stub")
        self.run_minutes(at(10, 0, DAY - dt.timedelta(days=1)), 1, choose=choose)
        self.ha.select(g.UNIT, at(11, 0, DAY - dt.timedelta(days=1)))
        self.run_minutes(at(11, 0, DAY - dt.timedelta(days=1)), 1, choose=choose)
        self.ha.select(g.RESEARCH, at(11, 5, DAY - dt.timedelta(days=1)))
        self.run_minutes(at(11, 5, DAY - dt.timedelta(days=1)), 3, choose=choose)
        self.assertEqual(len(calls), 2)

    # --- from the third review, 2026-12-19 ---------------------------------------------------

    def test_dry_run_choice_then_live_is_announced(self):
        dry = g.Governor(self.ha, self.record, TZ, curve, dry_run=True, sleep=lambda s: None, clock=lambda: 0.0)
        dry.tick(at(10, 0, DAY - dt.timedelta(days=1)), lambda now, days: (a_test(30.0, off_h=4), None))
        self.run_minutes(at(10, 5, DAY - dt.timedelta(days=1)), 1, choose=lambda now, days: (a_test(30.0, off_h=4), None))
        self.assertEqual(len(self.ha.notes), 2)
        self.assertFalse(self.record.test(DAY)["dry_run"])

    def test_live_test_left_heating_off_then_dry_run_stops(self):
        self.put(a_test(30.0, off_h=4))
        self.run_minutes(at(0, 0), 1)
        self.assertEqual(self.ha.calls, [("set_hvac_mode", "off")])
        self.gov = g.Governor(self.ha, self.record, TZ, curve, dry_run=True, sleep=lambda s: None, clock=lambda: 0.0)
        self.run_minutes(at(2, 0), 3)
        self.assertEqual(len(self.events("stopped")), 1)
        self.assertEqual(self.ha.calls, [("set_hvac_mode", "off")])

    def test_midnight_switch_before_the_choice(self):
        self.put(a_test(30.0, off_h=4))
        order = []
        self.run_minutes(at(0, 0), 1, choose=lambda now, days: order.append(len(self.ha.calls)) or (None, "stub"))
        self.assertEqual(order, [1])  # the off switch was made before the choice ran

    # --- missing inputs (principal, 2026-12-20) ----------------------------------------------

    def test_outage_the_evening_before_a_test_does_not_stop(self):
        # the test of DAY chosen (and the selection seen) before the outage on the day before
        self.run_minutes(at(21, 59, DAY - dt.timedelta(days=1)), 1, choose=lambda now, days: (a_test(30.0, off_h=4), None))
        self.ha.states[g.OUTDOOR] = {"state": "unavailable"}
        self.run_minutes(at(22, 0, DAY - dt.timedelta(days=1)), 120)  # until 00:00 of DAY
        self.assertEqual(self.events("stopped"), [])
        self.ha.states[g.OUTDOOR] = {"state": "10.0"}
        self.run_minutes(at(0, 0), 2)
        self.assertEqual(self.ha.calls, [("set_hvac_mode", "off")])

    def test_outage_into_a_test_day_counts_from_midnight(self):
        # the test of DAY chosen (and the selection seen) before the outage
        self.run_minutes(at(22, 59, DAY - dt.timedelta(days=1)), 1, choose=lambda now, days: (a_test(30.0), None))
        self.ha.states[g.OUTDOOR] = {"state": "unavailable"}
        self.run_minutes(at(23, 0, DAY - dt.timedelta(days=1)), 60 + 50)  # to 00:50 of DAY
        self.assertEqual(self.events("stopped"), [])
        self.run_minutes(at(0, 50), 15)
        self.assertEqual(len(self.events("stopped")), 1)

    def test_restart_during_an_outage_still_stops_after_an_hour(self):
        self.put(a_test(30.0))
        self.run_minutes(at(11, 59), 1)
        self.ha.states[g.OUTDOOR] = {"state": "unavailable"}
        self.gov = g.Governor(self.ha, self.record, TZ, curve, sleep=lambda s: None, clock=lambda: 0.0)
        self.run_minutes(at(12, 10), 65)
        self.assertEqual(len(self.events("stopped")), 1)

    def test_deselected_while_down_is_recorded_as_cut_short(self):
        self.put(a_test(30.0))
        self.run_minutes(at(11, 59), 1)
        self.ha.select(g.UNIT, at(12, 0))
        self.gov = g.Governor(self.ha, self.record, TZ, curve, sleep=lambda s: None, clock=lambda: 0.0)
        self.run_minutes(at(12, 5), 1)
        self.assertEqual(self.events("cut short"), [{"by": "selection: Unit's own control"}])

    def test_old_record_with_one_test_per_day_replaced_while_empty(self):
        path = str(Path(self.dir.name) / "old.sqlite")
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE test (day TEXT PRIMARY KEY, chosen_at TEXT NOT NULL, leaving_water_c REAL NOT NULL,"
                   " off_h INTEGER NOT NULL, forecast_mean_c REAL NOT NULL, plan TEXT NOT NULL, dry_run INTEGER NOT NULL)")
        db.commit()
        db.close()
        rec = g.Record(path, TZ)
        rec.add_test(DAY, at(10, 0), a_test(28.0), False)
        rec.add_test(DAY, at(18, 30), a_test(30.0), False)
        self.assertEqual(rec.test(DAY)["leaving_water_c"], 30.0)
        rec.conn.close()

    def test_finished_recorded(self):
        self.put(a_test(30.0))
        self.run_minutes(at(23, 59), 3)
        self.assertEqual(len(self.events("finished")), 1)

    # --- from the independent review, 2026-12-19 ---------------------------------------------

    def fail_writes(self):
        def call(domain, service, data):
            if domain == "notify":
                self.ha.notes.append(data["message"])
                return
            raise OSError("quota")
        self.ha.call = call

    def test_stop_holds_across_a_restart(self):  # M1
        self.put(a_test(30.0))
        real_call = self.ha.call
        self.fail_writes()
        self.run_minutes(at(12, 0), 2)
        self.assertEqual(len(self.events("stopped")), 1)
        self.ha.call = real_call
        self.gov = g.Governor(self.ha, self.record, TZ, curve, sleep=lambda s: None, clock=lambda: 0.0)
        self.run_minutes(at(12, 5), 60)
        self.assertEqual(self.ha.calls, [])

    def test_home_assistant_restart_is_no_new_selection(self):  # M2
        self.put(a_test(30.0))
        self.fail_writes()
        self.run_minutes(at(12, 0), 1)
        self.ha = StubHA()
        self.gov.ha = self.gov.writer.ha = self.ha
        self.ha.restart(at(15, 0))
        self.run_minutes(at(15, 0), 5)
        self.assertEqual(self.ha.calls, [])
        self.ha.select(g.RESEARCH, at(15, 10))
        self.run_minutes(at(15, 10), 1)
        self.assertEqual(self.ha.calls, [("set_value", 5)])
        self.assertEqual(len(self.events("resumed")), 1)

    def test_no_write_storm_in_the_first_hour(self):  # M3
        self.put(a_test(30.0))
        for m in range(60):
            self.ha.states[g.OUTDOOR] = {"state": "9.0" if m % 2 else "10.0"}
            self.gov.tick(at(0, 0) + dt.timedelta(minutes=m), lambda now, days: (None, "stub"))
        self.assertLessEqual(len(self.ha.calls), 2)
        self.assertEqual(self.events("stopped"), [])

    def test_dry_run_unless_exactly_zero(self):  # M5
        for value, dry in ((None, True), ("1", True), ("true", True), (" 1", True), ("0", False), (" 0 ", False)):
            env = {} if value is None else {"EM_GOVERNOR_DRY_RUN": value}
            self.assertEqual(g.dry_run_from(env), dry, value)

    def test_other_value_within_the_schedule_window_written_over(self):  # S1, principal 2026-12-21
        self.put(a_test(30.0))
        self.run_minutes(at(0, 0), 1)
        self.ha.states[writer.SHIFT] = {"state": "-3.0"}  # neither the 00:00 step's 0 nor the governor's 5
        self.run_minutes(at(0, 5), 2)
        self.assertEqual(self.ha.calls, [("set_value", 5), ("set_value", 5)])
        self.assertEqual(self.events("stopped"), [])
        self.assertEqual(self.events("overwritten"), [])  # the window's write, not a write-back

    def test_deselected_just_before_a_write(self):  # S2
        self.put(a_test(30.0))
        state = self.ha.state

        def flip(entity):  # the person taps Back between the governor's read and its write
            s = state(entity)
            if entity == g.OUTDOOR:
                self.ha.states[g.SELECTOR] = {"state": g.UNIT, "last_changed": at(12, 0).isoformat()}
            return s
        self.ha.state = flip
        self.run_minutes(at(12, 0), 1)
        self.assertEqual(self.ha.calls, [])
        self.assertEqual(self.events("stopped"), [])

    def test_reselected_after_an_intervention_resumes(self):  # S5
        self.put(a_test(30.0))
        self.run_minutes(at(12, 0), 1)
        self.gov.stop("a stop for any reason")
        self.ha.states[writer.SHIFT] = {"state": "0.0"}  # "back to the unit"
        self.run_minutes(at(13, 0), 1)
        self.assertEqual(len(self.events("stopped")), 1)
        self.ha.select(g.RESEARCH, at(13, 30))
        self.run_minutes(at(13, 30), 5)
        self.assertEqual(self.ha.calls, [("set_value", 5), ("set_value", 5)])
        self.assertEqual(len(self.events("stopped")), 1)

    def test_stop_for_missing_input_ends_the_test(self):  # S6
        self.put(a_test(30.0))
        self.run_minutes(at(11, 59), 1)
        self.ha.states[g.OUTDOOR] = {"state": "unavailable"}
        self.run_minutes(at(12, 0), 65)
        self.run_minutes(at(0, 1, DAY + dt.timedelta(days=1)), 1)
        days = self.record.conn.execute("SELECT day, kind FROM event WHERE kind IN ('stopped', 'finished')").fetchall()
        self.assertEqual(days, [(DAY.isoformat(), "stopped")])

    def test_only_finished_live_tests_count(self):  # S7
        self.put(a_test(30.0), dry_run=True)
        self.record.event(at(0, 1, DAY + dt.timedelta(days=1)), "finished", None, DAY.isoformat())
        other = dict(a_test(28.0, off_h=4), day=DAY + dt.timedelta(days=1))
        self.put(other)
        self.assertEqual(self.record.test_days(), {})
        self.record.event(at(0, 1, DAY + dt.timedelta(days=2)), "finished", None, other["day"].isoformat())
        self.assertEqual(self.record.test_days(), {(28.0, True, 2): 1})  # forecast 10 °C: band 10-12

    def test_todays_live_test_counts_for_tomorrows_choice(self):  # principal, 2026-12-21
        self.put(a_test(30.0, off_h=6))
        seen = []
        self.run_minutes(at(12, 0), 1, choose=lambda now, days: (seen.append(days), (None, "stub"))[1])
        self.assertEqual(seen[0], {(30.0, True, 2): 1})

    def test_midnight_choice_counts_yesterday_and_today(self):
        self.put(a_test(30.0, off_h=6))
        self.run_minutes(at(0, 0), 1)  # the day starts: written to
        tomorrow = dict(a_test(28.0, off_h=4), day=DAY + dt.timedelta(days=1))
        self.record.add_test(tomorrow["day"], at(18, 30), tomorrow, False)
        seen = []
        self.run_minutes(at(0, 0, DAY + dt.timedelta(days=1)), 1,
                         choose=lambda now, days: (seen.append(days), (None, "stub"))[1])
        self.assertEqual(seen[0], {(30.0, True, 2): 1, (28.0, True, 2): 1})

    def test_stop_before_the_choice_does_not_exclude_it(self):
        self.record.event(at(18, 0, DAY - dt.timedelta(days=1)), "stopped", {"why": "test"}, None)
        self.put(a_test(30.0, off_h=6))  # chosen at 18:30, after the stop
        self.assertEqual(self.record.test_days(running=DAY), {(30.0, True, 2): 1})

    def test_running_day_not_counted_when_stopped_dry_or_finished(self):
        self.put(a_test(30.0, off_h=6))
        self.record.event(at(3, 0), "stopped", {"why": "test"}, DAY.isoformat())
        self.assertEqual(self.record.test_days(running=DAY), {})
        self.record.conn.execute("DELETE FROM event")
        self.record.event(at(0, 1, DAY + dt.timedelta(days=1)), "finished", None, DAY.isoformat())
        self.assertEqual(self.record.test_days(running=DAY), {(30.0, True, 2): 1})  # once, not twice
        other = dict(a_test(28.0), day=DAY + dt.timedelta(days=1))
        self.put(other, dry_run=True)
        self.assertEqual(self.record.test_days(running=other["day"]), {(30.0, True, 2): 1})

    def test_stop_says_heating_is_off(self):  # S3
        self.put(a_test(30.0, off_h=4))
        self.run_minutes(at(0, 0), 1)
        self.fail_writes()
        self.run_minutes(at(4, 0), 1)
        self.assertIn("Room heating is OFF", self.ha.notes[-1])

    # --- from the second review, 2026-12-19 --------------------------------------------------

    def test_window_ends_on_time_after_write_backs(self):  # never left off beyond the plan
        self.put(a_test(30.0, off_h=4))
        for m in range(4 * 60 + 5):
            if m and m < 4 * 60 and m % 10 == 0:
                self.ha.states[writer.HEATING] = {"state": "heat"}  # switched on again and again
            self.run_minutes(at(0, 0) + dt.timedelta(minutes=m), 1)
        offs = self.ha.calls.count(("set_hvac_mode", "off"))
        self.assertEqual(offs, 1 + 16)  # the window's start, then 00:10, 00:25 ... 03:55
        self.assertEqual(self.ha.calls[-1], ("set_hvac_mode", "heat"))
        self.assertEqual(self.ha.states[writer.HEATING]["state"], "heat")
        self.assertEqual(self.events("stopped"), [])

    def test_heating_switched_off_in_a_test_without_window_is_switched_on(self):
        self.put(a_test(30.0))
        self.run_minutes(at(11, 0), 1)
        self.ha.states[writer.HEATING] = {"state": "off"}
        self.run_minutes(at(12, 0), 3)
        self.assertEqual(self.ha.calls, [("set_value", 5), ("set_hvac_mode", "heat")])
        self.assertEqual(self.events("stopped"), [])

    def test_reselected_in_an_off_window_switches_off_once(self):
        self.put(a_test(30.0, off_h=4))
        self.run_minutes(at(0, 0), 1)
        self.ha.select(g.UNIT, at(1, 0))
        self.ha.states[writer.HEATING] = {"state": "heat"}  # the script switched it on
        self.run_minutes(at(1, 0), 2)
        self.ha.select(g.RESEARCH, at(1, 30))
        self.run_minutes(at(1, 30), 5)
        self.assertEqual(self.ha.calls, [("set_hvac_mode", "off"), ("set_hvac_mode", "off")])
        self.assertEqual(self.events("stopped"), [])

    def test_service_restart_holds_the_window(self):
        self.put(a_test(30.0, off_h=4))
        self.run_minutes(at(0, 0), 1)
        self.ha.states[writer.HEATING] = {"state": "heat"}  # someone, in the Onecta app
        self.gov = g.Governor(self.ha, self.record, TZ, curve, sleep=lambda s: None, clock=lambda: 0.0)
        self.run_minutes(at(1, 0), 2)
        self.assertEqual(self.ha.calls, [("set_hvac_mode", "off"), ("set_hvac_mode", "off")])
        self.assertEqual(self.events("stopped"), [])

    def test_selector_unreadable_before_a_write_stops(self):
        self.put(a_test(30.0))
        state, n = self.ha.state, [0]

        def flaky(entity):
            if entity == g.SELECTOR:
                n[0] += 1
                if n[0] == 2:  # the read just before the write
                    raise OSError("connection reset")
            return state(entity)
        self.ha.state = flaky
        self.run_minutes(at(12, 0), 1)
        self.assertEqual(self.ha.calls, [])
        self.assertEqual(len(self.events("stopped")), 1)

    def test_not_finished_without_writes(self):
        self.put(a_test(30.0))
        self.ha.select(g.UNIT, at(18, 0, DAY - dt.timedelta(days=1)))
        self.run_minutes(at(12, 0), 1)
        self.ha.select(g.RESEARCH, at(0, 0, DAY + dt.timedelta(days=1)))
        self.run_minutes(at(0, 1, DAY + dt.timedelta(days=1)), 1)
        self.assertEqual(self.events("finished"), [])

    def test_dry_run_test_not_held_live(self):
        self.put(a_test(30.0), dry_run=True)
        self.run_minutes(at(12, 0), 5)
        self.assertEqual(self.ha.calls, [])

    def test_schedule_matches_the_unit_model(self):
        if not HAVE_JAX:
            self.skipTest("jax not installed")
        sys.path.insert(0, str(ROOT / "tools" / "house_model"))
        import unit
        self.assertEqual(g.SCHEDULE, dict(unit.UNIT_SHIFTS))
        self.assertEqual(g.SCHEDULE_STEPS, tuple(g.SCHEDULE))


@unittest.skipUnless(HAVE_JAX, "jax not installed")
class TestChoose(unittest.TestCase):
    """choose() with the real unit model and costs, and a stand-in for the house model's run."""

    def setUp(self):
        sys.path.insert(0, str(ROOT / "shadow"))
        import shadow
        import plan
        self.shadow_mod, self.plan = shadow, plan
        self.floor_cool_k = 0.0  # how far the felt temperature is below the dining room's in hours off

    def fake(self, outdoor_c, dining_of):
        """A shadow whose prepare gives a constant forecast and whose evaluate gives each
        candidate's dining room from dining_of(on, shift)."""
        plan, real = self.plan, self.shadow_mod.Shadow.__new__(self.shadow_mod.Shadow)
        real.cfg = self.shadow_mod.config()
        outer = self

        class Planner:
            def evaluate(self, fc, state, on, shift):
                details = [{"dining": d, "felt": d - outer.floor_cool_k * (1 - o), "below_edge_h": 0,
                            "hp_kwh": np.ones(plan.HOURS)}
                           for o, d in ((o, dining_of(o, s)) for o, s in zip(on, shift))]
                return None, details

            def drive(self, fc, on, shift):
                return (on, shift)

            def _run(self, x, carry, drive):
                on, shift = drive
                t = np.repeat(np.clip(np.array([curve(v) for v in fc_outdoor]) + shift, 25, 37), 12)
                return None, None, None, t, None

        fc_outdoor = np.full(plan.HOURS, outdoor_c)
        fc = plan.Forecast(at(18, 0, DAY - dt.timedelta(days=1)), fc_outdoor, np.zeros(plan.HOURS),
                           np.zeros(plan.HOURS), np.zeros(plan.HOURS), np.full(plan.HOURS, 2.0))
        real.planner = Planner()
        real.prepare = lambda *a: (fc, plan.State(np.zeros(4), 0.0, 0.5), None, None, None)
        outer.fc = fc
        return real

    def test_mild_day_chooses_a_point(self):  # E32
        sh = self.fake(11.0, lambda on, shift: np.full(self.plan.HOURS, 20.0))
        test, why = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)), {}, TZ)
        self.assertIsNone(why)
        self.assertEqual((test["leaving_water_c"], test["off_h"]), (34.0, 6))  # first from 7 °C
        self.assertEqual(test["day"], DAY)
        self.assertEqual(len(test["steps"]), 24)

    def test_cold_day_no_test(self):
        sh = self.fake(2.0, lambda on, shift: np.full(self.plan.HOURS, 20.0))
        test, why = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)), {}, TZ)
        self.assertIsNone(test)
        self.assertIn("2.0", why)

    def test_too_cool_window_shortened_and_fewest_days_first(self):
        # the dining room drops 0.4 K per hour off and is back once on; the night edge is
        # 18.2 °C (19.2 - 1), so 4 h pass and 5 h do not
        def dining(on, shift):
            out, run = [], 0
            for o in on:
                run = run + 1 if o < 0.5 else 0
                out.append(20.0 - 0.4 * run)
            return np.array(out)
        sh = self.fake(8.0, dining)
        test, why = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)),
                             {(34.0, True, 1): 1, (30.0, True, 1): 2, (28.0, True, 1): 1}, TZ)
        self.assertEqual((test["leaving_water_c"], test["off_h"]), (32.0, 4))
        # with the floor cooling too, the felt temperature is 0.5 K lower in hours off: 3 h pass
        self.floor_cool_k = 0.5
        test, why = g.choose(self.fake(8.0, dining), (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)),
                             {(34.0, True, 1): 1, (30.0, True, 1): 2, (28.0, True, 1): 1}, TZ)
        self.assertEqual((test["leaving_water_c"], test["off_h"]), (32.0, 3))

    def test_too_warm_point_skipped(self):
        sh = self.fake(11.0, lambda on, shift: 20.0 + shift[-1] * 0 + (shift > 6) * 4.0)
        test, _ = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)),
                           {(30.0, True, 2): 5, (28.0, True, 2): 5, (30.0, False, 2): 5, (28.0, False, 2): 5}, TZ)
        self.assertNotIn(test["leaving_water_c"], (32.0, 34.0))

    def test_bands(self):  # design decision 16
        self.assertEqual([g.band(c) for c in (4.0, 6.99, 7.0, 9.99, 10.0, 12.0)], [0, 0, 1, 1, 2, 2])

    def test_day_at_4_5_c_qualifies(self):  # principal, 2026-12-21: defrosts below about 3 °C
        sh = self.fake(4.5, lambda on, shift: np.full(self.plan.HOURS, 20.0))
        test, why = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)), {}, TZ)
        self.assertIsNone(why)
        self.assertAlmostEqual(test["forecast_mean_c"], 4.5)

    def test_day_below_4_c_no_test(self):
        sh = self.fake(3.99, lambda on, shift: np.full(self.plan.HOURS, 20.0))
        test, why = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)), {}, TZ)
        self.assertIsNone(test)
        self.assertIn("outside 4..12", why)

    def test_days_of_another_band_do_not_count(self):
        sh = self.fake(5.0, lambda on, shift: np.full(self.plan.HOURS, 20.0))
        test, _ = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)),
                           {(30.0, True, 1): 3, (30.0, True, 2): 3}, TZ)
        self.assertEqual((test["leaving_water_c"], test["off_h"]), (30.0, 6))

    def test_34_c_first_from_7_c(self):  # principal, 2026-12-22
        for mean, first in ((6.5, 30.0), (8.9, 34.0), (10.1, 34.0)):
            sh = self.fake(mean, lambda on, shift: np.full(self.plan.HOURS, 20.0))
            test, _ = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)), {}, TZ)
            self.assertEqual(test["leaving_water_c"], first, mean)

    def test_window_points_before_those_without_then_31_and_33(self):  # principal, 2026-12-22
        sh = self.fake(5.0, lambda on, shift: np.full(self.plan.HOURS, 20.0))
        done = {}
        for expected in ((30.0, 6), (28.0, 6), (32.0, 6), (34.0, 6), (30.0, 0), (28.0, 0), (32.0, 0),
                         (31.0, 6), (33.0, 6)):
            test, _ = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)), done, TZ)
            self.assertEqual((test["leaving_water_c"], test["off_h"]), expected)
            done[(test["leaving_water_c"], test["off_h"] > 0, 0)] = 1

    def test_order_from_7_c(self):
        sh = self.fake(8.9, lambda on, shift: np.full(self.plan.HOURS, 20.0))
        done = {}
        for expected in ((34.0, 6), (30.0, 6), (28.0, 6), (32.0, 6), (30.0, 0), (28.0, 0), (32.0, 0),
                         (31.0, 6), (33.0, 6)):
            test, _ = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)), done, TZ)
            self.assertEqual((test["leaving_water_c"], test["off_h"]), expected)
            done[(test["leaving_water_c"], test["off_h"] > 0, 1)] = 1

    def test_34_c_too_warm_then_the_next(self):
        sh = self.fake(8.9, lambda on, shift: np.full(self.plan.HOURS, 23.5 if shift.max() >= 8 else 20.0))
        test, _ = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)), {}, TZ)
        self.assertEqual((test["leaving_water_c"], test["off_h"]), (30.0, 6))

    def test_after_34_c_the_next_point_in_the_band(self):
        sh = self.fake(11.4, lambda on, shift: np.full(self.plan.HOURS, 20.0))
        test, _ = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)),
                           {(34.0, True, 2): 1}, TZ)
        self.assertEqual((test["leaving_water_c"], test["off_h"]), (30.0, 6))

    def test_34_c_once_the_others_are_tested_in_the_band(self):
        sh = self.fake(5.0, lambda on, shift: np.full(self.plan.HOURS, 20.0))
        days = {(*p, 0): 1 for p in g.POINTS if p != (34.0, True)}
        test, _ = g.choose(sh, (None, None, None), at(18, 30, DAY - dt.timedelta(days=1)), days, TZ)
        self.assertEqual((test["leaving_water_c"], test["off_h"]), (34.0, 6))
        self.assertTrue(all(s["leaving_water_c"] in (None, 34.0) for s in test["steps"]))


if __name__ == "__main__":
    unittest.main()
