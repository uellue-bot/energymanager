# Proposal: inverter log entries at their UTC time across clock changes

## Why

The inverter's log entries carry the inverter's own clock. On 2026-11-29 the principal set that clock from summer time (UTC+2, about 6 minutes fast) to UTC, a jump of about 2 h back. Two things break at such a jump (design/research/rct-onecta-data.md, "The inverter's clock and its logs", assumption now confirmed):

- Every reader converts all entries with the clock's latest offset (`archive/headroom.py` `clock_offset_s`, `tools/compare_pv_forecasts.py`). Since the jump, all history before it sits about 2 h off: the headroom's daily load curves (28 days) show the morning peak 2 h early, until the history rolls over.
- The collector keeps one entry per series and inverter timestamp (`UNIQUE (series, ts)` in `log_entry`). After a jump back, new entries arrive with timestamps already stored and are dropped: about 2 h per series on 2026-11-29.

The same happens at any later correction of the clock, and at every change to and from summer time if the inverter applies it by itself (it did on 2026-10-25, design/research/pv-forecast-first-look.md).

Persona: P1, the pilot operator, who relies on the record (E11) and the headroom (E23–E26) being placed at the right time.

The request named the jump of 2026-11-29. Read as an example of the rule: every entry is placed at the UTC time it was logged, whatever the inverter's clock did, and no entry is lost to a clock change.

## What Changes

- The collector stores new log entries in a new table that keeps the inverter's timestamp unchanged, the clock's offset at the query, and the UTC time derived from them, unique per series and UTC time. The old table `log_entry` stays as it is (append-only); nothing in it is changed or deleted.
- One function places any entry, old or new, at its UTC time: by the offset the clock had when the entry was read (table `clock`), corrected for an entry read just after a jump back; for entries read before the table `clock` existed, by the recorded offset and the summer-time change of 2026-10-25.
- The headroom (`archive/headroom.py`) and `tools/compare_pv_forecasts.py` read entries through that function, from both tables.
- Behaviour towards the user: the headroom chart's expected load returns to the right hours; nothing else visible changes.

## Capabilities

### New Capabilities
None.

### Modified Capabilities
- `inverter-log-import` (in the not yet archived change `collect-device-details`): requirements added for placing entries at their UTC time and for keeping entries across a clock change. `collect-device-details` is archived before this change.

## Premises nobody has confirmed

- The inverter's log keeps the entries logged after the jump and answers queries for them by the new clock (checked at the first clock reading after the jump; design, open question 1).
- An entry is read within the hour after it was logged, except during a gap of the collector; the offset at reading is then the offset at logging. Entries read after a gap that spans a jump may be misplaced (design, risks).
- Before 2026-11-22 the clock ran on UTC+3 until 2026-10-25 03:00 and UTC+2 after (inferred from the production-weighted mean hour, not from a recorded clock).

## Examples

E11 (should) and the headroom's E23, E24, E26 (must), which depend on the record being at the right time. The new scenarios cite E11 or are marked assumed.

## Impact

- `collector/collector.py`: new table, write path of the log walk and the catch-up; the existing tables unchanged.
- `archive/headroom.py`: `records` and `clock_offset_s` replaced by the placement function; both tables read.
- `tools/compare_pv_forecasts.py`: uses the placement function; its own summer-time correction removed.
- Tests: `tests/test_collector.py`, `tests/test_headroom.py`.
- No new dependency.
