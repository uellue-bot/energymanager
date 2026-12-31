# Spec Delta

## REMOVED Requirements

### Requirement: What controls the heat pump

**Reason**: Its scenario "The money-saving governor is selected before it exists" no longer holds; the requirement is replaced by "Selecting what controls the heat pump".

**Migration**: None; the selector and its other behaviour stay.

## ADDED Requirements

### Requirement: Selecting what controls the heat pump

A selector in Home Assistant SHALL choose what controls the heat pump's room heating: the unit's own control, the research governor or the money-saving governor. Only the selected one SHALL write; with the unit's own control selected, the project SHALL write nothing to the heat pump. The dashboard SHALL show what is selected, and the record SHALL keep every change of the selection with its time.

#### Scenario: The principal selects the research governor (E37)
- **WHEN** the principal selects the research governor
- **THEN** only the research governor writes from then on, the dashboard shows it as selected, and the record keeps when it was selected

#### Scenario: The principal selects the money-saving governor (E37)
- **WHEN** the principal selects the money-saving governor
- **THEN** only the money-saving governor writes from then on, starting with the current hour of the plan, the dashboard shows it as selected, and the record keeps when it was selected

#### Scenario: From one governor to the other (assumed)
- **WHEN** the principal changes the selection from the research governor to the money-saving governor during a test day
- **THEN** the test is recorded as cut short by the principal, and the money-saving governor sets room heating and the shift to the plan's current hour

### Requirement: Carrying out the plan

While the money-saving governor is selected, it SHALL set room heating on or off and the leaving-water shift to what the newest served room heating plan gives for the current hour, and nothing else. A plan arrives about 20 minutes into its hour: until it does, and at most until half past, the governor SHALL keep the step of the hour before if it was carrying that step out; when it is selected or starts, it begins with the current hour's step. It SHALL not change the plan's values by a rule of its own; only the limits at the write may lower a shift. It SHALL write only what differs from the unit's state.

#### Scenario: An hour with heating on (E38)
- **WHEN** the newest plan gives room heating on and a shift of +2 for the current hour, and room heating has been on for hours with shift 0
- **THEN** the governor sets the shift to +2 and writes nothing more in that hour

#### Scenario: An hour with heating off (assumed)
- **WHEN** the newest plan gives room heating off for the current hour and the unit is on
- **THEN** the governor switches room heating off and leaves the shift as it is

#### Scenario: Nothing to change (assumed)
- **WHEN** the newest plan gives for the current hour what the unit already has
- **THEN** the governor writes nothing

#### Scenario: The unit's schedule resets the shift (assumed)
- **WHEN** the unit's own schedule sets the shift to 0 at 00:00 while the plan's hour has room heating on with a shift of +3
- **THEN** the governor sets the shift to +3 again

### Requirement: Limits at the write

Before each write the money-saving governor SHALL check, independently of the plan, that the shift is within the range the unit takes and that the target it gives at the current outdoor temperature is within 25–37 °C. A shift that breaks a limit SHALL be lowered to the limit and recorded as limited.

#### Scenario: A shift beyond the unit's range (assumed)
- **WHEN** a plan's step holds a shift of +12
- **THEN** the governor writes +10 and the record says the write was limited

### Requirement: The screed's limit at the write

For 2 h after room heating came back on, the money-saving governor SHALL lower a shift so that the target is no more than 10 °C above the floor's temperature at the restart, less the margin by which the water settles above a target, and record the write as limited. A restart from a floor so cool that the unit's lowest target breaks this SHALL go ahead and be recorded. When the governor starts or is selected with room heating on, it SHALL take the time room heating came on from Home Assistant's recorded states of the last 2 h. A time of more than 15 minutes in which the unit was unavailable or nothing was recorded SHALL count as room heating off.

#### Scenario: The governor starts after a power cut (review, 2026-12-31)
- **WHEN** the host and the unit were without power for 5 h, the unit resumes with room heating on, and the governor starts 4 minutes after Home Assistant
- **THEN** the screed's limit holds for 2 h from the first recorded "on" after the cut

#### Scenario: The governor starts with room heating long on (principal, 2026-12-31, item 253)
- **WHEN** a deploy restarts the governor and Home Assistant at 12:46, room heating has been on since 03:21, and the plan's shift is +2
- **THEN** the governor writes +2 and the record shows no limit

#### Scenario: The governor starts soon after a restart of room heating
- **WHEN** the governor starts 90 minutes after room heating came back on with the floor at 20 °C, and the plan's shift would give a target of 31 °C
- **THEN** the governor writes the shift that gives a target of about 27 °C, for the 30 minutes left of the 2 h

#### Scenario: The plan's shift is too high after a restart (E39)
- **WHEN** room heating comes back on with the floor at 20 °C and the plan's shift for that hour would give a target of 31 °C
- **THEN** the governor writes the shift that gives a target of about 27 °C, and the record says the write was limited and by what

