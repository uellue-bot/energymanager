"""Tests for tools/house_model/unit_model.py (the unit with a minimum power and a settling point)
and its use in plan.Planner. Synthetic figures; skipped where jax is not installed."""

import datetime as dt
import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools" / "house_model"))
HAVE_JAX = importlib.util.find_spec("jax") is not None and importlib.util.find_spec("numpy") is not None

if HAVE_JAX:
    import jax
    import numpy as np

    import costs
    import plan
    import unit_model as um

    jax.config.update("jax_enable_x64", True)
    # About the refit's figures, rounded: a synthetic unit and house, not a record.
    U = {"K": 0.5, "q_min": 4.0, "q_min_slope": 0.1, "q_max": 8.0, "q_max_slope": 0.1, "cycle_frac": 0.75,
         "stop_c": 6.0, "eta": 0.55, "approach": 4.0, "defrost": 0.2, "aux_kw": 0.1, "stop_kwh": 0.03}
    P = {"C_l": 20.0, "C_u": 40.0, "UA": 0.22, "G_lu": 0.6, "m0": 0.01, "m1": 0.008, "g": 1.0, "w": 0.13,
         "C_s": 0.45, "G_s": 0.29, "PEOPLE": 0.15, "ETA": 0.403}


@unittest.skipUnless(HAVE_JAX, "the modelling stack (jax) is not installed")
class UnitModel(unittest.TestCase):
    def test_settling_point_is_where_the_floor_takes_the_minimum(self):
        # 7 °C outdoors: q_min 4 kW, K 0.5 kW/K, floor 24 °C -> 32 °C
        self.assertAlmostEqual(float(um.settling_point(U, 7.0, 24.0)), 32.0)

    def test_target_above_the_settling_point_is_reached(self):
        q, lw = um.heat(U, 7.0, 24.0, 35.0)
        self.assertAlmostEqual(float(lw), 35.0, delta=0.1)
        self.assertAlmostEqual(float(q), 5.5, delta=0.05)

    def test_target_within_the_overshoot_leaves_the_water_at_the_settling_point(self):
        q, lw = um.heat(U, 7.0, 24.0, 30.0)  # settling point 32, below 30 + 0.75 x 4
        self.assertAlmostEqual(float(lw), 32.0, delta=0.2)
        self.assertAlmostEqual(float(q), 4.0, delta=0.1)
        self.assertLess(float(um.cycling(U, 7.0, 24.0, 30.0)), 0.05)

    def test_target_far_below_the_settling_point_cycles(self):
        q, lw = um.heat(U, 7.0, 24.0, 25.0)  # settling point 32 above 25 + 4
        self.assertAlmostEqual(float(lw), 28.0, delta=0.2)
        self.assertLess(float(q), 4.0)
        self.assertGreater(float(um.cycling(U, 7.0, 24.0, 25.0)), 0.95)

    def test_heat_is_capped_at_the_maximum(self):
        q, lw = um.heat(U, 7.0, 18.0, 37.0)  # 0.5 x (37 - 18) = 9.5 kW wanted, 8 kW possible
        self.assertAlmostEqual(float(q), 8.0, delta=0.1)
        self.assertAlmostEqual(float(lw), 34.0, delta=0.2)

    def test_heat_has_gradients_across_the_switches(self):
        g = jax.grad(lambda t: um.heat(U, 7.0, 24.0, t)[0])
        for target in (28.0, 32.0, 36.0):
            self.assertTrue(np.isfinite(float(g(target))))

    def test_cop_falls_with_leaving_water_and_with_frost(self):
        self.assertGreater(float(um.cop(U, 30.0, 7.0, 4.0)), float(um.cop(U, 35.0, 7.0, 4.0)))
        self.assertGreater(float(um.cop(U, 30.0, 7.0, 4.0)), float(um.cop(U, 30.0, -3.0, 4.0)))

    def test_no_stops_at_or_above_the_minimum_heat(self):
        self.assertLess(float(um.stops_per_hour(U, 7.0, 4.0)), 0.1)
        self.assertLess(float(um.stops_per_hour(U, 7.0, 6.0)), 0.01)

    def test_stops_grow_below_the_minimum_heat_and_halve_at_twice_the_overshoot(self):
        # half the minimum heat at an overshoot of 2 K: 6 x 0.5 = 3 stops an hour
        self.assertAlmostEqual(float(um.stops_per_hour(U, 7.0, 2.0, 2.0)), 3.0, delta=0.05)
        self.assertAlmostEqual(float(um.stops_per_hour(U, 7.0, 2.0, 4.0)), 1.5, delta=0.05)

    def test_no_stops_and_only_the_auxiliaries_when_on_without_heat(self):
        self.assertAlmostEqual(float(um.stops_per_hour(U, 12.0, 0.0)), 0.0, places=6)
        q, lw = um.heat(U, 12.0, 30.0, 25.0)  # the floor warmer than the water the unit would hold
        self.assertEqual(float(q), 0.0)
        e = float(um.electricity(U, q, lw, 12.0, 1.0, um.stops_per_hour(U, 12.0, q)))
        self.assertAlmostEqual(e, U["aux_kw"], places=6)

    def test_a_restart_into_tank_heating_still_costs_one_stop(self):
        n = 24
        drive = {"outdoor": np.full(n, 7.0), "pv": np.zeros(n), "household": np.full(n, 0.3),
                 "wind": np.full(n, 2.0), "on": np.ones(n), "tank": np.r_[np.ones(6), np.zeros(n - 6)],
                 "target": np.full(n, 36.0)}
        x0 = np.array([24.0, 20.5, 24.0, 20.0])
        e_on = np.asarray(um.simulate(P, U, x0, drive, carry0=(1.0, 0.0, 1e9))[2]).sum() * um.STEP_H
        e_restart = np.asarray(um.simulate(P, U, x0, drive, carry0=(0.0, 0.0, 1e9))[2]).sum() * um.STEP_H
        self.assertAlmostEqual(e_restart - e_on, U["stop_kwh"], places=6)

    def test_the_restart_limit_holds_for_the_water(self):  # principal, 2026-12-28
        n = 24
        drive = {"outdoor": np.full(n, 14.0), "pv": np.zeros(n), "household": np.full(n, 0.3),
                 "wind": np.full(n, 2.0), "on": np.ones(n), "tank": np.zeros(n), "target": np.full(n, 37.0)}
        x0 = np.array([24.0, 20.5, 24.0, 20.0])
        lw = np.asarray(um.simulate(P, U, x0, drive, rise_max=10.0, window_h=2.0, carry0=(0.0, 0.0, 1e9))[3])
        self.assertLessEqual(lw.max(), 24.0 + 10.0 + 0.3)  # 0.3: the smoothed switch
        free = np.asarray(um.simulate(P, U, x0, drive, carry0=(0.0, 0.0, 1e9))[3])
        self.assertGreater(free.max(), 35.0)

    def test_measured_heat_is_zero_while_off_and_net_of_the_auxiliaries(self):
        h = np.asarray(um.measured_heat(U, np.array([1.0, 1.0, 0.05]), 30.0, 7.0, np.array([1.0, 0.0, 1.0])))
        self.assertAlmostEqual(h[0], 0.9 * float(um.cop(U, 30.0, 7.0, 4.5)), places=5)
        self.assertEqual(h[1], 0.0)
        self.assertEqual(h[2], 0.0)

    def test_stops_cost_electricity(self):
        steady = float(um.electricity(U, 2.0, 28.0, 7.0, 1.0, 0.0))
        cycling = float(um.electricity(U, 2.0, 28.0, 7.0, 1.0, 3.0))
        self.assertAlmostEqual(cycling - steady, 3.0 * U["stop_kwh"])

    def test_a_restart_costs_one_stop(self):
        n = 24
        drive = {"outdoor": np.full(n, 7.0), "pv": np.zeros(n), "household": np.full(n, 0.3),
                 "wind": np.full(n, 2.0), "on": np.ones(n), "tank": np.zeros(n), "target": np.full(n, 36.0)}
        x0 = np.array([24.0, 20.5, 24.0, 20.0])
        e_on = np.asarray(um.simulate(P, U, x0, drive, carry0=(1.0, 0.0, 1e9))[2]).sum() * um.STEP_H
        e_restart = np.asarray(um.simulate(P, U, x0, drive, carry0=(0.0, 0.0, 1e9))[2]).sum() * um.STEP_H
        self.assertAlmostEqual(e_restart - e_on, U["stop_kwh"], places=6)

    def test_no_heat_and_no_electricity_while_off(self):
        n = 24
        drive = {"outdoor": np.full(n, 7.0), "pv": np.zeros(n), "household": np.full(n, 0.3),
                 "wind": np.full(n, 2.0), "on": np.zeros(n), "tank": np.zeros(n), "target": np.full(n, 30.0)}
        xs, q, e, lw, _ = um.simulate(P, U, np.array([24.0, 20.5, 24.0, 20.0]), drive)
        self.assertEqual(float(np.abs(np.asarray(q)).max()), 0.0)
        self.assertEqual(float(np.abs(np.asarray(e)).max()), 0.0)
        self.assertEqual(np.asarray(xs).shape, (n, 4))


