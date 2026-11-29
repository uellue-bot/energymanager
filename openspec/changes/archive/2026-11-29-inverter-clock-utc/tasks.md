# Tasks

## 1. Before building

- [x] 1.1 Answer open question 1 from a log query after the jump of 2026-11-29: which entries the inverter returns for the overlapping timestamps. Verify: the query and its result recorded in design, Open Questions; decisions 4 and 5 revised from it.

## 2. Placement

- [x] 2.1 Placement of each entry of an answer by the clock runs, the rise of the timestamp, the run's start and the list of known clock changes (design 4); glitched readings ignored (design 6a). Verify: `PlaceTest` in `tests/test_collector.py` for the scenarios "Entry read just after a jump back" (observed 2026-11-29), "Entries from before the clock was recorded" (E11) and the boundary of 2026-11-29; `CopyTest.test_glitched_clock_reading_is_not_used`.
- [x] 2.2 Table `log_record` and the one-time copy of `log_entry` at start-up (design 2, 3). Verify: `CopyTest`: the copy inserts each placeable row once, leaves the overlap out, a second run inserts none, and `log_entry`'s rows are unchanged; on a snapshot of the PC's store of 2026-11-29: 3.6 s for 598 219 rows, 22 left to the catch-up, `log_entry` unchanged.

## 3. Collector

- [x] 3.1 The walks write `log_record`; the catch-up compares UTC times, reads on while it finds new entries and walks the overlap of each jump back until read through (design 5); the clock is read every minute (design 6a). Verify: `ClockChangeTest` for "Clock set back by two hours" (assumed) and "Read twice across a clock change" (E11), with answers of 30 entries so that the walk from the present ends exactly at the change; `test_deployed_days_after_the_change` for the migration three days later; the reviewer's simulation of the real migration with answers of 60 entries, deployed 1, 8, 47, 49 hours and 30 days after the change: nothing missing, nothing misplaced.
- [x] 3.2 The whole suite. Verify: `python3 -I -m unittest discover -s tests`: 173 tests, 42 skipped (the collector's, without rctclient); in the collector's image: the 42 collector tests pass.

## 4. Readers

- [x] 4.1 `archive/headroom.py`, `archive/forecast_archive.py` and `tools/compare_pv_forecasts.py` read the stored UTC time; `clock_offset_s`, the offset arguments and the summer-time shift go. Verify: `tests/test_headroom.py` and `tests/test_forecast_archive.py` pass; `LoadTest` shows the same curves for a record whose clock changes halfway (E23, E24, E26 depend on them).
- [x] 4.2 `tools/compare_pv_forecasts.py` on the PC after the deploy. Verify: it runs on the placed record (`align`, 2026-11-29: November measured 11.28 h UTC, ECMWF 11.88 h UTC). The criterion first planned, the monthly hours of the research note within 0.1 h, could not be applied: the archive's latest fetch covers November only, a different window from the note's. The placement itself is verified against Home Assistant in 5.2.

## 5. Review and deploy

- [x] 5.1 Independent review by an agent that did not write the change. Verify: findings and what became of them, below.
- [x] 5.2 Test deploy with the principal's OK; the checks of design, Migration Plan, step 2. Verify, 2026-11-29 after the deploy of 56fa201 at about 14:55 UTC:
  - the start-up copy: 598 197 of 598 219 rows, `log_entry` unchanged; `log_record` 599 032 rows after the first catch-up, all 43 series;
  - `log_overlap_done`: the overlap of the jump (first reading after it 12:34:18 UTC) read through for 30 series in the first round;
  - the household load (`logger.minutes_eload_log_ts`) around the jump is continuous: old clock to 12:23:35 UTC, the entry at the change 12:28:37, new clock from 12:30:03; the old clock's 11:48–12:23 entries, never read before, are present;
  - against Home Assistant's 30 s household load, 06–15 UTC: correlation 0.999 on 2026-11-28 and 0.970 on 2026-11-29 (restarts and the change that day), mean difference −3 and −18 W; shifted by ±10 min or ±2 h, 0.5 or below;
  - the headroom forecast of 15:02 UTC ran on the placed record, no errors in the archive's log; the clock is read every minute (35 readings 15:05–15:15).
- [x] 5.3 design/research/rct-onecta-data.md: the assumption about clock changes replaced by what was observed and how the record handles it. Verify: reread by a reader who has not seen the conversation (section "Clock changes (observed 2026-11-29)").

Review findings (2026-11-29) and what became of them:
1. The overlap walk expired two days after the jump, so a later deploy lost about 36 entries per series → fixed: walked until read through (`log_overlap_done`), test for a deploy three days later.
2. Answers full of the newer clock's entries can pass over older ones → recorded as a failure (design 5); with answers of 60 and a bound of a minute it needs a jump back of more than about 4.9 h.
3. A glitched clock reading could misplace entries for good → fixed: readings beyond 14 h 15 min from UTC are ignored, test.
4. The boundary of 2026-10-25 was probably an hour early → moved to 01:00 UTC, the legal change; the hour remains an assumption.
5. The list of known changes is specific to this installation → kept, said so in design 4.
6. The minute's clock is recorded with the time the round started, a few seconds early → accepted: seconds, same era.
7. The copy ran on every status request → moved to `main`.
8. The copy holds all rows in memory (257 MB peak for 600 000) → accepted.
Test gaps named: the migration path and a late deploy (added), cut answers in the overlap (not added: covered by recording the failure), the checksum of `log_entry` (added as a row comparison).

## 6. Hallway test

- [ ] 6.1 Hallway test (kaizen hallway-test) covering the scenarios of `specs/inverter-log-import/spec.md`. Deferred by the principal (2026-11-28) until the project goes beyond a one-off research deployment; the change may be archived with this task open.

## Workflow follow-up

- Archive `collect-device-details` before this change, so that `inverter-log-import` exists as a main spec when this change's requirements are added.
- Archive the change after the merge.
