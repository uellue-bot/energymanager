"""Check 3 × the smallest household phase power as a proxy for the heat pump's power.

Runs on the automation PC as the bot user, opens both databases read-only and prints
aggregates only (design/research/house-model-data.md):

    ssh automation 'python3 -I -' < tools/check_hp_proxy.py

Compares the proxy with the heat pump's own figures from Onecta: the 2-hour periods per
management point (collector table energy_period) and the daily counters in the Home
Assistant recorder. The phase series go on a 30 s grid; a value is held for at most 15 min,
"unavailable" counts as missing; periods and days below 90 % coverage are skipped.
"""
import datetime as dt
import sqlite3
import statistics as st
from collections import defaultdict
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Berlin")
HA_DB = "/srv/energymanager-data/homeassistant/home-assistant_v2.db"
COLLECTOR_DB = "/srv/energymanager-data/collector/collector.sqlite"
SINCE = dt.datetime(2026, 11, 21, tzinfo=dt.timezone.utc)  # Home Assistant's first record
PHASES = [f"sensor.rct_power_storage_consumer_power_p{i}" for i in (1, 2, 3)]
TOTAL = "sensor.rct_power_storage_consumer_power"
DAILY = ("sensor.altherma_climatecontrol_taglicher_stromverbrauch_heizung",
         "sensor.altherma_domestichotwatertank_taglicher_stromverbrauch_heizung")
STEP, HOLD, COVERAGE = 30, 900, 0.9


def series(ha, entity):
    """[(utc epoch, float or None)] of one entity's states since SINCE."""
    rows = ha.execute("SELECT s.last_updated_ts, s.state FROM states s JOIN states_meta m"
                      " ON s.metadata_id = m.metadata_id WHERE m.entity_id = ?"
                      " AND s.last_updated_ts >= ? ORDER BY 1", (entity, SINCE.timestamp()))
    out = []
    for ts, state in rows:
        try:
            out.append((ts, float(state)))
        except (TypeError, ValueError):
            out.append((ts, None))
    return out


def on_grid(ser, times):
    vals, i, last, last_t = [], 0, None, None
    for t in times:
        while i < len(ser) and ser[i][0] <= t:
            if ser[i][1] is not None:
                last, last_t = ser[i][1], ser[i][0]
            i += 1
        vals.append(last if last_t is not None and t - last_t <= HOLD else None)
    return vals


