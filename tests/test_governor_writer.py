"""Tests for governor/writer.py, the only code that writes to the heat pump (spec
heat-pump-governor: limits, write budget (E36), failure stops the governor (E34)). A stub stands
in for Home Assistant; nothing here talks to a network."""

import sys
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "governor"))
import writer  # noqa: E402


class StubHA:
    """Home Assistant as far as the writer sees it: a service call changes the entity's state,
    unless show is False (the cloud did not take it) or refuse is set (the call fails)."""

    def __init__(self, show=True, refuse=None):
        self.states = {writer.SHIFT: "0.0", writer.HEATING: "heat"}
        self.calls, self.show, self.refuse = [], show, refuse

    def call(self, domain, service, data):
        if self.refuse:
            raise self.refuse
        self.calls.append((domain, service, data))
        if self.show:
            self.states[data["entity_id"]] = str(float(data["value"])) if "value" in data else data["hvac_mode"]

    def state(self, entity):
        return {"state": self.states[entity]}


class Clock:
    def __init__(self):
        self.t = 0.0

    def sleep(self, s):
        self.t += s

    def __call__(self):
        return self.t


def make(ha, writes=0, dry_run=False):
    rows, clock = [], Clock()
    w = writer.Writer(ha, lambda e, v, r: rows.append((e, v, r)), lambda: writes + len(rows), dry_run,
                      clock.sleep, clock)
    return w, rows


class TestWriter(unittest.TestCase):
    def test_shift_written_and_confirmed(self):
        ha = StubHA()
        w, rows = make(ha)
        w.set_shift(3, 28.0)
        self.assertEqual(ha.calls, [("number", "set_value", {"entity_id": writer.SHIFT, "value": 3})])
        self.assertEqual(rows, [(writer.SHIFT, 3.0, "done")])

    def test_heating_off_and_on(self):
        ha = StubHA()
        w, rows = make(ha)
        w.set_heating(False)
        w.set_heating(True)
        self.assertEqual([c[2]["hvac_mode"] for c in ha.calls], ["off", "heat"])
        self.assertEqual([r[2] for r in rows], ["done", "done"])

    def test_limits_checked_before_writing(self):
        ha = StubHA()
        w, rows = make(ha)
        for shift, lw in ((11, 30.0), (-11, 30.0), (2.5, 30.0), (3, 24.0), (3, 38.0)):
            with self.subTest(shift=shift, lw=lw), self.assertRaises(writer.Stop):
                w.set_shift(shift, lw)
        self.assertEqual(ha.calls, [])
        self.assertEqual(rows, [])

    def test_41st_write_refused(self):  # E36
        ha = StubHA()
        w, rows = make(ha, writes=40)
        with self.assertRaises(writer.Stop):
            w.set_shift(1, 28.0)
        self.assertEqual(ha.calls, [])
        self.assertTrue(rows[0][2].startswith("refused"))

    def test_40th_write_allowed(self):
        ha = StubHA()
        w, rows = make(ha, writes=39)
        w.set_shift(1, 28.0)
        self.assertEqual(len(ha.calls), 1)

    def test_refused_call_stops_without_retry(self):  # E34
        ha = StubHA(refuse=urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None))
        w, rows = make(ha)
        with self.assertRaises(writer.Stop):
            w.set_heating(False)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0][2].startswith("failed"))

    def test_unconfirmed_write_stops(self):
        ha = StubHA(show=False)
        w, rows = make(ha)
        with self.assertRaises(writer.Stop):
            w.set_shift(2, 27.0)
        self.assertEqual(len(ha.calls), 1)  # written once, then only read
        self.assertIn("not confirmed", rows[0][2])

    def test_dry_run_makes_no_call(self):
        ha = StubHA()
        w, rows = make(ha, dry_run=True)
        w.set_shift(2, 27.0)
        w.set_heating(False)
        self.assertEqual(ha.calls, [])
        self.assertEqual([r[2] for r in rows], ["dry run", "dry run"])

    def test_not_written_when_deselected(self):  # read just before each write
        ha = StubHA()
        rows, clock = [], Clock()
        w = writer.Writer(ha, lambda e, v, r: rows.append((e, v, r)), lambda: 0, False, clock.sleep, clock,
                          allowed=lambda: False)
        with self.assertRaises(writer.Deselected):
            w.set_heating(False)
        self.assertEqual((ha.calls, rows), ([], []))

    def test_any_error_of_the_call_is_a_stop(self):
        import http.client
        ha = StubHA(refuse=http.client.IncompleteRead(b""))
        w, rows = make(ha)
        with self.assertRaises(writer.Stop):
            w.set_shift(1, 28.0)
        self.assertTrue(rows[0][2].startswith("failed"))

    def test_dry_run_counts_against_the_budget(self):
        ha = StubHA()
        w, rows = make(ha, writes=40, dry_run=True)
        with self.assertRaises(writer.Stop):
            w.set_shift(2, 27.0)


if __name__ == "__main__":
    unittest.main()
