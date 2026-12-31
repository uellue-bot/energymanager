"""Tests for governor/saving.py (spec heat-pump-governor, change money-saving-governor): the
plan's hour is carried out and nothing else (E38), the limits at the write (E39), no plan
(E40), carrying on by itself (E41), the dry run (E42), the write budget (E36) and a failed
write (E34). Stubs stand in for Home Assistant and the shadow service's record. Needs numpy
(governor.py imports it): skipped without, as the other governor tests."""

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
if HAVE_NUMPY:
    sys.path.insert(0, str(ROOT / "governor"))
    import governor as g
    import saving
    import writer

UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Berlin")
T0 = dt.datetime(2026, 12, 29, 10, 0, tzinfo=UTC)  # 11:00 local
MARGIN = 2.9


def curve(t):
    return min(37.0, max(25.0, 37.0 + (25.0 - 37.0) * (t + 6.0) / 16.0))


class StubHA:
    def __init__(self, selection="Money-saving governor", heating="off", shift="0.0", outdoor="6.0",
                 changed=T0 - dt.timedelta(days=1)):
        self.states = {saving.SELECTOR: {"state": selection}, saving.OUTDOOR: {"state": outdoor},
                       writer.SHIFT: {"state": shift}, saving.ALIVE: {"state": "unknown"},
                       writer.HEATING: {"state": heating, "last_changed": changed.isoformat()}}
        self.calls, self.notes, self.alive, self.fail = [], [], [], False

    def state(self, entity):
        return self.states[entity]

    def call(self, domain, service, data):
        if domain == "notify":
            self.notes.append(data["message"])
            return
        if domain == "input_datetime":
            self.alive.append(data["timestamp"])
            return
        if self.fail:
            raise OSError("Onecta refuses")
        self.calls.append((service, data.get("value", data.get("hvac_mode"))))
        if "value" in data:
            self.states[data["entity_id"]] = {"state": str(float(data["value"]))}
        else:
            self.states[data["entity_id"]] = {"state": data["hvac_mode"], "last_changed": self.clock().isoformat()}


