# Design: shadow the room heating with the plan

## Context

The planner (`tools/house_model/plan.py`) needs a starting state, 48 h of forecasts, the household load profile, the battery's state of charge and the floor wear average. In the replay these came from files made on the development machine. On the host they come from Home Assistant's recorder (room thermometers, unit, phase powers), the forecast archive (temperature forecast, headroom PV) and the collector (state of charge).

## Decisions

1. **A separate service `shadow`** (agent, 2026-12-10; reversible). The principal agreed to jax in the forecast archive's container; a container of its own keeps the archive on the standard library and its hourly fetches safe from a planner that fails or runs long. Same base image (Python 3.15), with jax, jaxlib 0.12.1 and numpy 2.5.5 pinned (the current releases, looked up 2026-12-10). **Deviation from the agreed lean, to be confirmed.**
2. **Inputs read where they are recorded, read-only.** Home Assistant's recorder database, mounted read-only and opened with `mode=ro`, as `extract_inputs.py` does on the host. The extraction becomes importable, so replay inputs and live inputs are the same code. Home Assistant's REST history would avoid the mount but returns about 100 000 rows of phase power per week (agent; reversible). The mount is the whole configuration folder, since the database's WAL files must be reachable; the container so can read `secrets.yaml` and the tokens in `.storage/`. It makes no outgoing requests and serves only its own plan, on loopback (noted after the review, agent).
3. **State estimate:** the house model runs over the last 3 days on the measured heat (phase-power proxy × COP outside tank heating, as in the fit), from a start where both floors' top layers are 1 K above the rooms, and after each 5-minute step the room states move a twelfth of the way towards what the thermometers read (time constant one hour). A missing reading leaves the state alone. (agent; reversible: a Kalman filter can replace it.)
4. **Fitted figures in the repository:** `tools/house_model/house_fit.toml` holds the house model's fitted parameters, the unit model's K and the wind used, as published in the research notes (ETA stays with the fixed figures in `house.py`); `unit.py` writes it after a fit. The fit's time series stay outside the repository (agent).
5. **Wind:** a constant, the fit period's mean (2.0 m/s), until change `record-wind` archives it (agent).
6. **Regular operation:** curve and daily shift schedule, always on; the principal's off windows are manual and not known in advance (agent).
7. **Timing:** a plan for the full hour, made at 20 minutes past, after the archive's hourly headroom record (made a few minutes past the hour). A missing input is stored as the hour's reason at once; any other failure (a store that cannot be opened while Home Assistant restarts, seen on the first deploy) is retried every 5 minutes and stored from :50 on. A restart within the hour makes the plan again only if none was stored. A plan is served as current until 1.5 h after its start (agent).
8. **Record:** an SQLite database in `<EM_DATA_DIR>/shadow/`, one row per hour: when it was made, the start, the reason if no plan, and the plan as JSON. Rows are never changed (agent).
9. **Serving:** `http://127.0.0.1:8767/room-heating-plan` on the host's loopback, like the archive; Home Assistant reads it as a REST sensor every 5 minutes, excluded from its recorder (the service keeps its own record).
10. **View:** three `apexcharts-card` charts (the card the overview already uses), 24 h back and 48 h ahead; the shift as bars on its own axis, off hours as grey bars; the measured series come from Home Assistant's history of the same entities. Principal chose the three panels (2026-12-10).
11. **Fresh inputs:** the grid holds a last value for hours, so before a plan each recorded input must have reported recently (Home Assistant's `last_reported_ts`): the dining room thermometer within 2 h, the inverter's powers within 30 min, the leaving water within 6 h, each above the longest gap seen on 2026-12-07 to 12-10. The upper corridor's thermometer reports up to 5 h apart and is not required. The headroom forecast must be made in the plan's hour (an earlier one does not cover hour 48); the state of charge is read at the plan's start (agent, after the review).
12. **Comfort edge 19.2 °C** (`shadow_edge_c` in `plan_costs.toml`; principal, 2026-12-10): the plan starts at the thermometers' values, and the calibrated 18.8 °C on the replay's model value is about 19.2 °C on the thermometer. With 18.8 °C the plan saved mostly by keeping the house 0.3 K cooler; with 19.2 °C it keeps the regular level.
13. **The battery's charge at the plan's end is priced** (principal, 2026-12-10): a sixth cost term, like the stored heat, so that a plan cannot look cheaper by leaving the battery emptier. It changes the planner of `plan-room-heating` and its spec there.
14. **Plan made for 60 h, shown for 48** (principal, 2026-12-30; reversible: one constant, `SERVED_PLAN_HOURS`): in its last hours a plan lets the house cool, because it does not see that the house must come up again after them; with 12 h more, those hours are not among the 48 shown. The whole plan is stored, so that the next plan's search can start from all of it. The headroom forecast covers 48 h; the PV past them is computed as that forecast computes it (`headroom.hourly_pv`: forecast.solar where it reaches, else Open-Meteo's irradiance times the measured loss factor), for which the service needs `EM_KWP`. If that source fails there is no plan for the hour, although the first 48 h were complete. The cost and the other totals are over all 60 h; the view's summary line says so.

## Risks

- The recorder database is about 230 MB; reading 7 days of phase power each hour takes a few seconds (measured on the host before merging).
- jax's first compile takes tens of seconds after each start of the container.
- The plan's leaving water is the target; the unit's measured leaving water lags it and drops to the tank's during tank heating, so the past panel shows differences that are not errors.

## Blocking questions

None. The build starts on the provisional ETA; the re-test changes `house_fit.toml` only.
