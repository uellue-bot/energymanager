# Spec Delta

## ADDED Requirements

### Requirement: Entries placed at their UTC time
Every reader of the inverter's log entries SHALL place each entry at the UTC time it was logged, using the offset the inverter's clock had then, not the clock's latest offset. The record SHALL keep the entry's timestamp as the inverter reported it alongside.

#### Scenario: History after a clock change
- **WHEN** the inverter's clock was set from UTC+2 to UTC, and entries from the day before are read afterwards (assumed)
- **THEN** each entry of the day before is placed at the same UTC time as before the change, and the household's daily load curve keeps its morning peak at the same hours

#### Scenario: Entry read just after a jump back
- **WHEN** the inverter answers a query after the clock was set back with the entries logged since, followed by entries logged before the change with the same or later timestamps (observed 2026-11-29)
- **THEN** the entries logged before the change are placed by the offset before it, and those logged since by the offset after it

#### Scenario: Entries from before the clock was recorded
- **WHEN** entries logged before 2026-11-22, the first recorded clock reading, are read (E11)
- **THEN** entries logged before the end of summer time on 2026-10-25 are placed by an offset one hour larger than those logged after it

### Requirement: No entry lost to a clock change
The collector SHALL keep an entry whose inverter timestamp equals one already stored, when the two were logged at different UTC times. It SHALL still store an entry read twice only once, and SHALL change no stored entry.

#### Scenario: Clock set back by two hours
- **WHEN** the inverter's clock is set back by about two hours and the following two hours are read (assumed)
- **THEN** the record holds the entries of those two hours as well as the earlier entries with the same inverter timestamps, each at its own UTC time

#### Scenario: Read twice across a clock change
- **WHEN** the same period is read again after the clock was changed (E11)
- **THEN** no entry is stored twice and no stored entry changes
