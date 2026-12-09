"""Write the forecasts as issued before each planning start as CSV to stdout, for replay.py.

Runs on the automation PC as the bot user, with the standard library only:

    ssh automation 'python3 -I - 2026-11-30T00:00 2026-12-19T00:00 6' < tools/house_model/extract_forecasts.py > DATA/forecasts.csv

Arguments: the first and the last planning start (UTC) and the hours between starts.
A plan for a start on the full hour is made at a quarter past, after that hour's headroom
forecast (which covers 48 h from its own quarter hour). For each start and each of the next
48 hours: the outdoor temperature of the latest Open-Meteo forecast fetched before then,
and the PV energy of the latest headroom forecast made before then (forecast.solar or
Open-Meteo, with the measured loss factor; summed per hour, empty unless all four quarter
hours are there). Also the battery's state of charge last read in the hour before the plan
is made, empty if none. Databases are opened read-only; nothing leaves the PC.
"""
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

FORECASTS = "/srv/energymanager-data/forecasts/forecasts.sqlite"
COLLECTOR = "/srv/energymanager-data/collector/collector.sqlite"
HOURS = 48


def utc(text):
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


first, last, every = utc(sys.argv[1]), utc(sys.argv[2]), int(sys.argv[3])
fc = sqlite3.connect(f"file:{FORECASTS}?mode=ro", uri=True)
col = sqlite3.connect(f"file:{COLLECTOR}?mode=ro", uri=True)
print("issued_at,hour,temperature_2m,pv_kwh,soc")
start = first
while start <= last:
    key = (start + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = fc.execute("SELECT body FROM fetch WHERE service = 'open-meteo' AND http_status = 200"
                     " AND fetched_at < ? ORDER BY fetched_at DESC LIMIT 1", (key,)).fetchone()
    temps = {}
    if row:
        hourly = json.loads(row[0])["hourly"]
        temps = {utc(t): v for t, v in zip(hourly["time"], hourly["temperature_2m"]) if v is not None}
    made = fc.execute("SELECT max(made_at) FROM headroom_forecast WHERE made_at < ?", (key,)).fetchone()[0]
    pv = {}
    if made:
        quarters = {}
        for step, kwh in fc.execute("SELECT step_start, pv_kwh FROM headroom_forecast WHERE made_at = ?", (made,)):
            hour = utc(step).replace(minute=0, second=0)
            pv[hour] = pv.get(hour, 0.0) + kwh
            quarters[hour] = quarters.get(hour, 0) + 1
        pv = {h: v for h, v in pv.items() if quarters[h] == 4}  # a partly covered hour counts as missing
    soc = col.execute("SELECT value FROM state WHERE object = 'battery.soc' AND read_at < ? AND read_at >= ?"
                      " ORDER BY read_at DESC LIMIT 1",
                      (key, (start - timedelta(minutes=45)).strftime("%Y-%m-%dT%H:%M:%SZ"))).fetchone()
    for k in range(HOURS):
        hour = start + timedelta(hours=k)
        t, p = temps.get(hour), pv.get(hour)
        print(f"{start.strftime('%Y-%m-%dT%H:%M')},{hour.strftime('%Y-%m-%dT%H:%M')},{'' if t is None else t},"
              f"{'' if p is None else round(p, 3)},{'' if soc is None else soc[0]}")
    start += timedelta(hours=every)