@unittest.skipUnless(HAVE_JAX, "the modelling stack (jax) is not installed")
class PlannerWithUnitModel(unittest.TestCase):
    def test_plan_on_the_unit_model_keeps_the_limits(self):
        cfg = costs.load()
        start = dt.datetime(2026, 12, 4, 5, tzinfo=dt.timezone.utc)
        fc = plan.Forecast(start, np.full(plan.HOURS, 8.0), np.zeros(plan.HOURS), np.full(plan.HOURS, 0.3),
                           np.full(plan.HOURS, 0.4), np.full(plan.HOURS, 2.0))
        state = plan.State(np.array([22.0, 19.8, 21.5, 19.0]), 0.5, 0.5)
        planner = plan.Planner(P, U, cfg, simulate=um.simulate,
                               stored_heat_cop=lambda outdoor: float(um.cop(U, 30.0, outdoor, 4.0)))
        pl = planner.make(fc, state, np.zeros(plan.HOURS))
        self.assertEqual(pl["on"].shape, (plan.HOURS,))
        lw = pl["leaving_water"][np.isfinite(pl["leaving_water"])]
        self.assertTrue((lw <= cfg["limits"]["leaving_water_max_c"] + U["cycle_frac"] * um.OVERSHOOT_K).all())

    def test_the_wide_family_is_at_least_as_cheap_and_may_stay_off_longer(self):
        cfg = costs.load()
        start = dt.datetime(2026, 12, 4, 5, tzinfo=dt.timezone.utc)
        fc = plan.Forecast(start, np.full(plan.HOURS, 10.0), np.zeros(plan.HOURS), np.full(plan.HOURS, 0.3),
                           np.full(plan.HOURS, 0.4), np.full(plan.HOURS, 2.0))
        state = plan.State(np.array([24.0, 21.5, 24.0, 21.0]), 0.5, 0.5)  # a warm house on a mild day
        cop_at = lambda outdoor: float(um.cop(U, 30.0, outdoor, 4.0))
        narrow = plan.Planner(P, U, cfg, simulate=um.simulate, stored_heat_cop=cop_at).make(fc, state, np.zeros(plan.HOURS))
        wide = plan.Planner(P, U, cfg, simulate=um.simulate, stored_heat_cop=cop_at, **plan.WIDE).make(
            fc, state, np.zeros(plan.HOURS))
        self.assertLessEqual(wide["cost"]["total"], narrow["cost"]["total"] + 1e-6)
        self.assertGreaterEqual(int((narrow["on"] == 0).sum()), 1)
        self.assertGreaterEqual(int((wide["on"] == 0).sum()), int((narrow["on"] == 0).sum()))

    def test_the_wide_family_gives_the_shift_in_effect(self):
        cfg = costs.load()
        start = dt.datetime(2026, 12, 4, 5, tzinfo=dt.timezone.utc)
        outdoor = np.full(plan.HOURS, 12.0)  # the curve is at its floor of 25 °C: no shift below 0 does anything
        fc = plan.Forecast(start, outdoor, np.zeros(plan.HOURS), np.full(plan.HOURS, 0.3),
                           np.full(plan.HOURS, 0.4), np.full(plan.HOURS, 2.0))
        state = plan.State(np.array([24.0, 21.5, 24.0, 21.0]), 0.5, 0.5)
        pl = plan.Planner(P, U, cfg, simulate=um.simulate, **plan.WIDE).make(fc, state, np.zeros(plan.HOURS))
        self.assertTrue((np.abs(pl["shift"]) <= 10).all())  # what the unit's shift takes
        target = 25.0 + pl["shift"]
        self.assertTrue((target >= cfg["limits"]["leaving_water_min_c"] - 1e-9).all())
        self.assertTrue((target <= cfg["limits"]["leaving_water_max_c"] + 1e-9).all())


if __name__ == "__main__":
    unittest.main()
