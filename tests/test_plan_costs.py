"""Tests for tools/house_model/costs.py and plan_costs.toml (spec room-heating-plan:
comfort, too-warm and floor wear costs, cost figures in one place). Synthetic data only."""

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools" / "house_model"))
import costs  # noqa: E402

CFG = costs.load()
DAY = [datetime(2026, 12, 4) + timedelta(hours=h) for h in range(24)]


class Anchors(unittest.TestCase):
    def test_day_at_the_edge_costs_nothing(self):
        temps = [costs.edge(h, CFG) for h in DAY]
        self.assertEqual(costs.comfort(temps, DAY, CFG), 0.0)

    def test_day_two_kelvin_below_costs_ten_percent_of_a_day_of_rent(self):
        temps = [costs.edge(h, CFG) - 2 for h in DAY]
        self.assertAlmostEqual(costs.comfort(temps, DAY, CFG), 1500 * 12 / 365.25 * 0.10, delta=0.05)

    def test_night_widens_the_band_but_not_upwards(self):
        day = CFG["comfort"]["edge_c"]
        self.assertEqual(costs.edge(datetime(2026, 12, 4, 22, 0), CFG), day - 1)  # 1 K since 2026-12-29
        self.assertEqual(costs.edge(datetime(2026, 12, 4, 5, 29), CFG), day - 1)
        self.assertEqual(costs.edge(datetime(2026, 12, 4, 5, 30), CFG), day)
        self.assertEqual(costs.edge(datetime(2026, 12, 4, 21, 29), CFG), day)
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

    def test_energy(self):
        self.assertAlmostEqual(costs.energy(10.0, 5.0, CFG), 3.0 - 0.4)

    def test_every_figure_has_a_place(self):
        for section in ("energy", "comfort", "too_warm", "floor_wear", "limits"):
            self.assertIn(section, CFG)


if __name__ == "__main__":
    unittest.main()
