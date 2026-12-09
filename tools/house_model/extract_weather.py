"""Write hourly outdoor temperature and wind for the house model as CSV to stdout.

Runs on the automation PC as the bot user, with the standard library only:

    ssh automation 'python3 -I - 2026-11-20 20' < tools/house_model/extract_weather.py > DATA/weather.csv

Arguments: the first UTC day, and how many past days to fetch wind for.
- Temperature: Open-Meteo's history as the forecast archive keeps it, and for the hours
  after its end, the forecast fetched within the same hour (database opened read-only).
- Wind: not archived yet, so fetched once from Open-Meteo's forecast API with
  `past_days`; the request carries the site's coordinates from the deployment's .env,
  the same ones the forecast archive sends every hour. Nothing else leaves the PC.
"""
import json
import os
import sqlite3
import sys
import urllib.parse
import urllib.request

ARCHIVE_DB = "/srv/energymanager-data/forecasts/forecasts.sqlite"
ENV = os.path.expanduser("~/energymanager/.env")  # the deployment's clone in the bot user's home
start, past_days = sys.argv[1], int(sys.argv[2])

db = sqlite3.connect(f"file:{ARCHIVE_DB}?mode=ro", uri=True)
history, forecast = {}, {}
for (body,) in db.execute("SELECT body FROM fetch WHERE service = 'open-meteo-history'"
                          " AND http_status = 200 ORDER BY fetched_at"):
    hourly = json.loads(body)["hourly"]
    for t, v in zip(hourly["time"], hourly["temperature_2m"]):
        if v is not None:
            history[t] = v
for fetched, body in db.execute("SELECT fetched_at, body FROM fetch WHERE service = 'open-meteo'"
                                " AND http_status = 200 ORDER BY fetched_at"):
    hourly = json.loads(body)["hourly"]
    for t, v in zip(hourly["time"], hourly["temperature_2m"]):
        if t == fetched[:13] + ":00" and v is not None:
            forecast[t] = v

env = {}
for line in open(ENV):
    line = line.strip()
    if "=" in line and not line.startswith("#"):
        key, value = line.split("=", 1)
        env[key] = value.strip().strip('"')
query = urllib.parse.urlencode({
    "latitude": env["EM_LATITUDE"], "longitude": env["EM_LONGITUDE"],
    "hourly": "wind_speed_10m,wind_direction_10m,wind_gusts_10m",
    "past_days": past_days, "forecast_days": 1, "timezone": "GMT", "wind_speed_unit": "ms"})
with urllib.request.urlopen("https://api.open-meteo.com/v1/forecast?" + query, timeout=30) as response:
    w = json.load(response)["hourly"]
wind = {t: (s, d, g) for t, s, d, g in zip(w["time"], w["wind_speed_10m"], w["wind_direction_10m"],
                                            w["wind_gusts_10m"])}

print("utc_hour,temperature_2m,temperature_source,wind_speed_10m_ms,wind_direction_10m,wind_gusts_10m_ms")
for t in sorted(set(history) | set(forecast)):
    if t < start or t not in wind or None in wind[t]:
        continue
    source = "history" if t in history else "forecast"
    print(f"{t},{history.get(t, forecast.get(t))},{source}," + ",".join(str(x) for x in wind[t]))
