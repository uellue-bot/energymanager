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

1. **Unit model: heat to the floor from the leaving-water target** (agent; reversible). The leaving water follows target = curve(outdoor) + shift, clipped to 25–37 °C. Heat into the floor = K × (target − floor top layer), K fitted; electricity = heat / COP. Below the unit's lowest continuous output the unit cycles; the model uses the average over an hour and counts a start when the hourly heat falls below that minimum (fitted from the proxy's cycling). Alternatives: a fixed capacity per setting (ignores the floor's state); a full refrigerant model (no data for it). Fitted on 2026-11-21 onward; checked against the measured heat pump electricity per hour and per day (E3).
2. **COP level from the panel** (principal, 2026-12-09; reversible): ETA from the re-test from 2026-12-19, calibrated to the panel's daily heat produced from 2026-11-23 on; until then 0.50.
3. **Search over a small family of plans** (agreed in requirements S3; reversible): per plan, at most two off windows in 48 h (start on the hour, length 1–6 h), and a shift per 3-hour block from −5 to +5 °C in 1 K steps, improved by coordinate descent from the baseline schedule and from a few starts; each candidate simulated with the house and unit model. Hard limits filter candidates. Alternative, gradient-based control over relaxed variables: later, when this one hits limits.
4. **Restart ramp** (requirements S3; reversible): after an off window the plan's target starts at no more than the floor top layer + 10 °C − margin and may rise by at most 10 °C over 2 h; checked on the predicted leaving water.
5. **Household load and battery** (agent; reversible): household load without the heat pump = the headroom's curve and degree-day fit applied to the recorded load minus the proxy; in a replay's grading, the recorded household load is used. Battery: `headroom.simulate`, the same rules for plan and baseline, starting from the recorded state of charge.
6. **Configuration file** `tools/house_model/plan_costs.toml` (agent; reversible): every figure with a comment giving its rationale and source (requirements S3, the research note). Read with the standard library (`tomllib`).
7. **Grading** (requirements S3; reversible): a plan is re-made every 6 h in the replay (hourly would multiply run time by 6 for little extra in a replay) and the first 6 h of each are simulated on what happened; the baseline is the recorded operation itself, its cost from the recorded grid import and feed-in. The plan's comfort is the model's; the baseline's is both the model's and the thermometers', so the model's bias shows.
8. **Where the code lives** (agent; reversible): `tools/house_model/` (unit model, plan, replay), beside the fit, sharing its model code; reports to a folder given as an argument, outside the repository.

## Risks / Trade-offs

- [The unit model is the weakest link: K and the minimum output are fitted on 3 weeks of one heating curve] → check its hourly and daily electricity against the proxy and the unit's daily counters before any plan is trusted; report its error in every replay.
- [The plan exploits model errors, e.g. a too-cheap storage] → the replay grades on what happened, not on the plan's own prediction; the model's error on the baseline days is reported next to the savings.
- [Few sunny days in December: savings may be near zero] → that is a valid result (fixed tariff); E4 needs a sunny day after a cloudy one, which the replay range may lack; then E4 is checked on the first suitable days later.
- [Search run time] → 48 h at 5-minute steps per candidate; if a replay of 19 days takes more than about an hour, reduce candidates or step length before anything else.
- [Comfort edge from 35 votes] → tunable; the replay's sensitivity report shows how much the edge matters.

## Migration Plan

None: new tools run by hand; nothing deployed.

## Open Questions

- E4 says the floor supply stays at or below 35 °C; the unit's maximum is 37 °C since the principal raised it (requirements 2.11). The spec uses 37 °C; E4's figure to be updated by the principal, or the limit lowered (changes one configuration value).
