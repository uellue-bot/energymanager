# Tasks

## 1. Premises

- [x] 1.1 The principal confirms the upper comfort limit for choosing a test (design decision 8). Done: 23 °C (principal, 2026-12-19), recorded in `design/requirements.md` S4a.

## 2. Home Assistant

- [ ] 2.1 Package `homeassistant/packages/governor.yaml`: the selector (starts at the unit's own control), the script "back to the unit", the automation that runs it when the unit's own control is selected or the notification's action is tapped, and the dashboard card with the selector and the button (E33, E37). Verify: YAML parses in the Home Assistant image; on the host, after the review: pressing the button with the unit's own control already selected writes heating on and shift 0, seen in the entities' history.
- [ ] 2.2 Panel reminder: the efficiency endpoint gains the newest complete day in the panel figures; a REST attribute and an automation at 19:00 (E35). Verify: test of the endpoint's field with a small panel file; the automation's condition checked with Home Assistant's template tool on the host.

## 3. Governor

- [x] 3.1 The writing module: the only code calling Home Assistant services; checks the shift range, 25–37 °C and the write budget (20 planned, never a 41st) before each write; confirms each write within 15 minutes; on any failure records, notifies once and stops; dry run (design decisions 5, 9, 12). Verify: tests against a stub Home Assistant: a 41st write is refused and stops (E36); a refused call stops without retry (E34); a dry run makes no call. Done: `tests/test_governor_writer.py`, 9 tests, run without jax.
- [x] 3.2 Interventions: a shift or on/off state the governor did not write, outside 30 minutes after a schedule step, stops it (design decision 6). Verify: tests with a stub that changes the shift at 13:00 (stops) and at 15:01 (rewrites once). Done: `tests/test_governor.py`, also heating switched on in an off window (stops).
- [x] 3.3 Choosing a test at 18:30: qualifying days, the six points through the house model from the state estimate, comfort limits, fewest test days first; recorded and announced (design decision 8; E32). Verify: tests with a forecast of 11 °C (a point chosen), 2 °C (none), and a point predicted too cool (skipped). Done: `tests/test_governor.py` `TestChoose`, with a stand-in for the house model's run; also a point too warm (skipped) and the window shortened to the longest that stays above the edge. From 2026-12-21 (design decision 16): a higher point with an off window, days from 4 °C, test days counted per band of outdoor temperature; tests for the bands, 4.5 and 3.99 °C, and counting per band.
- [x] 3.4 Holding a test: shifts from the outdoor sensor, rewrites after schedule steps, the off window and the ramp after it within the restart limit (design decisions 5, 7). Verify: a replay of a recorded mild day (2026-12-15) with a stub Home Assistant lists the writes: at most 20, none outside −10..+10, the model's screed rise within 10 °C in 2 h. Done: the unit's outdoor temperature of 2026-12-15 (7–12 °C), the schedule overwriting the shift at each step: 6–7 writes a day without an off window, 9–10 with a 4 h window and a ramp hour, shifts +1..+7, no stop. The ramp hour's leaving water is the house model's, with the planner's restart limit.
- [x] 3.5 Record and service: SQLite record (design decision 10), compose service `governor` from the shadow image with `EM_GOVERNOR_DRY_RUN` (1 unless set) and `HA_TOKEN`, outgoing requests only to Home Assistant. Verify: tests of the record; image builds; `docker compose config` shows the service. Done.
- [ ] 3.6 Marks on the views: the shadow service reads the governor's record read-only; the efficiency view marks test days with their operating point, the room heating plan's view marks test days. Verify: test of the payloads with a small record; screenshots on the host.
- [x] 3.7 README: what the governor does, the selector and the button, what to do when it notifies, the dry run. Verify: reread as a newcomer. Done: section "Heat pump governor"; the panel reminder and the test-day marks under "Heat pump efficiency".

## 4. Review and first runs

- [x] 4.1 Independent review by an agent that did not write it, of the writing module, the stops, the Home Assistant package and the compose service, before anything is deployed (AGENTS.md). Verify: the review's findings and their resolution listed in the pull request. Done 2026-12-19: five must-fix findings (stop not kept across restarts; resumption judged by the selector's last_changed; a write storm in a step's first hour; heating left off when the money-saving governor is selected; the dry-run switch failing open), all fixed with a test each (design decision 14); should-fix S1, S2, S4–S8, S10 fixed; S3 handled by saying in the stop's notification that room heating is off; S9 (the unit's clock at the summer-time switch) open, to check on 2027-03-28.
- [ ] 4.2 Deploy with `tools/deploy.sh --test` after the principal's OK, selector at the unit's own control: nothing written for a day. Verify: the governor's record has no write; the entities' history shows no change by the governor.
- [ ] 4.3 Dry run: the principal selects the research governor with `EM_GOVERNOR_DRY_RUN=1` for at least one test day. Verify: the principal reads the planned writes in the record and agrees before the dry run is switched off.
- [ ] 4.4 First live test day, with the principal watching. Verify: the test's record (writes, measured conditions) and the efficiency view's mark after the panel figures are in (E32); over a step of the unit's schedule, the entity's history shows the schedule replacing the written shift (the fallback's premise, principal 2026-12-19); if not, no further test until the fallback is redesigned.

## 5. Hallway test (deferred)

- [ ] 5.1 Hallway test of the selector, the button, the notifications and the README. Deferred by the principal on 2026-11-28 until beyond a one-off research deployment.
