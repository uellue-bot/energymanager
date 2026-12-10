# Proposal: shadow the room heating with the plan

## Why

The plan for room heating (change `plan-room-heating`) saved money in replays and scenarios, but only on recorded and historical days. Requirements S3 asks for a plan every hour, shown with its expected saving; requirements 2.x (evaluate before switchover) asks for the optimizer to run in shadow and be shown against what ran. Real plans from December to March decide whether the optimizer is worth its complexity, or whether a seasonal fixed schedule does most of it (`design/research/room-heating-plan-first-replay.md`).

Persona: P1, the pilot operator (`design/stakeholders.md`). The request (principal, 2026-12-10): run the optimizer in shadow, and a separate dashboard tab that overlays the temperature and solar forecasts with the planned leaving water and on/off state, and shows the plan's shift against the regular leaving water, warmer and cooler marked in red and blue. The principal chose three panels (inputs; leaving water with the shift; rooms against the comfort edge), with the last 24 h next to the next 48 h. That is the whole request; the weekly evaluation of E16 builds on the record this change keeps.

## What Changes

- A new service on the host, `shadow`, makes a plan every hour from the live state of the house and the forecasts as issued, with the planner, cost figures and models of `plan-room-heating`, and keeps each plan.
- The house model's current state is estimated from the last three days: the model runs on the measured heat and is pulled towards the two room thermometers.
- The service serves the latest plan, with the regular operation (curve and daily shift schedule, always on) predicted on the same forecasts, and the first hour of each plan made in the last 24 h.
- A dashboard view "Room heating plan" with three charts and a line with the expected cost and saving.
- The fitted model figures move into a file in the repository (`tools/house_model/house_fit.toml`), so the service needs no file from the development machine.
- jax runs in a container on the host (principal, 2026-12-10).

## Capabilities

### New Capabilities

- `room-heating-shadow`: the hourly plan from the live state, its record, and its view.

### Modified Capabilities

None. `room-heating-plan` is not yet archived; its planner is used as it is.

## Premises nobody has confirmed

- The state estimate is good enough: the house model on measured heat stays within about 0.4 K of the thermometers (research note); pulling it towards them each hour is assumed to keep the plan's start within 0.2 K.
- Wind is not recorded yet (change `record-wind`); the plan uses the mean wind of the fit period, 2.0 m/s. The house model's wind term is small (0.006 kW/K per m/s).
- The regular operation is predicted always on: the principal's manual off windows are not known in advance.
- The COP level (ETA 0.403) is provisional until the re-test from 2026-12-19 (task 2.3 of `plan-room-heating`).

## Behaviour towards the user

A new dashboard view. Nothing is written to any device; the heat pump runs as before.

## Examples

- E16 (must): its first part, the plan's shifts and switching shown against what ran, the predicted room temperature, the saving in grid import and heat pump electricity. The weekly evaluation and the share of advice outside the acceptable band need a week of the record: not in this change.
- E2 (must, never invented values): a missing input gives no plan, with the reason shown.
