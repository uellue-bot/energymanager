"""house.flows() against house.derivative(): the heat flows shown on the dashboard's view
"House model" are the ones the model computes with. Skipped where the modelling stack (jax)
is not installed, as in the repository's own test run."""

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HAVE_JAX = importlib.util.find_spec("jax") is not None and importlib.util.find_spec("numpy") is not None

if HAVE_JAX:
    sys.path.insert(0, str(ROOT / "tools" / "house_model"))
    import numpy as np

    import house


@unittest.skipUnless(HAVE_JAX, "needs jax and numpy")
class Flows(unittest.TestCase):
    P = {"C_l": 12.8, "C_u": 104.0, "UA": 0.149, "G_lu": 0.63, "m0": 0.043, "m1": 0.009, "g": 0.054, "w": 0.19,
         "C_s": 1.4}

    def balance(self, x, outdoor, heat, pv, household, wind):
        """Each node's capacity x its rate of change, from the flows: added up here, and as
        flows() gives it."""
        f = {k: np.asarray(v) for k, v in house.flows(self.P, np.asarray(x), outdoor, heat, pv, household, wind).items()}
        sums = [f["heat_ground_kw"] - f["floor_room_ground_kw"],
                f["floor_room_ground_kw"] + f["household_kw"] + f["sun_ground_kw"] - f["loss_ground_kw"] - f["ceiling_kw"],
                f["heat_upper_kw"] - f["floor_room_upper_kw"],
                f["floor_room_upper_kw"] + f["sun_upper_kw"] + f["ceiling_kw"] + f["air_up_kw"] - f["loss_upper_kw"]]
        stored = [f[f"store_{n}_kw"] for n in ("floor_ground", "room_ground", "floor_upper", "room_upper")]
        np.testing.assert_allclose(stored, sums, rtol=1e-6)
        return stored

    def test_the_flows_add_up_to_the_models_rate_of_change(self):
        capacity = np.array(house.capacities(self.P))
        self.assertEqual(tuple(capacity), (1.4, 12.8, 1.4, 104.0))
        # the fitted air flow takes more than the basement ceiling (0.013 kW/K) at any wind;
        # with hardly any air the ceiling's loss counts instead
        for wind, m0 in ((0.0, self.P["m0"]), (8.0, self.P["m0"]), (0.0, 0.001)):
            self.P = {**self.P, "m0": m0}
            x, inputs = [24.0, 19.5, 23.0, 18.0], (3.0, 4.0, 1.5, 0.3, wind)
            expected = np.asarray(house.derivative(self.P, np.array(x), *inputs)) * capacity
            np.testing.assert_allclose(self.balance(x, *inputs), expected, rtol=1e-5)
        ua_b = self.P["UA"] * house.UA_SHARE_BASEMENT
        self.assertGreater(ua_b, 0.001)  # the last case is on the ceiling's side

    def test_many_states_at_once(self):
        xs = np.array([[24.0, 19.5, 23.0, 18.0], [22.0, 20.0, 22.5, 19.0]])
        outdoor, heat, pv = np.array([3.0, -2.0]), np.array([4.0, 0.0]), np.array([1.5, 0.0])
        household, wind = np.array([0.3, 0.5]), np.array([2.0, 2.0])
        both = np.array(self.balance(xs, outdoor, heat, pv, household, wind))
        for i in range(2):
            one = self.balance(xs[i], outdoor[i], heat[i], pv[i], household[i], wind[i])
            np.testing.assert_allclose(both[:, i], one, rtol=1e-6)


if __name__ == "__main__":
    unittest.main()
