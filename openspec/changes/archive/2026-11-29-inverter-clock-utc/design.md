# Design

## Context

See proposal.md, Why. Current state:

- `log_entry(series, ts, value, read_at)`, unique on `(series, ts)`, append-only by triggers. `ts` is the inverter's timestamp.
- Every query of the log (`_query` in `collector/collector.py`) first reads the inverter's clock and inserts `clock(read_at, inverter_ts)` with the same `read_at` as the entries it then stores. So each stored entry has an exact clock reading, and with it the offset at reading.
- The backwards walk reached the oldest entries on 2026-11-22 (5-minute series from 2026-08-26). The catch-up reads, once an hour, from the inverter's present back to the newest stored timestamp (`max(ts)`), comparing inverter timestamps only.
- Readers: `archive/headroom.py` (`clock_offset_s`, `records`; load curves over 28 days, today's PV for the correction factor, the latest state of charge), `tools/compare_pv_forecasts.py` (via `records`, plus its own summer-time shift).

## Goals / Non-Goals

**Goals:**
- One rule places every entry, old and new, at its UTC time.
- No entry is lost when the clock jumps, back or forward.

**Non-Goals:**
- Recovering the entries dropped on 2026-11-29 from the inverter; Home Assistant's 30 s history covers that stretch.
- Setting or correcting the inverter's clock from the collector (it writes only to `logger.*`, requirements 2.3).
- The daily, monthly and yearly series' day boundaries, which follow the inverter's clock; they are stored and placed like the others, but what "a day" meant for them stays the inverter's day.

## Decisions

1. **Keep the inverter's timestamp, derive UTC from it** (principal, 2026-11-29; reversible). The record keeps `ts` unchanged plus the offset at reading; UTC is derived. This is also the target for a production version.
2. **A new table instead of changing `log_entry`** (agent, agreed by the principal as a stopgap for the pilot, 2026-11-29; reversible). SQLite cannot change a table's unique constraint in place, and the table is append-only. New table `log_record(series, ts, offset_s, value, read_at)`, unique on `(series, ts, era)` with `era = round(offset_s / 900)`: the clock's drift (seconds to minutes) keeps an entry in the same era, a jump of a quarter of an hour or more starts a new one. Alternative considered: unique on the derived UTC time; rejected because the drift moves the derived time between two readings of the same entry, which would store it twice.
3. **Copy, then switch** (agent; reversible until `log_entry` is dropped, which this change does not do). At start-up the collector copies every row of `log_entry` into `log_record` once, with the offset of the clock reading at the same `read_at` (insert only; `log_entry` is not touched). Rows read after a jump back whose timestamps fall in the window both clock settings cover are not copied: the old collector cannot have told them apart, and the catch-up reads them again from the inverter (decision 5). From then on it writes only `log_record`, and readers read only `log_record`. Alternative considered: readers union both tables; rejected, since the catch-up re-reads the newest hour into the new table and readers would have to remove those doubles.
4. **The offset of an entry** (agent; reversible; revised after the probe of 2026-11-29, see Open Questions):
   - The inverter answers a log query with the entries logged before the given timestamp, newest logged first, and keeps entries of both clock settings after a jump back. The collector therefore reads the answer in its own order, not sorted and not merged by timestamp (rctclient's decoder merges them).
   - The clock readings form runs of one era each. A walk from the present starts in the current run; where the timestamps rise from one entry to the next in answer order, the walk steps to the previous run (a jump back). The run is carried from answer to answer within one catch-up.
   - An entry whose UTC time under the current run would lie before that run's previous run ended belongs to the previous run (a jump forward of an hour or more).
   - Known clock changes, one list with sources, specific to this installation: before 2026-10-25 03:00 by the UTC+2 clock (01:00 UTC, the legal end of summer time; the day is inferred in design/research/pv-forecast-first-look.md, the hour assumed), the offset is 3600 s larger; before 2026-11-29 12:28:34 by the UTC clock (the first entry logged after the principal set it, seen in the probe), the offset is the old one.
   The collector stores the offset and the UTC time with each entry; readers read the UTC time and need no clock logic of their own (`clock_offset_s` and the offset arguments go).
5. **The catch-up compares UTC times and reads on while it finds new entries** (agent; reversible). Its target is the newest stored entry's UTC time. It stops at the first answer that adds nothing and whose oldest entry is at or before the target. Normally that is the second query per series and hour.
   - After a jump back, both clocks' entries share a range of timestamps; a walk that moves on below the oldest timestamp of each answer passes over the older clock's entries in that range. So for each jump back the catch-up also walks the overlap: from just above where the old clock can have got (the first reading after the jump plus the old offset), moving on from the entry logged first in each answer, which takes both clocks' entries in the order they were logged.
   - When that walk adds nothing and the new clock has passed its start, the overlap counts as read through for the series (table `log_overlap_done`) and is not walked again. Until then it is walked every hour, however long after the jump the change is deployed (review of 2026-11-29: an earlier limit of two days lost entries).
   - An answer of that walk with 50 or more entries, all of the newer clock, may have passed over older ones; it is recorded in `failure`.
6a. **The clock is read every minute with the state** (agent; reversible). Readings only during the hourly catch-up bounded the jump of 2026-11-29 to 47 minutes; a minute's bound leaves at most one 5-minute entry whose clock cannot be told. Readings further than 14 h 15 min from UTC are glitches and place nothing.
6. **`tools/compare_pv_forecasts.py`** drops its own summer-time shift, now covered by decision 4.

## Risks / Trade-offs

- [A jump forward of less than an hour (e.g. a clock correction of minutes that crosses a quarter-hour era boundary)] → entries logged between the last reading before it and the jump get the new offset, off by the size of the jump. Accepted: minutes, rare.
- [The clock's drift crosses the middle between two eras (offset n·900 + 450 s)] → entries read on both sides of that moment are stored twice, a few minutes apart. Rare (the drift was 6 minutes in 19 months); visible as doubled entries.
- [A walk that does not start at the present (the backwards walk of the first import, finished on 2026-11-22)] → it sees no rise at the start and uses the current run and the known changes. It runs again only for a new installation.
- [The copy at start-up runs on a 600 000-row table while the stack runs] → one transaction, in `main` only (not on every status request); measured on a snapshot of the store of 2026-11-29: 3.6 s for 598 219 rows, of which 22 left to the catch-up.
- [More than one jump back within one overlap, or a jump back of more than about 4.9 h] → the overlap walk's answers fill with the newer clock's entries; recorded as a failure, not handled.
- [The headroom's load curves stay wrong until the change is deployed] → accepted; the forecast is a display, nothing acts on it.

## Migration Plan

1. Deploy on the branch after the independent review. The collector copies `log_entry` into `log_record` at start-up; the archive and the tools read `log_record`.
2. Check: the counts per series match; the household's load curve before and after 2026-11-29 lines up with Home Assistant's 30 s household load; the hours after the jump are present.
3. Rollback: deploy main again. `log_entry` is untouched and the old code reads it as before; entries logged meanwhile reach it again through the old catch-up, apart from the overlap this change fixes.

## Open Questions

1. Answered 2026-11-29 by one log query of `logger.minutes_soc_log_ts` from the collector's container (clock read 12:42 UTC, set to UTC at about 12:28 UTC from UTC+2:06): the answer to "before 12:43" lists 12:40, 12:35, 12:30, 12:28:34 (logged after the change), then 12:40, 12:35, …, 08:05 (logged before it); 3 timestamps occur twice. "Before 12:12" returns only entries logged before the change. So the inverter keeps both and answers newest logged first; decision 4 follows from it.
