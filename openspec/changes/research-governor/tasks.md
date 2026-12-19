# Tasks

## 1. Premises (before any code writes)

- [ ] 1.1 The schedule premise: the principal sets the shift once by hand in Home Assistant between two schedule steps (for example at 12:00 to the current value + 1) and the agent reads the entity's history until after the 15:00 step. Verify: the written value holds until 15:00 and the schedule's value replaces it then; recorded in design.md. If not, stop and redesign the fallback.
- [ ] 1.2 The principal confirms the upper comfort limit for choosing a test (design decision 8; proposed 22 °C). Verify: the answer recorded in `design/requirements.md` S4a.

## 2. Home Assistant

- [ ] 2.1 The principal creates a Home Assistant user for the governor and its long-lived token, as `EM_GOVERNOR_TOKEN` in the host's `.env` (design decision 3). Verify: a read of `/api/states/number.altherma_austrittswasser_offset` with it returns 200; the token is never printed.
- [ ] 2.2 Package `homeassistant/packages/governor.yaml`: the selector (starts at the unit's own control), the script "back to the unit", the automation that runs it when the unit's own control is selected or the notification's action is tapped, and the dashboard card with the selector and the button (E33, E37). Verify: YAML parses in the Home Assistant image; on the host, after the review: pressing the button with the unit's own control already selected writes heating on and shift 0, seen in the entities' history.
- [ ] 2.3 Panel reminder: the efficiency endpoint gains the newest complete day in the panel figures; a REST attribute and an automation at 19:00 (E35). Verify: test of the endpoint's field with a small panel file; the automation's condition checked with Home Assistant's template tool on the host.

## 3. Governor

- [ ] 3.1 The writing module: the only code calling Home Assistant services; checks the shift range, 25–37 °C and the write budget (20 planned, never a 41st) before each write; confirms each write within 15 minutes; on any failure records, notifies once and stops; dry run (design decisions 5, 9, 12). Verify: tests against a stub Home Assistant: a 41st write is refused and stops (E36); a refused call stops without retry (E34); a dry run makes no call.
- [ ] 3.2 Interventions: a shift or on/off state the governor did not write, outside 5 minutes after a schedule step, stops it (design decision 6). Verify: tests with a stub that changes the shift at 13:00 (stops) and at 15:01 (rewrites once).
- [ ] 3.3 Choosing a test at 18:00: qualifying days, the six points through the house model from the state estimate, comfort limits, fewest test days first; recorded and announced (design decision 8; E32). Verify: tests with a forecast of 11 °C (a point chosen), 2 °C (none), and a point predicted too cool (skipped).
- [ ] 3.4 Holding a test: shifts from the outdoor sensor, rewrites after schedule steps, the off window and the ramp after it within the restart limit (design decisions 5, 7). Verify: a replay of a recorded mild day (2026-12-15) with a stub Home Assistant lists the writes: at most 20, none outside −10..+10, the model's screed rise within 10 °C in 2 h.
- [ ] 3.5 Record and service: SQLite record (design decision 10), compose service `governor` from the shadow image with `EM_GOVERNOR_DRY_RUN` and the token, outgoing requests only to Home Assistant. Verify: tests of the record; image builds; `docker compose config` shows the service.
- [ ] 3.6 Marks on the views: the shadow service reads the governor's record read-only; the efficiency view marks test days with their operating point, the room heating plan's view marks test days. Verify: test of the payloads with a small record; screenshots on the host.
- [ ] 3.7 README: what the governor does, the selector and the button, what to do when it notifies, the dry run. Verify: reread as a newcomer.

## 4. Review and first runs

- [ ] 4.1 Independent review by an agent that did not write it, of the writing module, the stops, the Home Assistant package and the compose service, before anything is deployed (AGENTS.md). Verify: the review's findings and their resolution listed in the pull request.
- [ ] 4.2 Deploy with `tools/deploy.sh --test` after the principal's OK, selector at the unit's own control: nothing written for a day. Verify: the governor's record has no write; the entities' history shows no change by the governor.
- [ ] 4.3 Dry run: the principal selects the research governor with `EM_GOVERNOR_DRY_RUN=1` for at least one test day. Verify: the principal reads the planned writes in the record and agrees before the dry run is switched off.
- [ ] 4.4 First live test day, with the principal watching. Verify: the test's record (writes, measured conditions) and the efficiency view's mark after the panel figures are in (E32).

## 5. Hallway test (deferred)

- [ ] 5.1 Hallway test of the selector, the button, the notifications and the README. Deferred by the principal on 2026-11-28 until beyond a one-off research deployment.
