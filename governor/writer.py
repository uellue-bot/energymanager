"""The only code in the project that writes to the heat pump (change research-governor,
design decisions 2, 5, 9, 12). Everything else in the governor reads.

Home Assistant's REST API carries the writes: the leaving-water shift
(number.altherma_austrittswasser_offset) and room heating on/off
(climate.altherma_leaving_water_temperature). Before each write the limits are checked:
the shift's range, the leaving water the write asks for, and the day's write budget. A write
counts as done once Home Assistant accepts it and the entity shows the value; anything else
raises Stop, and the governor stops writing (spec "Failure stops the governor"). Nothing
here retries.
"""
import json
import ssl
import time
import urllib.error
import urllib.request

SHIFT = "number.altherma_austrittswasser_offset"
HEATING = "climate.altherma_leaving_water_temperature"
SHIFT_RANGE = (-10, 10)          # the entity's min and max (seen on the host, 2026-12-19)
LEAVING_WATER = (25.0, 37.0)     # the unit's limits [9-01], [9-00]
PLANNED_WRITES = 20              # a test is planned with at most this many (principal, 2026-12-19)
MAX_WRITES = 40                  # never more in a local day: the 41st is a failure
CONFIRM_S = 15 * 60              # the entity must show the written value within this
CONFIRM_POLL_S = 30


class Stop(Exception):
    """Something went wrong; the governor writes nothing more until the principal selects it again."""


class Deselected(Exception):
    """The research governor is no longer selected: the write is not made, nothing went wrong."""


class HomeAssistant:
    """Home Assistant's REST API with a long-lived token."""

    def __init__(self, url, token, cafile=None, timeout=30):
        self.url, self.token, self.timeout = url.rstrip("/"), token, timeout
        self.context = ssl.create_default_context(cafile=cafile) if cafile else None

    def _request(self, path, body=None):
        req = urllib.request.Request(self.url + path, method="POST" if body is not None else "GET",
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.token}",
                                              "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout, context=self.context) as r:
            return json.loads(r.read() or b"null")

    def state(self, entity):
        """The entity's state object (state, attributes, last_changed)."""
        return self._request(f"/api/states/{entity}")

    def call(self, domain, service, data):
        return self._request(f"/api/services/{domain}/{service}", data)


class Writer:
    """Writes the shift and room heating on/off within the limits and the write budget.

    record(entity, value, result) stores each write and returns nothing; writes_today() counts
    the writes of the current local day, dry runs included; allowed() is read just before each
    write and must say that the research governor is still selected."""

    def __init__(self, ha, record, writes_today, dry_run=False, sleep=time.sleep, clock=time.monotonic,
                 allowed=lambda: True):
        self.ha, self.record, self.writes_today, self.dry_run = ha, record, writes_today, dry_run
        self.sleep, self.clock, self.allowed = sleep, clock, allowed

    def set_shift(self, shift, leaving_water_c):
        """Set the shift; leaving_water_c is the leaving water the governor asks for with it."""
        if shift != int(shift) or not SHIFT_RANGE[0] <= shift <= SHIFT_RANGE[1]:
            raise Stop(f"shift {shift} outside {SHIFT_RANGE[0]}..{SHIFT_RANGE[1]}")
        if not LEAVING_WATER[0] <= leaving_water_c <= LEAVING_WATER[1]:
            raise Stop(f"leaving water {leaving_water_c:.1f} °C outside {LEAVING_WATER[0]:.0f}..{LEAVING_WATER[1]:.0f} °C")
        self._write(SHIFT, float(int(shift)), "number", "set_value", {"entity_id": SHIFT, "value": int(shift)},
                    lambda s: _number(s["state"]) == int(shift))

    def set_heating(self, on):
        mode = "heat" if on else "off"
        self._write(HEATING, mode, "climate", "set_hvac_mode", {"entity_id": HEATING, "hvac_mode": mode},
                    lambda s: s["state"] == mode)

    def _write(self, entity, value, domain, service, data, shows):
        n = self.writes_today()
        if n >= MAX_WRITES:
            self.record(entity, value, f"refused: {n} writes today, at most {MAX_WRITES}")
            raise Stop(f"write budget used up: {n} writes today, at most {MAX_WRITES}")
        if not self.allowed():
            raise Deselected(f"not writing {value} to {entity}: the research governor is no longer selected")
        if self.dry_run:
            self.record(entity, value, "dry run")
            return
        try:
            self.ha.call(domain, service, data)
        except Exception as e:  # any error of the call: counted, recorded, a stop
            self.record(entity, value, f"failed: {type(e).__name__}: {e}")
            raise Stop(f"writing {value} to {entity} failed: {type(e).__name__}: {e}") from e
        start = self.clock()
        while True:
            try:
                if shows(self.ha.state(entity)):
                    self.record(entity, value, "done")
                    return
            except (urllib.error.URLError, OSError, ValueError, KeyError):
                pass  # a read while waiting may fail; only the deadline decides
            if self.clock() - start >= CONFIRM_S:
                self.record(entity, value, f"not confirmed within {CONFIRM_S // 60} min")
                raise Stop(f"{entity} does not show {value} {CONFIRM_S // 60} minutes after the write")
            self.sleep(CONFIRM_POLL_S)


def _number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None
