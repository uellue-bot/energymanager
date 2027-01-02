# Spec Delta

## Purpose

Run the room-heating plan every hour on the live state of the house and the forecasts as issued, keep every plan, and show the latest one next to what ran, as advice only.

## ADDED Requirements

### Requirement: A plan every hour, advice only

Every hour, the shadow run SHALL make a plan for room heating over 60 h (capability `room-heating-plan`) starting at the next full hour, made before that hour begins, from the house's state estimated from the last three days of measurements, the latest temperature forecast, the battery's state of charge, the latest solar headroom forecast's PV for the first 48 h and, past them, the PV computed as that forecast computes it. It SHALL keep the whole plan and serve its first 48 h: a plan lets the house cool in its last hours, since it does not see what follows them, and those hours are not shown. It SHALL write nothing to any device.

#### Scenario: A plan in an ordinary hour (E16)
- **WHEN** 10 minutes before a full hour the current hour's headroom forecast, a temperature forecast, a state of charge newer than 45 minutes and the room thermometers' readings are available
- **THEN** before that full hour a plan is made with 60 hourly steps from it, of which the first 48 are served, each with on or off, the shift, the planned leaving water, the predicted dining room value, the outdoor temperature and PV it was made on

#### Scenario: An input is missing (E2)
- **WHEN** an input above is missing or older than the limit
- **THEN** no plan is made for that hour, the reason is recorded and shown, and the previous plan is not presented as current

### Requirement: The regular operation on the same forecasts

With each plan, the shadow run SHALL predict the regular operation from the same state and forecasts: the unit's heating curve and the daily shift schedule it ran until 2026-12-23, room heating always on. Both carry the expected cost over the plan's 60 h, grid import and heat pump electricity (kWh), so that the saving can be read in € and in kWh (requirements 2.x: kWh until the switchover, € as well).

#### Scenario: Saving shown (E16)
- **WHEN** a plan is made
- **THEN** the view shows the plan's and the regular operation's expected cost in €, grid import and heat pump electricity in kWh, and the differences

### Requirement: Every plan is kept

Every plan, and every hour without a plan with its reason, SHALL be stored with the time it was made, outside the repository and never changed afterwards, so that plans can later be set against what ran (E16).

#### Scenario: Last 24 hours
- **WHEN** plans were made in each of the last 24 hours
- **THEN** the view shows for each of those hours the first hour of the plan made for it, next to the measured leaving water and dining room temperature

### Requirement: A view of the plan

The dashboard SHALL have a view "Heating" (principal, 2027-01-02, requirements 2.1, dashboard rework; it replaces the view "Room heating plan"). On top it SHALL say who controls room heating, how often the governor wrote to the unit today, when the plan was made and for how many hours, and what the plan and the regular operation are expected to cost; then come the comfort vote and the selector of who controls. Below, seven charts SHALL share one time axis, the last 24 h and the next 48 h: solar power and solar headroom; the outdoor temperature; the heat pump's power; the leaving water; the shift; the dining room; the hot-water tank. Each chart says which line is predicted and which measured (requirements 2.x). In the past, a predicted line is what each hour's plan expected for its first hour.

#### Scenario: What the charts hold (principal, 2027-01-02)
- **WHEN** a plan is shown
- **THEN** the solar chart has the PV forecast the plan was made on, the measured PV and the headroom ahead; the outdoor chart the forecast the plan was made on and the temperature measured at the heat pump; the power chart the plan's electricity for room heating, that of the regular operation, and the measured hourly means for room heating and for tank heating; the leaving-water chart the target given to the unit, the water the unit model expects, the measured water and the off hours; the shift chart the planned shift, the regular operation's and the shift set at the unit; the dining room chart the predicted value under the plan and, ahead, under the regular operation, the comfort edge, the predicted and the measured felt temperature and the thermometer; the tank chart the measured temperature

#### Scenario: A plan is missing
- **WHEN** no plan could be made for the current hour
- **THEN** the top of the view gives the reason, and the charts keep the measured lines

### Requirement: Comfort votes against the felt temperature

The view "Heating" SHALL show a map of the comfort votes (principal, 2027-01-02: "a map that helps me judge how well we are predicting comfort from measured temp and floor temp"): one point per vote at the dining room thermometer's reading and at how much warmer the ground floor's top layer was estimated than is usual for the outdoor temperature, coloured by the vote, with the lines on which the felt temperature equals the comfort edge of the day and of the night. The votes SHALL be kept with those values at the time of the vote, each once.

#### Scenario: A cool vote (principal, 2027-01-02)
- **WHEN** a vote "slightly cool" was given at 19.6 °C on the thermometer with the floor 3.5 K cooler than usual
- **THEN** its point lies left of the day's line: the felt temperature of 18.9 °C is below the comfort edge of 19.2 °C

### Requirement: A view of the house model

The dashboard SHALL have a view "House model" (principal, 2027-01-02, requirements 2.1, dashboard rework): a diagram of the house model's nodes (each floor's top layer and rooms, the heat pump, outdoors) with the heat flows between them, carrying the means of the hour before the newest plan and, for each node, the heat its mass takes up and the rate of change that gives (principal, 2027-01-02: without it "it looks like heat got lost on the way"), and below it the time series of every node's temperature and every heat flow over the last 24 h, estimated from the measurements, and the next 48 h, as the plan expects them. The values SHALL be those of the newest plan only; they are not kept with every plan.

#### Scenario: The flows are the model's (assumed)
- **WHEN** the heat flows into and out of a node are added up
- **THEN** the sum is that node's heat capacity times the rate of change the model computes for it

#### Scenario: A plan without the values (assumed)
- **WHEN** the values could not be computed with a plan, or the newest plan is missing
- **THEN** the view says that they are not available and shows no values of an older plan
