# Spec Delta

## Purpose

Compute an advice-only plan for the house's room heating, of 48 h or a longer length given to the planner, from a starting state and the forecasts as issued, price it with the cost terms agreed in requirements S3, and grade plans on recorded days against the heating as it actually ran.

## ADDED Requirements

### Requirement: A plan covers 48 hours of room heating or the length it is made for

Given a start time, the recorded state up to then and the forecasts issued before it, the planner SHALL return a plan for the next 48 h, or for a longer length the caller sets (the shadow run uses 60 h): for each hour, whether room heating is on and the leaving-water shift, together with the predicted room temperatures (both floors), leaving water, heat pump electricity, grid import, feed-in and battery state of charge. Hot water follows the unit's schedule and is not planned. Nothing is written to any device.

#### Scenario: Plan from a recorded morning (E3)
- **WHEN** the planner is started at 2026-12-04 06:00 local with the data recorded up to then and the forecasts issued before then
- **THEN** it returns 48 hourly steps with heating on or off, a shift, and the predicted quantities listed above, and it makes no request to the unit or the inverter

#### Scenario: Missing forecast (assumed)
- **WHEN** no PV or temperature forecast issued before the start time covers part of the plan's hours
- **THEN** the planner returns no plan and names the missing forecast, rather than planning on invented values

### Requirement: The plan's cost is broken down by term

Every plan SHALL carry its expected cost over the plan's hours in euros, as the sum of: grid import at the import price minus feed-in at the feed-in price; the comfort cost; the too-warm cost; the floor wear cost; and the stored heat cost, the heat the house loses between the plan's start and end priced at the import price over the heat pump's COP, so that switching off in the plan's last hours does not look free; and the battery's end cost (next requirement). Each term is reported on its own.

#### Scenario: Terms add up (assumed)
- **WHEN** a plan is returned
- **THEN** it lists the six terms in euros, and their sum equals the plan's total cost

### Requirement: The battery's charge at the end is priced

The battery's end cost SHALL be the charge the battery lacks at the plan's end against its start, priced at the import price through one direction's loss, and negative when it holds more (principal, 2026-12-10, change shadow-room-heating-plan).

#### Scenario: Battery left emptier (assumed)
- **WHEN** a plan ends with the battery 20 percentage points emptier than it started
- **THEN** its end cost is 0.2 × the battery's capacity × one direction's efficiency × the import price

### Requirement: Comfort cost below the comfort edge

The comfort cost SHALL be zero at or above the comfort edge and grow with the kelvin below it, as a share of the assumed rent prorated per hour: about 5–10 % up to 2 K below, 20–30 % at 2–4 K below, 50–70 % further below (requirements S3, `design/research/rent-reduction-heating.md`, option A). It is measured on a felt temperature: the model's value for the dining room thermometer, lowered by a configured weight (0.2) for each kelvin by which the ground floor's top layer is less above it than in regular operation at that hour's outdoor temperature, and raised likewise where it is more (principal, 2026-12-31, items 254 and 255). The gap of regular operation is configured as a line over the outdoor temperature with a lowest value (4.9 K at 0 °C, 0.165 K less per kelvin warmer, at least 2.8 K). From 21:30 to 05:30 the edge is lower by the configured night offset (1 K since 2026-12-29).

#### Scenario: At the edge
- **WHEN** the felt temperature stays at or above the configured edge by day (18.8 °C, calibrated on the hand-tuned settings) and no more than the night offset below it from 21:30 to 05:30 for the whole plan
- **THEN** the comfort cost is 0 €

#### Scenario: A cool floor (principal, 2026-12-31, item 254)
- **WHEN** at 5 °C outdoors the model's dining room value is 19.6 °C and the ground floor's top layer 20.4 °C, hours after room heating went off
- **THEN** the comfort cost is that of 18.95 °C

#### Scenario: Regular operation in any weather (principal, 2026-12-31, item 255)
- **WHEN** the top layer is 4.075 K above the dining room value at 5 °C outdoors, or 4.9 K above it at 0 °C
- **THEN** the comfort cost is that of the dining room value

#### Scenario: A floor warmer than usual (principal, 2026-12-31, item 255)
- **WHEN** at 5 °C outdoors the dining room value is 19.0 °C and the top layer 2 K warmer than in regular operation
- **THEN** the comfort cost is that of 19.4 °C

#### Scenario: A day 2 K below
- **WHEN** the felt temperature stays 2 K below the edge for a whole day with the configuration's starting values
- **THEN** the comfort cost for that day is about 4.9 € (10 % of 1500 € a month, prorated; the starting value at the top of the courts' 5–10 % for up to 2 K)

### Requirement: Too-warm cost, not a cap

Above 21 °C the plan SHALL incur a cost growing with the square of the excess, 5 € for a full day at 23 °C with the starting values; there is no hard upper limit on room temperature, so heat may be stored. The night offset does not lower this threshold.

#### Scenario: Storing heat for a cold night (E4)
- **WHEN** a sunny day is followed by a cold, cloudy night and storing heat at midday costs less than buying it at night
- **THEN** the plan may raise the rooms above 21 °C at midday, and the too-warm cost appears in its breakdown

### Requirement: Floor wear builds up over days

The plan SHALL incur a floor wear cost from the leaving water above 32 °C, averaged with a time constant of about 3 days, the average carried over from the recorded leaving water before the start; the cost grows with the square of that average and reaches 20 € a day after a lasting spell at 37 °C with the starting values.

#### Scenario: After a cold spell (assumed)
- **WHEN** two plans start from the same state except that the recorded leaving water of the 3 days before was 37 °C in one and 32 °C in the other
- **THEN** the floor wear cost of the same hourly settings is higher in the first

### Requirement: Hard limits

A plan SHALL keep the leaving water within 25–37 °C and SHALL NOT raise the leaving water reaching the floor by more than 10 °C within 2 h after room heating comes back on. A plan that cannot meet these is not returned.

#### Scenario: Restart after an off window
- **WHEN** a plan switches room heating off for some hours and back on
- **THEN** the predicted leaving water to the floor rises by at most 10 °C over the 2 h after the restart

### Requirement: Cost figures in one place

All prices and cost figures (import and feed-in prices, rent, comfort shares and edge, night window and offset, too-warm threshold and anchor, wear threshold, time constant and anchor) SHALL be read from one configuration file, each with its rationale and source next to it, and each plan or replay report SHALL state the values it used.

#### Scenario: Tuning a figure (assumed)
- **WHEN** the floor wear anchor is changed from 20 € to 10 € in the configuration file
- **THEN** the next replay uses 10 €, and its report says so

### Requirement: Replay grades plans on recorded days

A replay over a range of recorded days SHALL plan on the forecasts as issued, grade the plans on what actually happened (measured weather, PV and household load), and compare them with the heating as it ran. Its report SHALL give, per day and in total, the figures named in the scenarios below, the house model's error on the recorded days, and the effect of halving and doubling each cost figure.

#### Scenario: First test cases (E3)
- **WHEN** the replay runs over 2026-11-30 to 2026-12-18
- **THEN** it reports, per day and in total, the plan's and the baseline's cost, comfort hours, starts and wear, the model's error against the recorded room temperatures, leaving water and heat pump electricity, and the sensitivity to each cost figure

#### Scenario: Sunny after cloudy (E4)
- **WHEN** the replay includes a sunny day after a cloudy one
- **THEN** the report shows the plan's heat pump electricity moved towards the sunny hours and the change in grid import against the baseline for that day