def a_plan(made_at, steps, floor_c=20.0, start=None):
    """steps: (on, shift) per hour from start, by default the hour made_at lies in."""
    start = start or made_at.replace(minute=0, second=0, microsecond=0)
    return (saving.iso(start), saving.iso(made_at), None, json.dumps({
        "steps": [{"start": saving.iso(start + dt.timedelta(hours=h)), "on": on, "shift_k": shift}
                  for h, (on, shift) in enumerate(steps)],
        "estimate": {} if floor_c is None else {"floor_c": floor_c}}))


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class TestSaving(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.record = g.Record(str(Path(self.dir.name) / "governor.sqlite"), TZ)
        self.plans = str(Path(self.dir.name) / "shadow.sqlite")
        conn = sqlite3.connect(self.plans)
        conn.execute("CREATE TABLE plan (start TEXT PRIMARY KEY, made_at TEXT NOT NULL, missing TEXT, payload TEXT)")
        conn.commit()
        conn.close()
        self.now = T0
        self.make()

    def make(self, dry_run=False, **ha):
        self.ha = StubHA(**ha)
        self.ha.clock = lambda: self.now
        self.saver = saving.Saver(self.ha, self.record, lambda: sqlite3.connect(self.plans), TZ, curve, MARGIN,
                                  dry_run=dry_run, sleep=lambda s: None, clock=lambda: 0.0)

    def tearDown(self):
        self.record.conn.close()
        self.dir.cleanup()

    def put(self, *plan):
        conn = sqlite3.connect(self.plans)
        conn.execute("INSERT OR REPLACE INTO plan VALUES (?, ?, ?, ?)", plan)
        conn.commit()
        conn.close()

    def run_minutes(self, start, minutes):
        for m in range(minutes):
            self.now = start + dt.timedelta(minutes=m)
            self.saver.tick(self.now)

    def events(self, kind):
        return [json.loads(d) for (d,) in self.record.conn.execute("SELECT detail FROM event WHERE kind = ?", (kind,))]

    def hours(self):
        return self.record.conn.execute("SELECT plan_on, plan_shift, shift, floor_c, limited, dry_run FROM hour").fetchall()

    # --- carrying out the plan ---

    def test_an_hour_with_heating_on(self):  # E38
        self.make(heating="heat", shift="0.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (1, 2.0)]))
        self.run_minutes(T0, 30)
        self.assertEqual(self.ha.calls, [("set_value", 2)])
        self.assertEqual(self.hours(), [(1, 2.0, 2, None, None, 0)])
        self.assertEqual(len(self.ha.alive), 30)

    def before(self, start, steps, **kw):
        """Store a plan for the hours from start, made 10 minutes before it."""
        self.put(*a_plan(start - dt.timedelta(minutes=10), steps, start=start, **kw))

    def test_each_step_begins_on_the_full_hour_from_the_plan_made_for_it(self):  # principal, 2026-12-31
        hour = lambda n: T0 + dt.timedelta(hours=n)            # T0: 11:00 local
        self.make(heating="heat", shift="-1.0")
        self.before(hour(-1), [(1, -1.0), (1, 0.0), (0, 0.0)])  # made at 09:50 for 10:00: 11:00 would be 0
        self.run_minutes(hour(0) - dt.timedelta(minutes=15), 5)
        self.before(hour(0), [(1, -1.0), (1, 0.0)])            # made at 10:50: 11:00 stays -1
        self.run_minutes(hour(0) - dt.timedelta(minutes=10), 55)
        self.assertEqual(self.ha.calls, [])                    # the new plan does not count before its hour, the old step never did
        self.before(hour(1), [(1, 2.0), (0, 0.0)])             # made at 11:50 for 12:00
        self.run_minutes(hour(0) + dt.timedelta(minutes=45), 15)
        self.assertEqual(self.ha.calls, [])
        self.run_minutes(hour(1), 2)
        self.assertEqual(self.ha.calls, [("set_value", 2)])   # one write, on the full hour
        self.assertEqual([r[:3] for r in self.hours()], [(1, -1.0, -1), (1, -1.0, -1), (1, 2.0, 2)])
        self.assertEqual((self.events("saving cannot control"), len(self.ha.alive)), ([], 77))  # in control at every pass

    def test_a_plan_is_followed_for_three_hours_from_its_first_hour(self):  # principal, 2026-12-28; review of 2026-12-31
        hour = lambda n: T0 + dt.timedelta(hours=n)
        self.make(heating="heat", shift="0.0")
        self.before(hour(-3), [(1, 0.0), (1, 0.0), (1, 2.0), (1, 3.0)])  # the plans for the two hours after it are missing
        self.run_minutes(hour(-1), 50)
        self.before(hour(0), [(1, -2.0)])                       # made at 10:50
        self.run_minutes(hour(0) - dt.timedelta(minutes=10), 10)
        self.assertEqual(self.ha.calls, [("set_value", 2)])   # followed until the next plan's first hour
        self.assertEqual((self.events("saving cannot control"), len(self.ha.alive)), ([], 60))
        self.run_minutes(hour(0), 2)
        self.assertEqual(self.ha.calls, [("set_value", 2), ("set_value", -2)])

    def test_a_plans_fourth_hour_is_not_followed(self):
        self.make(heating="heat", shift="0.0")
        self.before(T0 - dt.timedelta(hours=3), [(1, 0.0), (1, 0.0), (1, 0.0), (1, 3.0)])
        self.run_minutes(T0 - dt.timedelta(minutes=1), 3)
        self.assertEqual((self.ha.calls, len(self.ha.alive)), ([], 1))
        self.assertEqual([e["kind"] for e in self.events("saving cannot control")], ["plan"])

    def test_without_the_hours_plan_the_plan_before_gives_the_step(self):
        hour = lambda n: T0 + dt.timedelta(hours=n)
        self.make(heating="heat", shift="-1.0")
        self.before(hour(-1), [(1, -1.0), (1, 0.0), (0, 0.0)])
        self.run_minutes(hour(0) - dt.timedelta(minutes=5), 10)  # no plan for 11:00: the older plan's step, at once
        self.assertEqual(self.ha.calls, [("set_value", 0)])
        self.before(hour(0), [(1, 1.0), (1, 1.0)])             # the hour's plan comes late, at 11:07
        self.run_minutes(hour(0) + dt.timedelta(minutes=7), 3)
        self.assertEqual(self.ha.calls, [("set_value", 0), ("set_value", 1)])
        self.run_minutes(hour(1), 2)                           # 12:00: no newer plan, the same plan's next step
        self.assertEqual(self.ha.calls, [("set_value", 0), ("set_value", 1)])

    def test_a_plan_for_the_next_hour_gives_no_step_for_this_one(self):
        self.make(heating="heat", shift="0.0")
        self.before(T0 + dt.timedelta(hours=1), [(1, 2.0), (1, 2.0)])  # the only plan: for 12:00
        self.run_minutes(T0 + dt.timedelta(minutes=52), 5)
        self.assertEqual(self.ha.calls, [])
        self.assertEqual([e["kind"] for e in self.events("saving cannot control")], ["plan"])
        self.run_minutes(T0 + dt.timedelta(hours=1), 2)
        self.assertEqual(self.ha.calls, [("set_value", 2)])

    def test_a_failed_write_is_tried_again_with_the_hour_then(self):
        self.make(heating="heat", shift="0.0")
        self.before(T0 - dt.timedelta(hours=1), [(1, 2.0), (1, -3.0)])
        self.ha.fail = True
        self.run_minutes(T0 - dt.timedelta(minutes=39), 5)     # 10:21: the write of +2 fails
        self.ha.fail = False
        self.run_minutes(T0, 5)                                # tried again at 11:00, with the step for 11:00
        self.assertEqual(self.ha.calls, [("set_value", -3)])

    def test_which_plan_and_step_count(self):
        conn = sqlite3.connect(self.plans)
        hour = lambda n: T0 + dt.timedelta(hours=n)
        self.assertIsNone(saving.newest_plan(conn, T0))
        self.before(hour(-1), [(0, 0.0), (1, 1.0)])
        self.before(hour(0), [(1, 2.0), (1, 3.0)])
        self.before(hour(1), [(1, 4.0)])
        conn.execute("INSERT INTO plan VALUES (?, ?, 'no forecast', NULL)",  # an hour without a plan, stored late
                     (saving.iso(hour(2)), saving.iso(hour(2) + dt.timedelta(minutes=20))))
        conn.commit()
        shift = lambda now: (saving.step_at(saving.newest_plan(conn, now), now) or {}).get("shift_k")
        self.assertEqual(shift(hour(0) - dt.timedelta(seconds=1)), 0.0)
        self.assertEqual(shift(hour(0)), 2.0)
        self.assertEqual(shift(hour(0) + dt.timedelta(minutes=59)), 2.0)
        self.assertEqual(shift(hour(1)), 4.0)
        self.assertIsNone(shift(hour(2)))                      # the plan for 12:00 has no step for 13:00
        self.assertIsNone(saving.newest_plan(conn, hour(-2)))
        conn.close()

    def test_an_hour_with_heating_off_leaves_the_shift(self):
        self.make(heating="heat", shift="3.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 3.0), (0, -1.5)]))
        self.run_minutes(T0, 30)
        self.assertEqual(self.ha.calls, [("set_hvac_mode", "off")])

    def test_nothing_to_change_writes_nothing(self):
        self.make(heating="heat", shift="2.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 2.0), (1, 2.0)]))
        self.run_minutes(T0, 30)
        self.assertEqual(self.ha.calls, [])

    def test_the_newest_plan_counts_from_when_it_is_stored(self):
        self.make(heating="heat", shift="2.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 2.0), (1, 2.0)]))
        self.run_minutes(T0, 20)
        self.put(*a_plan(T0 + dt.timedelta(minutes=20), [(0, 0.0)]))
        self.run_minutes(T0 + dt.timedelta(minutes=20), 5)
        self.assertEqual(self.ha.calls, [("set_hvac_mode", "off")])

    def test_the_units_schedule_resets_the_shift(self):
        self.make(heating="heat", shift="3.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 3.0), (1, 3.0)]))
        self.run_minutes(T0, 5)
        self.ha.states[writer.SHIFT] = {"state": "0.0"}  # the unit's schedule
        self.run_minutes(T0 + dt.timedelta(minutes=5), 5)
        self.assertEqual(self.ha.calls, [("set_value", 3)])

    def test_anothers_change_is_written_back_at_most_every_15_minutes(self):
        self.make(heating="heat", shift="0.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 3.0), (1, 3.0)]))
        for m in range(40):
            self.now = T0 + dt.timedelta(minutes=m)
            self.ha.states[writer.SHIFT] = {"state": "0.0"}  # someone keeps setting it back
            self.saver.tick(self.now)
        self.assertEqual(self.ha.calls, [("set_value", 3)] * 3)  # at minutes 0, 15 and 30

    def test_not_selected_writes_nothing_and_gives_no_sign_of_life(self):
        self.make(selection="Unit's own control")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (1, 2.0)]))
        self.run_minutes(T0, 10)
        self.assertEqual((self.ha.calls, self.ha.alive, self.hours()), ([], [], []))

    # --- limits at the write ---

    def test_a_restart_lowers_the_shift_to_the_screeds_limit(self):  # E39
        # floor 20 °C, outdoor 6 °C: the curve is 28 °C; the plan asks for 31 °C; 20 + 10 - 2.9 = 27.1
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(0, 0.0), (1, 3.0)], floor_c=20.0))
        self.run_minutes(T0, 10)
        self.assertEqual(self.ha.calls, [("set_value", -1), ("set_hvac_mode", "heat")])
        (row,) = self.hours()
        self.assertEqual(row[:4], (1, 3.0, -1, 20.0))
        self.assertIn("screed's limit", row[4])

    def test_after_two_hours_the_plans_shift_is_written(self):  # E39
        self.before(T0, [(1, 3.0), (1, 3.0), (1, 3.0)])
        self.run_minutes(T0, 119)
        self.assertEqual(self.ha.calls, [("set_value", -1), ("set_hvac_mode", "heat")])
        self.run_minutes(T0 + dt.timedelta(minutes=119), 5)
        self.assertEqual(self.ha.calls[-1], ("set_value", 3))

    def test_a_restart_from_a_cold_floor_goes_ahead_and_is_recorded(self):  # principal, 2026-12-28, item 208
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(0, 0.0), (1, 3.0)], floor_c=17.0))
        self.run_minutes(T0, 5)
        # the limit allows 24.1 °C; the unit's lowest target is 25 °C: shift -3 at a curve of 28 °C
        self.assertEqual(self.ha.calls, [("set_value", -3), ("set_hvac_mode", "heat")])
        self.assertIn("not kept", self.hours()[0][4])

    def test_heating_switched_on_by_someone_else_is_limited_from_the_floor_before(self):
        self.make(heating="heat", shift="0.0", changed=T0 - dt.timedelta(minutes=50))
        self.put(*a_plan(T0 - dt.timedelta(minutes=100), [(0, 0.0)], floor_c=19.0))   # before the restart
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 5.0), (1, 5.0)], floor_c=23.0))  # after it
        self.run_minutes(T0, 5)
        self.assertEqual(self.ha.calls, [("set_value", -2)])  # 19 + 10 - 2.9 - 28 = -1.9

    # found by the review of 2026-12-28

    def test_heating_is_not_switched_on_while_the_shift_could_not_be_written(self):
        self.make(shift="5.0")  # off, with a shift far above the screed's limit
        self.before(T0, [(1, 3.0), (1, 3.0)])
        self.ha.fail = True
        self.run_minutes(T0 + dt.timedelta(minutes=20), 10)   # the shift's write fails at 11:20
        self.ha.fail = False
        self.run_minutes(T0 + dt.timedelta(minutes=60), 3)    # tried again at 12:00
        self.assertEqual(self.ha.calls, [("set_value", -1), ("set_hvac_mode", "heat")])

    def test_a_shift_above_the_screeds_limit_is_lowered_at_once(self):
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(0, 0.0), (1, 3.0)]))
        self.run_minutes(T0, 3)
        self.ha.states[writer.SHIFT] = {"state": "0.0"}  # the unit's schedule, or a person, right after
        self.run_minutes(T0 + dt.timedelta(minutes=3), 2)
        self.assertEqual(self.ha.calls, [("set_value", -1), ("set_hvac_mode", "heat"), ("set_value", -1)])

    def test_a_shift_that_keeps_coming_back_is_lowered_at_once_three_times_only(self):  # second review
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(0, 0.0), (1, 3.0)]))
        for m in range(40):
            self.now = T0 + dt.timedelta(minutes=m)
            if m:
                self.ha.states[writer.SHIFT] = {"state": "3.0"}  # falls back after each write
            self.saver.tick(self.now)
        shifts = [c for c in self.ha.calls if c[0] == "set_value"]
        # three at once (minutes 0, 1, 2), then every 15 minutes (17, 32)
        self.assertEqual(len(shifts), 5)

    def test_no_writes_while_the_sign_of_life_fails(self):  # second review
        self.make(heating="heat", shift="0.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (1, 2.0), (0, 0.0)]))
        real = self.ha.call
        self.ha.call = lambda d, s, data: (_ for _ in ()).throw(OSError("refused")) if d == "input_datetime" \
            else real(d, s, data)
        self.run_minutes(T0, 70)
        self.assertEqual(self.ha.calls, [("set_value", 2)])  # the pass in which it first failed
        self.ha.call = real
        self.run_minutes(T0 + dt.timedelta(minutes=70), 2)
        self.assertEqual(self.ha.calls, [("set_value", 2), ("set_hvac_mode", "off")])

    def test_without_the_helper_of_the_sign_of_life_nothing_is_written(self):
        self.make(heating="heat", shift="0.0")
        del self.ha.states[saving.ALIVE]
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (1, 2.0)]))
        self.run_minutes(T0, 3)
        self.assertEqual(self.ha.calls, [])
        self.assertEqual(self.events("saving cannot control")[0]["kind"], "inputs")

    def test_an_outdoor_reading_that_is_no_number(self):
        self.make(heating="heat", shift="0.0", outdoor="nan")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (1, 2.0)]))
        self.run_minutes(T0, 3)
        self.assertEqual(self.ha.calls, [])

    def test_an_old_off_does_not_hold_back_a_dry_runs_sign_of_life(self):
        self.record.write(T0 - dt.timedelta(days=60), writer.HEATING, "off", "done")
        self.make(dry_run=True)
        self.run_minutes(T0, 3)
        self.assertEqual(len(self.ha.alive), 3)

    def test_the_limit_follows_a_colder_hour_but_not_back(self):
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(0, 0.0), (1, 3.0), (1, 3.0)]))
        self.run_minutes(T0, 3)                               # 6 °C: the curve is 28, the cap -1
        self.ha.states[saving.OUTDOOR] = {"state": "2.0"}     # the curve is 31: 27.1 needs -4
        self.run_minutes(T0 + dt.timedelta(minutes=3), 3)
        self.ha.states[saving.OUTDOOR] = {"state": "6.0"}
        self.run_minutes(T0 + dt.timedelta(minutes=6), 20)
        self.assertEqual(self.ha.calls, [("set_value", -1), ("set_hvac_mode", "heat"), ("set_value", -4)])

    def test_heating_toggled_by_someone_is_a_restart(self):
        self.make(heating="heat", shift="0.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (1, 5.0), (1, 5.0)]))
        self.run_minutes(T0, 2)
        self.assertEqual(self.ha.calls, [("set_value", 5)])
        self.ha.states[writer.HEATING] = {"state": "off"}
        self.put(*a_plan(T0 + dt.timedelta(minutes=1), [(0, 0.0), (0, 0.0)]))  # the plan agrees for now
        self.run_minutes(T0 + dt.timedelta(minutes=2), 2)
        self.ha.states[writer.HEATING] = {"state": "heat"}   # someone switches it on again
        self.put(*a_plan(T0 + dt.timedelta(minutes=3), [(1, 5.0), (1, 5.0)], floor_c=20.0))
        self.run_minutes(T0 + dt.timedelta(minutes=4), 2)
        self.assertEqual(self.ha.calls[-1], ("set_value", -1))

    def test_a_spell_of_unavailable_is_no_restart(self):
        self.make(heating="heat", shift="5.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 5.0), (1, 5.0)]))
        self.run_minutes(T0, 2)
        self.ha.states[writer.HEATING] = {"state": "unavailable"}
        self.run_minutes(T0 + dt.timedelta(minutes=2), 3)
        self.ha.states[writer.HEATING] = {"state": "heat", "last_changed": self.now.isoformat()}
        self.run_minutes(T0 + dt.timedelta(minutes=5), 3)
        self.assertEqual(self.ha.calls, [])

    def started_after_a_deploy(self, states):
        """The governor starts 5 minutes after Home Assistant did (the entity's last change),
        with room heating on, a shift of 0 and a plan asking for +5; states is the record."""
        self.make(heating="heat", shift="0.0", changed=T0 - dt.timedelta(minutes=5))
        self.saver.history = lambda entity, since, now: {writer.HEATING: states}[entity]
        self.put(*a_plan(T0 - dt.timedelta(minutes=10), [(1, 5.0), (1, 5.0)]))
        self.run_minutes(T0, 2)
        return self.ha.calls

    def test_started_with_heating_on_for_long_the_screeds_limit_is_over(self):  # principal, 2026-12-31
        ago = lambda m: T0 - dt.timedelta(minutes=m)
        calls = self.started_after_a_deploy([(ago(540), "heat"), (ago(7), "unavailable"), (ago(5), "heat")])
        self.assertEqual(calls, [("set_value", 5)])
        self.assertEqual(self.hours(), [(1, 5.0, 5, None, None, 0)])

    def test_started_within_two_hours_of_a_restart_the_screeds_limit_holds(self):
        ago = lambda m: T0 - dt.timedelta(minutes=m)
        self.put(*a_plan(ago(100), [(0, 0.0)], floor_c=20.0))  # the floor before the restart
        calls = self.started_after_a_deploy([(ago(300), "off"), (ago(90), "heat"), (ago(7), "unavailable"),
                                             (ago(5), "heat")])
        self.assertEqual(calls, [("set_value", -1)])

    def test_started_without_a_usable_record_the_entitys_last_change_counts(self):
        for states in ([], [(T0 - dt.timedelta(minutes=30), "heat")]):  # nothing, or not reaching back 2 h
            with self.subTest(states=states):
                self.assertEqual(self.started_after_a_deploy(states), [("set_value", -1)])
        self.make(heating="heat", shift="0.0", changed=T0 - dt.timedelta(minutes=5))
        self.saver.history = lambda entity, since, now: 1 / 0
        self.run_minutes(T0, 2)
        self.assertEqual(self.ha.calls, [("set_value", -1)])
        whys = [e["why"] for e in self.events("saving restart time from the entity's last change")]
        self.assertEqual(whys, ["the recorded states do not reach back 2 h"] * 2 + ["ZeroDivisionError: division by zero"])

    def test_started_after_a_power_cut_the_screeds_limit_holds(self):  # review of 2026-12-31
        # the host and the unit were without power for hours: no "off" is recorded, nothing is
        ago = lambda m: T0 - dt.timedelta(minutes=m)
        self.put(*a_plan(ago(400), [(1, 0.0)], floor_c=20.0))
        calls = self.started_after_a_deploy([(ago(540), "heat"), (ago(300), saving.SILENT), (ago(6), "unavailable"),
                                             (ago(4), "heat")])
        self.assertEqual(calls, [("set_value", -1)])

    def test_when_room_heating_came_on_from_its_record(self):
        now = T0
        ago = lambda m: now - dt.timedelta(minutes=m)
        window = now - saving.RESTART_WINDOW
        for states, want in (
                ([(ago(540), "heat")], window),
                ([(ago(540), "heat"), (ago(60), "heat")], window),                              # the same state again
                ([(ago(540), "off"), (ago(50), "heat")], ago(50)),
                ([(ago(540), "heat"), (ago(100), "off"), (ago(50), "heat"), (ago(40), "off"), (ago(30), "heat")], ago(30)),
                ([(ago(540), "off"), (ago(200), "heat")], window),                              # on before the window
                ([(ago(540), "heat"), (ago(20), "unavailable"), (ago(10), "heat")], window),    # a short spell
                ([(ago(540), "heat"), (ago(60), "unavailable"), (ago(10), "heat")], ago(10)),   # a long one
                ([(ago(540), "unavailable"), (ago(110), "heat")], ago(110)),                    # long, from before the window
                ([(ago(540), "off"), (ago(60), "unavailable"), (ago(55), "heat")], ago(55)),
                ([(ago(540), "heat"), (ago(3), "off")], now),                                   # the "on" not yet recorded
                ([(ago(540), "heat"), (ago(3), "unavailable")], window),
                ([(ago(540), "heat"), (ago(30), "unknown")], now),
                # the spell counts from its first row, and an "off" within it counts
                ([(ago(540), "heat"), (ago(60), "unavailable"), (ago(50), "unknown"), (ago(40), "heat")], ago(40)),
                ([(ago(540), "heat"), (ago(60), "unknown"), (ago(58), "off"), (ago(56), "unknown"), (ago(50), "heat")], ago(50)),
                # not known to be on at the window's start: the first "on" is a restart
                ([(ago(125), "unavailable"), (ago(115), "heat")], ago(115)),
                ([(ago(540), ""), (ago(100), None), (ago(5), "heat")], ago(5)),
                ([(ago(540), "off"), (ago(100), "auto"), (ago(5), "heat")], ago(5)),
                ([(ago(540), "cool"), (ago(60), "heat_cool")], window),
                # the recorder silent: a power cut, Home Assistant down
                ([(ago(540), "heat"), (ago(300), saving.SILENT), (ago(4), "heat")], ago(4)),
                ([(ago(540), "heat"), (ago(300), saving.SILENT)], now),
                ([(ago(540), "heat"), (ago(20), saving.SILENT), (ago(10), "heat")], window),
                ([(ago(30), "heat")], None),
                ([], None)):
            with self.subTest(states=states):
                self.assertEqual(saving.on_since(states, now), want)

    def test_recorded_states_start_with_the_one_in_force(self):
        ha = sqlite3.connect(":memory:")
        ha.executescript("CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id TEXT);"
                         "CREATE TABLE states (metadata_id INTEGER, state TEXT, last_updated_ts REAL);"
                         "INSERT INTO states_meta VALUES (1, 'climate.altherma_leaving_water_temperature'), (2, 'sensor.other');")
        at = lambda m: (T0 + dt.timedelta(minutes=m))

        def record(states, silent=()):
            """The entity's states (minutes from T0, state); another entity reports every
            minute from 7 h before T0 to T0, but not strictly inside the silent spans."""
            ha.execute("DELETE FROM states")
            ha.executemany("INSERT INTO states VALUES (1, ?, ?)", [(s, at(m).timestamp()) for m, s in states])
            ha.executemany("INSERT INTO states VALUES (2, '7', ?)",
                           [(at(m).timestamp(),) for m in range(-420, 1) if not any(a < m < b for a, b in silent)])
            return saving.recorded(ha, writer.HEATING, at(-120), at(0))

        usual = [(-300, "off"), (-200, "heat"), (-60, "unavailable"), (-58, "heat")]
        self.assertEqual(record(usual), [(at(-200), "heat"), (at(-60), "unavailable"), (at(-58), "heat")])
        self.assertEqual(saving.recorded(ha, writer.HEATING, at(-400), at(0))[0], (at(-300), "off"))
        self.assertEqual(saving.on_since(record(usual), at(0)), at(-120))  # a deploy: 2 minutes unavailable
        # nothing recorded for 40 minutes: the "on" after it is a restart
        got = record(usual, silent=[(-100, -60)])
        self.assertEqual(got, [(at(-200), "heat"), (at(-100), saving.SILENT), (at(-60), "unavailable"), (at(-58), "heat")])
        self.assertEqual(saving.on_since(got, at(0)), at(-58))
        # a silence that began before the window (review of 2026-12-31)
        got = record([(-200, "heat"), (-106, "heat")], silent=[(-130, -106)])
        self.assertEqual(got, [(at(-200), "heat"), (at(-130), saving.SILENT), (at(-106), "heat")])
        self.assertEqual(saving.on_since(got, at(0)), at(-106))
        # 14 minutes of silence and 14 unavailable add up
        got = record([(-200, "heat"), (-36, "unavailable"), (-22, "heat")], silent=[(-50, -36)])
        self.assertEqual(saving.on_since(got, at(0)), at(-22))
        # 10 minutes of silence alone are no off period
        self.assertEqual(saving.on_since(record([(-200, "heat"), (-40, "heat")], silent=[(-50, -40)]), at(0)), at(-120))
        # nothing recorded up to now
        self.assertEqual(saving.recorded(ha, writer.HEATING, at(-30), at(20))[-1], (at(0), saving.SILENT))
        got = record([(-200, "heat")], silent=[(-200, 1)])
        self.assertEqual(got, [(at(-200), "heat"), (at(-200), saving.SILENT)])
        self.assertEqual(saving.on_since(got, at(0)), at(0))
        ha.close()

    def test_a_dry_run_gives_no_sign_of_life_when_a_live_governor_left_heating_off(self):
        self.record.write(T0 - dt.timedelta(hours=1), writer.HEATING, "off", "done")
        self.make(dry_run=True)
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (1, 0.0)]))
        self.run_minutes(T0, 10)
        self.assertEqual((self.ha.calls, self.ha.alive), ([], []))  # Home Assistant's safe state switches it on
        self.ha.states[writer.HEATING] = {"state": "heat"}
        self.run_minutes(T0 + dt.timedelta(minutes=10), 3)
        self.assertEqual(len(self.ha.alive), 3)

    def test_an_unreadable_plan_record_is_recorded_not_raised(self):
        self.make(heating="heat")
        self.saver.plans = lambda: sqlite3.connect(str(Path(self.dir.name) / "none" / "x.sqlite"))
        self.run_minutes(T0, 3)
        self.assertEqual([e["kind"] for e in self.events("saving cannot control")], ["plan"])
        conn = sqlite3.connect(self.plans)
        conn.execute("INSERT INTO plan VALUES ('2026-12-29T10:00:00Z', '2026-12-29T09:20:00Z', NULL, '{\"steps\": 5}')")
        conn.commit()
        conn.close()
        self.saver.plans = lambda: sqlite3.connect(self.plans)
        self.saver.cause = None
        self.run_minutes(T0 + dt.timedelta(minutes=3), 2)
        self.assertEqual([e["kind"] for e in self.events("saving cannot control")], ["plan", "plan"])
        self.assertEqual(self.ha.calls, [])

    def test_a_failed_sign_of_life_is_recorded_and_notified_once(self):
        self.make(heating="heat", shift="0.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (1, 0.0)]))
        real = self.ha.call
        self.ha.call = lambda d, s, data: (_ for _ in ()).throw(OSError("no helper")) if d == "input_datetime" \
            else real(d, s, data)
        self.run_minutes(T0, 5)
        self.assertEqual(len(self.events("saving sign of life failed")), 1)
        self.assertEqual(len(self.ha.notes), 1)

    def test_no_floor_estimate_means_no_write(self):
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(0, 0.0), (1, 3.0)], floor_c=None))
        self.run_minutes(T0, 5)
        self.assertEqual(self.ha.calls, [])
        self.assertEqual(self.ha.alive, [])
        self.assertEqual(self.events("saving cannot control")[0]["kind"], "plan")

    def test_limit_shift(self):
        self.assertEqual(saving.limit_shift(12.0, 28.0), (12, 9, "shift +12 outside what the unit takes, +9 written"))
        self.assertEqual(saving.limit_shift(-3.4, 25.0)[:2], (-3, 0))   # at 10 °C outdoors the curve is the minimum
        self.assertEqual(saving.limit_shift(2.5, 28.0), (3, 3, None))
        self.assertEqual(saving.limit_shift(-2.5, 28.0), (-2, -2, None))
        self.assertEqual(saving.limit_shift(3.0, 28.0, cap=-1)[:2], (-1, -1))
        self.assertEqual(saving.restart_cap(20.0, 28.0, 2.9), -1)

    def test_the_shift_does_not_follow_the_outdoor_sensors_noise(self):
        self.make(heating="heat", shift="0.0", outdoor="8.0")   # curve 26.5: the lowest shift is -1
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, -3.0), (1, -3.0)]))
        for m, outdoor in enumerate(("8.0", "8.7", "8.0", "8.7", "8.0", "7.3", "8.7")):
            self.now = T0 + dt.timedelta(minutes=20 * m)
            self.ha.states[saving.OUTDOOR] = {"state": outdoor}
            self.put(*a_plan(self.now - dt.timedelta(minutes=40), [(1, -3.0), (1, -3.0)]))
            self.saver.tick(self.now)
        # -1 at 8.0 °C, kept at 8.7 °C (0 would be the bound) and back; -2 once 7.3 °C allows it
        self.assertEqual(self.ha.calls, [("set_value", -1), ("set_value", -2)])

    # --- without a plan, failures, carrying on ---

    def test_an_hour_without_a_new_plan_follows_the_last_one(self):  # principal, 2026-12-28, item 214
        self.make(heating="heat", shift="0.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=100), [(1, 0.0), (1, 0.0), (0, 0.0)]))
        self.run_minutes(T0, 5)
        self.assertEqual(self.ha.calls, [("set_hvac_mode", "off")])

    def test_no_plan_for_three_hours_stops_the_writes_and_a_new_plan_resumes_them(self):  # E40
        self.make(heating="heat", shift="0.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=181), [(1, 0.0), (1, 0.0), (1, 0.0), (0, 0.0)]))
        self.run_minutes(T0, 10)
        self.assertEqual((self.ha.calls, self.ha.alive), ([], []))
        self.assertEqual([e["kind"] for e in self.events("saving cannot control")], ["plan"])  # once, not each minute
        self.put(*a_plan(T0 + dt.timedelta(minutes=10), [(0, 0.0)]))
        self.run_minutes(T0 + dt.timedelta(minutes=10), 3)
        self.assertEqual(self.ha.calls, [("set_hvac_mode", "off")])
        self.assertEqual(self.events("saving carried on"), [{"after": "plan"}])
        self.assertEqual(len(self.ha.alive), 3)

    def test_a_failed_write_is_tried_again_at_the_next_full_hour(self):  # E34
        self.make(heating="heat", shift="0.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (1, 2.0), (1, 2.0)]))
        self.ha.fail = True
        self.run_minutes(T0 + dt.timedelta(minutes=5), 25)
        rows = self.record.conn.execute("SELECT result FROM write").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0][0].startswith("failed"))
        self.assertEqual((len(self.ha.notes), self.ha.alive), (1, []))
        self.ha.fail = False
        self.run_minutes(T0 + dt.timedelta(minutes=30), 30)
        self.assertEqual(self.ha.calls, [])                    # not before the next full hour
        self.run_minutes(T0 + dt.timedelta(minutes=60), 2)
        self.assertEqual(self.ha.calls, [("set_value", 2)])
        self.assertEqual(self.events("saving carried on"), [{"after": "write"}])

    def test_writes_that_keep_failing_notify_once(self):
        self.make(heating="heat", shift="0.0")
        self.before(T0, [(1, 2.0)] * 3)
        self.ha.fail = True
        self.run_minutes(T0, 150)
        self.assertEqual(self.record.conn.execute("SELECT count(*) FROM write").fetchone()[0], 3)  # 11:00, 12:00, 13:00
        self.assertEqual(len(self.ha.notes), 1)

    def test_the_41st_write_is_refused_until_the_next_day(self):  # E36
        self.make(heating="heat", shift="0.0")
        for i in range(writer.MAX_WRITES):
            self.record.write(T0 - dt.timedelta(minutes=i + 1), writer.SHIFT, 1.0, "done")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (1, 2.0)]))
        self.run_minutes(T0, 30)
        self.assertEqual((self.ha.calls, self.ha.alive, len(self.ha.notes)), ([], [], 1))
        self.assertEqual(self.events("saving cannot control")[0]["kind"], "budget")
        midnight = dt.datetime(2026, 12, 30, tzinfo=TZ).astimezone(UTC)
        self.put(*a_plan(midnight - dt.timedelta(minutes=40), [(1, 2.0), (1, 2.0)]))
        self.run_minutes(midnight, 2)
        self.assertEqual(self.ha.calls, [("set_value", 2)])

    def test_the_budget_counts_the_research_governors_writes_too(self):
        self.make(heating="heat", shift="0.0")
        gov = g.Governor(self.ha, self.record, TZ, curve, sleep=lambda s: None, clock=lambda: 0.0)
        gov.now = T0
        for _ in range(writer.MAX_WRITES):
            gov.writer.record(writer.SHIFT, 1.0, "done")   # the research governor's writes of today
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (1, 2.0)]))
        self.run_minutes(T0, 3)
        self.assertEqual(self.ha.calls, [])
        self.assertEqual(self.events("saving cannot control")[0]["kind"], "budget")

    def test_unreadable_inputs_give_no_sign_of_life_and_resume(self):  # E41, seen from the governor
        self.make(heating="heat", shift="0.0")
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (1, 2.0)]))
        self.ha.states[saving.OUTDOOR] = {"state": "unavailable"}
        self.run_minutes(T0, 5)
        self.assertEqual((self.ha.calls, self.ha.alive), ([], []))
        self.ha.states[saving.OUTDOOR] = {"state": "6.0"}
        self.run_minutes(T0 + dt.timedelta(minutes=5), 2)
        self.assertEqual(self.ha.calls, [("set_value", 2)])
        self.assertEqual(len(self.ha.alive), 2)

    def test_a_new_service_carries_on_at_the_plans_hour(self):  # E41
        self.make(heating="heat", shift="0.0")  # the safe state: on, shift 0
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(1, 0.0), (0, 0.0)]))
        self.run_minutes(T0, 2)
        self.assertEqual(self.ha.calls, [("set_hvac_mode", "off")])

    # --- dry run ---

    def test_a_dry_run_keeps_the_safe_state_away_even_without_a_plan(self):  # E42
        self.make(dry_run=True)
        self.run_minutes(T0, 10)  # no plan at all
        self.assertEqual((self.ha.calls, len(self.ha.alive)), ([], 10))

    def test_a_dry_run_changes_nothing_at_the_unit(self):  # E42
        self.make(dry_run=True)
        self.put(*a_plan(T0 - dt.timedelta(minutes=40), [(0, 0.0), (1, 3.0)]))
        self.run_minutes(T0, 30)
        self.assertEqual((self.ha.calls, len(self.ha.alive)), ([], 30))
        rows = self.record.conn.execute("SELECT entity, value, result FROM write").fetchall()
        self.assertEqual(rows, [(writer.SHIFT, "-1.0", "dry run"), (writer.HEATING, "heat", "dry run")])
        self.assertEqual(self.hours()[0][5], 1)

    def test_dry_run_switches_are_apart(self):
        for value, dry in ((None, True), ("", True), ("1", True), ("0", False)):
            env = {} if value is None else {"EM_MONEY_SAVING_DRY_RUN": value}
            self.assertEqual(g.dry_run_from(env | {"EM_GOVERNOR_DRY_RUN": "0"}, "EM_MONEY_SAVING_DRY_RUN"), dry)
        self.assertTrue(g.dry_run_from({"EM_MONEY_SAVING_DRY_RUN": "0"}))

    def test_the_same_names_as_the_governor(self):
        self.assertEqual((saving.SELECTOR, saving.SAVING, saving.OUTDOOR), (g.SELECTOR, g.SAVING, g.OUTDOOR))


if __name__ == "__main__":
    unittest.main()
