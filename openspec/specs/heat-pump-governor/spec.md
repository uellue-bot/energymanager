# heat-pump-governor Specification

## Purpose

Control the heat pump's room heating from the project, within limits the principal set: first to put it into operating points the record lacks (research governor), later to save money (money-saving governor), with the unit's own control as the fallback.

## Requirements

### Requirement: What controls the heat pump

A selector in Home Assistant SHALL choose what controls the heat pump's room heating: the unit's own control, the research governor or the money-saving governor. Only the selected one SHALL write; with the unit's own control selected, the project SHALL write nothing to the heat pump. The dashboard SHALL show what is selected, and the record SHALL keep every change of the selection with its time. Until the money-saving governor exists, selecting it SHALL do what "back to the unit" does and notify that it is not available.

#### Scenario: The principal selects the research governor (E37)
- **WHEN** the principal selects the research governor
- **THEN** only the research governor writes from then on, the dashboard shows it as selected, and the record keeps when it was selected

#### Scenario: The money-saving governor is selected before it exists (principal, 2026-12-19)
- **WHEN** the principal selects the money-saving governor
- **THEN** the governors write nothing, room heating is switched on and the shift set to 0 as by "back to the unit", and a notification says that it is not available yet (changed after the review of 2026-12-19: otherwise room heating could stay off after an off window with nobody controlling it)

### Requirement: Back to the unit

Selecting the unit's own control on the dashboard, and the button "Back to the unit" in every notification of the governor, SHALL switch room heating on, set the shift to 0 and select the unit's own control (on the dashboard the selection is the button: principal, 2026-12-19). It SHALL work while the governor is stopped or failing, as long as Home Assistant runs. The governor SHALL write nothing until the principal selects it again.

#### Scenario: The house feels too cool during a test (E33)
- **WHEN** during a test the principal taps "back to the unit" on the phone
- **THEN** room heating is on and the shift is 0 within a minute, the governor writes nothing more, and the test is recorded as cut short by the principal

### Requirement: Choosing a test

While the research governor is selected, it SHALL choose whether the next local day is a test day, at its start, at each selection, whenever the next day has no choice, and once more each evening, the newest choice counting, and, if so, which operating point: leaving water 28, 30 or 32 °C, with or without one off window of 3 to 6 h at night, or 34 °C with one. A day qualifies when its forecast daily mean outdoor temperature is between 4 and 12 °C. Among the points whose test the house model predicts to keep the dining room above the comfort edge and at or below 23 °C, it SHALL choose the one with the fewest test days recorded in the day's band of forecast daily mean (4–7, 7–10 or 10–12 °C). The choice SHALL be recorded with the forecast it was based on, and announced in a notification.

#### Scenario: A mild day ahead (E32)
- **WHEN** the forecast gives 11 °C for tomorrow and 30 °C with an off window has the fewest test days
- **THEN** tomorrow is a test day at 30 °C with an off window, and the choice is recorded with the forecast and announced

#### Scenario: Each band gets each point (principal, 2026-12-21)
- **WHEN** the forecast gives 5 °C for tomorrow and 30 °C with an off window was tested only on days at 7–12 °C
- **THEN** that point counts as untested for tomorrow's band 4–7 °C

#### Scenario: A cold day ahead (assumed)
- **WHEN** the forecast gives 2 °C for tomorrow
- **THEN** tomorrow is no test day and the governor writes nothing that day

#### Scenario: The model predicts the house too cool (assumed)
- **WHEN** at 5 °C forecast, 28 °C with a 6 h off window is predicted to let the dining room fall below the comfort edge
- **THEN** that point is not chosen for that day

### Requirement: Holding a test

On a test day, from 00:00 to 24:00 local time, the governor SHALL hold the chosen leaving water by setting the shift to the leaving water minus the heating curve's value at the current outdoor temperature, rounded to whole degrees, within the shift's range; and set it again after each step of the unit's own shift schedule. With an off window, it SHALL switch room heating off and on at the planned times. A test SHALL go ahead whatever weather comes and SHALL be recorded with the conditions it got.

#### Scenario: The day turns out colder than forecast (E32)
- **WHEN** a test at 30 °C was chosen for 11 °C and the day turns out at 9 °C
- **THEN** the governor holds 30 °C all day, and the test is recorded with the measured 9 °C and is not discarded

### Requirement: Limits

The governor SHALL keep the leaving water it asks for within the unit's limits, 25–37 °C. After an off window it SHALL bring the leaving water up so that the screed's temperature rises by no more than 10 °C in 2 h, the limit of requirements 2.11.

#### Scenario: Heating back on after an off window (assumed)
- **WHEN** room heating comes back on after a 5 h off window with the floor at 21 °C and the test at 32 °C
- **THEN** the governor asks for leaving water that rises in steps, and the model's screed temperature rises by no more than 10 °C in any 2 h

### Requirement: Write budget

The governor SHALL plan a test with at most 20 writes, count every write per local day, and never make more than 40 in a day. A write that would be the 41st SHALL be treated as a failure.

#### Scenario: The 41st write (E36)
- **WHEN** the governor has written 40 times today and a step of the test needs another write
- **THEN** it does not write, tries to notify the principal, and stops

### Requirement: Failure stops the governor

When a write fails, its result cannot be confirmed, an input it needs is missing for an hour during a test day (outside a test day it waits; principal, 2026-12-20), or the write budget is used up, the governor SHALL try to notify the principal with what happened, record it, and stop writing until the principal selects it again. It SHALL not retry, switch heating on, or otherwise try to repair the situation.

#### Scenario: Onecta's quota is used up (E34)
- **WHEN** a write fails because Onecta refuses further calls today
- **THEN** the governor writes nothing more, the record says why, and the principal gets a notification with the "back to the unit" button

#### Scenario: The host fails during an off window (principal, 2026-12-19; risk accepted)
- **WHEN** the host stops during an off window
- **THEN** room heating stays off until the principal switches it on in the Onecta app; nothing in the project prevents this

#### Scenario: The governor's service crashes during an off window (principal, 2026-12-19)
- **WHEN** room heating is still off 6.5 hours after local midnight while the research governor is selected
- **THEN** Home Assistant notifies the principal with the "back to the unit" button, and switches nothing itself

### Requirement: The record

The governor SHALL keep for every test: the chosen point, its forecast and the model's prediction, every write with its time, value and result, and whether the test finished or was cut short, when and by what. The efficiency view SHALL show each test day's operating point next to the day's measured outdoor and leaving-water temperatures, electricity and, once the panel figures hold it, COP; the room heating plan's view SHALL mark test days.

#### Scenario: A finished test on the efficiency view (assumed)
- **WHEN** a test day at 30 °C with an off window has its panel figures
- **THEN** its COP point on the efficiency view is marked as a test with its operating point, and the room heating plan's view marks that day
