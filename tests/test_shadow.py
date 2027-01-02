"""Tests for shadow/shadow.py (spec room-heating-shadow: a plan every hour, a missing input
gives no plan (E2), every plan is kept, the last 24 hours (E16)). Small synthetic SQLite stores;
skipped where the modelling stack (jax) is not installed, as in the repository's own test run."""

import datetime as dt
import importlib.util
import json
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HAVE_JAX = importlib.util.find_spec("jax") is not None and importlib.util.find_spec("numpy") is not None

if HAVE_JAX:
    sys.path.insert(0, str(ROOT / "shadow"))
    import numpy as np

    import shadow  # puts tools/house_model and archive on the path

    import house
    import plan
    import unit

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 10, 6, 20, tzinfo=UTC)
START = dt.datetime(2026, 12, 10, 6, tzinfo=UTC)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def archive(temps=True, headroom_age_h=0.3, quarters=4):
    """A forecast archive with one Open-Meteo fetch and one headroom forecast."""
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE fetch (service TEXT, fetched_at TEXT, http_status INT, body TEXT)")
    db.execute("CREATE TABLE headroom_forecast (made_at TEXT, step_start TEXT, pv_kwh REAL)")
    hours = [START + dt.timedelta(hours=h) for h in range(-24, 60)]
    if temps:
        body = {"hourly": {"time": [h.strftime("%Y-%m-%dT%H:%M") for h in hours], "temperature_2m": [3.0] * len(hours)}}
        db.execute("INSERT INTO fetch VALUES ('open-meteo', ?, 200, ?)", (iso(NOW - dt.timedelta(minutes=30)), json.dumps(body)))
    made = iso(NOW - dt.timedelta(hours=headroom_age_h))
    for h in range(48):
        for q in range(quarters if h == 10 else 4):
            step = START + dt.timedelta(hours=h, minutes=15 * q)
            db.execute("INSERT INTO headroom_forecast VALUES (?, ?, 0.1)", (made, iso(step)))
    return db


def collector(soc_age_min=5):
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE state (read_at TEXT, object TEXT, value REAL)")
    db.execute("INSERT INTO state VALUES (?, 'battery.soc', 0.4)", (iso(START - dt.timedelta(minutes=soc_age_min)),))
    db.execute("INSERT INTO state VALUES (?, 'battery.soc', 0.9)", (iso(NOW),))  # after the start: not used
    return db


def recorder(ages_min):
    """Home Assistant's recorder with one row per entity, reported ages_min[entity] before START."""
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE states_meta (metadata_id INT, entity_id TEXT)")
    db.execute("CREATE TABLE states (metadata_id INT, state TEXT, last_updated_ts REAL, last_reported_ts REAL)")
    for i, (entity, age) in enumerate(ages_min.items()):
        db.execute("INSERT INTO states_meta VALUES (?, ?)", (i, entity))
        t = START.timestamp() - 60 * age
        db.execute("INSERT INTO states VALUES (?, '20.0', ?, NULL)", (i, t - 86400))  # changed a day ago,
        db.execute("INSERT INTO states VALUES (?, '20.0', ?, ?)", (i, t - 86400, t))   # reported since
    return db


@unittest.skipUnless(HAVE_JAX, "the modelling stack (jax) is not installed")
class Inputs(unittest.TestCase):
    def test_forecast_as_issued(self):
        outdoor, pv, soc = shadow.forecast(archive(), collector(), START, NOW)
        self.assertEqual((outdoor.size, pv.size), (plan.HOURS, plan.HOURS))
        self.assertTrue(np.allclose(outdoor, 3.0))
        self.assertAlmostEqual(pv[0], 0.4)
        self.assertEqual(soc, 0.4)

    def test_a_longer_plan_takes_its_last_hours_of_pv_from_the_headrooms_source(self):  # principal, 2026-12-30
        from unittest import mock
        later = {START + dt.timedelta(hours=h): 250.0 for h in (47, 50, 51)}   # Wh; 47 is covered already
        later[START + dt.timedelta(hours=59)] = 0.0
        with mock.patch.object(plan.headroom, "hourly_pv", return_value=later) as source:
            outdoor, pv, _ = shadow.forecast(archive(), collector(), START, NOW, hours=60, kwp=9.0)
        self.assertEqual(source.call_args.args[2:], (NOW, 9.0))
        self.assertEqual((outdoor.size, pv.size), (60, 60))
        self.assertAlmostEqual(pv[47], 0.4)   # the headroom forecast's own value
        self.assertEqual(list(pv[48:53]), [0.0, 0.0, 0.25, 0.25, 0.0])  # an hour the source omits: night
        self.assertFalse(np.isnan(pv).any())
        with mock.patch.object(plan.headroom, "hourly_pv", return_value={START + dt.timedelta(hours=50): 250.0}):
            _, pv, _ = shadow.forecast(archive(), collector(), START, NOW, hours=60, kwp=9.0)
        self.assertEqual(pv[50], 0.25)
        self.assertTrue(np.isnan(pv[51:]).all())   # past the source's last hour: missing, no plan
        with mock.patch.object(plan.headroom, "hourly_pv", side_effect=plan.headroom.Missing("no PV forecast")):
            with self.assertRaisesRegex(plan.Missing, "no PV forecast"):
                shadow.forecast(archive(), collector(), START, NOW, hours=60, kwp=9.0)
        _, pv, _ = shadow.forecast(archive(), collector(), START, NOW, hours=60)   # without the peak power
        self.assertTrue(np.isnan(pv[48:]).all())

    def test_partial_pv_hour_is_missing(self):
        _, pv, _ = shadow.forecast(archive(quarters=3), collector(), START, NOW)
        self.assertTrue(np.isnan(pv[10]))
        self.assertEqual(int(np.isnan(pv).sum()), 1)

    def test_missing_inputs_are_named(self):  # E2: no plan on stale or invented values
        cases = {"temperature forecast": (archive(temps=False), collector()),
                 "headroom forecast": (archive(headroom_age_h=3), collector()),
                 "state of charge": (archive(), collector(soc_age_min=50))}
        for name, (a, c) in cases.items():
            with self.subTest(name), self.assertRaisesRegex(plan.Missing, name):
                shadow.forecast(a, c, START, NOW)

    def test_stale_recorded_inputs_are_named(self):  # E2: a held last value is not a reading
        fresh = {entity: 5 for entity in shadow.MAX_REPORT_AGE}
        shadow.check_reports(recorder(fresh), START)
        for entity, (name, limit) in shadow.MAX_REPORT_AGE.items():
            with self.subTest(name), self.assertRaisesRegex(plan.Missing, name):
                shadow.check_reports(recorder(fresh | {entity: limit.total_seconds() / 60 + 5}), START)


    def test_a_plan_made_before_its_first_hour_holds_the_last_full_power(self):  # review of 2026-12-31
        # the compressor at 0.9 kW; at 05:50:20 one reading of 4.5 kW, the plan for 06:00 made at 05:51
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE states_meta (metadata_id INT, entity_id TEXT)")
        db.execute("CREATE TABLE states (metadata_id INT, state TEXT, last_updated_ts REAL, last_reported_ts REAL)")
        s = START.timestamp()
        rows = {"sensor.rct_power_storage_consumer_power": [(s - 1500, "1000")],
                "sensor.altherma_climatecontrol_austrittswasser_temperatur": [(s - 3600, "30.0")],
                "sensor.altherma_domestichotwatertank_tanktemperatur": [(s - 3600, "45.0")],
                "climate.altherma_leaving_water_temperature": [(s - 3600, "heat")],
                **{f"sensor.rct_power_storage_consumer_power_p{i}": [(s - 1500, "300"), (s - 580, "1500")] for i in (1, 2, 3)}}
        for i, (entity, states) in enumerate(rows.items()):
            db.execute("INSERT INTO states_meta VALUES (?, ?)", (i, entity))
            db.executemany("INSERT INTO states VALUES (?, ?, ?, NULL)", [(i, state, t) for t, state in states])
        now = START - dt.timedelta(minutes=9)
        d, _ = shadow.record(db, archive(), START, 2.0, now)
        np.testing.assert_allclose(d["space_heating"][-4:], 0.9)      # 05:40 to 05:55: the last full mean held
        self.assertEqual((d["heating_on"][-1], d["leaving_water"][-1]), (1.0, 30.0))
        d, _ = shadow.record(db, archive(), START, 2.0)               # read after the hour: as measured
        np.testing.assert_allclose(d["space_heating"][-4:], [0.9, 0.9, 4.14, 4.5])  # the step from 05:50 began at 0.9


