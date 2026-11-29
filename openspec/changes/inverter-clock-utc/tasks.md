# Tasks

## 1. Before building

- [ ] 1.1 Archive `collect-device-details`, so that `inverter-log-import` exists as a main spec. Verify: `openspec list --specs` lists it; `openspec validate inverter-clock-utc` passes.
- [ ] 1.2 Answer open question 1 from the collector's first log queries after the jump of 2026-11-29: which entries the inverter returns for the overlapping timestamps. Verify: the query and its result recorded in design/research/rct-onecta-data.md; design updated if decision 4 or 5 changes.

## 2. Placement

- [ ] 2.1 One function that places an entry at UTC from its timestamp and the clock reading of its query, with the "later than the clock" rule and the list of known clock changes (design 4). Verify: unit tests for the three scenarios of "Entries placed at their UTC time" (E11 and assumed), on a synthetic clock table with a jump back of 2 h.
- [ ] 2.2 Table `log_record` and the one-time copy of `log_entry` at start-up (design 2, 3). Verify: unit test that the copy inserts every row once, a second start inserts none, and `log_entry` is unchanged (row count and a checksum of its rows); timing on a database of 600 000 rows.

## 3. Collector

- [ ] 3.1 The backwards walk and the catch-up write `log_record`; the catch-up compares UTC times (design 5). Verify: unit tests with a fake inverter whose clock jumps back 2 h: the scenario "Clock set back by two hours" (assumed) keeps both sets, and "Read twice across a clock change" (E11) stores nothing twice.
- [ ] 3.2 Existing collector tests pass unchanged apart from the table name. Verify: `python3 -m unittest discover -s tests`, the command the pre-commit hook and the project use, with the number of skipped tests.

## 4. Readers

- [ ] 4.1 `archive/headroom.py` reads through the placement function; `clock_offset_s` and `records` go. Verify: `tests/test_headroom.py` passes; a new test with a jump in the synthetic record shows the load curve's peak at the same hour before and after (E23, E24, E26 depend on it).
- [ ] 4.2 `tools/compare_pv_forecasts.py` uses the placement function and drops its summer-time shift (design 6). Verify: run on the PC; the monthly mean hours match those in design/research/pv-forecast-first-look.md within 0.1 h.

## 5. Review and deploy

- [ ] 5.1 Independent review of the branch by an agent that did not write it (the collector writes data). Verify: findings listed with what became of each.
- [ ] 5.2 Test deploy with the principal's OK; the migration checks of design, Migration Plan, step 2. Verify: counts per series, the load curve against Home Assistant's 30 s household load around 2026-11-29, the hours after the jump present.
- [ ] 5.3 design/research/rct-onecta-data.md: the assumption about clock changes replaced by what was observed and how the record handles it. Verify: reread by a reader who has not seen the conversation.

## 6. Hallway test

- [ ] 6.1 Hallway test (kaizen hallway-test) covering the scenarios of `specs/inverter-log-import/spec.md`. Deferred by the principal (2026-11-28) until the project goes beyond a one-off research deployment; the change may be archived with this task open.

## Workflow follow-up

- Archive the change after the merge.
