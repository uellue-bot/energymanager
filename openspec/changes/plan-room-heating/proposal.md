# Proposal: plan room heating

## Why

The house model predicts the rooms within about 0.2 K over days it was not fitted on (`design/research/house-model-first-look.md`), and the principal judges it good enough to build the optimizer on (requirements S2, 2026-12-09). Requirements S3 now has a first version agreed in detail: what it plans, what each cost is worth and which limits are hard. This change builds that plan and grades it on recorded days, before anything runs hourly or is shown as advice.

Persona: P1, the pilot operator (`design/stakeholders.md`). The request named "the optimizer's first version" (requirements S3, block "First version"). That block is the whole need for now; running it hourly in shadow and showing it on the dashboard (E16) is the next step, not this change.

## What Changes

- A planner that, from a starting state and the forecasts as issued, chooses for the next 48 h when room heating is off and the hourly leaving-water shift, and reports the plan with its expected cost broken down by term.
- The cost: grid import at 30 ct minus feed-in at 8 ct; the comfort cost from rent reduction at the edge the comfort votes show; a too-warm cost; floor wear from hot leaving water building up over days. Hard limits: leaving water 25–37 °C, at most 10 °C rise in 2 h after the heating comes back on. All figures in one configuration file, each with its rationale, as tunable starting values.
- A unit model that turns a leaving-water setting into heat for the floor and electricity, fitted on the recorded data. The house model so far takes the measured heat pump power as input; a plan needs it the other way round.
- A replay that runs the planner on recorded days with the forecasts as they were issued, and grades each plan on what actually happened against the heating curve and schedule as they ran: euros, hours below the comfort edge and above the too-warm threshold, starts, floor wear. Also how the result moves when each cost figure is halved or doubled.
- Hot water stays on the unit's schedule; its recorded electricity is part of the load in both the plan and the baseline. The battery is simulated as the inverter runs it (the headroom simulation). Nothing is written to any device.

## Capabilities

### New Capabilities

- `room-heating-plan`: computing a 48 h plan for room heating from a starting state and forecasts, its cost terms and limits, and grading plans on recorded days.

### Modified Capabilities

None. The battery simulation of `solar-headroom` is reused as it is.

## Premises nobody has confirmed

- The unit model can be fitted well enough from the leaving water, the phase-power proxy and the house model's floor temperature; nothing like it exists yet. Its check is part of this change (predicted against measured heat pump electricity, E3).
- The heat per kWh of electricity: the November calibration is about 35 % low; from 2026-11-23 on the unit's panel gives ETA ≈ 0.50 (requirements S2; re-test from 2026-12-19). The plan uses the re-test's value once it exists.
- The comfort edge rests on 35 votes from 2026-11-28 to 12-08 (19.0 °C on the thermometer) and on the hand-tuned settings (18.8 °C on the model's value, about 19.2 °C on the thermometer; principal 2026-12-09), and the night offset is to be revisited after nights with stored heat (requirements 2.11, S3).
- The household load without the heat pump follows the headroom's daily curve, fitted to the load minus the heat pump proxy (assumed; the headroom fits the total load).

## Behaviour towards the user

None changes. The planner and the replay run by hand on the development machine and write a report; no dashboard, no hourly run, no device writes.

## Examples

- E3 (must): the planner is run on recorded test cases; predicted against measured room temperature, floor supply temperature and heat pump energy, and the plan graded on what happened. Covered.
- E4 (should): a sunny day after a cloudy one; the plan moves heat into the sunny midday and shows the change in grid import. Covered, except the vehicles' charging (not planned). E4's floor supply limit is 37 °C (raised from 35 °C on 2026-12-09).
- E16 (must), E17 (should): shadow running and comparing candidates; not this change.

## Impact

- New code in `tools/house_model/` beside the fit (unit model, planner, replay), with the modelling dependencies already agreed (JAX, diffrax, optimistix; requirements S2). No container, no deployment.
- New configuration file for the cost figures, in the repository (no private data in it).
- The replay reads the same extractions from the PC as the fit; its reports, like the fit's, show when the house was empty and stay outside the repository.