@unittest.skipUnless(HAVE_JAX, "the modelling stack (jax) is not installed")
class Estimate(unittest.TestCase):
    def test_follows_the_thermometers(self):
        p, _, _ = house.load_figures()
        n = 3 * 24 * unit.PER_HOUR
        d = {"outdoor": np.full(n, 3.0), "leaving_water": np.full(n, 28.0), "space_heating": np.full(n, 0.6),
             "pv": np.zeros(n), "household": np.full(n, 0.3), "wind": np.full(n, 2.0)}
        y = np.tile([20.5, 19.5], (n, 1))
        y[: n // 2] = np.nan  # no reading in the first half: the model runs free there
        xs = shadow.estimate(p, d, y, 0)
        obs = np.asarray(house.observe(p, xs[-1]))
        self.assertTrue(np.allclose(obs, [20.5, 19.5], atol=0.1), obs)

    def test_restart_within_the_window(self):
        xs = np.tile([22.0, 19.0, 21.0, 18.0], (36, 1))
        on = np.r_[np.zeros(30), np.ones(6)]
        carry = shadow.restart_carry(on, xs, 2.0)
        self.assertEqual(carry[0], 1.0)
        self.assertAlmostEqual(carry[2], 0.5)
        self.assertAlmostEqual(carry[1], float(house.floor_temperature(xs[29])))
        self.assertEqual(shadow.restart_carry(np.ones(36), xs, 2.0), (1.0, 0.0, 1e9))


@unittest.skipUnless(HAVE_JAX, "the modelling stack (jax) is not installed")
class Record(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(shadow.SCHEMA)

    def plan_at(self, start):
        return {"start": iso(start), "steps": [{"start": iso(start + dt.timedelta(hours=h)), "shift_k": float(h)}
                                               for h in range(plan.HOURS)]}

    def test_a_row_is_never_changed(self):
        shadow.store(self.conn, START, NOW, result=self.plan_at(START))
        shadow.store(self.conn, START, NOW, missing="later attempt")
        row = self.conn.execute("SELECT missing, payload FROM plan").fetchone()
        self.assertIsNone(row[0])
        self.assertIsNotNone(row[1])

    def test_last_24_hours_first_steps(self):  # E16
        for h in range(30, -1, -1):
            s = START - dt.timedelta(hours=h)
            if h == 5:
                shadow.store(self.conn, s, s, missing="state of charge")
            else:
                shadow.store(self.conn, s, s, result=self.plan_at(s))
        out = shadow.served(self.conn, NOW)
        self.assertEqual(len(out["steps"]), plan.HOURS)
        self.assertEqual(len(out["past"]), 25)  # the hours from -24 to 0
        self.assertEqual(out["past"][0]["start"], iso(START - dt.timedelta(hours=24)))
        gap = out["past"][24 - 5]  # the hour without a plan: nulls, a gap in the charts
        self.assertEqual(gap["start"], iso(START - dt.timedelta(hours=5)))
        self.assertTrue(all(gap[k] is None for k in shadow.STEP_KEYS if k != "edge_c"))
        self.assertEqual(gap["edge_c"], 18.2)  # 02:00 local, night: the edge also where no plan was made
        self.assertTrue(all(s["shift_k"] == 0.0 for s in out["past"] if s is not gap))

    def test_no_plan_shown_as_current_when_stale(self):  # E2
        shadow.store(self.conn, START - dt.timedelta(hours=3), NOW, result=self.plan_at(START))
        out = shadow.served(self.conn, NOW)
        self.assertEqual(out["steps"], [])
        self.assertIn("no plan since", out["missing"])

    def test_failure_retried_then_stored(self):  # e.g. Home Assistant restarting
        import tempfile

        class Failing:
            def make(self, *args, **kwargs):
                raise RuntimeError("store busy")

        with tempfile.TemporaryDirectory() as d:
            env = {"EM_HA_DB": f"{d}/none.db", "EM_ARCHIVE_DB": f"{d}/none.db", "EM_COLLECTOR_DB": f"{d}/none.db",
                   "EM_SHADOW_DB": f"{d}/shadow.sqlite"}
            # the plan for the hour from START is made 10 minutes before it
            self.assertFalse(shadow.run_once(Failing(), env, START - dt.timedelta(minutes=10)))
            self.assertFalse(shadow.run_once(Failing(), env, START.replace(minute=15)))
            conn = sqlite3.connect(env["EM_SHADOW_DB"])
            self.assertIsNone(conn.execute("SELECT 1 FROM plan").fetchone())
            self.assertTrue(shadow.run_once(Failing(), env, START.replace(minute=20)))
            self.assertEqual([(s, "failed" in m) for s, m in conn.execute("SELECT start, missing FROM plan")],
                             [(iso(START), True)])
            self.assertTrue(shadow.run_once(Failing(), env, START.replace(minute=45)))  # settled: not tried again
            conn.close()

    def test_a_missing_input_is_tried_again_until_20_past(self):  # review of 2026-12-31
        import tempfile

        class Late:  # e.g. the hour's headroom forecast, made a few minutes past the hour
            def make(self, *args, **kwargs):
                raise plan.Missing("headroom forecast (PV): none made since the hour")

        with tempfile.TemporaryDirectory() as d:
            env = {"EM_HA_DB": f"{d}/ha.db", "EM_ARCHIVE_DB": f"{d}/ha.db", "EM_COLLECTOR_DB": f"{d}/ha.db",
                   "EM_SHADOW_DB": f"{d}/shadow.sqlite"}
            sqlite3.connect(env["EM_HA_DB"]).close()
            for minutes in (-10, 0, 15):
                self.assertFalse(shadow.run_once(Late(), env, START + dt.timedelta(minutes=minutes)))
            conn = sqlite3.connect(env["EM_SHADOW_DB"])
            self.assertIsNone(conn.execute("SELECT 1 FROM plan").fetchone())
            self.assertTrue(shadow.run_once(Late(), env, START.replace(minute=20)))
            self.assertEqual(conn.execute("SELECT start, missing FROM plan").fetchall(),
                             [(iso(START), "headroom forecast (PV): none made since the hour")])
            conn.close()

    def test_a_plan_is_made_ten_minutes_before_its_first_hour(self):  # principal, 2026-12-31
        self.assertEqual(shadow.plan_start(START - dt.timedelta(minutes=10)), START)
        self.assertEqual(shadow.plan_start(START - dt.timedelta(minutes=11)), START - dt.timedelta(hours=1))
        self.assertEqual(shadow.plan_start(START.replace(minute=49, second=59)), START)
        self.assertEqual(shadow.plan_start(START.replace(minute=50)), START + dt.timedelta(hours=1))
        # its inputs: the headroom forecast made in the hour before the plan's first, whose 48 h
        # end an hour early, and the newest state of charge
        start, now = START + dt.timedelta(hours=1), START.replace(minute=50)
        outdoor, pv, soc = shadow.forecast(archive(), collector(), start, now)
        self.assertAlmostEqual(pv[0], 0.4)
        self.assertTrue(np.isfinite(pv[:-1]).all() and np.isnan(pv[-1]))
        self.assertEqual(soc, 0.9)
        with self.assertRaisesRegex(plan.Missing, "headroom forecast"):
            shadow.forecast(archive(headroom_age_h=1.5), collector(), start, now)  # made in the hour before that

    def test_the_previous_plan_carried_on(self):  # principal, 2026-12-30
        regular = np.full(plan.HOURS, 2.0)
        prev = {"steps": [{"start": iso(START + dt.timedelta(hours=h)), "on": int(h >= 3), "shift_k": -1.0}
                          for h in range(plan.HOURS)]}
        prev["steps"][5]["shift_k"] = -1.37   # cut at the unit's lower limit: the next whole shift beyond
        prev["steps"][6]["shift_k"] = 2.4
        on, shift = shadow.carried_on(prev, START + dt.timedelta(hours=1), regular)
        self.assertEqual(list(on[:3]), [0, 0, 1])           # its hours 1 to 3
        self.assertEqual(list(shift[3:6]), [-1.0, -2.0, 3.0])
        self.assertEqual((on[-1], shift[-1]), (1, 2.0))     # the hour it did not reach: regular operation
        self.assertIsNone(shadow.carried_on(None, START, regular))
        self.assertIsNone(shadow.carried_on({"missing": "x", "steps": []}, START, regular))
        self.assertIsNone(shadow.carried_on(prev, START + dt.timedelta(hours=48), regular))  # no hour left
        # a payload that cannot be used counts as none, so that the plans after it are made
        for broken in ([1], {"steps": [{"on": 1, "shift_k": 0.0}]}, {"steps": [{"start": "x", "on": 1, "shift_k": "a"}]},
                       {"steps": 5}):
            self.assertIsNone(shadow.carried_on(broken, START, regular))
        prev["steps"][8]["shift_k"] = None  # an hour without a value: regular operation
        self.assertEqual(shadow.carried_on(prev, START, regular)[1][8], 2.0)
        self.conn.execute("INSERT INTO plan VALUES (?, ?, NULL, '{')", (iso(START), iso(NOW)))
        self.assertIsNone(shadow.previous_plan(self.conn, START + dt.timedelta(hours=1)))

    def test_a_stored_plan_carried_on_is_the_same_plan(self):
        # shifts cut at the unit's lower limit (mild weather): stored as the shift in effect,
        # carried on they give the same targets
        outdoor = np.full(plan.HOURS, 9.0)
        chosen = np.r_[np.full(24, -10.0), np.full(24, 3.0)]
        limits = shadow.config()["limits"]
        effective = np.asarray(unit.target(outdoor, chosen, limits)) - np.asarray(unit.curve(outdoor))
        self.assertNotEqual(effective[0], round(effective[0]))
        prev = {"steps": [{"start": iso(START + dt.timedelta(hours=h)), "on": 1, "shift_k": shadow.r2(effective[h])}
                          for h in range(plan.HOURS)]}
        _, shift = shadow.carried_on(prev, START, np.zeros(plan.HOURS))
        self.assertTrue((shift == np.round(shift)).all())
        np.testing.assert_allclose(unit.target(outdoor, shift, limits), unit.target(outdoor, chosen, limits), atol=0.006)

    def test_the_plan_before_is_passed_on(self):
        import tempfile

        class Seen:
            def make(self, *args, previous=None):
                self.previous = previous
                raise plan.Missing("stop here")

        with tempfile.TemporaryDirectory() as d:
            env = {"EM_HA_DB": f"{d}/none.db", "EM_ARCHIVE_DB": f"{d}/none.db", "EM_COLLECTOR_DB": f"{d}/none.db",
                   "EM_SHADOW_DB": f"{d}/shadow.sqlite"}
            sqlite3.connect(env["EM_HA_DB"]).close()  # the stores must exist to be opened read-only
            conn = shadow.connect(env["EM_SHADOW_DB"])
            shadow.store(conn, START - dt.timedelta(hours=3), NOW, result={"start": "older"})
            shadow.store(conn, START - dt.timedelta(hours=2), NOW, result={"start": "newest"})
            shadow.store(conn, START - dt.timedelta(hours=1), NOW, missing="no forecast")  # an hour without a plan
            conn.close()
            seen = Seen()
            self.assertTrue(shadow.run_once(seen, env, START.replace(minute=20)))
            self.assertEqual(seen.previous, {"start": "newest"})

    def test_missing_reason_served(self):
        shadow.store(self.conn, START, NOW, missing="state of charge: none since x")
        out = shadow.served(self.conn, NOW)
        self.assertEqual(out["missing"], "state of charge: none since x")
        self.assertEqual(out["steps"], [])


@unittest.skipUnless(HAVE_JAX, "the modelling stack (jax) is not installed")
class Figures(unittest.TestCase):
    def test_edge_on_the_thermometers_scale(self):  # principal, 2026-12-10
        s = shadow.Shadow()
        self.assertEqual(s.cfg["comfort"]["edge_c"], s.cfg["comfort"]["shadow_edge_c"])
        self.assertEqual(s.cfg["comfort"]["edge_c"], 19.2)  # principal, 2026-12-30

    def test_the_served_plan_uses_the_refitted_model_and_the_governor_does_not(self):  # principal, 2026-12-28
        import unit_model
        served, governor = shadow.Shadow(refit_figures=unit_model.FIGURES), shadow.Shadow()
        self.assertGreater(served.p["C_s"], house.FIXED["C_s"])
        self.assertIn("q_min", served.u)
        self.assertTrue(served.planner.effective_shift)
        self.assertIsNone(governor.u)
        self.assertEqual(governor.p["C_s"], house.FIXED["C_s"])
        self.assertEqual(len(governor.planner.shifts), len(plan.SHIFTS))
        self.assertIsNone(governor.measured_heat({}))

    def test_a_plan_on_the_refitted_model_as_served(self):
        import unit_model
        s = shadow.Shadow(refit_figures=unit_model.FIGURES)
        start = dt.datetime(2026, 12, 27, 0, tzinfo=dt.timezone.utc)
        fc = plan.Forecast(start, np.full(plan.HOURS, 7.0), np.zeros(plan.HOURS), np.full(plan.HOURS, 0.3),
                           np.full(plan.HOURS, 0.4), np.full(plan.HOURS, s.wind))
        state = plan.State(np.array([20.0, 19.5, 20.0, 19.5]), 0.5, 0.5, (0.0, 0.0, 1e9))
        regular = np.zeros(plan.HOURS)
        pl = s.planner.make(fc, state, regular)
        _, (reg,) = s.planner.evaluate(fc, state, np.ones((1, plan.HOURS)), regular[None])
        out = shadow.payload(start, start, fc, pl, reg, regular, s.target_hourly(fc, state, pl), s.cfg, {"floor_c": 19.94},
                             on_before=0.0,
                             regular_lw=s.target_hourly(fc, state, {"on": np.ones(plan.HOURS), "shift": regular}))
        steps = out["steps"]
        self.assertEqual(out["estimate"]["floor_c"], 19.94)  # where the governor reads it (saving.floor_before)
        self.assertEqual(len(steps), plan.HOURS)
        self.assertGreater(sum(st["on"] for st in steps), 0)
        for st in steps:
            self.assertEqual(st["leaving_water_c"] is None, st["on"] == 0)
            if st["on"]:
                self.assertTrue(24.0 <= st["leaving_water_c"] <= 40.0)
                self.assertTrue(25.0 <= 27.25 + st["shift_k"] <= 37.0)  # the curve at 7 °C is 27.25
        # the two hours after a restart: the water within 10 K of the floor, which is at most
        # 20 °C at any restart here before the first heating
        first = next(i for i, st in enumerate(steps) if st["on"])
        for st in steps[first:first + 2]:
            if st["on"]:
                self.assertLess(st["leaving_water_c"], 20.0 + 10.0 + 0.1)

    def test_a_plan_made_for_60_hours_is_stored_whole_and_shown_for_48(self):  # principal, 2026-12-30
        import tempfile
        import unit_model
        s = shadow.Shadow(refit_figures=unit_model.FIGURES, hours=60)
        self.assertEqual((s.planner.hours, shadow.Shadow().planner.hours), (60, plan.HOURS))
        hour = (np.arange(60) + 6) % 24
        fc = plan.Forecast(START, 5.0 + 3.0 * np.sin((hour - 9) / 24 * 2 * np.pi), np.where(abs(hour - 12) < 3, 2.0, 0.0),
                           np.full(60, 0.3), np.full(60, 0.4), np.full(60, s.wind))
        state = plan.State(np.array([21.0, 20.0, 21.0, 19.5]), 0.5, 0.5)
        regular = np.zeros(60)
        pl = s.planner.make(fc, state, regular)
        self.assertEqual((len(pl["on"]), len(pl["dining"])), (60, 60))
        _, (reg,) = s.planner.evaluate(fc, state, np.ones((1, 60)), regular[None])
        self.assertLessEqual(pl["cost"]["total"], reg["cost"]["total"] + 1e-9)
        out = shadow.payload(START, NOW, fc, pl, reg, regular, s.target_hourly(fc, state, pl), s.cfg, {})
        self.assertEqual((out["hours"], len(out["steps"])), (60, 60))
        # the house model's nodes and heat flows with it: the 24 hours before, then the plan's
        n = 30 * unit.PER_HOUR
        d = {"outdoor": np.full(n, 5.0), "space_heating": np.full(n, 0.8), "leaving_water": np.full(n, 30.0),
             "heating_on": np.ones(n), "pv": np.zeros(n), "household": np.full(n, 0.3), "wind": np.full(n, s.wind)}
        d["leaving_water"][-3:] = np.nan  # no reading in the last minutes
        nodes = s.house_hourly(fc, state, pl, d, np.tile(state.x, (n, 1)), START)
        json.dumps(nodes, allow_nan=False)
        self.assertEqual([len(nodes[k]) for k in ("past", "steps")], [24, 60])
        self.assertEqual((nodes["past"][0]["start"], nodes["past"][-1]["start"], nodes["steps"][0]["start"]),
                         (iso(START - dt.timedelta(hours=24)), iso(START - dt.timedelta(hours=1)), iso(START)))
        self.assertGreater(nodes["past"][0]["heat_ground_kw"], 0.5)
        for h, step in enumerate(nodes["steps"]):  # no heat in the hours planned off, the plan's outdoor temperature
            self.assertEqual(step["heat_ground_kw"] > 0, bool(pl["on"][h]), h)
            self.assertAlmostEqual(step["outdoor_c"], fc.outdoor[h], places=2)
        self.assertAlmostEqual(nodes["steps"][-1]["room_ground_c"], float(np.mean(pl["dining"][-1:])), delta=1.5)
        self.assertEqual(shadow.r2(-0.001), 0.0)
        self.assertEqual(str(shadow.r2(-0.001)), "0.0")  # not "-0.0"
        # the felt temperature of each step, as the plan priced it
        self.assertEqual([x["felt_c"] for x in out["steps"]], [shadow.r2(v) for v in pl["felt"]])
        self.assertNotEqual([x["felt_c"] for x in out["steps"]], [x["dining_c"] for x in out["steps"]])
        self.assertIn("felt_c", shadow.STEP_KEYS)
        self.assertEqual(out["plan"]["off_h"], int(60 - pl["on"].sum()))
        # the next plan starts from all the hours of this one that are left
        on, shift = shadow.carried_on(out, START + dt.timedelta(hours=1), np.full(60, 7.0))
        self.assertEqual(list(on[:59]), [st["on"] for st in out["steps"][1:]])
        self.assertEqual(shift[59], 7.0)
        # a stored plan of 48 h (from before the longer plan): regular operation for the rest
        old = {"steps": out["steps"][:48]}
        on, shift = shadow.carried_on(old, START + dt.timedelta(hours=1), np.full(60, 7.0))
        self.assertEqual((on.size, list(on[47:]), list(shift[47:])), (60, [1.0] * 13, [7.0] * 13))
        with tempfile.TemporaryDirectory() as d:
            conn = shadow.connect(f"{d}/shadow.sqlite")
            shadow.store(conn, START, NOW, result=out)
            served = shadow.served(conn, NOW)
            conn.close()
        self.assertEqual((served["hours"], len(served["steps"])), (60, plan.HOURS))
        self.assertEqual(served["steps"][-1]["start"], iso(START + dt.timedelta(hours=47)))
        with self.assertRaisesRegex(plan.Missing, "12 of 60 hours missing"):   # a forecast of 48 h does not do
            s.planner.make(plan.Forecast(START, *(np.zeros(48) for _ in range(5))), state, regular)

    def test_the_efficiency_view_runs_on_the_old_figures(self):
        s = shadow.Shadow()
        self.assertIsInstance(s.k, float)

    def test_round_trip(self):
        import tempfile
        p, k, wind = house.load_figures()
        self.assertEqual(p["ETA"], house.FIXED["ETA"])
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "f.toml"
            house.write_figures(path, p, k, wind, "test")
            q, k2, w2 = house.load_figures(path)
        self.assertEqual(set(p), set(q))
        for name in p:
            self.assertAlmostEqual(p[name], q[name], delta=1e-5 * abs(p[name]))
        self.assertAlmostEqual(k, k2, places=5)
        self.assertAlmostEqual(wind, w2, places=2)


@unittest.skipUnless(HAVE_JAX, "the modelling stack (jax) is not installed")
class GovernorMarks(unittest.TestCase):  # change research-governor: test days on both views
    def test_test_days_from_the_record(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "governor.sqlite"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE test (day TEXT, chosen_at TEXT, leaving_water_c REAL, off_h INT,"
                       " forecast_mean_c REAL, plan TEXT, dry_run INT)")
            db.execute("CREATE TABLE event (time TEXT, day TEXT, kind TEXT, detail TEXT)")
            # a choice replaced by a newer one, and one replaced by "no test"
            db.execute("INSERT INTO test VALUES ('2026-12-21', '2026-12-20T09:00:00Z', 28.0, 0, 10.0, '{\"steps\": []}', 0)")
            db.execute("INSERT INTO test VALUES ('2026-12-24', '2026-12-23T09:00:00Z', 28.0, 0, 10.0, '{}', 0)")
            db.execute("INSERT INTO event VALUES ('2026-12-23T17:30:00Z', '2026-12-24', 'no test', NULL)")
            db.execute("INSERT INTO test VALUES ('2026-12-21', '2026-12-20T17:30:00Z', 30.0, 4, 10.0, ?, 0)",
                       (json.dumps({"steps": [{"start": "2026-12-20T23:00:00Z", "on": 0, "leaving_water_c": None,
                                               "dining_c": 19.8},
                                              {"start": "2026-12-21T03:00:00Z", "on": 1, "leaving_water_c": 30.0,
                                               "dining_c": 18.9}]}),))
            db.execute("INSERT INTO test VALUES ('2026-12-22', '2026-12-21T17:30:00Z', 28.0, 0, 9.0, '{}', 0)")
            db.execute("INSERT INTO test VALUES ('2026-12-23', '2026-12-22T17:30:00Z', 32.0, 3, 9.0, '{}', 1)")
            db.execute("INSERT INTO event VALUES ('', '2026-12-21', 'finished', NULL)")
            db.execute("INSERT INTO event VALUES ('', '2026-12-22', 'cut short', NULL)")
            db.commit()
            db.close()
            self.assertEqual(shadow.governor_tests(str(path)),
                             {"2026-12-21": "30 °C, 4 h off", "2026-12-22": "28 °C (cut short)",
                              "2026-12-23": "32 °C, 3 h off (dry run) (planned or running)"})
            self.assertEqual(shadow.governor_steps(str(path), dt.date(2026, 12, 20), dt.date(2026, 12, 21)),
                             [{"start": "2026-12-20T23:00:00Z", "leaving_water_c": None, "dining_c": 19.8},
                              {"start": "2026-12-21T03:00:00Z", "leaving_water_c": 30.0, "dining_c": 18.9}])
        self.assertEqual(shadow.governor_tests(None), {})

    def test_money_saving_days_from_the_record(self):  # change money-saving-governor; principal, 2026-12-20
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "governor.sqlite"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE test (day TEXT, chosen_at TEXT, leaving_water_c REAL, off_h INT,"
                       " forecast_mean_c REAL, plan TEXT, dry_run INT)")
            db.execute("CREATE TABLE event (time TEXT, day TEXT, kind TEXT, detail TEXT)")
            db.execute("CREATE TABLE hour (time TEXT, step TEXT, plan_made_at TEXT, plan_on INT, plan_shift REAL,"
                       " shift INT, floor_c REAL, limited TEXT, dry_run INT)")
            db.execute("INSERT INTO test VALUES ('2026-12-30', '2026-12-29T17:30:00Z', 30.0, 0, 9.0, '{}', 0)")
            for step, dry in (("2026-12-29T23:00:00Z", 1), ("2026-12-30T00:00:00Z", 1),   # 30 Dec local, dry
                              ("2026-12-31T10:00:00Z", 1), ("2026-12-31T10:00:00Z", 0),   # the same hour twice
                              ("2026-12-31T11:00:00Z", 0)):
                db.execute("INSERT INTO hour VALUES ('', ?, '', 1, 0.0, 0, NULL, NULL, ?)", (step, dry))
            db.commit()
            db.close()
            self.assertEqual(shadow.governor_tests(str(path)),
                             {"2026-12-30": "30 °C (planned or running); money-saving governor, 2 h (dry run)",
                              "2026-12-31": "money-saving governor, 2 h"})

    def test_control_by_day(self):  # principal, 2026-12-20
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            settings = Path(d) / "unit-settings-changes.tsv"
            settings.write_text("time\tsetting\tmenu\told\tnew\tby\tnote\n"
                                "2026-12-19T07:44+0100\t[9-04]\t[4.B] Overshoot\t2\t4\tprincipal\t\n", encoding="utf-8")
            path = Path(d) / "governor.sqlite"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE write (time TEXT, day TEXT, entity TEXT, value TEXT, result TEXT)")
            db.execute("INSERT INTO write VALUES ('2026-12-20T03:21:44Z', '2026-12-20', 'climate.x', 'off', 'done')")
            db.execute("INSERT INTO write VALUES ('2026-12-21T03:21:44Z', '2026-12-21', 'climate.x', 'off', 'dry run')")
            db.commit()
            db.close()
            got = shadow.control_by_day(str(settings), str(path), ["2026-12-18", "2026-12-19", "2026-12-20", "2026-12-21"])
            self.assertEqual({k: v["control"] for k, v in got.items()},
                             {"2026-12-18": "overshoot 2", "2026-12-19": "overshoot 2→4",
                              "2026-12-20": "overshoot 4 + research governor", "2026-12-21": "overshoot 4"})
            self.assertEqual((got["2026-12-19"]["overshoot"], got["2026-12-19"]["overshoot_changed"]), (4.0, True))
        self.assertEqual(shadow.control_by_day(None, None, ["2026-12-18"])["2026-12-18"]["control"], "unit's own control")

    def test_newest_panel_day(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "unit-panel-figures.csv"
            path.write_text("period_start,resolution,heating_produced_kwh,heating_consumed_kwh,note\n"
                            "2026-12-17,day,46,12,\n2026-12-18,day,43,10,\n2026-12-19,day,11,2,partial\n")
            self.assertEqual(shadow.newest_panel_day(str(path)), "2026-12-18")


@unittest.skipUnless(HAVE_JAX, "the modelling stack (jax) is not installed")
class Charts(unittest.TestCase):  # the dashboard's rework (principal, 2027-01-02)
    def record(self, hours=72):
        """Three days on the 5-minute grid up to START: the heat pump at 1.2 kW in the last
        hour, of which the last half heats the tank; the dining room at 19 °C, the floor's
        top layer at 21 °C, 5 °C outdoors."""
        n = hours * unit.PER_HOUR
        t = START.timestamp() - shadow.STEP * np.arange(n, 0, -1)
        room = np.zeros(n)
        room[-12:-6] = 1.2
        heat_pump = room.copy()
        heat_pump[-6:] = 1.2
        d = {"t": t, "outdoor": np.full(n, 5.0), "space_heating": room, "heat_pump": heat_pump}
        y = np.full((n, 2), 19.0)
        y[-2:] = np.nan  # no reading yet in the last ten minutes
        xs = np.tile([21.0, 19.0, 21.0, 19.0], (n, 1))
        return d, y, xs

    def test_the_measured_hours_before_a_plan(self):
        d, y, xs = self.record()
        cfg = shadow.config()
        rows = shadow.recent(d, y, xs, cfg, START)
        self.assertEqual(len(rows), 24)
        self.assertEqual((rows[0]["start"], rows[-1]["start"]),
                         (iso(START - dt.timedelta(hours=24)), iso(START - dt.timedelta(hours=1))))
        self.assertEqual((rows[-1]["room_kw"], rows[-1]["tank_kw"]), (0.6, 0.6))
        self.assertEqual((rows[0]["room_kw"], rows[0]["tank_kw"]), (0.0, 0.0))
        # the floor 2 K above the reading, usual at 5 °C are 4.075 K: felt 0.2 x 2.075 K cooler
        self.assertEqual(rows[-1]["felt_c"], round(19.0 - 0.2 * (4.9 - 0.165 * 5.0 - 2.0), 2))
        y[-12:] = np.nan  # an hour without a reading: no felt temperature
        self.assertIsNone(shadow.recent(d, y, xs, cfg, START)[-1]["felt_c"])

    def test_the_measured_hours_next_to_each_hours_plan(self):
        conn = sqlite3.connect(":memory:")
        conn.executescript(shadow.SCHEMA)
        step = {"start": iso(START), "shift_k": 1.0}
        before = iso(START - dt.timedelta(hours=1))
        shadow.store(conn, START, NOW, result={"start": iso(START), "steps": [step], "recent": [
            {"start": before, "room_kw": 0.6, "tank_kw": 0.1, "felt_c": 18.9}]})
        out = shadow.served(conn, NOW)
        self.assertNotIn("recent", out)
        row = next(s for s in out["past"] if s["start"] == before)
        self.assertEqual((row["room_kw_measured"], row["tank_kw_measured"], row["felt_measured_c"]), (0.6, 0.1, 18.9))
        self.assertIsNone(out["past"][-1]["felt_measured_c"])  # the plan's first hour is not measured yet
        self.assertIsNone(row["shift_k"])  # no plan was stored for that hour

    def test_the_house_models_nodes_and_heat_flows_per_hour(self):
        p, _, _ = house.load_figures()
        n = 2 * unit.PER_HOUR
        xs = np.tile([24.0, 20.0, 23.0, 19.0], (n, 1))
        xs[unit.PER_HOUR:, 0] = 26.0  # the ground floor's top layer is warmer in the second hour
        heat = np.r_[np.zeros(unit.PER_HOUR), np.full(unit.PER_HOUR, 4.0)]
        rows = shadow.house_rows(p, xs, np.full(n, 5.0), heat, np.zeros(n), np.full(n, 0.3), np.full(n, 2.0), START)
        self.assertEqual([r["start"] for r in rows], [iso(START), iso(START + dt.timedelta(hours=1))])
        first, second = rows
        self.assertEqual([first[k] for k in shadow.NODES], [24.0, 20.0, 23.0, 19.0])
        self.assertEqual((first["outdoor_c"], first["heat_ground_kw"], second["floor_ground_c"]), (5.0, 0.0, 26.0))
        self.assertEqual(second["heat_ground_kw"] + second["heat_upper_kw"], 4.0)
        self.assertEqual(first["floor_room_ground_kw"], round(p["G_s"] * 4.0, 2))
        self.assertEqual(second["floor_room_ground_kw"], round(p["G_s"] * 6.0, 2))
        self.assertEqual(first["household_kw"], round(0.3 + p["PEOPLE"], 2))
        self.assertEqual((first["sun_ground_kw"], first["sun_upper_kw"]), (0.0, 0.0))
        self.assertEqual(first["ceiling_kw"], round(p["G_lu"] * 1.0, 2))
        # what the floor's top layer takes up: the heat pump's heat less what goes on to the rooms,
        # and its rate of change with it
        self.assertEqual(second["store_floor_ground_kw"], round(4.0 * house.SHARE_L - p["G_s"] * 6.0, 2))
        self.assertEqual(second["floor_ground_k_per_h"], round((4.0 * house.SHARE_L - p["G_s"] * 6.0) / p["C_s"], 3))
        # the upper rooms' large mass: a rate of a few thousandths keeps its sign
        self.assertEqual(first["room_upper_k_per_h"], round(first["store_room_upper_kw"] / p["C_u"], 3))
        self.assertNotEqual(first["room_upper_k_per_h"], 0.0)
        self.assertLess(first["floor_ground_k_per_h"], 0)  # no heat: the floor cools
        self.assertEqual(set(first) - {"start", "outdoor_c"} - set(shadow.NODES) - {k for k in first if k.endswith("_kw")},
                         {"floor_ground_k_per_h", "room_ground_k_per_h", "floor_upper_k_per_h", "room_upper_k_per_h"})
        self.assertGreater(first["loss_ground_kw"], first["loss_upper_kw"] * 0.5)

    def test_the_newest_plans_nodes_are_kept_apart_from_the_plans(self):
        import tempfile

        class Made:
            def __init__(self, nodes):
                self.nodes = nodes

            def make(self, *args, previous=None):
                return {"start": "", "steps": [{"start": ""}], "house": self.nodes,
                        "plan": {"cost_eur": {"total": 1.0}}, "regular": {"cost_eur": {"total": 2.0}}}

        rows = lambda first, hours, c: [{"start": iso(first + dt.timedelta(hours=h)), "room_ground_c": c} for h in range(hours)]
        nodes = lambda start, c: {"past": rows(start - dt.timedelta(hours=24), 24, c), "steps": rows(start, 60, c)}
        later = START + dt.timedelta(hours=1)
        with tempfile.TemporaryDirectory() as d:
            env = {"EM_HA_DB": f"{d}/none.db", "EM_ARCHIVE_DB": f"{d}/none.db", "EM_COLLECTOR_DB": f"{d}/none.db",
                   "EM_SHADOW_DB": f"{d}/shadow.sqlite"}
            sqlite3.connect(env["EM_HA_DB"]).close()
            self.assertTrue(shadow.run_once(Made(nodes(START, 19.0)), env, START - dt.timedelta(minutes=10)))
            conn = sqlite3.connect(env["EM_SHADOW_DB"])
            out = shadow.served(conn, NOW)
            self.assertEqual((len(out["house"]["past"]), len(out["house"]["steps"])), (24, 48))  # as many hours as the plan shows
            self.assertEqual(out["house"]["steps"][0], {"start": iso(START), "room_ground_c": 19.0})
            self.assertTrue(shadow.run_once(Made(nodes(later, 20.0)), env, later - dt.timedelta(minutes=10)))
            self.assertEqual(conn.execute("SELECT start FROM house").fetchall(), [(iso(later),)])
            self.assertFalse(any("house" in json.loads(body) for body, in conn.execute("SELECT payload FROM plan")))
            self.assertEqual(shadow.served(conn, later)["house"]["steps"][0]["room_ground_c"], 20.0)
            # a plan whose nodes could not be computed: the older plan's are not shown as its own
            self.assertTrue(shadow.run_once(Made(None), env, later + dt.timedelta(minutes=50)))
            self.assertIsNone(shadow.served(conn, later + dt.timedelta(hours=1))["house"])
            self.assertEqual(conn.execute("SELECT count(*) FROM plan WHERE payload IS NOT NULL").fetchone()[0], 3)
            conn.close()

    def recorder_with_votes(self, votes):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE states_meta (metadata_id INT, entity_id TEXT)")
        db.execute("CREATE TABLE state_attributes (attributes_id INT, shared_attrs TEXT)")
        db.execute("CREATE TABLE states (metadata_id INT, state TEXT, last_updated_ts REAL, attributes_id INT)")
        db.execute("INSERT INTO states_meta VALUES (1, 'sensor.comfort_vote')")
        for i, (state, at, recorded) in enumerate(votes):
            db.execute("INSERT INTO state_attributes VALUES (?, ?)", (i, json.dumps({"voted_at": at} if at else {})))
            db.execute("INSERT INTO states VALUES (1, ?, ?, ?)", (state, recorded.timestamp(), i))
        return db

    def test_votes_with_the_reading_and_the_floor_at_their_time(self):
        d, y, xs = self.record()
        y[-30:-24, 0] = 18.4  # the dining room in the half hour before the vote
        xs[-24, 0] = 20.5
        at = START - dt.timedelta(hours=2)
        ha = self.recorder_with_votes([
            ("-1", at.astimezone(dt.timezone(dt.timedelta(hours=1))).isoformat(), at + dt.timedelta(minutes=1)),
            ("-1", at.isoformat(), at + dt.timedelta(minutes=5)),                    # the same vote, a second state
            ("unavailable", None, START - dt.timedelta(hours=1)),
            ("1", (START - dt.timedelta(days=5)).isoformat(), START - dt.timedelta(hours=1)),  # before the estimate
        ])
        self.assertEqual(shadow.votes(ha, d, y, xs), [(iso(at), -1, 19.0, 20.5, 5.0)])
        y[-24, 0] = np.nan  # no reading at the vote's step: the last one of the hour before
        self.assertEqual(shadow.votes(ha, d, y, xs), [(iso(at), -1, 18.4, 20.5, 5.0)])
        y[-40:-20, 0] = np.nan  # none in that hour: the vote is left out
        self.assertEqual(shadow.votes(ha, d, y, xs), [])
        # an estimate that starts later than the record, as in the service: the same floor,
        # and a vote before its first step is left out
        d, y, xs = self.record()
        xs[-24, 0] = 20.5
        self.assertEqual(shadow.votes(ha, d, y, xs[-30:]), [(iso(at), -1, 19.0, 20.5, 5.0)])
        self.assertEqual(shadow.votes(ha, d, y, xs[-24:]), [(iso(at), -1, 19.0, 20.5, 5.0)])
        self.assertEqual(shadow.votes(ha, d, y, xs[-23:]), [])

    def test_votes_are_kept_once_and_served_for_the_map(self):
        import tempfile
        at = iso(START - dt.timedelta(hours=2))

        class Made:
            def make(self, *args, previous=None):
                return {"start": iso(START), "steps": [{"start": iso(START)}], "votes": [[at, -1, 19.0, 21.0, 5.0]],
                        "plan": {"cost_eur": {"total": 1.0}}, "regular": {"cost_eur": {"total": 2.0}}}

        with tempfile.TemporaryDirectory() as d:
            env = {"EM_HA_DB": f"{d}/none.db", "EM_ARCHIVE_DB": f"{d}/none.db", "EM_COLLECTOR_DB": f"{d}/none.db",
                   "EM_SHADOW_DB": f"{d}/shadow.sqlite"}
            sqlite3.connect(env["EM_HA_DB"]).close()
            self.assertTrue(shadow.run_once(Made(), env, START - dt.timedelta(minutes=10)))
            self.assertTrue(shadow.run_once(Made(), env, START + dt.timedelta(minutes=50)))  # the next hour: the same vote
            conn = sqlite3.connect(env["EM_SHADOW_DB"])
            self.assertEqual(conn.execute("SELECT count(*) FROM vote").fetchone()[0], 1)
            self.assertNotIn("votes", json.loads(conn.execute("SELECT payload FROM plan").fetchone()[0]))
            out = shadow.served(conn, NOW + dt.timedelta(hours=1))
            conn.close()
        # the floor 2 K above the reading where 4.075 K are usual at 5 °C
        self.assertEqual(out["votes"], [{"at": at, "vote": -1, "dining_c": 19.0, "floor_rel_k": -2.08, "felt_c": 18.59,
                                         "edge_c": 18.2}])  # 05:00 local: the night's edge
        self.assertEqual(out["comfort"], {"floor_weight": 0.2, "edge_c": 19.2, "night_edge_c": 18.2})

        class BadVotes(Made):  # votes that cannot be stored do not cost the plan
            def make(self, *args, previous=None):
                return super().make() | {"votes": [["too", "short"]]}

        with tempfile.TemporaryDirectory() as d:
            env = {"EM_HA_DB": f"{d}/none.db", "EM_ARCHIVE_DB": f"{d}/none.db", "EM_COLLECTOR_DB": f"{d}/none.db",
                   "EM_SHADOW_DB": f"{d}/shadow.sqlite"}
            sqlite3.connect(env["EM_HA_DB"]).close()
            self.assertTrue(shadow.run_once(BadVotes(), env, START - dt.timedelta(minutes=10)))
            conn = sqlite3.connect(env["EM_SHADOW_DB"])
            self.assertEqual(conn.execute("SELECT missing, payload IS NOT NULL FROM plan").fetchall(), [(None, 1)])
            conn.close()
        self.assertIsNone(out["house"])  # these plans came without the house model's nodes
        old = sqlite3.connect(":memory:")  # a record from before the votes' table
        old.execute("CREATE TABLE plan (start TEXT PRIMARY KEY, made_at TEXT, missing TEXT, payload TEXT)")
        shadow.store(old, START, NOW, result={"start": iso(START), "steps": [{"start": iso(START)}]})
        self.assertEqual(shadow.served(old, NOW)["votes"], [])

    def test_the_target_the_unit_is_given(self):
        hours = 4
        fc = plan.Forecast(START, np.array([7.0, 7.0, -10.0, 12.0]), np.zeros(hours), np.zeros(hours), np.zeros(hours),
                           np.zeros(hours))
        z = np.zeros(hours)
        r = {"on": np.ones(hours), "shift": z, "dining": z, "felt": z, "hp_kwh": z, "import_kwh": z, "feed_in_kwh": z,
             "cost": {}, "below_edge_h": 0, "above_warm_h": 0}
        pl = r | {"on": np.array([1.0, 0.0, 1.0, 1.0]), "shift": np.array([-3.0, 2.0, 5.0, -4.0])}
        out = shadow.payload(START, NOW, fc, pl, r, z, [None] * hours, shadow.config(), {})
        # the curve at 7 °C is 27.25 °C; the unit holds the target within 25 to 37 °C; none while off
        self.assertEqual([s["target_c"] for s in out["steps"]], [25.0, None, 37.0, 25.0])
        self.assertEqual(shadow.payload(START, NOW, fc, pl | {"shift": np.array([1.0, 0, 0, 0])}, r, z, [None] * hours,
                                        shadow.config(), {})["steps"][0]["target_c"], 28.25)
        self.assertIn("target_c", shadow.STEP_KEYS)

    def test_the_governors_writes_of_the_day(self):
        import tempfile
        self.assertIsNone(shadow.writes_today(None, dt.date(2027, 1, 1)))
        with tempfile.TemporaryDirectory() as d:
            db = sqlite3.connect(f"{d}/governor.sqlite")
            db.execute("CREATE TABLE write (time TEXT, day TEXT, entity TEXT, value TEXT, result TEXT)")
            db.executemany("INSERT INTO write VALUES ('t', ?, 'e', '1', 'done')", [("2027-01-01",)] * 3 + [("2026-12-31",)])
            db.commit()
            db.close()
            self.assertEqual(shadow.writes_today(f"{d}/governor.sqlite", dt.date(2027, 1, 1)), 3)
