"""The heat pump's efficiency as measured, against the data book and the model, and what a
compressor start costs (change heat-pump-efficiency; requirements S2, example E19). Computed
once a day by the shadow service (shadow.py) from the same read-only stores, served at
/heat-pump-efficiency.

- Daily COP: heat for space heating from the unit's panel (read from photos into
  unit-panel-figures.csv, whole kWh) over the space-heating electricity measured by the phase
  powers; against the data book's COP and the model's (ETA x Carnot), both at the day's
  outdoor and leaving-water temperature.
- Starts of the compressor: running after a pause of at least 20 minutes, by cause: after room
  heating was switched back on, for tank heating, or for room heating on its own (cycling). Run
  lengths (E19), shorter pauses bridged.
- Short stops: pauses shorter than 20 minutes, counted per day. On mild days the unit cycles
  this way at its lowest power; on cold days some of them may be defrosts.
- COP after a start: the heat into the floors estimated as K x (measured leaving water - the
  house model's floor temperature), over the measured electricity, relative to the model's COP,
  by minutes since the start; the shortfall against later running is the cost of a start.
"""
import csv
import datetime as dt
import json
import os

import numpy as np

import shadow  # noqa: F401  (puts tools/house_model on the path)

import extract_inputs
import house
import unit
import unit_model

UTC = dt.timezone.utc
TZ = shadow.TZ
DAYS = 21                         # the record read: three weeks
AFTER_START_STEPS = 24            # two hours in 5-minute steps
STEADY_AFTER_STEPS = 24           # running at least this long after a start counts as steady
RUNNING_KW = 0.3                  # as unit.measured_starts
MIN_STARTS_FOR_COST = 10          # fewer starts of room heating give no cost per start
HEATING_LAG_STEPS = 6            # room heating reported on up to 30 minutes after the start
TANK_LAG_STEPS = 2                # tank heating reported up to 10 minutes after the start
ESTIMATE_SETTLE_STEPS = 12 * 12  # the first 12 hours of the floor estimate
MIN_COVERAGE = 0.95              # share of a day's 5-minute steps with measured power for its COP

# Data book points at 35 °C leaving water, from design/research/heat-pump-model.md (data book
# EEDEN23): (outdoor °C, COP).
# Full load, EN 14511, ERLA14D2W1: -7 °C 3.00, +2 °C 3.50, +7 °C 4.87.
FULL_LOAD_35 = ((-7.0, 3.00), (2.0, 3.50), (7.0, 4.87))
# Part load, EN 14825 average climate (points A-D), for ERLA14DV3 with another indoor unit
# (EBVH16SU23D6V); the data book declares no loss from cycling there (Cdh = 1.0).
PART_LOAD_35 = ((-7.0, 2.99), (2.0, 4.35), (7.0, 6.70), (12.0, 8.65))


def data_book(points, outdoor, leaving_water):
    """The data book's COP at 35 °C, interpolated in outdoor temperature (NaN outside the
    points: the data book says nothing there), moved to the actual leaving water by the ratio
    of Carnot COPs."""
    xs, ys = zip(*points)
    at35 = np.interp(outdoor, xs, ys, left=np.nan, right=np.nan)
    ratio = np.asarray(house.cop(1.0, leaving_water, outdoor)) / np.asarray(house.cop(1.0, 35.0, outdoor))
    return at35 * ratio


def nullable(value, digits=2):
    """A number for the payload; NaN becomes null."""
    value = float(value)
    return None if np.isnan(value) else round(value, digits)


def panel_days(path):
    """Daily figures read from the unit's panel: {date: (heat kWh, electricity kWh)} for
    space heating, complete days only (rows noted "partial" are left out)."""
    out = {}
    if not path or not os.path.exists(path):
        return out
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f, dialect="excel-tab" if path.endswith(".tsv") else "excel"):
            try:
                if row["resolution"] == "day" and "partial" not in (row.get("note") or ""):
                    out[dt.date.fromisoformat(row["period_start"][:10])] = (
                        float(row["heating_produced_kwh"]), float(row["heating_consumed_kwh"]))
            except (KeyError, ValueError, TypeError):
                continue
    return out


