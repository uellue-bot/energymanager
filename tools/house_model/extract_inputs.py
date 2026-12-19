"""Write the house model's inputs on a 5-minute grid as CSV to stdout.

Runs on the automation PC as the bot user, with the standard library only, and opens
Home Assistant's recorder database read-only (design/research/house-model-first-look.md):

    ssh automation 'python3 -I - 2026-11-21T12:00' < tools/house_model/extract_inputs.py > DATA/grid.csv

The argument is the grid's first time, in UTC. The output shows when the heating was off and so
when the house was empty: keep it outside the repository. The shadow run (shadow/shadow.py)
imports grid() for the same columns.

Columns: room temperatures (dining room, upper corridor), the heat pump's outdoor,
leaving-water and tank temperatures, the heating and water-heater states, 3 x the
smallest household phase power as the heat pump's power (`proxy_w`, research note
house-model-data.md), total household load and PV power, and the household power of
each phase, as 5-minute means of a 30 s
grid over [t, t + 5 min), while temperatures and states are the value at t; the powers so
lead by 2.5 minutes, which the model's time constants make negligible. Home Assistant
writes a row only when a value changes, so temperatures and states are held until the
next row (24 h for the room thermometers, 12 h otherwise); "unavailable" counts as missing.
"""
import datetime as dt
import sqlite3
import sys

HA_DB = "/srv/energymanager-data/homeassistant/home-assistant_v2.db"
STEP = 300
HOLD = 12 * 3600


def number(state):
    try:
        return float(state)
    except (TypeError, ValueError):
        return None


def grid(ha, t0, t1):
    """The columns on the 5-minute grid from t0 to t1 (Unix seconds, multiples of STEP), from
    Home Assistant's recorder database ha. Returns the grid times and a dict of columns."""
    def rows(entity):
        return ha.execute("SELECT s.last_updated_ts, s.state FROM states s JOIN states_meta m"
                          " ON s.metadata_id = m.metadata_id WHERE m.entity_id = ?"
                          " AND s.last_updated_ts >= ? AND s.last_updated_ts < ? ORDER BY 1",
                          (entity, t0 - 86400, t1)).fetchall()

    def held(entity, hold, numeric=True):
        """The last value at each grid time, if not older than hold seconds."""
        r, out, i, last, last_t = rows(entity), [], 0, None, None
        for t in range(t0, t1, STEP):
            while i < len(r) and r[i][0] <= t:
                v = r[i][1]
                v = number(v) if numeric else (None if v in ("unavailable", "unknown") else v)
                last, last_t = v, r[i][0]
                i += 1
            out.append(last if last_t is not None and t - last_t <= hold else None)
        return out

    def mean(entities, combine=lambda v: v[0], hold=900, sub=30):
        """Mean over each 5-minute step of a 30 s grid; combine merges the entities' values."""
        rs = [rows(e) for e in entities]
        idx, last, last_t = [0] * len(rs), [None] * len(rs), [None] * len(rs)
        out = []
        for t in range(t0, t1, STEP):
            acc, n = 0.0, 0
            for u in range(t, t + STEP, sub):
                vals = []
                for k, r in enumerate(rs):
                    while idx[k] < len(r) and r[idx[k]][0] <= u:
                        last[k], last_t[k] = number(r[idx[k]][1]), r[idx[k]][0]
                        idx[k] += 1
                    vals.append(last[k] if last_t[k] is not None and u - last_t[k] <= hold else None)
                if None not in vals:
                    acc += combine(vals)
                    n += 1
            out.append(acc / n if n >= 8 else None)
        return out

    cols = {
        "dining": held("sensor.dining_room_temperature", 24 * 3600),
        "corridor": held("sensor.upper_corridor_temperature", 24 * 3600),
        "outdoor_onecta": held("sensor.altherma_climatecontrol_aussentemperatur", HOLD),
        "leaving_water": held("sensor.altherma_climatecontrol_austrittswasser_temperatur", HOLD),
        "tank": held("sensor.altherma_domestichotwatertank_tanktemperatur", HOLD),
        # the zone's climate entity; daikin_onecta v6 removed climate.altherma_leaving_water_offset,
        # whose on/off history was the same (checked over 30 days, 2026-12-19)
        "heating": held("climate.altherma_leaving_water_temperature", HOLD, numeric=False),
        "water_heater": held("water_heater.altherma", HOLD, numeric=False),
        "proxy_w": mean([f"sensor.rct_power_storage_consumer_power_p{i}" for i in (1, 2, 3)],
                        combine=lambda v: 3 * min(v)),
        "load_w": mean(["sensor.rct_power_storage_consumer_power"]),
        "pv_w": mean(["sensor.rct_power_storage_all_generators_power"]),
        # each phase on its own: a fingerprint of what runs (the vehicles charge single-phase at
        # about 450 and 800 W, on a phase that depends on the socket), to separate it later
        **{f"phase{i}_w": mean([f"sensor.rct_power_storage_consumer_power_p{i}"]) for i in (1, 2, 3)},
    }
    return list(range(t0, t1, STEP)), cols


def main(first):
    ha = sqlite3.connect(f"file:{HA_DB}?mode=ro", uri=True)
    t0 = int(dt.datetime.fromisoformat(first).replace(tzinfo=dt.timezone.utc).timestamp())
    t1 = int(dt.datetime.now(dt.timezone.utc).timestamp()) // STEP * STEP
    times, cols = grid(ha, t0, t1)
    out = sys.stdout
    out.write("utc," + ",".join(cols) + "\n")
    for k, t in enumerate(times):
        cells = []
        for c in cols.values():
            v = c[k]
            cells.append("" if v is None else f"{v:.2f}" if isinstance(v, float) else str(v))
        out.write(dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M") + "," + ",".join(cells) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
