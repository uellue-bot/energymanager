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
