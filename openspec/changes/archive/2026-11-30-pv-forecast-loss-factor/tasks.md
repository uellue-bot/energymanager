# Tasks

## 1. Build

- [x] 1.1 `hourly_pv` scales Open-Meteo's estimate by measured ÷ estimate over the last 14 days, at most 1, and caps every hour at the peak power per hour of day (design 1–5). Verify: `PvTest` in `tests/test_headroom.py` for E30 (services disagree: the third day does not follow forecast.solar, capped), afternoon shade, production above the estimate (factor 1), too few hours (`Missing`).
- [x] 1.2 The whole suite. Verify: `python3 -I -m unittest discover -s tests`, with the number of skipped tests: 176 tests, 42 skipped (the collector's, without rctclient).
- [x] 1.3 Dry run on the PC's stores, read-only, before deploying. Verify, 2026-11-29 about 17:00 UTC: factors per UTC hour 0.74 (08–09), 0.89 (10), 0.96 (11), 0.78 (12), 0.57 (13), 0.19 (14), the others the overall 0.72; forecast for 2026-12-01 at most 3.0 kWh in an hour (11 UTC), against 12.2 before; `loss_factors` 0.07 s.

## 2. On the PC

- [x] 2.1 Test deploy with the principal's OK. Verify: the factor and the forecast for the third day on the PC, the 12.2 kW of 2026-11-29 recomputed; the run's duration. 2026-11-29, deploy of 94ff183 at 16:39 UTC: the endpoint's forecast made at 16:39:19 peaks at 0.756 kWh per quarter hour on 2026-12-01 11 UTC (3.0 kW), against 12.2 kW before; the run's duration as in 1.3.

## 3. Hallway test

- [ ] 3.1 Hallway test (kaizen hallway-test) covering the scenarios of `specs/solar-headroom/spec.md`. Deferred by the principal (2026-11-28) until the project goes beyond a one-off research deployment; the change may be archived with this task open.