def main():
    ha = sqlite3.connect(f"file:{HA_DB}?mode=ro", uri=True)
    col = sqlite3.connect(f"file:{COLLECTOR_DB}?mode=ro", uri=True)
    phases = [series(ha, e) for e in PHASES]
    t0 = int(SINCE.timestamp())
    times = list(range(t0, int(max(s[-1][0] for s in phases)), STEP))
    grid = list(zip(*(on_grid(s, times) for s in phases)))
    total = on_grid(series(ha, TOTAL), times)
    pos = {t: k for k, t in enumerate(times)}

    unit, dhw = defaultdict(float), defaultdict(float)
    for start, mp, kwh in col.execute("SELECT period_start_utc, management_point, kwh FROM energy_period"):
        t = int(dt.datetime.fromisoformat(start).timestamp())
        unit[t] += kwh
        if mp == "domesticHotWaterTank":
            dhw[t] += kwh

    rows = []  # (start, unit kWh, hot-water kWh, proxy kWh, total kWh, mean sorted phases W)
    for p0 in sorted(unit):
        if p0 not in pos:
            continue
        idx = range(pos[p0], min(pos[p0] + 7200 // STEP, len(times)))
        ok = [k for k in idx if None not in grid[k]]
        if len(ok) < COVERAGE * 7200 / STEP:
            continue
        srt = [sorted(grid[k]) for k in ok]
        mean_sorted = [st.mean(s[j] for s in srt) for j in range(3)]
        proxy = 3 * mean_sorted[0] * 2 / 1000
        tot = st.mean(total[k] for k in ok if total[k] is not None) * 2 / 1000
        rows.append((p0, unit[p0], dhw[p0], proxy, tot, mean_sorted))

    unit_kwh = [r[1] for r in rows]
    print(f"2-hour periods: {len(rows)}")
    print(f"  correlation with the unit: proxy {st.correlation(unit_kwh, [r[3] for r in rows]):.2f},"
          f" total household load {st.correlation(unit_kwh, [r[4] for r in rows]):.2f}")
    res = [r[3] - r[1] for r in rows]
    print(f"  proxy - unit: mean {st.mean(res):+.2f} kWh, sd {st.stdev(res):.2f}")

    print("\nby local start hour: n, unit kWh, proxy kWh, difference")
    by_hour = defaultdict(list)
    for r in rows:
        by_hour[dt.datetime.fromtimestamp(r[0], TZ).hour].append(r)
    for h in sorted(by_hour):
        g = by_hour[h]
        print(f"  {h:02d}  {len(g):2d}  {st.mean(x[1] for x in g):.2f}  {st.mean(x[3] for x in g):.2f}"
              f"  {st.mean(x[3] - x[1] for x in g):+.2f}")

    print("\nby unit kWh in the period: n, proxy kWh, difference")
    for k in sorted({r[1] for r in rows}):
        g = [r for r in rows if r[1] == k]
        print(f"  {k:.0f}  {len(g):2d}  {st.mean(x[3] for x in g):.2f}  {st.mean(x[3] - x[1] for x in g):+.2f}")

    print("\nphases sorted smallest to largest, mean W: n, phases, difference proxy - unit")
    groups = (("hot water", lambda r: r[2] > 0),
              ("room heating, 00-06 local", lambda r: r[2] == 0 and dt.datetime.fromtimestamp(r[0], TZ).hour < 6),
              ("room heating, 06-22 local", lambda r: r[2] == 0 and 6 <= dt.datetime.fromtimestamp(r[0], TZ).hour < 22))
    for name, sel in groups:
        g = [r for r in rows if sel(r)]
        ph = " / ".join(f"{st.mean(x[5][j] for x in g):.0f}" for j in range(3))
        print(f"  {name}: {len(g)}  {ph}  {st.mean(x[3] - x[1] for x in g):+.2f}")

    day_unit = defaultdict(float)
    for entity in DAILY:
        last = {}
        for ts, v in series(ha, entity):
            if v is not None:
                last[dt.datetime.fromtimestamp(ts, TZ).date()] = v
        for d, v in last.items():
            day_unit[d] += v
    day_periods = defaultdict(float)
    for p0, kwh in unit.items():
        day_periods[dt.datetime.fromtimestamp(p0, TZ).date()] += kwh
    day_sum, day_n = defaultdict(float), defaultdict(int)
    for k, t in enumerate(times):
        if None not in grid[k]:
            d = dt.datetime.fromtimestamp(t, TZ).date()
            day_sum[d] += 3 * min(grid[k])
            day_n[d] += 1
    print("\nday: daily counter kWh, sum of 2-hour periods kWh, proxy kWh (scaled to 24 h), coverage")
    pairs = []
    for d in sorted(day_unit):
        cov = day_n[d] * STEP / 86400
        if cov >= COVERAGE:
            px = day_sum[d] / day_n[d] * 24 / 1000
            pairs.append((day_unit[d], px))
            print(f"  {d}  {day_unit[d]:.0f}  {day_periods[d]:.0f}  {px:.1f}  {cov:.2f}")
    if len(pairs) > 2:
        print(f"  correlation {st.correlation(*zip(*pairs)):.2f},"
              f" proxy / counter {sum(b for a, b in pairs) / sum(a for a, b in pairs):.2f}")

    mins = sorted(min(v) for v in grid if None not in v)
    print("\nsmallest phase, quantiles W: " + " ".join(
        f"p{q}={mins[int(q / 100 * (len(mins) - 1))]:.0f}" for q in (1, 5, 10, 25, 50, 75, 90, 99)))


if __name__ == "__main__":
    main()
