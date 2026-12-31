"""Tests for shadow/efficiency.py (change heat-pump-efficiency: daily COP against the data book,
starts by cause, run lengths (E19)). Skipped where the modelling stack (jax) is not installed,
as in the repository's own test run."""

import importlib.util
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HAVE_JAX = importlib.util.find_spec("jax") is not None and importlib.util.find_spec("numpy") is not None

if HAVE_JAX:
    sys.path.insert(0, str(ROOT / "shadow"))
    import numpy as np

    import efficiency
    import unit


@unittest.skipUnless(HAVE_JAX, "the modelling stack (jax) is not installed")
class Efficiency(unittest.TestCase):
    def test_data_book_at_35_is_the_data_book(self):
        self.assertAlmostEqual(float(efficiency.data_book(efficiency.FULL_LOAD_35, 7.0, 35.0)), 4.87)
        self.assertAlmostEqual(float(efficiency.data_book(efficiency.PART_LOAD_35, 2.0, 35.0)), 4.35)
        # cooler leaving water: higher COP, by the Carnot ratio
        self.assertGreater(float(efficiency.data_book(efficiency.FULL_LOAD_35, 7.0, 28.0)), 4.87)
        # no full-load point above 7 °C: no value, not the 7 °C one held
        self.assertIsNone(efficiency.nullable(efficiency.data_book(efficiency.FULL_LOAD_35, 10.0, 30.0)))
        self.assertIsNotNone(efficiency.nullable(efficiency.data_book(efficiency.PART_LOAD_35, 10.0, 30.0)))

    def test_panel_days_skip_partial_and_months(self):
        rows = ("resolution\tperiod_start\tperiod_end\theating_produced_kwh\theating_consumed_kwh\tnote\n"
                "day\t2026-12-08\t2026-12-09\t76\t19\t\n"
                "day\t2026-12-09\t2026-12-10\t18\t6\tpartial, photos taken in the evening\n"
                "month\t2026-11-01\t2026-12-01\t1737\t498\t\n")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "panel.tsv"
            path.write_text(rows)
            self.assertEqual(efficiency.panel_days(str(path)), {date(2026, 12, 8): (76.0, 19.0)})
        self.assertEqual(efficiency.panel_days(None), {})

    def test_runs_bridge_defrost_dips(self):
        p = np.r_[np.zeros(5), np.ones(10), np.zeros(2), np.ones(5), np.zeros(unit.MIN_PAUSE_STEPS), np.ones(3)]
        self.assertEqual(efficiency.runs(p), [(5, 22), (22 + unit.MIN_PAUSE_STEPS, 25 + unit.MIN_PAUSE_STEPS)])

    def test_short_stops_counted(self):
        # as on 2026-12-15: running at about 0.7 kW, stopping for 5-15 minutes
        p = np.r_[np.full(6, 0.7), 0, np.full(4, 0.7), 0, 0, 0, np.full(4, 0.7),
                  np.zeros(unit.MIN_PAUSE_STEPS), np.full(3, 0.7)]
        measured, tank = np.ones(p.size, bool), np.zeros(p.size)
        self.assertEqual(efficiency.short_stops(p, measured, tank), [6, 11])  # the long pause is a start
        measured[11] = False  # a pause not measured throughout is not counted
        self.assertEqual(efficiency.short_stops(p, measured, tank), [6])
        tank[5] = 1  # nor one at a switch to or from tank heating
        self.assertEqual(efficiency.short_stops(p, np.ones(p.size, bool), tank), [11])
        self.assertEqual(efficiency.short_stops(np.zeros(3), np.ones(3, bool), np.zeros(3)), [])

    def test_cause_of_a_start(self):  # E19: starts by cause
        n = 60
        d = {"heating_on": np.ones(n), "tank": np.zeros(n)}
        self.assertEqual(efficiency.cause(50, 30, d), "cycling")
        d["heating_on"][40] = 0  # switched off and on again since the last run
        self.assertEqual(efficiency.cause(50, 30, d), "after_off")
        self.assertEqual(efficiency.cause(50, 45, d), "cycling")  # a later start
        d["tank"][50] = 1
        self.assertEqual(efficiency.cause(50, 30, d), "tank")  # tank heating while room heating is off
        d["tank"][50] = 0
        d["heating_on"][45:] = 0
        self.assertEqual(efficiency.cause(50, 30, d), "while_off")
        d["heating_on"][53:] = 1  # reported on 15 minutes after the start (seen on the host)
        self.assertEqual(efficiency.cause(50, 30, d), "after_off")
        d["heating_on"][45:] = 0
        d["tank"][51] = 1  # tank heating reported 5 minutes after the start
        self.assertEqual(efficiency.cause(50, 30, d), "tank")

    def test_failures_retried_after_5_minutes_then_hourly(self):
        import datetime as dt
        import shadow
        shadow._efficiency_tried, shadow._efficiency_failures = None, 0
        t = dt.datetime(2026, 12, 10, 9, 5, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as d:  # no Home Assistant database: every attempt fails
            env = {"EM_SHADOW_DB": f"{d}/shadow.sqlite", "EM_HA_DB": f"{d}/missing.db",
                   "EM_ARCHIVE_DB": f"{d}/missing.db"}
            attempts = []
            for minutes in range(0, 120, 5):
                now = t + dt.timedelta(minutes=minutes)
                try:
                    self.assertFalse(shadow.efficiency_once(None, env, now))
                except Exception:
                    attempts.append(minutes)
        self.assertEqual(attempts, [0, 5, 10, 70])
        shadow._efficiency_tried, shadow._efficiency_failures = None, 0

    def test_each_hours_plan_against_the_measurement(self):  # principal, 2026-12-31
        # three hours on the 5-minute grid: running at 30 °C with one short stop; off; tank heating
        t = np.arange(1_800_000_000 // 3600 * 3600, 1_800_000_000 // 3600 * 3600 + 3 * 3600, 300)
        h = lambda n: slice(12 * n, 12 * n + 12)
        power = np.zeros(36)
        power[h(0)] = 0.8
        power[5] = 0.0
        power[h(2)] = 2.0
        tank = np.zeros(36)
        tank[h(2)] = 1.0
        on = np.ones(36)
        on[h(1)] = 0.0
        lw = np.full(36, 30.0)
        lw[5] = 26.0  # while stopped: not in the mean
        lw[h(2)] = 50.0
        d = {"heating_on": on, "space_heating": np.where(tank > 0, 0.0, power), "tank": tank, "leaving_water": lw}
        shift = np.r_[np.full(4, 0.0), np.full(32, 2.0)]  # the write came 20 minutes into the first hour
        iso = lambda n: f"2027-01-15T{8 + n:02d}:00:00Z"
        import datetime as dt
        start = lambda n: int(dt.datetime.fromisoformat(iso(n).replace("Z", "+00:00")).timestamp())
        t = t - t[0] + start(0)
        steps = {start(0): {"start": iso(0), "on": 1, "shift_k": 2.0, "leaving_water_c": 29.0, "hp_kwh": 0.9},
                 start(1): {"start": iso(1), "on": 0, "shift_k": 2.0, "leaving_water_c": None, "hp_kwh": 0.0},
                 start(2): {"start": iso(2), "on": 1, "shift_k": 2.0, "leaving_water_c": 29.5, "hp_kwh": 0.8},
                 start(3): {"start": iso(3), "on": 1, "shift_k": 2.0, "leaving_water_c": 29.5, "hp_kwh": 0.8}}
        measured = np.ones(36, bool)
        measured[h(1)][3] = False
        rows = efficiency.plan_hours(steps, {iso(0), iso(1)}, t, d, measured, shift,
                                     efficiency.short_stops(power, measured, tank))
        self.assertEqual([r["start"] for r in rows], [iso(0), iso(1), iso(2)])  # the fourth hour is not on the grid
        self.assertEqual(rows[0], {"start": iso(0), "governor": True, "plan_on": 1, "on_min": 60, "plan_shift_k": 2.0,
                                   "shift_k": 1.33, "plan_leaving_water_c": 29.0, "leaving_water_c": 30.0,
                                   "plan_hp_kwh": 0.9, "hp_kwh": 0.73, "run_min": 55, "tank_min": 0, "short_stops": 1})
        self.assertEqual({k: rows[1][k] for k in ("plan_on", "on_min", "plan_shift_k", "shift_k", "leaving_water_c",
                                                  "hp_kwh", "run_min", "short_stops")},
                         {"plan_on": 0, "on_min": 0, "plan_shift_k": None, "shift_k": None, "leaving_water_c": None,
                          "hp_kwh": None, "run_min": 0, "short_stops": 0})  # the power not measured throughout
        self.assertEqual({k: rows[2][k] for k in ("governor", "leaving_water_c", "hp_kwh", "run_min", "tank_min")},
                         {"governor": False, "leaving_water_c": None, "hp_kwh": 0.0, "run_min": 0, "tank_min": 60})
        self.assertEqual(efficiency.plan_summary(rows),
                         {"hours": 2, "water_hours": 1, "water_mean_k": 1.0, "water_mean_abs_k": 1.0, "energy_hours": 1,
                          "plan_hp_kwh": 0.9, "hp_kwh": 0.7, "on_off_differs_min": 0, "short_stops": 1})
        self.assertEqual(efficiency.plan_summary([])["water_mean_k"], None)

    def test_the_shift_and_the_plans_first_steps_from_the_records(self):
        import json
        import sqlite3
        ha = sqlite3.connect(":memory:")
        ha.executescript("CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id TEXT);"
                         "CREATE TABLE states (metadata_id INTEGER, state TEXT, last_updated_ts REAL);"
                         f"INSERT INTO states_meta VALUES (1, '{efficiency.SHIFT}'), (2, 'sensor.other');"
                         "INSERT INTO states VALUES (1, '1.0', 500), (1, '-2.0', 1300), (2, '9', 1400),"
                         " (1, 'unavailable', 1900), (1, '3.0', 2200);")
        got = efficiency.shift_on_grid(ha, np.arange(900, 2700, 300))
        np.testing.assert_array_equal(got, [1.0, 1.0, -2.0, -2.0, np.nan, 3.0])
        np.testing.assert_array_equal(efficiency.shift_on_grid(ha, np.arange(0, 600, 300)), [np.nan, np.nan])
        ha.execute("DELETE FROM states")
        self.assertTrue(np.isnan(efficiency.shift_on_grid(ha, np.arange(0, 600, 300))).all())
        plans = sqlite3.connect(":memory:")
        plans.execute("CREATE TABLE plan (start TEXT PRIMARY KEY, made_at TEXT NOT NULL, missing TEXT, payload TEXT)")
        step = lambda hour, shift: {"start": f"2027-01-15T{hour:02d}:00:00Z", "on": 1, "shift_k": shift}
        plans.executemany("INSERT INTO plan VALUES (?, ?, ?, ?)", [
            ("2027-01-15T07:00:00Z", "2027-01-15T07:20:00Z", None, json.dumps({"steps": [step(7, 0.0), step(8, 1.0)]})),
            ("2027-01-15T08:00:00Z", "2027-01-15T08:20:00Z", None, json.dumps({"steps": [step(8, 2.0), step(9, 1.0)]})),
            ("2027-01-15T09:00:00Z", "2027-01-15T09:20:00Z", "no temperature forecast", None)])
        got = efficiency.first_steps(plans, 1800000000)  # 2027-01-15T08:00Z
        self.assertEqual(list(got.values()), [step(8, 2.0)])
        self.assertEqual(list(got), [1800000000])
        governor = sqlite3.connect(":memory:")
        governor.execute("CREATE TABLE hour (step TEXT, dry_run INTEGER)")
        governor.executemany("INSERT INTO hour VALUES (?, ?)", [("a", 0), ("a", 0), ("b", 1)])
        self.assertEqual(efficiency.carried_out(governor), {"a"})

    def test_recomputed_after_a_start_of_the_service(self):
        import datetime as dt
        import os
        import shadow
        shadow._efficiency_tried, shadow._efficiency_failures = None, 0
        now = dt.datetime.now(dt.timezone.utc)
        with tempfile.TemporaryDirectory() as d:
            env = {"EM_SHADOW_DB": f"{d}/shadow.sqlite", "EM_HA_DB": f"{d}/missing.db",
                   "EM_ARCHIVE_DB": f"{d}/missing.db"}
            old = Path(d) / shadow.EFFICIENCY_FILE
            old.write_text("{}")
            started = shadow._service_started
            try:
                earlier = (shadow._service_started - dt.timedelta(minutes=1)).timestamp()
                os.utime(old, (earlier, earlier))  # written today, before this run of the service
                if dt.datetime.fromtimestamp(earlier, shadow.TZ).date() == now.astimezone(shadow.TZ).date():
                    with self.assertRaises(Exception):  # so it computes again (and fails here)
                        shadow.efficiency_once(None, env, now)
                shadow._service_started = now - dt.timedelta(hours=2)
                self.assertTrue(shadow.efficiency_once(None, env, now))  # written by this run: done
            finally:
                shadow._service_started = started
                shadow._efficiency_tried, shadow._efficiency_failures = None, 0

    def test_imported_by_the_service_run_as_a_script(self):
        # the container runs `python3 -I shadow.py`: shadow is __main__, its folder not on the path
        import subprocess
        script = ("import sys, importlib.util;"
                  # loaded under another name than shadow, as __main__ is, without running main()
                  f"spec = importlib.util.spec_from_file_location('service', {str(ROOT / 'shadow' / 'shadow.py')!r});"
                  "m = importlib.util.module_from_spec(spec); sys.modules['service'] = m;"
                  "spec.loader.exec_module(m); e = m.load_efficiency();"
                  "assert e.shadow is m, 'shadow loaded twice'; print('ok')")
        out = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "ok", out.stderr[-2000:])
