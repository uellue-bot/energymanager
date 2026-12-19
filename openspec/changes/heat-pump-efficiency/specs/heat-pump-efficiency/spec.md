# Spec Delta

## Purpose

Show how efficiently the heat pump heats the rooms, against its data book and the model, and what a compressor start costs.

## ADDED Requirements

### Requirement: Daily COP against its references

Once a day, the COP for space heating SHALL be computed for each of the last 21 days that has the panel's heat figure: the panel's heat over the space-heating electricity measured by the phase powers; next to it the panel's own COP, the data book's full-load and part-load COP and the model's COP at the day's mean outdoor and leaving-water temperature.

#### Scenario: A day with panel figures (principal, 2026-12-10)
- **WHEN** the panel figures hold a complete day with 76 kWh heat and the phase powers measured 17.5 kWh for space heating
- **THEN** that day's COP is 4.34, shown against the data book's and the model's COP for its conditions

#### Scenario: A day without panel figures (assumed)
- **WHEN** a day has no panel figure or only a partial one
- **THEN** it has no measured COP, but its starts and running hours are shown

### Requirement: Compressor starts by cause

Every start of the compressor after a pause of at least 20 minutes SHALL be counted per day by cause: for tank heating; while room heating was off; the first start after room heating was switched back on; or room heating on its own (cycling); with the length of each run (E19).

#### Scenario: Tank heating during an off window (assumed)
- **WHEN** room heating is off and the compressor starts for tank heating
- **THEN** the start counts as tank heating, not as a start of room heating

#### Scenario: Defrost is not a start (assumed)
- **WHEN** the compressor's power drops for 10 minutes and comes back
- **THEN** no start is counted and the run continues

### Requirement: Short stops

Every pause of the compressor shorter than 20 minutes between two running steps SHALL be counted per day as a short stop, if its power is measured throughout and no tank heating is reported from the step before it to the step after it; the daily COP points SHALL be coloured by it.

#### Scenario: A mild day (principal, 2026-12-19)
- **WHEN** on 2026-12-15, at 10 °C outdoors, the compressor runs at about 0.7 kW and stops for 5–15 minutes 75 times
- **THEN** the day shows 75 short stops and no cycling start, and its COP point is coloured by the 75 stops

### Requirement: The cost of a start

The COP in each 5 minutes of the two hours after a start of room heating SHALL be shown relative to steady running, with the extra electricity per start in kWh and € at the import price, and the number of starts it rests on.

#### Scenario: Too few starts (assumed)
- **WHEN** fewer than 10 starts of room heating are in the period, as on 2026-12-09 with 2 starts giving −0.2 kWh per start, or no running step lies two hours or more after a start
- **THEN** no cost per start is given, and the view says how many starts it needs
