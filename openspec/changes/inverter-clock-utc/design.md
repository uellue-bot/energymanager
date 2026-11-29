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
3. **Copy, then switch** (agent; reversible until `log_entry` is dropped, which this change does not do). At start-up the collector copies every row of `log_entry` into `log_record` once, with the offset of the clock reading at the same `read_at` (insert only; `log_entry` is not touched). From then on it writes only `log_record`, and readers read only `log_record`. Alternative considered: readers union both tables; rejected, since the catch-up re-reads the newest hour into the new table and readers would have to remove those doubles.
4. **The offset of an entry** (agent; reversible):
   - normally the offset of the clock reading of the query that returned it;
   - if the entry's timestamp lies later than the inverter's clock at that query, it was logged before a jump back: the offset of the latest earlier reading in another era;
   - for entries read before 2026-11-22 08:00 UTC and logged before 2026-10-25 03:00 by the inverter's clock, the offset plus 3600 s (the end of summer time, inferred in design/research/pv-forecast-first-look.md). Kept as a list of known clock changes before the clock was recorded, with its source; one entry now.
   Readers get `utc = ts − offset_s` from one function in the collector's package that both the archive and the tools import, replacing `clock_offset_s` and `records` in `archive/headroom.py`.
5. **The catch-up compares UTC times** (agent; reversible). Its target is the newest stored entry's UTC time, converted to the inverter's present clock; the walk back stops at it. After a jump back the target then lies in the new clock's past, and the hours since the jump are read rather than taken for stored.
6. **`tools/compare_pv_forecasts.py`** drops its own summer-time shift, now covered by decision 4.

## Risks / Trade-offs

- [The inverter's log keeps both the old and the new entries for the same timestamps after a jump back, and answers a query with both] → decision 4 cannot tell them apart by timestamp alone. Checked at the first clock reading after the jump (open question 1) before the collector part is built; if so, an answer's order or a second entry per timestamp decides, and the design is updated before coding.
- [The collector is down across a jump, and entries logged before it are read after it] → they get the new offset, except those caught by the "later than the clock" rule. The table `clock` shows such a gap; a check in the tests covers the rule, the gap stays a documented limit.
- [The copy at start-up runs on a 600 000-row table while the stack runs] → one transaction, measured in the tests on a copy of the size; the collector's other work waits for it once.
- [The headroom's load curves stay wrong until the change is deployed] → accepted; the forecast is a display, nothing acts on it.

## Migration Plan

1. Deploy on the branch after the independent review. The collector copies `log_entry` into `log_record` at start-up; the archive and the tools read `log_record`.
2. Check: the counts per series match; the household's load curve before and after 2026-11-29 lines up with Home Assistant's 30 s household load; the hours after the jump are present.
3. Rollback: deploy main again. `log_entry` is untouched and the old code reads it as before; entries logged meanwhile reach it again through the old catch-up, apart from the overlap this change fixes.

## Open Questions

1. Does the inverter's log keep the entries logged after the jump back, and what does a query for the overlapping timestamps return? Answered from the first clock reading and log query after 2026-11-29 12:47 local, before task group 2.
