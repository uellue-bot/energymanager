# Design: money-saving governor for the heat pump

## Context

See proposal.md for why. What exists:

- The `shadow` service makes a plan at 20 past each hour for the hour that started, on the refitted house and unit model with the wide search, and stores it in `shadow.sqlite` (table `plan`, 48 hourly steps with `on` and `shift_k`). A plan takes 50–80 s on the host (2026-12-28).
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
4. **Timing** (agent; reversible): the governor acts on the plan for the current hour as soon as it is stored (about 21 past). Until then the last plan's step for this hour holds, so a change planned for 11:00 happens at 11:00 from the plan of 10:20, and the plan of 11:20 may correct it. No hold time or hysteresis is added: each plan already prices stops and restarts, and whether hourly replanning makes the unit switch more than one plan says is measured in the dry run (risk 1).
5. **What is written** (agent): with the plan's hour on: the shift, rounded to a whole degree, then room heating on. With the hour off: room heating off; the shift is left alone. Only differences from the entities' state are written. After the unit's schedule step at 00:00 the shift is written again, as the research governor does.
6. **The restart limit at the write** (principal, 2026-12-28, items 204, 208, 209; the mechanism: agent). For 2 h after a restart the writer lowers the shift so that the curve at the unit's outdoor sensor plus the shift is at most the floor's temperature at the restart + 10 °C − `cycle_frac` × overshoot (about 2.9 °C), and not below the unit's 25 °C. The floor's temperature comes from the shadow's state estimate stored with the plan. The plan keeps the same limit; the check at the write guards against a plan made for a different state than the unit is in, and against a bug. A write that was lowered is recorded as limited.
7. **Without a current plan** (agent; reversible): the last plan is followed for up to 3 h after it was made, the age up to which the shadow accepts a temperature forecast; then the governor stops.
8. **When it stops, Home Assistant goes back to the unit** (proposed by the agent; **the principal's decision, question 1**). The research governor leaves the unit as it is when it stops, which the principal accepted for single test days with someone watching. The money-saving governor runs for weeks, also when nobody is at home, and is off for most hours: a stop would often leave room heating off. So: the governor writes a time stamp to a helper in Home Assistant every minute while the money-saving governor is selected and running; an automation runs "back to the unit" when the stamp is 30 minutes old or the governor reports a stop. This is in Home Assistant, not in the governor, which still repairs nothing. If Home Assistant or the host is down, room heating stays as it is, as today.
9. **Dry run** (principal, 2026-12-28): `EM_MONEY_SAVING_DRY_RUN`, on unless set to `0`, apart from the research governor's switch. In a dry run the time stamp of decision 8 is not written and the fallback does not act.
10. **Selection** (agent): Home Assistant stamps the selection of the money-saving governor in a helper of its own, as for the research governor; a stop ends only with a new selection. The automation that sent the selection back to the unit is removed.
11. **Record** (agent): a table of the hours (time, the plan's `made_at`, the plan's on and shift, the floor estimate, limited or not) next to the existing writes and events. Rows are added, never changed. The shadow service marks the days from it.
12. **Someone else's change** (as the research governor since 2026-12-21, principal): the governor writes the plan's value back, at most every 15 minutes per entity, and records it. Stepping in is done by "back to the unit".
13. **Write budget** (principal, 2026-12-19, for the research governor; carried over by the agent): 20 planned, never a 41st. The first plans need about 6 on/off writes and about 6 shift writes a day. The plan's search does not know the budget; if the dry run shows days above 20, that comes back to the principal as a question about the cost function, not as a rule in the governor.

## Risks / Trade-offs

- [Hourly replanning flips on and off more often than a single plan, costing stops and writes] → counted in the dry run before going live; if it does, the cure is in the plan (the state it starts from, the cost of a stop), not in the governor.
- [The house is too cool at the comfort edge] → "back to the unit" at any time; the edge is raised in `plan_costs.toml` after votes.
- [The model's floor estimate is wrong, so the limit is checked against a wrong value] → the estimate is pulled to the thermometers every 5 minutes; the limit has the unit's own protection behind it; no screed sensor exists (requirements, item 196).
- [A stale or wrong plan is written] → the plan's age is checked; the limits at the write do not depend on the plan.
- [The fallback acts when only the governor's time stamp failed] → the cost is a few hours under the unit's own control and a notification.
- [Home Assistant or the host down during an off period] → room heating stays off until switched on in the Onecta app (accepted for the research governor, 2026-12-19; to confirm for longer absences, question 2).
- [The research governor and the money-saving governor share the write budget of a day] → one count per local day for both.

## Migration Plan

1. Archive the change `research-governor` (its open tasks 2.1, 2.2, 3.6 and 4.2–4.4 are done in practice or deferred; to check with the principal), so that the capability's spec exists.
2. Build, independent review of everything that writes, deploy with `tools/deploy.sh --test`.
3. Dry run: the principal selects the money-saving governor with the dry run on for at least a day and reads the hours and writes it would have made.
4. The principal's go; `EM_MONEY_SAVING_DRY_RUN=0`; first day with the principal at home.

Rollback: "back to the unit", or select the unit's own control; the unit's schedule resets the shift at 00:00.

## Open Questions

1. **When it stops, should Home Assistant go back to the unit by itself** (decision 8)? Lean: yes. The alternative is the research governor's behaviour: notify only, room heating stays as it was.
2. **Longer absences:** if the host fails during an off period while nobody is at home, room heating stays off until someone switches it on in the Onecta app; frost protection is the unit's. Accept as for the research governor, or select the unit's own control before travelling?
3. **Following the last plan for up to 3 h without a new one** (decision 7): right, or shorter?
4. **Acceptance examples** for `design/examples.md`, proposed: (a) the plan's hour is carried out and nothing else is written; (b) a shift is lowered at the write after a restart; (c) no plan for 3 h ends in the unit's own control; (d) the governor's service down for 30 minutes ends in the unit's own control; (e) a dry run changes nothing at the unit.
5. **Is one day of dry run enough before going live**, given 2027-01-01?

## Blocking questions

Question 1 decides what is built in Home Assistant and must be answered before the build of that part. The rest of the build may start on decisions 1–7 and 9–13 as written; questions 2–5 do not change the code's structure.
