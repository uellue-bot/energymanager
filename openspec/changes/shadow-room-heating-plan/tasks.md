## 1. Inputs and figures

- [x] 1.1 Make `extract_inputs.py` importable (same output when run on the host); move the derivation of the model's inputs out of `fit_two_zone.py` into a module without the fit's dependencies. Verify: the fit on the same CSVs gives the same RMSE (0.203 K dining room, 0.134 K corridor). Done: same RMSE and parameters; the extraction's CSV for two days identical before and after.
- [x] 1.2 `house_fit.toml` with the fitted figures; `unit.py` writes it; the shadow run reads it. Verify: test that loading it gives the parameters of the fit. Done: test round trip; `unit.py` on the fit writes the same values.

## 2. Shadow run

- [x] 2.1 State estimate from the last 3 days. Verify: test on a synthetic record that the estimate follows the thermometers; on the host's data, the dining room estimate within 0.2 K of the thermometer. Done: on a read-only copy of the host's data (2026-12-10 06:00 UTC) 0.09 K dining room, 0.07 K corridor.
- [x] 2.2 Forecast, state of charge, load profile and freshness of the recorded inputs; a missing or stale input gives no plan with its reason (E2). Verify: tests with small SQLite fixtures.
- [x] 2.3 Hourly plan and the regular operation, stored; endpoint with the latest plan and the first hours of the last 24 plans, with a gap for hours without one (E16). Verify: tests of the record and payload; 25 hourly plans backfilled on the copy of the host's data, 2–5 s each.
- [ ] 2.4 Container and compose service. Verify: image builds (done, about 1 GB); on the host, `docker compose logs shadow` shows a plan per hour (after the principal's OK to deploy).

## 3. View

- [ ] 3.1 REST sensor, recorder exclusion, dashboard view with three charts and the cost line (E16). Verify: YAML parses (done); the view on the host, a screenshot (after deploying).
- [x] 3.2 README: what the view shows, how far to trust it, setup. Verify: reread as a newcomer.

## 5. Dashboard rework (principal, 2027-01-02)

- [x] 5.1 View "Heating" in place of "Room heating plan": status on top, seven charts on one time axis with the measured hours next to each hour's plan, the comfort map with the votes kept in their own table (`shadow/shadow.py`, the package, `homeassistant/dashboards/energymanager/heating.yaml`, README). Verify: tests of the measured hours, the votes and the served plan; YAML parses; on the host the endpoint (2027-01-02, test 5be09bb: 24 of 25 past hours with measurements, 18 votes) and the principal's look (2027-01-02: "Much clearer and more tidy!").
- [x] 5.2 View "House model": the model's heat flows (`house.flows`) with what each node's mass takes up and its rate of change, the nodes and flows per hour served with the newest plan, the diagram and the time series (`shadow/shadow.py`, `homeassistant/dashboards/energymanager/house.yaml`, README). Verify: tests of the flows against the model's rate of change, of the hourly rows and of the record; tried on the host's data before the deploy, with the cards rendered in a browser from it (2027-01-02); on the host, the endpoint (2027-01-02, test 25c63fe: 24 estimated and 48 planned hours with the plan for 13:00 UTC) and the principal's look (2027-01-02: "It looks good").

## 4. Hallway test (deferred)

- [ ] 4.1 Hallway test of the view and README. Deferred by the principal on 2026-11-28 until beyond a one-off research deployment.
