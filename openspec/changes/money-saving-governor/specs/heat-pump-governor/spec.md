# Spec Delta

## MODIFIED Requirements

### Requirement: What controls the heat pump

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

## ADDED Requirements

### Requirement: Carrying out the plan

While the money-saving governor is selected, it SHALL set room heating on or off and the leaving-water shift to what the served room heating plan gives for the current hour, and nothing else. It SHALL take each hour from the newest plan, so that of every plan only the first hour is carried out. It SHALL not change the plan's values by a rule of its own; only the limits below may lower or refuse a write. It SHALL write only what differs from the unit's state, and set the shift again after the unit's own schedule has reset it.

#### Scenario: An hour with heating on (principal, 2026-12-28, item 211)
- **WHEN** the plan made at 11:20 gives room heating on and a shift of +2 for the hour from 11:00, and the unit is off with shift 0
- **THEN** the governor sets the shift to +2 and switches room heating on, and writes nothing more in that hour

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

Before each write the money-saving governor SHALL check, independently of the plan: the shift within the range the unit takes; the target it gives at the current outdoor temperature within 25–37 °C; and, for 2 h after room heating came back on, the target no more than 10 °C above the floor's temperature at the restart less the margin by which the water settles above a target (requirements S4b, items 204, 209). A shift that breaks a limit SHALL be lowered to the limit and recorded as limited. A restart from a floor so cool that the unit's lowest target breaks the limit SHALL go ahead and be recorded (item 208).

#### Scenario: The plan's shift is too high after a restart (principal, 2026-12-28, item 204)
- **WHEN** room heating comes back on with the floor at 20 °C and the plan's shift for that hour would give a target of 31 °C
- **THEN** the governor writes the shift that gives a target of about 27 °C, and the record says the write was limited and by what

#### Scenario: A restart from a cold floor (principal, 2026-12-28, item 208)
- **WHEN** room heating comes back on with the floor at 17 °C
- **THEN** the governor writes the shift that gives the unit's lowest target, 25 °C, and the record says the limit could not be kept

### Requirement: Without a current plan

When the newest plan is older than its second hour, the money-saving governor SHALL keep following the last plan's hours for up to 3 h after that plan was made. After that it SHALL stop as on a failure.

#### Scenario: One hour without a plan (assumed)
- **WHEN** the plan for the hour from 14:00 could not be made because the temperature forecast was too old, and the plan made at 13:20 gives room heating off from 14:00 to 15:00
- **THEN** the governor keeps room heating off in that hour, following the plan of 13:20

#### Scenario: No plan for 3 h (assumed)
- **WHEN** no plan has been made since 13:20 and it is 16:20
- **THEN** the governor stops and notifies, and room heating goes back to the unit's own control

### Requirement: The money-saving governor stops safely

When the money-saving governor stops for a failure (a write that fails or cannot be confirmed, the write budget, no plan for 3 h), or has shown no sign of life for 30 minutes while it is selected, Home Assistant SHALL switch room heating on, set the shift to 0, select the unit's own control and notify the principal with the reason. The governor itself SHALL not retry or repair. The write budget (20 writes planned, never a 41st in a local day) SHALL be the research governor's.

#### Scenario: A write fails (E34)
- **WHEN** a write fails because Onecta refuses further calls today
- **THEN** the governor writes nothing more, the record says why, Home Assistant tries to go back to the unit's own control, and the principal gets a notification that says whether that worked

#### Scenario: The 41st write (E36)
- **WHEN** the governor has written 40 times today and the plan's hour needs another write
- **THEN** it does not write, stops, and the principal is notified

#### Scenario: The governor's service is down during an off period (principal, 2026-12-28, proposed; design question 1)
- **WHEN** the governor's service has been down for 30 minutes while the money-saving governor is selected and room heating is off
- **THEN** Home Assistant switches room heating on, sets the shift to 0, selects the unit's own control and notifies the principal

#### Scenario: The house feels too cool (E33)
- **WHEN** the principal taps "back to the unit" while the money-saving governor is selected
- **THEN** room heating is on and the shift is 0 within a minute, and the governor writes nothing more until it is selected again

### Requirement: Dry run of the money-saving governor

The money-saving governor SHALL make no write unless its own dry-run switch is set to off; in a dry run it SHALL record every write it would make. The research governor's dry-run switch SHALL not affect it, nor the reverse.

#### Scenario: Selected in a dry run (principal, 2026-12-28, item 211)
- **WHEN** the principal selects the money-saving governor while its dry run is on
- **THEN** the record lists each hour's writes as not made, the unit's state is not changed by the governor, and the fallback does not switch anything

### Requirement: The money-saving governor's record

The money-saving governor SHALL keep for every hour it is selected: which plan it followed, what the plan gave for the hour, every write with its time, value and result, and whether it was limited. The efficiency view and the room heating plan's view SHALL mark the days it controlled the unit as its own control, apart from the research governor's test days.

#### Scenario: A day under the money-saving governor (principal, 2026-12-20)
- **WHEN** the money-saving governor was selected for a whole local day with its dry run off
- **THEN** both views mark that day as the money-saving governor's, and the record holds each hour's plan and writes
