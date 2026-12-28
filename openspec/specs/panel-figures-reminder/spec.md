# panel-figures-reminder Specification

## Purpose

Remind the principal to read the unit's daily panel figures before the panel's week chart loses them, since the daily COP and the governor's tests are measured with them.

## Requirements

### Requirement: Reminder to read the panel figures

A notification SHALL ask the principal for the panel's daily figures every Sunday evening, and on any day when the newest complete day in the panel figures is more than 7 days old.

#### Scenario: Sunday evening (E35)
- **WHEN** it is Sunday at 19:00 local time
- **THEN** a notification on the principal's phone asks for the panel's daily figures

#### Scenario: The figures fall behind (E35)
- **WHEN** the newest complete day in the panel figures is 8 days old on a Wednesday
- **THEN** a notification asks for them that day, and again each following day until they are read in
