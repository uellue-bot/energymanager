## 1. Computation

- [x] 1.1 Daily COP, references, starts by cause, run lengths, COP after a start (`shadow/efficiency.py`). Verify: tests (data book at 35 °C, panel rows, defrost dips, causes); a run on a copy of the host's data (8 days with a COP of 4.1–5.1; 2 starts of room heating, so no cost per start).
- [x] 1.2 Once a day in the shadow service, served at `/heat-pump-efficiency`. Verify: on the host, the log line and the endpoint (2026-12-10, test cce9ed9: failed while Home Assistant restarted, computed 5 minutes later, 21 days, 8 runs).

## 2. View

- [x] 2.1 REST sensor, recorder exclusion, view "Heat pump efficiency" (E19). Verify: YAML parses; the view on the host, a screenshot by the principal (2026-12-10, test cce9ed9: "Lgtm!").
- [x] 2.2 README section. Verify: reread as a newcomer.

## 6. Dashboard rework (principal, 2027-01-02)

- [x] 6.1 View "Efficiency": the COP over the outdoor temperature with the panel's readings only and the curve of the unit model the plan uses; the COP per day and per week over time; the two weekly cost charts moved here; the charts of starts, run lengths, the COP after a start and each hour's plan left out (`shadow/efficiency.py`, `homeassistant/dashboards/energymanager/efficiency.yaml`, README). Verify: tests; YAML parses; on the host the endpoint (2027-01-02, test 5be09bb: model curve 3.65 / 4.21 / 5.49 at −5 / 0 / 5 °C) and the principal's look (2027-01-02: "Much clearer and more tidy!").

## 3. Hallway test (deferred)

- [ ] 3.1 Deferred by the principal on 2026-11-28 until beyond a one-off research deployment.

## 4. Short stops (principal, 2026-12-19)

- [x] 4.1 Count pauses under 20 minutes per day, colour the COP points by them, and show them in the starts chart (`shadow/efficiency.py`, the view, README). Verify: test with the 2026-12-15 pattern; on the host, 15 December shows about 75 short stops (2026-12-19, test b0c0b78: 71); a screenshot by the principal (2026-12-19, after b0c0b78).

## 5. Each hour's plan against the measurement (principal, 2026-12-31, item 252)

- [ ] 5.1 Per hour: the plan's and the measured leaving water, shift, electricity, short stops, whether the governor carried out the plan; the summary; the chart and its line in the view; README (`shadow/efficiency.py`, `shadow/shadow.py`, the package, the dashboard). Verify: tests of the hours, the summary and the reads from the records; tried on the host's records before the deploy (2026-12-31: 168 hours, 22 carried out, measured water +0.5 K from the plan's on average over 8 hours, 5.8 kWh against 5.7 kWh planned); on the host, the endpoint and a screenshot by the principal.
