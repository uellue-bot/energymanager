# Design: money-saving governor for the heat pump

## Context

See proposal.md for why. What exists:

- The `shadow` service makes a plan at 10 to each hour for the hours from that full hour (until 2026-12-31: at 20 past, for the hour that had started), on the refitted house and unit model with the wide search, and stores it in `shadow.sqlite` (table `plan`, 60 hourly steps with `on` and `shift_k` since 2026-12-30, 48 before). A plan takes about 12 s on the host (2026-12-30; 50–80 s before the candidates were priced in one compiled function).
- The `governor` service runs from the same image. Its loop reads the selector every minute; `writer.py` is the only code that calls a service of Home Assistant, checks the shift range, 25–37 °C and the write budget, confirms each write within 15 minutes, and stops on a failure. A stop is kept in the record across restarts until a new selection.
- Home Assistant: `input_select.heat_pump_control` with three choices; selecting the money-saving governor runs "back to the unit" and notifies. The script "back to the unit" sets room heating on, the shift to 0 and selects the unit's own control.
- The unit's own shift schedule has one step, shift 0 at 00:00. The shift entity takes −10 to +10 in steps of 1; the heating curve is 37 °C at −6 °C and 25 °C at +10 °C.
- The research governor's dry run is off on the host (`EM_GOVERNOR_DRY_RUN=0`).

## Goals / Non-Goals

**Goals:** carry out the plan as it is, with the smallest amount of new code that writes; every limit checked at the write, apart from the plan; failures end in the unit's own control.

**Non-Goals:** changes to the model, the cost figures or the plan's search beyond decision 3; moving the comfort edge from votes automatically (the edge stays a figure in `plan_costs.toml`, changed by hand after votes); hot water; the research governor's behaviour; the comparison of savings against the old control.

## Decisions

1. **A second mode of the `governor` service, not a new service** (agent; reversible). The writer, the record, the selector's reading, the budget and the stop are there and reviewed. The mode is chosen by the selector's value. Alternative: a service of its own; it would duplicate the writer or share its record across two processes.
2. **The governor carries out the stored shadow plan; it makes none itself** (agent; reversible). What the dashboard shows is what is written, and the plan is computed once. The governor mounts the shadow's record read-only. Alternative: plan inside the governor, as the research governor does for its tests; two plans an hour that could differ by the minute their inputs were read.
3. **The plan's shifts are −10 to +10** (agent; reversible): `plan.WIDE` is narrowed from ±12 to the entity's range, for the shadow plan too, so that no plan asks for what cannot be written. The lost cases are targets above 35 °C at 10 °C outdoors and warmer.
4. **Timing** (principal, 2026-12-31, item 251: "go ahead with 251 as well"; the mechanism: agent). The shadow makes the plan for an hour 10 minutes before it, and the governor follows the plan stored for the current hour, so each step begins on the full hour, as the plan assumes; in an ordinary hour that is at most one change of the shift and one of room heating. Without a plan for the current hour it follows the newest plan for an hour before (decision 7); a plan stored late counts from when it is stored. History: until 2026-12-31 the plan for an hour was made 20 minutes into it. At first each hour began on the older plan's next step and changed again when the new plan came, about half of the writes on the morning of 2026-12-31; then the step of the hour before was held until the plan came (item 249, one day), which made every step 20 minutes late: over the first 36 h live, room heating was on or off against the plan for 43 minutes and the shift 0.4 K off on average. No hold time or hysteresis is added: each plan already prices stops and restarts, and whether hourly replanning makes the unit switch more than one plan says is measured in the dry run (risk 1).
5. **What is written** (agent): with the plan's hour on: the shift, rounded to a whole degree, then room heating on. With the hour off: room heating off; the shift is left alone. Only differences from the entities' state are written. After the unit's schedule step at 00:00 the shift is written again, as the research governor does.
6. **The restart limit at the write** (principal, 2026-12-28, items 204, 208, 209; the mechanism: agent). For 2 h after a restart the writer lowers the shift so that the curve at the unit's outdoor sensor plus the shift is at most the floor's temperature at the restart + 10 °C − `cycle_frac` × overshoot (about 2.9 °C), and not below the unit's 25 °C. The floor's temperature comes from the shadow's state estimate stored with the plan. The plan keeps the same limit; the check at the write guards against a plan made for a different state than the unit is in, and against a bug. A write that was lowered is recorded as limited. When the governor starts or is selected with room heating on, the restart's time comes from the entity's states in Home Assistant's recorder over the last 2 h: the first "on" after the last "off", or 2 h ago if it was on throughout; "unavailable" for up to 15 minutes is no off period, for longer the "on" after it counts as a restart; so does a time in which the recorder wrote no row of any entity for more than 2 minutes (Home Assistant or the host down, a power cut: no "off" is recorded then; review of 2026-12-31), if it is more than 15 minutes from its start to the entity's next "on", together with any "unavailable" after it. Without states reaching back 2 h it is the entity's last change, as before, and the record says so. Before, it was always the last change, which a deploy moves to Home Assistant's restart: on 2026-12-31 the limit held for 2 h after a deploy with room heating on for 9 h (principal, 2026-12-31, item 253). Not covered: room heating switched off and on at the unit within 15 minutes in which Home Assistant was down or the unit unavailable (agent; the floor does not cool in that time).
7. **Without a current plan** (agent; confirmed by the principal, 2026-12-28, item 214): the last plan is followed for the 3 h from its first hour, about the age up to which the shadow accepts a temperature forecast; then the governor stops. Until 2026-12-31 the 3 h counted from when the plan was made; with plans made 10 minutes before their first hour that would leave 10 minutes without a plan when two plans in a row are missing (agent, from the review of 2026-12-31).
8. **A safe state, applied by Home Assistant, and the governor carries on by itself** (principal, 2026-12-28, item 212: "on during the official heating period, off otherwise. It should also come back on by itself if possible, and I should be able to switch, like now with the governor choice"; the mechanism: agent). The governor writes a time stamp to a helper in Home Assistant every minute while the money-saving governor is selected and it can control. An automation applies the safe state when the stamp is 30 minutes old: shift 0, and room heating on from 1 October to 30 April, off otherwise. The dates live in one place in the package (principal, 2026-12-28, item 219: "let's run with that"). The selection is not changed, so the governor carries on by itself: when its service is back, when a plan exists again, at the next full hour after a failed write, on the next local day after the budget was used up. Unlike the research governor, a stop is therefore not kept until a new selection. A failed write is tried again once an hour, so at most 24 further calls a day, within the budget; the principal is notified at the first failure and when it carries on, not every hour. "Back to the unit" stays as it is and does change the selection. If Home Assistant or the host is down, room heating stays as it is; the principal manages that remotely (item 213).
9. **Dry run** (principal, 2026-12-28): `EM_MONEY_SAVING_DRY_RUN`, on unless set to `0`, apart from the research governor's switch. In a dry run the governor writes the time stamp of decision 8 every minute it runs while selected, whatever it finds, so that Home Assistant does not apply the safe state. (Changed during the build from "the stamp is not written": Home Assistant cannot tell a dry run from a governor that is down. If the service itself is down for 30 minutes during a dry run, the safe state is applied.)
10. **Selection** (agent): the automation that sent the selection back to the unit is removed. No stamp of the selection is kept (dropped during the build): the governor compares the plan with the unit's state at every pass and needs no memory of its earlier writes. The safe state waits 30 minutes after a selection, taken from the selector's last change.
11. **Record** (agent): a table of the hours (time, the plan's `made_at`, the plan's on and shift, the floor estimate, limited or not) next to the existing writes and events. Rows are added, never changed. The shadow service marks the days from it.
12. **Someone else's change** (as the research governor since 2026-12-21, principal): the governor writes the plan's value back, at most every 15 minutes per entity, and records it. Stepping in is done by "back to the unit".
13. **Write budget** (principal, 2026-12-19, for the research governor; carried over by the agent): 20 planned, never a 41st. The first plans need about 6 on/off writes and about 6 shift writes a day. The plan's search does not know the budget; if the dry run shows days above 20, that comes back to the principal as a question about the cost function, not as a rule in the governor.

