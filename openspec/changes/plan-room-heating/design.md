# Design

## Context

See proposal.md for why. What exists:

- `tools/house_model/fit_two_zone.py`: two zones, a floor top layer and a room each; input the heat pump's space-heating electricity (phase-power proxy) × COP (ETA × Carnot from leaving water and outdoor), household gains, PV as a solar proxy, wind; JAX, diffrax, optimistix. Extractions from the PC: `extract_inputs.py`, `extract_weather.py`.
- `archive/headroom.py` (standard library, runs hourly on the PC): expected household load (daily curve × degree-day fit), PV forecast × measured loss factor, battery simulation for self-consumption (`simulate`).
- The forecast archive keeps every forecast with its issue time (E6), so replays can use the forecasts as issued.
- The unit's settings (requirements, baseline 2026-11-23): curve 37 °C at −6 °C outdoors, 25 °C at +10 °C, flat beyond; daily shift schedule −2/0/+3/+1/0/−1 °C; overshoot [9-04] 2 °C; leaving water 25–37 °C ([9-01], [9-00]).

What is missing: the house model is driven by measured electricity, but a plan sets a leaving-water target and an on/off state; the electricity follows from how the unit reaches that target.

## Goals / Non-Goals

**Goals:** a planner and a replay that run by hand on the development machine; a unit model fitted on recorded data; results comparable with the baseline in euros and comfort hours.

**Non-Goals:** hourly shadow running, the dashboard (E16, next change); hot water planning; battery control; vehicles; variable tariffs; part-load COP beyond what the unit model's fit captures.

## Decisions

1. **Unit model: heat to the floor from the leaving-water target** (agent; reversible). The leaving water follows target = curve(outdoor) + shift, clipped to 25–37 °C. Heat into the floor = K × (target − floor top layer), K fitted; electricity = heat / COP. Starts: the record (2026-11-21 to 12-08) shows no cycling: of 37 starts after a pause of at least 20 minutes, 29 followed tank heating and the rest the off windows (shorter dips are defrost or the measurement), so a plan's starts are its restarts after off windows (changed while building, 2026-12-09). Alternatives: a fixed capacity per setting (ignores the floor's state); a full refrigerant model (no data for it). Fitted on 2026-11-21 onward; checked against the measured heat pump electricity per hour and per day (E3).
2. **COP level from the panel** (principal, 2026-12-09; reversible): ETA from the re-test from 2026-12-19, calibrated to the panel's daily heat produced from 2026-11-23 on; until then 0.50.
3. **Search over a small family of plans** (agreed in requirements S3; reversible): per plan, at most two off windows in 48 h (start on the hour, length 1–6 h), and a shift per 3-hour block from −5 to +5 °C in 1 K steps, improved by coordinate descent from the baseline schedule and from a few starts; each candidate simulated with the house and unit model. Hard limits filter candidates. Alternative, gradient-based control over relaxed variables: later, when this one hits limits.
4. **Restart ramp** (requirements S3; reversible): for 2 h after room heating comes back on, the plan's target is held at most 10 °C above the floor's temperature at the restart (a clamp in the simulation, so every plan keeps the limit). The baseline runs without it, as the unit does today.
5. **Household load and battery** (agent; reversible; changed while building): the plan's household load is the hour-of-day mean of the 7 days before the start, split into gains (load minus the heat pump) and the load the battery sees (load minus room heating, so tank heating stays in); wind is the mean of the 24 h before (the archived forecast has none). In a replay's grading the recorded values are used. Battery: `headroom.simulate`, the same rules for plan and baseline, starting from the recorded state of charge; so the baseline's grid import is simulated too, which keeps the comparison even.
6. **Configuration file** `tools/house_model/plan_costs.toml` (agent; reversible): every figure with a comment giving its rationale and source (requirements S3, the research note). Read with the standard library (`tomllib`).
7. **Grading** (requirements S3; reversible): a plan is re-made every 6 h in the replay (hourly would multiply run time by 6 for little extra in a replay) and the first 6 h of each are simulated on what happened; the baseline is the recorded on/off state with the unit's curve and schedule, run through the same unit and house model from the same state, so that model errors largely cancel; the report gives the model's errors against the thermometers and the measured electricity beside it. Scenarios (`scenario.py`) run the same on other seasons' weather and PV with perfect forecasts; they are not replays, since the house was not recorded then.
8. **Where the code lives** (agent; reversible): `tools/house_model/` (unit model, plan, replay), beside the fit, sharing its model code; reports to a folder given as an argument, outside the repository.
9. **Stored heat** (agent, while building; reversible): a fifth cost term prices the heat the house model loses between the plan's start and end at the import price over the COP at 30 °C and the last day's mean outdoor temperature. Without it, the first replay put every off window at the plan's end, where it looked free, and never reached one.
10. **Comfort edge calibrated on the hand-tuned settings** (principal, 2026-12-09; reversible): the curve and schedule were tuned by hand, so they should sit near a minimum of the cost within their own freedom. `replay.py --calibrate` moves the baseline along its two degrees of freedom (the level of the whole schedule; day against night) and finds the edge and the factor on the comfort shares at which both least-cost moves are 0. Over 2026-11-30 to 12-09 the result is a ridge, not a point (18.85 °C at the starting shares, 18.7 °C at twice, 18.6 °C at four times), so only the edge is set from it (18.8 °C on the model's value, about 19.2 °C on the thermometer); the shape stays at its starting values until colder spells, stored heat or votes tell more. Gains are to come from the plan's extra freedom, not from moving the working point.

## Risks / Trade-offs

- [The unit model is the weakest link: K is fitted on 3 weeks of one heating curve, in December] → check its hourly and daily electricity against the proxy and the unit's daily counters before any plan is trusted; report its error in every replay.
- [The plan exploits model errors, e.g. a too-cheap storage] → the replay grades on what happened, not on the plan's own prediction; the model's error on the baseline days is reported next to the savings.
- [Few sunny days in December: savings may be near zero] → that is a valid result (fixed tariff); E4 needs a sunny day after a cloudy one, which the replay range may lack; then E4 is checked on the first suitable days later.
- [Search run time] → 48 h at 5-minute steps per candidate; if a replay of 19 days takes more than about an hour, reduce candidates or step length before anything else.
- [EV charging counts as heat in the house: the gains are all electricity other than the heat pump, and charging does not warm the rooms (principal, 2026-12-09)] → the vehicles charge single-phase at about 800 W and 450 W, from sockets whose phase may vary (principal, 2026-12-09); that is the size of the mean other load (about 450 W), so charging can hide in the fitted period. It can also raise the heat pump's reading, three times the smallest phase power, when a car charges on the otherwise smallest phase. Not yet checked: detect it as a lasting single-phase load of 0.4–0.9 kW in the phase powers (to be added to the extraction), or from the principal's account of when the cars charged, and take it out of gains and reading before trusting a refit.
- [Comfort edge from 35 votes] → tunable; the replay's sensitivity report shows how much the edge matters.

## Migration Plan

None: new tools run by hand; nothing deployed.
