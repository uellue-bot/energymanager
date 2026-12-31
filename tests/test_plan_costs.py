"""Tests for tools/house_model/costs.py and plan_costs.toml (spec room-heating-plan:
comfort, too-warm and floor wear costs, cost figures in one place). Synthetic data only."""

import importlib.util
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools" / "house_model"))
import costs  # noqa: E402

CFG = costs.load()
DAY = [datetime(2026, 12, 4) + timedelta(hours=h) for h in range(24)]


EDGES = [costs.edge(h, CFG) for h in DAY]


class Figures(unittest.TestCase):
    def test_night_widens_the_band(self):
        day = CFG["comfort"]["edge_c"]
        self.assertEqual(costs.edge(datetime(2026, 12, 4, 22, 0), CFG), day - 1)  # 1 K since 2026-12-29
        self.assertEqual(costs.edge(datetime(2026, 12, 4, 5, 29), CFG), day - 1)
        self.assertEqual(costs.edge(datetime(2026, 12, 4, 5, 30), CFG), day)
        self.assertEqual(costs.edge(datetime(2026, 12, 4, 21, 29), CFG), day)

    def test_energy(self):
        self.assertAlmostEqual(costs.energy(10.0, 5.0, CFG), 3.0 - 0.4)

    def test_every_figure_has_a_place(self):
        for section in ("energy", "comfort", "too_warm", "floor_wear", "limits"):
            self.assertIn(section, CFG)


@unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy is not installed")
class Anchors(unittest.TestCase):
    def test_the_floor_moves_the_temperature_the_comfort_term_judges(self):  # principal, 2026-12-31, items 254, 255
        cfg = {"comfort": {"floor_weight": 0.2, "floor_gap_at_0c_k": 4.9, "floor_gap_per_outdoor_k": -0.165,
                           "floor_gap_min_k": 2.8}}
        self.assertAlmostEqual(float(costs.usual_floor_gap(5.0, cfg)), 4.075)
        self.assertAlmostEqual(float(costs.usual_floor_gap(15.0, cfg)), 2.8)   # the curve at its lowest
        self.assertAlmostEqual(float(costs.felt(19.6, 23.675, 5.0, cfg)), 19.6)   # the gap of regular operation
        self.assertAlmostEqual(float(costs.felt(19.6, 24.5, 0.0, cfg)), 19.6)     # and in colder weather
        self.assertAlmostEqual(float(costs.felt(19.6, 20.4, 5.0, cfg)), 18.945)   # hours after heating went off
        self.assertAlmostEqual(float(costs.felt(19.0, 25.075, 5.0, cfg)), 19.4)   # a floor 2 K warmer than usual (item 255)
        self.assertAlmostEqual(float(costs.felt(19.6, 20.4, 5.0, {"comfort": {}})), 19.6)  # without a weight: the thermometer
        for outdoor in (-5.0, 5.0, 15.0):  # the configured figures, the lowest gap included
            self.assertEqual(costs.felt(19.6, 20.4, outdoor, CFG), costs.felt(19.6, 20.4, outdoor, cfg))

    def test_day_at_the_edge_costs_nothing(self):
        self.assertEqual(costs.comfort(EDGES, EDGES, CFG), 0.0)

    def test_day_two_kelvin_below_costs_ten_percent_of_a_day_of_rent(self):
        temps = [e - 2 for e in EDGES]
        self.assertAlmostEqual(costs.comfort(temps, EDGES, CFG), 1500 * 12 / 365.25 * 0.10, delta=0.05)

    def test_share_of_the_rent_between_and_beyond_the_points(self):
        # share_points: 1 K 5 %, 2 K 10 %, 3 K 25 %, ..., 8 K 70 %
        shares = costs.share([-1.0, 0.0, 0.5, 1.0, 2.5, 8.0, 20.0], CFG)
        for got, want in zip(shares, [0.0, 0.0, 0.025, 0.05, 0.175, 0.70, 0.70]):
            self.assertAlmostEqual(got, want)

    def test_floor_wear_is_the_average_stepped_hour_by_hour(self):
        f = CFG["floor_wear"]
        water = [30.0, 36.0, None, 37.0, 33.5, float("nan"), 35.0] * 9
        k = f["anchor_eur_per_day"] / 24 / (f["anchor_c"] - f["threshold_c"]) ** 2
        want, history = 0.0, [1.2]   # an average of 1.2 K before, as one hour of history weighs it
        e0 = costs.wear_average(history, CFG)
        for n, lw in enumerate(water):
            excess = 0.0 if lw is None or lw != lw else max(0.0, lw - f["threshold_c"])
            history.append(excess)
            want += k * costs.wear_average(history, CFG) ** 2
        cost, e = costs.floor_wear(water, e0, CFG)
        self.assertAlmostEqual(cost, want, places=9)
        self.assertAlmostEqual(e, costs.wear_average(history, CFG), places=12)

    def test_the_night_does_not_move_the_too_warm_threshold(self):
        self.assertGreater(costs.too_warm([22.0], CFG), 0.0)

    def test_full_day_at_23_costs_five_euros(self):
        self.assertAlmostEqual(costs.too_warm([23.0] * 24, CFG), 5.0)
        self.assertEqual(costs.too_warm([21.0] * 24, CFG), 0.0)

    def test_lasting_spell_at_37_costs_twenty_euros_a_day(self):
        start = costs.wear_average([5.0] * 24 * 60, CFG)
        cost, _ = costs.floor_wear([37.0] * 24, start, CFG)
        self.assertAlmostEqual(cost, 20.0, delta=0.05)

    def test_wear_builds_up_over_days(self):
        first_day, e = costs.floor_wear([37.0] * 24, 0.0, CFG)
        for _ in range(5):
            day, e = costs.floor_wear([37.0] * 24, e, CFG)
        self.assertLess(first_day, 1.0)
        self.assertGreater(day, 10 * first_day)

    def test_hot_history_makes_the_same_settings_dearer(self):
        hot = costs.wear_average([5.0] * 72, CFG)
        mild = costs.wear_average([0.0] * 72, CFG)
        self.assertGreater(costs.floor_wear([35.0] * 6, hot, CFG)[0], costs.floor_wear([35.0] * 6, mild, CFG)[0])

    def test_heating_off_counts_as_no_excess(self):
        self.assertEqual(costs.floor_wear([float("nan"), None], 0.0, CFG), (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