## Risks / Trade-offs

- [Hourly replanning flips on and off more often than a single plan, costing stops and writes] → counted in the dry run before going live; if it does, the cure is in the plan (the state it starts from, the cost of a stop), not in the governor.
- [The house is too cool at the comfort edge] → "back to the unit" at any time; the edge is raised in `plan_costs.toml` after votes.
- [The model's floor estimate is wrong, so the limit is checked against a wrong value] → the estimate is pulled to the thermometers every 5 minutes; the limit has the unit's own protection behind it; no screed sensor exists (requirements, item 196).
- [A stale or wrong plan is written] → the plan's age is checked; the limits at the write do not depend on the plan.
- [The safe state is applied when only the governor's time stamp failed] → the governor writes the plan's hour again at its next step; the cost is a notification and two writes.
- [Home Assistant or the host down during an off period] → room heating stays off until switched on in the Onecta app; the principal manages that remotely while the internet connection holds (2026-12-28, item 213).
- [Writes keep failing, and the hourly retry uses up Onecta's quota for the integration's reads] → at most 24 retries a day inside the budget of 40; the unit is in the safe state meanwhile.
- [The research governor and the money-saving governor share the write budget of a day] → one count per local day for both.

## Migration Plan

1. The change `research-governor` is archived (2026-12-28, principal's OK, item 217), so the capability's spec exists.
2. Build, independent review of everything that writes, deploy with `tools/deploy.sh --test`.
3. Dry run: the principal selects the money-saving governor with the dry run on and reads the hours and writes it would have made. No fixed length (principal, 2026-12-28, item 216: "I can monitor, keep an eye on the plan before it executes, and abort or adjust if it goes sideways").
4. The principal's go; `EM_MONEY_SAVING_DRY_RUN=0`; the principal watches the first days.

Rollback: "back to the unit", or select the unit's own control; the unit's schedule resets the shift at 00:00.

## Open Questions

None.

Answered on 2026-12-28 (requirements S4b): the safe state and carrying on (items 212, 218), the heating period from 1 October to 30 April (219), absences (213), 3 h on the last plan (214), the acceptance examples E38–E42 (215), no fixed length of the dry run (216), archiving `research-governor` (217).

## Blocking questions

None. The build may start on the decisions as written.