def runs(power_kw):
    """Runs of the compressor: (first index, last index + 1), dips shorter than 20 minutes
    bridged (defrosts), as unit.measured_starts counts starts."""
    on = np.asarray(power_kw) > RUNNING_KW
    out, start, off = [], None, unit.MIN_PAUSE_STEPS
    for i, running in enumerate(on):
        if running:
            if start is None or off >= unit.MIN_PAUSE_STEPS:
                if start is not None:
                    out.append((start, last + 1))
                start = i
            last, off = i, 0
        else:
            off += 1
    if start is not None:
        out.append((start, last + 1))
    return out


def short_stops(power_kw, measured, tank):
    """Short stops of the compressor: indices of the first step of each pause shorter than 20
    minutes between two running steps, which runs() bridges. On mild days the unit stops
    and restarts like this dozens of times a day (2026-12-15: 75 pauses of 5-15 minutes, at its
    lowest power of about 0.7 kW in between). Only pauses whose power is measured throughout,
    and with no tank heating from the step before to the step after."""
    on = np.asarray(power_kw) > RUNNING_KW
    out, first = [], None
    for i in range(1, on.size):
        if not on[i] and on[i - 1]:
            first = i
        elif on[i] and first is not None:
            span = slice(first - 1, i + 1)
            if i - first < unit.MIN_PAUSE_STEPS and measured[first:i].all() and not (tank[span] > 0.5).any():
                out.append(first)
            first = None
    return out


SHIFT = "number.altherma_austrittswasser_offset"
PLAN_DAYS = 7                     # each hour's plan against the measurement: this many days


def shift_on_grid(ha, t):
    """The leaving-water shift in force at each grid time, from Home Assistant's recorder; NaN
    before the first recorded value and while the entity gave none."""
    q = ("SELECT s.last_updated_ts, s.state FROM states s JOIN states_meta m ON s.metadata_id = m.metadata_id"
         " WHERE m.entity_id = ? AND s.last_updated_ts {} ORDER BY s.last_updated_ts {}")
    rows = (ha.execute(q.format("<= ?", "DESC LIMIT 1"), (SHIFT, float(t[0]))).fetchall()
            + ha.execute(q.format("> ? AND s.last_updated_ts <= ?", "ASC"), (SHIFT, float(t[0]), float(t[-1]))).fetchall())
    if not rows:
        return np.full(len(t), np.nan)
    at = np.searchsorted([r[0] for r in rows], t, side="right") - 1
    values = np.array([np.nan if extract_inputs.number(r[1]) is None else extract_inputs.number(r[1]) for r in rows])
    return np.where(at >= 0, values[np.clip(at, 0, None)], np.nan)


