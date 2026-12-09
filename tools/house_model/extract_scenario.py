"""Write hourly weather and PV for a scenario period as CSV to stdout, for scenario.py.

Runs on the automation PC as the bot user, with the standard library only:

    ssh automation 'python3 -I - 2026-02-01 2026-02-21' < tools/house_model/extract_scenario.py > DATA/feb.csv

Arguments: the first and the last UTC day. Weather (temperature, wind, shortwave radiation)
from Open-Meteo's historical archive; the request carries the site's coordinates from the
deployment's .env, the same ones the forecast archive sends every hour. PV: the inverter's
daily total (both strings, from the collector, opened read-only), spread over the day's
hours in proportion to the radiation. Nothing else leaves the PC.
"""
import json
import os
import sqlite3
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

COLLECTOR = "/srv/energymanager-data/collector/collector.sqlite"
ENV = os.path.expanduser("~/energymanager/.env")  # the deployment's clone in the bot user's home
first, last = sys.argv[1], sys.argv[2]

env = {}
for line in open(ENV):
    line = line.strip()
    if "=" in line and not line.startswith("#"):
        key, value = line.split("=", 1)
        env[key] = value.strip().strip('"')
query = urllib.parse.urlencode({"latitude": env["EM_LATITUDE"], "longitude": env["EM_LONGITUDE"],
                                "start_date": first, "end_date": last, "timezone": "GMT", "wind_speed_unit": "ms",
                                "hourly": "temperature_2m,wind_speed_10m,shortwave_radiation"})
with urllib.request.urlopen("https://archive-api.open-meteo.com/v1/archive?" + query, timeout=60) as r:
    hourly = json.load(r)["hourly"]

# Daily records are stamped at the day's end by the inverter's clock (set to UTC); an hour
# back from the stamp is inside the day they count.
col = sqlite3.connect(f"file:{COLLECTOR}?mode=ro", uri=True)
pv_day = {}
for series in ("logger.day_ea_log_ts", "logger.day_eb_log_ts"):
    one = {}  # one record per day: a day stored again under another clock era counts once
    for ts, wh in col.execute("SELECT utc_ts, value FROM log_record WHERE series = ? ORDER BY utc_ts", (series,)):
        one[(datetime.fromtimestamp(ts, timezone.utc) - timedelta(hours=1)).date().isoformat()] = wh / 1000
    for day, kwh in one.items():
        pv_day[day] = pv_day.get(day, 0.0) + kwh

# Open-Meteo gives radiation as the mean of the preceding hour: the value stamped t + 1 h
# belongs to the hour starting at t.
radiation = hourly["shortwave_radiation"][1:] + [0.0]
radiation_day = {}
for t, rad in zip(hourly["time"], radiation):
    radiation_day[t[:10]] = radiation_day.get(t[:10], 0.0) + (rad or 0.0)
print("utc_hour,temperature_2m,wind_speed_10m_ms,pv_kwh")
for t, temp, wind, rad in zip(hourly["time"], hourly["temperature_2m"], hourly["wind_speed_10m"], radiation):
    day = t[:10]
    pv = pv_day.get(day)
    share = (rad or 0.0) / radiation_day[day] if radiation_day[day] > 0 else 0.0
    print(f"{t},{'' if temp is None else temp},{'' if wind is None else wind},"
          f"{'' if pv is None else round(pv * share, 3)}")
