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

With each plan, the shadow run SHALL predict the regular operation from the same state and forecasts: the unit's heating curve and daily shift schedule, room heating always on. Both carry the expected cost over the plan's 60 h, grid import and heat pump electricity (kWh), so that the saving can be read in € and in kWh (requirements 2.x: kWh until the switchover, € as well).

#### Scenario: Saving shown (E16)
- **WHEN** a plan is made
- **THEN** the view shows the plan's and the regular operation's expected cost in €, grid import and heat pump electricity in kWh, and the differences

### Requirement: Every plan is kept

Every plan, and every hour without a plan with its reason, SHALL be stored with the time it was made, outside the repository and never changed afterwards, so that plans can later be set against what ran (E16).

#### Scenario: Last 24 hours
- **WHEN** plans were made in each of the last 24 hours
- **THEN** the view shows for each of those hours the first hour of the plan made for it, next to the measured leaving water and dining room temperature

### Requirement: A view of the plan

The dashboard SHALL have a view "Room heating plan" with three charts over the last 24 h and the next 48 h: the inputs, the leaving water with the plan's shift, and the rooms against the comfort edge, with the felt temperature the plan's comfort cost is measured on. Each chart says which line is predicted and which measured (requirements 2.x). The view's summary line says that its figures cover all the hours the plan is made for.

#### Scenario: What the charts hold (principal, 2026-12-10)
- **WHEN** a plan is shown
- **THEN** the inputs chart has the outdoor temperature and PV forecast; the leaving-water chart the regular and planned leaving water, the shift as bars, off hours marked, and the measured leaving water in the past; the rooms chart the predicted dining room value under plan and regular operation, the comfort edge, and the measured dining room temperature in the past

#### Scenario: A cooler night and a warmer noon (assumed)
- **WHEN** the plan lowers the shift at night and raises it at noon
- **THEN** the night shows blue bars below zero, noon red bars above zero, and the planned leaving water below and above the regular one accordingly
