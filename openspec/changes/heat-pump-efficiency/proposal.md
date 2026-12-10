# Proposal: heat pump efficiency and the cost of compressor starts

## Why

The principal asked (2026-12-10) how much compressor restarts cost, and whether the unit reaches the COP its data sheet promises, above all on the warm days now coming, when the heat demand falls below the unit's smallest output and it has to cycle. Requirements S2 and example E19 ask for starts per day and run lengths; requirements 2.x ask for the measured seasonal COP against the theoretical one from the data sheet's curves.

Persona: P1, the pilot operator (`design/stakeholders.md`). The request named a plot in a new tab: daily COP measured against the data sheet, and the cost of a start. That is the whole request.

## What Changes

- Once a day, the shadow service computes for the last three weeks: the daily COP for space heating (heat from the unit's panel, electricity from the phase powers), the data book's and the model's COP for the same conditions, compressor starts by cause, run lengths, and the COP in the two hours after a start relative to steady running, with the extra electricity per start.
- A dashboard view "Heat pump efficiency" with four charts and a summary line.

## Capabilities

### New Capabilities

- `heat-pump-efficiency`: the measured efficiency, its references, and the starts.

### Modified Capabilities

None.

## Premises nobody has confirmed

- The heat after a start is estimated by the house and unit model (K × (leaving water − floor)); heat going into the water in the pipes is not counted, so the cost per start is an upper estimate.
- The data book's part-load points are for another indoor unit of the same outdoor unit; they are moved from 35 °C to the actual leaving water by the ratio of Carnot COPs (`design/research/heat-pump-model.md`).
- The panel's daily figures are whole kWh, read from photos at least weekly (principal, 2026-12-10).

## Behaviour towards the user

A new dashboard view. Nothing is written to any device.

## Examples

- E19 (should): starts per day and run lengths shown. Its second part, simulating overshoot of 2 °C and 4 °C, is not in this change.