#### Scenario: A restart from a cold floor (principal, 2026-12-28, item 208)
- **WHEN** room heating comes back on with the floor at 17 °C
- **THEN** the governor writes the shift that gives the unit's lowest target, 25 °C, and the record says the limit could not be kept

### Requirement: Without a current plan

When no new plan was made, the money-saving governor SHALL keep following the last plan's hours for up to 3 h after that plan was made. After that it SHALL stop writing until a plan is there again.

#### Scenario: One hour without a plan (principal, 2026-12-28, item 214)
- **WHEN** room heating is on, the plan for the hour from 14:00 could not be made, and the plan made at 13:20 gives room heating off from 14:00 to 15:00
- **THEN** the governor switches room heating off at 14:30, following the plan of 13:20, and keeps it off until the next plan arrives, or until 15:30 if none does

#### Scenario: The hour's plan arrives (principal, 2026-12-31)
- **WHEN** the plan made at 09:20 gives a shift of −1 from 09:00 and 0 from 10:00, and the plan made at 10:20 gives −1 from 10:00
- **THEN** the shift stays at −1 throughout, and nothing is written at 10:00

#### Scenario: No plan for 3 h (E40)
- **WHEN** no plan has been made since 13:20 and it is 16:20
- **THEN** the governor stops writing, the principal is notified, and the unit is put into its safe state

### Requirement: Safe state when the money-saving governor cannot control

When the money-saving governor is selected and cannot control (a write failed or could not be confirmed, the write budget is used up, no plan for 3 h, or no sign of life from it for 30 minutes), Home Assistant SHALL set the shift to 0 and room heating on during the heating period, off outside it, and notify the principal with the reason. The selection SHALL stay, and the principal SHALL be able to change it at any time. The write budget (20 writes planned, never a 41st in a local day) SHALL be the research governor's, counted for both together.

#### Scenario: The service is down during an off period in winter (E41)
- **WHEN** the governor's service has been down for 30 minutes in January while the money-saving governor is selected and room heating is off
- **THEN** Home Assistant switches room heating on, sets the shift to 0 and notifies the principal

#### Scenario: The same in summer (principal, 2026-12-28, item 212)
- **WHEN** the governor's service has been down for 30 minutes in July while the money-saving governor is selected
- **THEN** Home Assistant sets the shift to 0, leaves or switches room heating off and notifies the principal

#### Scenario: A write fails (E34)
- **WHEN** a write fails because Onecta refuses further calls today
- **THEN** the governor writes nothing more for now, the record says why, Home Assistant tries to put the unit into the safe state, and the notification says whether that worked

#### Scenario: The 41st write (E36)
- **WHEN** the governor has written 40 times today and the plan's hour needs another write
- **THEN** it does not write, and the principal is notified

#### Scenario: The house feels too cool (E33)
- **WHEN** the principal taps "back to the unit" while the money-saving governor is selected
- **THEN** room heating is on and the shift is 0 within a minute, the unit's own control is selected, and the governor writes nothing more until it is selected again

### Requirement: The money-saving governor carries on by itself

After it could not control, the money-saving governor SHALL carry on with the plan's current hour by itself once the cause is gone, without a new selection: when its service runs again, when a plan is there again, at the next full hour after a failed write, and on the next local day after the write budget was used up. Each time it SHALL record that it carried on.

#### Scenario: The service comes back (E41)
- **WHEN** the governor's service starts again after an hour down, with the money-saving governor still selected and a current plan
- **THEN** it sets room heating and the shift to the plan's current hour, and the record says it carried on

#### Scenario: Writes keep failing (assumed)
- **WHEN** the write at the next full hour fails again
- **THEN** the unit stays in the safe state, the governor tries again an hour later, and the principal is notified once, not every hour

### Requirement: Dry run of the money-saving governor

The money-saving governor SHALL make no write unless its own dry-run switch is set to off; in a dry run it SHALL record every write it would make, and the safe state SHALL not be applied while its service runs. The research governor's dry-run switch SHALL not affect it, nor the reverse.

#### Scenario: Selected in a dry run (E42)
- **WHEN** the principal selects the money-saving governor while its dry run is on
- **THEN** the record lists each hour's writes as not made, and nothing at the unit changes

### Requirement: The money-saving governor's record

The money-saving governor SHALL keep for every hour it is selected: which plan it followed, what the plan gave for the hour, every write with its time, value and result, and whether it was limited. The efficiency view and the room heating plan's view SHALL mark the days it controlled the unit as its own control, apart from the research governor's test days.

#### Scenario: A day under the money-saving governor (principal, 2026-12-20)
- **WHEN** the money-saving governor was selected for a whole local day with its dry run off
- **THEN** both views mark that day as the money-saving governor's, and the record holds each hour's plan and writes
