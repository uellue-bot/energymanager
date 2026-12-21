# Proposal: research governor for the heat pump

## Why

The record lacks the operating points the optimizer would need to judge: on mild days (5–12 °C) the heating curve gives about 25–29 °C leaving water, and the unit runs at its lowest power and stops for 5–15 minutes about 70 times a day (2026-12-15). Whether a higher leaving water with an off window at night costs less can only be measured there, and running such days by hand is too tedious (principal, 2026-12-19). Requirements S4a, the first part of control; the money-saving governor (S4b) builds on what this one measures.

Persona: P1, the pilot operator (`design/stakeholders.md`). The request (principal, 2026-12-19): a governor that holds comfort and the boundary conditions while it puts the heat pump into operating points we want data on, picks its tests itself and keeps a record; a way to step back to the unit's own control; a reminder to upload the panel figures. That is the whole need for this change; the money-saving governor is a later change.

## What Changes

- A new service on the host, `governor`, writes to the heat pump through Home Assistant: the leaving-water shift and room heating on/off. It is the first code in the project that writes to a device.
- Each evening it picks the next day's operating-point test from the forecast: leaving water 28, 30 or 32 °C, with or without one night off window of 3–6 h, or a higher point with one, on days forecast at 4–12 °C, spread over bands of outdoor temperature (from 2026-12-21; first 5–12 °C and three points); it checks the test's comfort with the house model before choosing it.
- During the test day it holds the chosen leaving water by setting the shift, re-writing it after each step of the unit's own shift schedule, and brings the water up gradually after the off window (10 °C in 2 h at the screed).
- It plans with 20 writes a day and never makes a 41st; on any failure it tries to notify and stops writing. It repairs nothing.
- A selector in Home Assistant chooses what controls the heat pump: the unit's own control, the research governor or the money-saving governor (offered, but refused until it exists). A button "back to the unit", on the dashboard and in the phone notification, switches room heating on, sets the shift to 0 and selects the unit's own control; it runs in Home Assistant, not in the governor.
- A record of every test and every write; the efficiency view and the room heating plan's view mark the test days.
- A reminder for the panel figures: Sunday evening, and when the newest complete day is more than 7 days old.

## Capabilities

### New Capabilities

- `heat-pump-governor`: the selector, the research governor's choice of tests, how it holds a test, its limits and write budget, its behaviour on failure, and its record.
- `panel-figures-reminder`: the reminder to read the unit's panel figures.

### Modified Capabilities

None among the archived specs. The efficiency view (change `heat-pump-efficiency`) and the room heating plan's view (change `shadow-room-heating-plan`) are not archived; marking test days on them is specified in `heat-pump-governor`.

## Premises nobody has confirmed

- The unit's daily shift schedule overwrites a written shift at its next step (requirements S4, "fallback by construction": "the schedule's next step resets the shift on its own"), and a shift written between two steps holds until the next one. In the Onecta app the schedule resets a shift set by hand, and Home Assistant uses the same API (principal, 2026-12-19); checked live in the first test day (task 4.4).
- Switching room heating off through the climate entity stops room heating only, not tank heating or frost protection (requirements S4, from the principal's memory of the installer documentation, not checked against the manual).
- The house model predicts the rooms well enough at leaving water above the curve, where it has not been fitted (fit on curve operation, about 0.4 K).
- Onecta's quota shows only as a failed write: v6 exposes no counter of calls left (seen on the host, 2026-12-19).
- Whether the minimum running timer [8-00] applies after switching on (requirements S4, unknown).

## Behaviour towards the user

The heat pump is controlled by the governor on test days, when the principal selects it. New: the selector and the button, test days on two views, notifications on failure and for the panel figures. With the unit's own control selected, nothing is written.

## Examples

- E32 (must): a test that goes ahead with the weather it got.
- E33 (must): "back to the unit".
- E34 (must): a failed write stops the governor and notifies.
- E36 (must): the 40-write limit.
- E37 (must): the selector.
- E35 (should): the panel reminder.

No must-example without a scenario.

## Impact

- New service `governor` in `compose.yaml`, built from the shadow image (house model, jax); it calls Home Assistant's services with the existing `HA_TOKEN` (principal, 2026-12-19), the first service of this project to do so.
- Home Assistant: a package with the selector, the button's script, the actionable notification and the reminder.
- Its own record under `<EM_DATA_DIR>/governor/`; the shadow service reads it read-only for the marks.
- Independent review of all code that writes before it runs anywhere (AGENTS.md).
