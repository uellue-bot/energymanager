"""Tests for tools/house_model/plan.py and unit.py (spec room-heating-plan: a plan covers 48
hours, cost broken down, hard limits, missing forecast). Synthetic house; skipped where the
modelling stack (jax) is not installed, as in the repository's own test run."""

import datetime as dt
import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools" / "house_model"))
HAVE_JAX = importlib.util.find_spec("jax") is not None and importlib.util.find_spec("numpy") is not None

if HAVE_JAX:
    import numpy as np

    import costs
    import plan
    import unit

    # About the fitted values of 2026-12-09, rounded: a synthetic house, not a record.
    P = {"C_l": 13.0, "C_u": 18.0, "UA": 0.17, "G_lu": 0.45, "m0": 0.005, "m1": 0.006, "g": 0.05, "w": 0.13,
         "C_s": 0.45, "G_s": 0.29, "PEOPLE": 0.15, "ETA": 0.403}
    K = 0.29
    CFG = costs.load()
    START = dt.datetime(2026, 12, 4, 5, tzinfo=dt.timezone.utc)

    def forecast(**change):
        f = {"outdoor": np.full(plan.HOURS, 2.0), "pv_kw": np.zeros(plan.HOURS), "gains_kw": np.full(plan.HOURS, 0.3),
             "other_load_kw": np.full(plan.HOURS, 0.4), "wind": np.full(plan.HOURS, 2.0)}
        f.update(change)
        return plan.Forecast(START, **f)

    STATE = plan.State(np.array([22.0, 19.5, 21.5, 18.5]), 0.5, 0.5)


@unittest.skipUnless(HAVE_JAX, "the modelling stack (jax) is not installed")
class Plan(unittest.TestCase):
    def test_missing_forecast_hour_is_named(self):
        outdoor = np.full(plan.HOURS, 2.0)
        outdoor[7] = np.nan
        with self.assertRaises(plan.Missing) as caught:
            forecast(outdoor=outdoor).check()
        self.assertIn("outdoor", str(caught.exception))
        self.assertIn("2026-12-04 12:00", str(caught.exception))

    def test_restart_rises_at_most_ten_kelvin_in_two_hours(self):
        n = 6 * unit.PER_HOUR
        on = np.r_[np.zeros(2 * unit.PER_HOUR), np.ones(n - 2 * unit.PER_HOUR)]
        drive = {"outdoor": np.full(n, -6.0), "pv": np.zeros(n), "household": np.full(n, 0.3),
                 "wind": np.zeros(n), "on": on, "tank": np.zeros(n), "target": np.full(n, 37.0)}
        xs, q, e, tgt, _ = unit.simulate(P, K, STATE.x, drive, 10.0, 2.0)
        tgt = np.asarray(tgt)
        restart = 2 * unit.PER_HOUR
        floor = float(np.asarray(unit.house.floor_temperature(np.asarray(xs)[restart - 1])))
        self.assertLessEqual(tgt[restart:restart + 2 * unit.PER_HOUR].max(), floor + 10.0 + 0.05)
        self.assertEqual(tgt[-1], 37.0)

    def test_plan_has_48_hours_six_terms_and_keeps_the_limits(self):
        pl = plan.Planner(P, K, CFG).make(forecast(), STATE, np.zeros(plan.HOURS))
        self.assertEqual(len(pl["on"]), plan.HOURS)
        self.assertEqual(len(pl["dining"]), plan.HOURS)
        terms = {k: v for k, v in pl["cost"].items() if k != "total"}
        self.assertEqual(set(terms), {"energy", "comfort", "too_warm", "floor_wear", "stored_heat", "battery_end"})
        self.assertAlmostEqual(sum(terms.values()), pl["cost"]["total"])
        lw = pl["leaving_water"][np.isfinite(pl["leaving_water"])]
        self.assertTrue((lw >= 25.0 - 1e-9).all() and (lw <= 37.0 + 1e-9).all())

    def test_battery_left_emptier_costs_its_import(self):  # principal, 2026-12-10
        planner = plan.Planner(P, K, CFG)
        price = CFG["energy"]["import_eur_per_kwh"]
        self.assertAlmostEqual(planner.battery_end_cost(0.6, 0.4),
                               0.2 * plan.headroom.BATTERY_KWH * plan.headroom.ETA * price)
        self.assertAlmostEqual(planner.battery_end_cost(0.4, 0.6), -planner.battery_end_cost(0.6, 0.4))

    def test_battery_feeds_in_only_what_it_cannot_store(self):
        imp, feed, soc = plan.battery(np.array([3.0, 0.0]), np.array([0.5, 0.5]), 0.97)
        self.assertAlmostEqual(feed[0], 2.5, places=6)
        self.assertAlmostEqual(imp[1], 0.0, places=6)


if __name__ == "__main__":
    unittest.main()
