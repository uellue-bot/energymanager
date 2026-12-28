# Proposal: money-saving governor for the heat pump

## Why

The shadow plan has shown since 2026-12-28 what an optimisation on the refitted house and unit model would do with room heating: runs of a few hours at about 29–32 °C leaving water with long off periods, at about 1.3 € less per 48 h than regular operation in the model (`design/research/house-unit-refit.md`). Whether that holds in the house, and where "too cool" lies, can only be found by running it (principal, 2026-12-28: "we want it to scrape right by 'too cool' and for that we need to know where exactly 'too cool' is"). Requirements S4b; the principal's date for it is 2027-01-01.

Persona: P1, the pilot operator (`design/stakeholders.md`). The request (principal, 2026-12-28, item 211): the proposal for the governor that writes the plan to the unit, with the write budget, the screed's limit enforced at the unit's side as well as in the plan, the selector between the governors, a dry run and the principal's go. That is the whole need for this change. The comparison of what it saved against the old control (requirements S4, unknown how to normalise) is not part of it.

## What Changes

- The `governor` service gains a second mode. While the money-saving governor is selected, it carries out the served room heating plan hour by hour: room heating on or off, and the leaving-water shift.
- The control inputs are the plan's, unchanged. The governor adds no rule of its own for off periods, ramps or targets (requirements S4, core objective). It only refuses or lowers a write that would break a limit.
- The limits at the write: the shift within what the unit takes, the target within 25–37 °C, and for 2 h after a restart the target low enough that the water stays within 10 °C of the floor (requirements S4b, items 204, 208, 209).
- The plan's search is narrowed to shifts the unit's entity takes (−10 to +10), so that every plan can be written as it is.
- Selecting the money-saving governor no longer goes back to the unit; it starts it. **BREAKING** for the research governor's spec, which says it is refused.
- A dry run of its own, on unless switched off, that records the writes it would make.
- When the money-saving governor cannot control or goes silent, Home Assistant puts the unit into a safe state: shift 0, room heating on in the heating period and off outside it. The governor carries on by itself once it can; the selector stays the way to switch (principal, 2026-12-28, item 212).
- Its days are marked as its own control on the efficiency view and the room heating plan's view (requirements S4b, principal 2026-12-20).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `heat-pump-governor`: the selector starts the money-saving governor; requirements for carrying out the plan, its limits at the write, its behaviour without a current plan, the fallback when it stops, and its record. The requirement on the selector is replaced by one without the scenario that refused the money-saving governor.

## Premises nobody has confirmed

- The model's plan is comfortable. The comfort edge (19.2 °C on the dining thermometer by day) comes from votes under the unit's own control; under the plan the room sits at the edge for hours (principal, 2026-12-28, item 205: accepted, to adjust with votes).
- A plan made anew every hour, of which only the first hour is carried out, switches the unit about as often as each single plan says (4 restarts in 48 h in the first plans). Seen only on the dashboard so far; the dry run counts the writes.
- The house coasts as long as the model says: supported for off periods of up to 18 h (research note).
- Switching room heating off stops room heating only, not tank heating or frost protection (as for the research governor; held on the test days since 2026-12-20).
- The floor temperature the limit is checked against is the model's estimate; there is no sensor in the screed.

## Behaviour towards the user

With the money-saving governor selected, the heat pump's room heating follows the plan shown on the dashboard: it is off for long stretches and the house runs cooler than under the unit's own control, at the comfort edge. New: the third choice of the selector works; notifications when it stops; its days are marked on two views. "Back to the unit" works as before.

## Examples

Carried over from the research governor, each with a scenario here: E33 (back to the unit), E34 (a failed write stops it), E36 (the 40-write limit), E37 (the selector).

New, each with a scenario here (all must; principal, 2026-12-28): E38 (the plan's hour is carried out), E39 (a shift lowered after a restart), E40 (no plan for 3 h), E41 (the service down during an off period), E42 (the dry run).

No must-example without a scenario.

## Impact

- `governor/governor.py` and `governor/writer.py` (code that writes to the unit: independent review before it runs anywhere, AGENTS.md); `shadow/shadow.py` (the plan's family, marks on the views); `tools/house_model/plan.py` (the wide family's shifts).
- Home Assistant package `governor.yaml`: the selector's third choice, a time stamp of its selection, the fallback automation.
- `compose.yaml`: the governor reads the shadow service's record read-only; a new switch `EM_MONEY_SAVING_DRY_RUN`.
- The research governor stays as it is, on the old model.
- No new dependency.
