# Tasks

## 1. Before the build

- [x] 1.1 The principal answers the design's questions on the safe state, absences, following the last plan and the dry run. Done 2026-12-28 (items 212–214, 216), recorded in `design/requirements.md` S4b.
- [x] 1.2 Acceptance examples for the new behaviour in `design/examples.md`, confirmed by the principal. Done 2026-12-28 (item 215): E38–E42, cited in the spec.
- [x] 1.3 Archive the change `research-governor`. Done 2026-12-28 (item 217): `openspec/specs/heat-pump-governor/spec.md` exists and `openspec validate money-saving-governor` passes.
- [x] 1.4 The principal confirms that "carries on by itself" is read right, and the heating period's dates. Done 2026-12-28 (items 218, 219), recorded in `design/requirements.md` S4b.

## 2. Plan

- [x] 2.1 `plan.WIDE` with shifts −10 to +10 (design decision 3). Verify: the test of the wide family asserts that every shift of a plan lies within −10..+10 and the target within 25–37 °C; the shadow tests pass.
- [x] 2.2 The shadow's stored plan carries the floor's estimated temperature at the plan's start, for the limit at the write (design decision 6). Verify: test of the payload's field; an older stored plan without it is read as "no floor estimate" and stops the governor instead of writing.

## 3. Governor

- [x] 3.1 Reading the plan: the newest stored plan from the shadow's record, read-only; the step for the current hour; the plan's age (design decisions 2, 4, 7). Verify: tests with a small record: the newest plan wins; a plan 2 h old still gives its third step; a plan older than 3 h gives none.
- [x] 3.2 The limit at the write (built in `governor/saving.py`, before the call to `writer.py`, which is unchanged): for 2 h after a restart the shift is lowered to floor + 10 °C − `cycle_frac` × overshoot at the unit's outdoor temperature, not below 25 °C, and the write is marked as limited (design decision 6; items 204, 208). Verify: tests against the stub Home Assistant: floor 20 °C and a planned target of 31 °C is written as about 27 °C and marked; floor 17 °C is written as 25 °C and marked as not kept; more than 2 h after the restart the planned shift is written.
- [ ] 3.3 Carrying out the hour: on with shift, off without touching the shift, only differences written, the shift again after the schedule's step at 00:00, another's change written back at most every 15 minutes (design decisions 5, 12). Verify: a replay of the stored plans of 2026-12-28 to 12-30 against the stub lists the writes per day: none outside −10..+10, at most 20 a day, and the same on/off hours as the plans' first steps.
- [x] 3.4 Selection, stop and budget (no selection stamp: design decision 10 as changed during the build); one write count per local day for both governors; after it could not control it carries on by itself: with its service, with a plan, at the next full hour after a failed write, on the next local day after the budget; one notification per cause (design decisions 8, 10, 13). Verify: tests: a 41st write is refused (E36) and the next day's first step is written; a failed write is not repeated within the hour and is tried at the next (E34); no plan for 3 h stops the writes and the next plan resumes them (E40); a restart of the service resumes at the plan's hour (E41); changing the selection from the research governor cuts its test short and starts the plan's hour (spec scenario).
- [x] 3.5 Dry run `EM_MONEY_SAVING_DRY_RUN`, on unless `0`, apart from `EM_GOVERNOR_DRY_RUN` (design decision 9). Verify: tests: unset, empty and `1` make no call; `0` writes; the research governor's switch does not change it.
- [x] 3.6 Record: the table of hours; rows added only (design decision 11). Verify: test of the record; a day's hours listed by a query in the README.

## 4. Home Assistant and views

- [ ] 4.1 Package `governor.yaml`: the third choice starts the money-saving governor (the automation sending it back is removed), the selection stamp, the time stamp helper, and the automation that applies the safe state when the stamp is 30 minutes old: shift 0, room heating on from 1 October to 30 April and off otherwise, the selection unchanged (design decisions 8, 10). Verify: YAML parses in the Home Assistant image; the season's condition checked with Home Assistant's template tool for a date in January and one in July; on the host in a dry run the safe state is not applied; with the dry run off and the governor's container stopped for 30 minutes during an off hour, the entities' history shows heating on and shift 0 and the selection unchanged, and after the container starts, the plan's hour written again (E41).
- [ ] 4.2 The efficiency view and the room heating plan's view mark the money-saving governor's days (requirements S4b, principal 2026-12-20). Verify: test of the payloads with a small record; a screenshot on the host.
- [ ] 4.3 `compose.yaml`: the governor mounts the shadow's record read-only; the new switch. Verify: `docker compose config`; the image builds.
- [x] 4.4 README: what the money-saving governor does, how to select it, what the notifications mean, the dry run, what happens when it stops. Verify: reread as a newcomer.

## 5. Review and first runs

- [x] 5.1 (Two reviews on 2026-12-28, of 059d57c and of d2b96ec; the second round's fixes are small and were not reviewed a third time.) Independent review by an agent that did not write it, of everything that writes or decides a write (`writer.py`, the governor's new mode, the Home Assistant package, the compose service), before anything is deployed (AGENTS.md). Verify: the findings and their resolution listed in the pull request.
- [ ] 5.2 Deploy with `tools/deploy.sh --test`, dry run on; the principal selects the money-saving governor, for as long as they want to watch it (item 216). Verify: the record's hours and would-be writes read by the principal; writes per day and restarts per day counted against the plans' (risk 1); the principal agrees before the dry run is switched off.
- [ ] 5.3 First live day with the principal at home, after the principal's go. Verify: the entities' history against the record; the limit at the write seen at the first restart; the measured dining-room temperature against the plan's on the dashboard.

## 6. Hallway test (deferred)

- [ ] 6.1 Hallway test of the selector's third choice, the notifications and the README. Deferred by the principal on 2026-11-28 until beyond a one-off research deployment.
