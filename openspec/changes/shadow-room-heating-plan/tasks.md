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

## 4. Hallway test (deferred)

- [ ] 4.1 Hallway test of the view and README. Deferred by the principal on 2026-11-28 until beyond a one-off research deployment.