def plan_hours(first_steps, carried, t, d, measured, shift, stops):
    """Each hour's plan against what was measured in that hour (principal, 2026-12-31), to see
    where the plan's model of the unit is off and whether the plan is carried out as made.

    first_steps: {the hour's start (Unix seconds): the first step of the plan made for it};
    carried: the starts (as in the steps) of the steps the money-saving governor carried out,
    not in a dry run; t, d, measured: the 5-minute grid, its derived columns and where the
    power is measured; shift: the shift in force; stops: the grid indices of short stops.
    Only hours the grid covers whole. The measured leaving water is the mean over the steps in
    which the compressor ran for room heating, the measured shift the mean over the steps in
    which room heating was on; the plan's leaving water is the water its unit model expects,
    None in an hour planned off."""
    per = 3600 // extract_inputs.STEP
    index = {int(x): i for i, x in enumerate(t)}
    stop_hours = [int(t[i]) // 3600 * 3600 for i in stops]
    mean = lambda values, where: (round(float(values[where].mean()), 2)
                                  if where.any() else None)
    rows = []
    for start in sorted(first_steps):
        a = index.get(start)
        if a is None or a + per > len(t):
            continue
        step, s = first_steps[start], slice(a, a + per)
        on = d["heating_on"][s] > 0.5
        running = (d["space_heating"][s] > RUNNING_KW) & (d["tank"][s] == 0)
        planned_on = bool(step.get("on"))
        rows.append({
            "start": step["start"], "governor": step["start"] in carried,
            "plan_on": int(planned_on), "on_min": int(on.sum()) * 5,
            "plan_shift_k": step.get("shift_k") if planned_on else None,
            "shift_k": mean(shift[s], on & np.isfinite(shift[s])),
            "plan_leaving_water_c": step.get("leaving_water_c"),
            "leaving_water_c": mean(d["leaving_water"][s], running & np.isfinite(d["leaving_water"][s])),
            "plan_hp_kwh": step.get("hp_kwh"),
            "hp_kwh": round(float(d["space_heating"][s].sum() * unit.STEP_H), 2) if measured[s].all() else None,
            "run_min": int(running.sum()) * 5, "tank_min": int((d["tank"][s] > 0.5).sum()) * 5,
            "short_stops": stop_hours.count(start)})
    return rows


def plan_summary(rows):
    """Over the hours the money-saving governor carried out: how far the measured leaving water
    was from the plan's (hours with both in which the compressor ran for room heating at least
    half the time), the electricity of plan and measurement (hours with both and without tank
    heating), the minutes room heating was not as planned, and the short stops."""
    rows = [r for r in rows if r["governor"]]
    water = [r["leaving_water_c"] - r["plan_leaving_water_c"] for r in rows
             if r["leaving_water_c"] is not None and r["plan_leaving_water_c"] is not None and r["run_min"] >= 30]
    # an hour with tank heating: its measured electricity leaves the tank's minutes out, the plan's does not
    energy = [(r["plan_hp_kwh"], r["hp_kwh"]) for r in rows
              if r["hp_kwh"] is not None and r["plan_hp_kwh"] is not None and not r["tank_min"]]
    return {"hours": len(rows), "water_hours": len(water),
            "water_mean_k": round(float(np.mean(water)), 2) if water else None,
            "water_mean_abs_k": round(float(np.mean(np.abs(water))), 2) if water else None,
            "energy_hours": len(energy),
            "plan_hp_kwh": round(sum(e[0] for e in energy), 1) if energy else None,
            "hp_kwh": round(sum(e[1] for e in energy), 1) if energy else None,
            "on_off_differs_min": sum(abs(60 * r["plan_on"] - r["on_min"]) for r in rows),
            "short_stops": sum(r["short_stops"] for r in rows)}


CAUSES = ("after_off", "tank", "cycling", "while_off")


def cause(i, previous_end, d):
    """Why the compressor started at index i, the previous run having ended at previous_end:
    for tank heating; while room heating was off (neither, e.g. frost protection); for the
    first time after room heating was switched back on; or room heating on its own. The states
    come from the cloud and lag the compressor: they are looked at a little after the start."""
    if (d["tank"][i:i + TANK_LAG_STEPS + 1] > 0.5).any():
        return "tank"
    soon = i + HEATING_LAG_STEPS + 1
    if (d["heating_on"][i:soon] < 0.5).all():
        return "while_off"
    if (d["heating_on"][previous_end:soon] < 0.5).any():
        return "after_off"
    return "cycling"


def first_steps(plans, since):
    """{the hour's start (Unix seconds): the first step of the plan stored for it} from the
    shadow record, for the hours from since (Unix seconds) on."""
    out = {}
    start = shadow.iso(dt.datetime.fromtimestamp(since, UTC))
    for (payload,) in plans.execute("SELECT payload FROM plan WHERE payload IS NOT NULL AND start >= ?", (start,)):
        steps = json.loads(payload).get("steps") or []
        if steps:
            out[int(dt.datetime.fromisoformat(steps[0]["start"].replace("Z", "+00:00")).timestamp())] = steps[0]
    return out


def carried_out(governor):
    """The starts of the steps the money-saving governor carried out, not in a dry run."""
    return {step for (step,) in governor.execute("SELECT DISTINCT step FROM hour WHERE dry_run = 0")}


def compute(ha, archive, unit_figures, now, p, k, wind, plans=None, governor=None):
    """The payload of /heat-pump-efficiency for the DAYS local days before today. plans: the
    shadow record, governor: the governor's record (either may be None), for each hour's plan
    against the measurement (plan_hours)."""
    today = now.astimezone(TZ).date()
    end = dt.datetime.combine(today, dt.time(), TZ).astimezone(UTC)
    t1 = int(end.timestamp())
    # local midnight, so that each day is whole across a change of summer time
    t0 = int(dt.datetime.combine(today - dt.timedelta(days=DAYS), dt.time(), TZ).timestamp())
    times, cols = extract_inputs.grid(ha, t0, t1)
    t = np.array(times, float)
    arr = lambda key: np.array([np.nan if v is None else v for v in cols[key]], float)
    temps = shadow.outdoor_hourly(archive, dt.datetime.fromtimestamp(t0, UTC), end)
    th = sorted(temps)
    outdoor = np.interp(t, [h.timestamp() for h in th], [temps[h] for h in th])
    col = {key: arr(key) for key in ("leaving_water", "tank", "proxy_w", "pv_w", "load_w")}
    d = shadow.inputs.derive(col, cols["heating"], outdoor, np.full(t.size, wind))
    power = shadow.inputs.bridged(col["proxy_w"]) / 1000
    measured = np.isfinite(col["proxy_w"])
    y = np.stack([arr("dining"), arr("corridor")], axis=1)
    xs = shadow.estimate(p, d, y, 0)
    states = np.vstack([xs[:1], xs[:-1]])  # the state at each grid time
    floor = np.asarray(house.floor_temperature(states))
    lw = d["leaving_water"]
    cop_model = np.asarray(house.cop(p["ETA"], lw, d["outdoor"]))
    local = [dt.datetime.fromtimestamp(x, TZ) for x in t]
    dates = np.array([x.date() for x in local])

    all_runs = runs(power)
    starts = [(a, b, cause(a, all_runs[n - 1][1] if n else 0, d))
              for n, (a, b) in enumerate(all_runs) if a > 0]  # a run already going at t0 is no start
    by_day = {}
    for a, _, why in starts:
        by_day.setdefault(dates[a], dict.fromkeys(CAUSES, 0))[why] += 1
    stops_by_day = {}
    stops = short_stops(power, measured, d["tank"])
    for i in stops:
        stops_by_day[dates[i]] = stops_by_day.get(dates[i], 0) + 1
    hours, hours_missing = [], None
    if plans is not None:
        try:  # an addition to the view: a record it cannot read must not cost the rest
            since = int(dt.datetime.combine(today - dt.timedelta(days=PLAN_DAYS), dt.time(), TZ).timestamp())
            hours = plan_hours(first_steps(plans, since), carried_out(governor) if governor is not None else set(),
                               t, d, measured, shift_on_grid(ha, t), stops)
        except Exception as e:
            hours_missing = f"{type(e).__name__}: {e}"

    panel = panel_days(unit_figures)
    days = []
    for day in sorted(set(dates)):
        m = dates == day
        heating = m & (d["space_heating"] > RUNNING_KW) & (d["tank"] == 0)
        e = float(d["space_heating"][m].sum() * unit.STEP_H)
        lw_day = float(np.average(lw[heating], weights=d["space_heating"][heating])) if heating.any() else None
        out_day = float(d["outdoor"][m].mean())
        heat, panel_e = panel.get(day, (None, None))
        if measured[m].mean() < MIN_COVERAGE:  # the electricity would be interpolated, not measured
            heat = panel_e = None
            e = None
        row = {"date": day.isoformat(), "outdoor_c": round(out_day, 2),
               "leaving_water_c": None if lw_day is None else round(lw_day, 2),
               "electricity_kwh": None if e is None else round(e, 2), "heat_kwh": heat,
               "panel_electricity_kwh": panel_e,
               "cop": round(heat / e, 2) if heat and e and e > 0.5 else None,
               "cop_panel": round(heat / panel_e, 2) if heat and panel_e else None,
               "run_h": round(float((m & (power > RUNNING_KW)).sum() * unit.STEP_H), 2),
               "short_stops": stops_by_day.get(day, 0),
               **{f"starts_{c}": n for c, n in by_day.get(day, dict.fromkeys(CAUSES, 0)).items()}}
        if lw_day is not None:
            row["cop_model"] = round(float(house.cop(p["ETA"], lw_day, out_day)), 2)
            row["cop_full_load"] = nullable(data_book(FULL_LOAD_35, out_day, lw_day))
            row["cop_part_load"] = nullable(data_book(PART_LOAD_35, out_day, lw_day))
        days.append(row)

    # COP after a start of room heating, relative to the model's COP at that moment
    heat_est = k * np.clip(lw - floor, 0, None)
    # the floor estimate starts from a guess: its first hours are left out
    settled = np.arange(t.size) >= ESTIMATE_SETTLE_STEPS
    clean = (d["space_heating"] > RUNNING_KW) & (d["tank"] == 0) & settled & measured
    ratio = np.where(clean, heat_est / np.maximum(d["space_heating"], 1e-6) / cop_model, np.nan)
    since = np.full(t.size, np.inf)
    for a, b in all_runs:  # the run going at t0 too: its time since the start is unknown, not long
        since[a:b] = np.arange(b - a)
    steady = clean & (since >= STEADY_AFTER_STEPS)
    steady_ratio = float(np.nanmean(ratio[steady])) if steady.any() else None
    bins, cost_kwh = [], 0.0
    room_starts = [a for a, _, why in starts if why in ("after_off", "cycling")]
    for j in range(AFTER_START_STEPS):
        idx = [a + j for a in room_starts if a + j < t.size and since[a + j] == j and clean[a + j]]
        if not idx:
            bins.append({"minutes": 5 * j, "ratio": None, "n": 0})
            continue
        r = float(np.nanmean(ratio[idx]))
        e_mean = float(d["space_heating"][idx].mean())
        bins.append({"minutes": 5 * j, "ratio": round(r, 3), "n": len(idx), "electricity_kw": round(e_mean, 3)})
        if steady_ratio:
            # electricity beyond what steady running would have needed for the same heat, per
            # start, weighted by the share of starts still running at this step
            cost_kwh += e_mean * (1 - r / steady_ratio) * unit.STEP_H * len(idx) / max(len(room_starts), 1)
    enough = steady_ratio is not None and len(room_starts) >= MIN_STARTS_FOR_COST
    # every run, the one going at the start of the record without a cause
    causes = {a: why for a, _, why in starts}
    run_list = [{"start": shadow.iso(dt.datetime.fromtimestamp(t[a], UTC)), "hours": round((b - a) * unit.STEP_H, 2),
                 "cause": causes.get(a), "ongoing": b == t.size} for a, b in all_runs]
    # reference curves over outdoor temperature at the period's mean leaving water
    _, plan_unit, _ = unit_model.load(unit_model.FIGURES)
    lws = [r["leaving_water_c"] for r in days if r["leaving_water_c"] is not None]
    lw_ref = float(np.mean(lws)) if lws else 30.0
    grid_c = np.arange(-10.0, 16.0)
    curves = {"leaving_water_c": round(lw_ref, 1), "outdoor_c": grid_c.tolist(),
              "full_load": [nullable(v) for v in data_book(FULL_LOAD_35, grid_c, lw_ref)],
              "part_load": [nullable(v) for v in data_book(PART_LOAD_35, grid_c, lw_ref)],
              # the unit model the plan uses (principal, 2027-01-02): steady running at its
              # lowest output, which is where the unit runs in most of the season
              "model": np.round(np.asarray(unit_model.cop(plan_unit, lw_ref, grid_c, unit_model.q_min(plan_unit, grid_c))),
                                2).tolist()}
    return {"made_at": shadow.iso(now), "first_day": days[0]["date"] if days else None, "days": days,
            "after_start": bins, "steady_ratio": None if steady_ratio is None else round(steady_ratio, 3),
            "room_starts": len(room_starts),
            "min_starts_for_cost": MIN_STARTS_FOR_COST,
            "cost_per_start_kwh": round(cost_kwh, 3) if enough else None,
            "cost_per_start_eur": round(cost_kwh * shadow.costs.load()["energy"]["import_eur_per_kwh"], 3)
            if enough else None,
            "runs": run_list, "curves": curves, "plan_hours": hours, "plan_summary": plan_summary(hours),
            "plan_hours_missing": hours_missing}
