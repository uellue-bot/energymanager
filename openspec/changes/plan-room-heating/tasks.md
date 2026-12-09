# Tasks

## 1. Configuration

- [x] 1.1 Write `tools/house_model/plan_costs.toml` with every figure of requirements S3 (prices, rent, comfort shares, edge 19.0 °C, night 21:30–05:30 −2 K, too-warm 21 °C / 5 € at 23 °C, wear 32 °C / 3 days / 20 € at 37 °C, limits 25–37 °C and 10 °C in 2 h), each with its rationale and source; verify with a unit test that loads it and checks the cost functions at their anchors (a day 2 K below → 2.5–4.9 €; a day at 23 °C → 5 €; a lasting spell at 37 °C → 20 € a day) (spec: comfort, too-warm, wear, one place).

## 2. Unit model

- [x] 2.1 Extract the recorded leaving water, proxy, outdoor temperature and on/off state from 2026-11-21 with the existing extraction; fit K and the lowest continuous output; verify by reporting hourly and daily predicted against measured heat pump electricity (proxy and the unit's daily counters) over 2026-11-21 to the latest day, with the RMSE (E3).
- [x] 2.2 Couple the unit model to the house model so that a target sequence gives room temperatures, leaving water and electricity; verify by replaying the recorded baseline schedule over the fitted period and reporting the error against the thermometers, the leaving water and the proxy (E3).
- [ ] 2.3 Set ETA from the re-test of 2026-12-19 (panel heat from 2026-11-23 on) and record it in the configuration file with its source; verify that the panel's daily heat for 2026-11-30 to 12-08 is reproduced within the panel's rounding.

## 3. Planner

- [x] 3.1 Implement the cost terms and hard limits on a simulated plan, with unit tests per term and for the restart ramp (spec: cost broken down, hard limits).
- [x] 3.2 Implement the search over off windows and 3-hour shift blocks; verify on the 2026-12-04 06:00 start (spec scenario, E3) that a plan with 48 steps and its cost breakdown is returned, that it never exceeds 25–37 °C or the restart ramp, and that no device is contacted.
- [x] 3.3 Refuse to plan when a forecast for the 48 h is missing; verify with a test case that removes one hour of forecast (spec scenario).

## 4. Replay

- [x] 4.1 Implement the replay (plan every 6 h on forecasts as issued, grade the first 6 h on what happened, baseline from recorded operation); verify over 2026-11-30 to 2026-12-18 that the report has the per-day and total figures named in the spec (E3).
- [x] 4.2 Add the sensitivity report (each cost figure halved and doubled); verify that the report lists, for each figure, the change in euros, comfort hours and wear.
- [x] 4.3 Check E4 on the first sunny day after a cloudy one in the replay range, or record that the range has none; verify by the report's per-day electricity by hour for that day.
- [x] 4.4 Write a research note with the replay's results (`design/research/`), its caveats and how to reproduce it; verify the private-data check passes and that no report with switching times entered the repository.
- [x] 4.5 Calibrate the comfort edge on the hand-tuned settings (`replay.py --calibrate`; principal, 2026-12-09); verify that the unit's own settings sit at a least-cost move of 0 along both of their degrees of freedom with the configured edge.
- [x] 4.6 Run scenarios on other seasons (start of the heating season, February, March, April) with `scenario.py` (principal, 2026-12-09); verify that the report marks them as scenarios with perfect forecasts and gives plan against baseline per period.

## 5. Hallway test (deferred)

- [ ] 5.1 Deferred by the principal on 2026-11-28 until the project goes beyond a one-off research deployment: a fresh agent runs the replay from the docstrings and the research note alone, with the spec's scenarios as coverage.

## Workflow follow-up

- Next change: run the planner hourly in shadow and show it on the dashboard (E16).
- Archive this change after the principal accepts the replay's results.
