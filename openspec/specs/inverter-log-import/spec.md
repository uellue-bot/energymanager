# inverter-log-import Specification

## Purpose

Reads the inverter's own logs, so that the record covers the time before it started and its gaps (E11).

## Requirements

### Requirement: Logs read back and kept
The collector SHALL read every time series the inverter logs (`logger.*`: 5-minute, daily, monthly and yearly series) back to the oldest entry the inverter returns, and then read the newest entries at least once an hour. It SHALL keep each entry once, with the series, the entry's timestamp as the inverter reports it, and the value, marked as coming from the inverter's log.

#### Scenario: Before the recording started
- **WHEN** the logs have been read once (E11)
- **THEN** the record holds the inverter's 5-minute state of charge, battery, grid and household values for the days before 2026-11-21, as far back as the inverter keeps them

#### Scenario: A gap filled
- **WHEN** the record has a gap of several hours, such as the night to 2026-11-22 (E11)
- **THEN** the inverter's 5-minute entries for that gap are in the record, and nothing marks them as measured by Home Assistant

#### Scenario: Read twice (assumed)
- **WHEN** the same period is read again
- **THEN** no entry is stored twice and no stored entry changes

### Requirement: Only log queries are written
To read a log, the collector SHALL send the inverter a write of a timestamp to a `logger.*` object, and nothing else. It SHALL send no write to any other object (requirements 2.3, exception of 2026-11-22).

#### Scenario: Writes limited (assumed)
- **WHEN** the collector's frames to the inverter are listed over a day
- **THEN** every write frame addresses a `logger.*` object and carries a timestamp

### Requirement: Gentle on the inverter
The collector SHALL space its log queries so that the Home Assistant integration keeps receiving values; a burst of queries SHALL pause when the integration's values stop.

#### Scenario: Integration keeps working during the first import (assumed)
- **WHEN** the first full import runs
- **THEN** the household load in Home Assistant has no gap longer than 2 minutes caused by it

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
