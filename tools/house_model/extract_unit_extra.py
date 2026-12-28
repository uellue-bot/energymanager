"""Write the leaving-water shift and the comfort votes as CSV to stdout, for refit.py.

Runs on the automation PC as the bot user, with the standard library only, and opens
Home Assistant's recorder database read-only:

    ssh automation 'python3 -I - 2026-11-21T12:00' < tools/house_model/extract_unit_extra.py > DATA/extra.csv

The argument is the first time, in UTC. Rows: kind ("shift" or "vote"), UTC time (ISO 8601),
value. The shift is the unit's leaving-water offset as Home Assistant read it (recorded from
2026-12-19 on); a vote is each comfort vote once, at the time it was cast (attribute voted_at).
The output shows when the house was occupied: keep it outside the repository.
"""
import datetime as dt
import json
import sqlite3
import sys

HA_DB = "/srv/energymanager-data/homeassistant/home-assistant_v2.db"


def rows(ha, entity, t0):
    return ha.execute("SELECT s.last_updated_ts, s.state, a.shared_attrs FROM states s JOIN states_meta m"
                      " ON s.metadata_id = m.metadata_id LEFT JOIN state_attributes a ON s.attributes_id = a.attributes_id"
                      " WHERE m.entity_id = ? AND s.last_updated_ts >= ? ORDER BY 1", (entity, t0)).fetchall()


def main(first):
    ha = sqlite3.connect(f"file:{HA_DB}?mode=ro", uri=True)
    t0 = dt.datetime.fromisoformat(first).replace(tzinfo=dt.timezone.utc).timestamp()
    iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="seconds")
    print("kind,utc,value")
    for t, state, _ in rows(ha, "number.altherma_austrittswasser_offset", t0):
        if state not in ("unknown", "unavailable"):
            print(f"shift,{iso(t)},{state}")
    seen = set()
    for _, state, attrs in rows(ha, "sensor.comfort_vote", t0):
        voted_at = json.loads(attrs or "{}").get("voted_at")
        if voted_at and voted_at not in seen and state not in ("unknown", "unavailable"):
            seen.add(voted_at)
            print(f"vote,{iso(dt.datetime.fromisoformat(voted_at).timestamp())},{state}")


if __name__ == "__main__":
    main(sys.argv[1])
