# Design: research governor for the heat pump

## Context

See proposal.md for why. Today nothing in the project writes to a device. The `shadow` service reads Home Assistant's recorder read-only, estimates the house's state every hour (`estimate` in `shadow/shadow.py`) and plans with the house model (`tools/house_model`). The collector already calls Home Assistant's REST API with the long-lived token `HA_TOKEN` from `.env`, read-only. Notifications go to Home Assistant's notify group `energymanager` (`homeassistant/packages/alerts.yaml`).

Seen on the host (2026-12-19): `number.altherma_austrittswasser_offset` takes −10 to +10 in steps of 1; daikin_onecta v6 exposes no counter of calls left, only a disabled sensor "retry after". The unit's own shift schedule steps at 00:00, 10:00, 11:00, 15:00, 18:00 and 22:00 (`BASELINE_SHIFTS` in `tools/house_model/unit.py`). The heating curve is 37 °C at −6 °C and 25 °C at +10 °C, so 28–32 °C at 5–12 °C outdoors needs shifts of about −1 to +7.

## Goals / Non-Goals

**Goals:** the smallest controller that runs the tests of requirements S4a safely, whose writing part can be reviewed on its own; failures stop it.

**Non-Goals:** the money-saving governor (S4b); hot water (stays on the unit's schedule); a second Onecta application (deferred until the call limits are hit); comfort feedback from the thermometers (principal, 2026-12-19: the principal intervenes).

## Decisions

1. **A service of its own, `governor`, from the shadow image** (agent; reversible). It needs the house model and the state estimate, which live there; a container of its own keeps the writing code apart from the shadow plan, which stays read-only. The writing part is one small module, the only code that calls a service of Home Assistant, so that the review can concentrate on it.
2. **Writes through Home Assistant's REST API** (`number.set_value`, `climate.set_hvac_mode`), not through Onecta directly (principal, 2026-12-19, the second application deferred). The integration's state shows what was written.
3. **The existing token** `HA_TOKEN` from `.env`, as the collector uses it (principal, 2026-12-19: a token of its own "not necessary"; reversible). Home Assistant has no scoped tokens, so a second one would only have separated revocation.
4. **The selector and the button live in Home Assistant** (agent; reversible): an `input_select` with the three choices, a script "back to the unit" (heating on, shift 0, select the unit's own control), and an automation that runs the script whenever the selection changes to the unit's own control, by hand or by the button. They work while the governor is down. The governor reads the selection every minute and writes only while the research governor is selected.
5. **Holding the leaving water** (agent; reversible): the shift is the chosen leaving water minus the curve at the hourly mean of the unit's outdoor sensor, rounded and clipped to −10..+10; it is written only when the rounded value changes and has held for 30 minutes, and again 2 minutes after each step of the unit's schedule. Estimated writes on a test day: 6 after schedule steps, about 4 for outdoor changes, 2 for the off window, about 3 for the ramp: about 15, under the target of 20 (agent's estimate).
6. **Someone else's change stops the governor** (agent, from the principal's "I can see and override it in the Onecta app"): a shift that differs from the last written one outside the 30 minutes after a schedule step (Onecta's state reaches Home Assistant only at the integration's next poll; within those 30 minutes the governor writes at most twice), or heating switched on or off other than as planned, counts as the principal's intervention: the governor records it, notifies and stops. It never writes back over such a change.
7. **The off window** (agent; reversible): from 00:00, the start of the test day, as long as the model allows: 6, 5, 4 or 3 h (so it may reach into the day's comfort edge from 05:30; the model's check covers that). Before heating comes back on, the shift is set to the leaving water the planner's restart limit allows (`restart_rise_max_k` above the floor for `restart_window_h`, in `plan_costs.toml`), as the model predicts it for that hour; then to the point. (Changed during the build from "ending at 05:30, starting from 25 °C": the window must lie within the test day, and the model's restart limit is the one the requirements and the plan use.)
8. **Choosing the test at 18:30** (agent; reversible): after the forecast archive's evening runs and the hour's headroom forecast, which the house model's run needs. The forecast's daily mean decides whether the day qualifies; for each of the six points the house model runs the day from the current state estimate on the forecast. A point qualifies if the model's dining-room value stays above the comfort edge (`shadow_edge_c`, 19.2 °C by day, 2 K lower 21:30–05:30) and below an upper limit; among those, the one with the fewest recorded test days wins, ties broken by the order 30, 28, 32 °C, with window first. The upper limit is 23 °C on the model's dining-room value (principal, 2026-12-19).
9. **Write confirmation** (agent; reversible): a write counts as done when Home Assistant accepts the call and the entity shows the value within 15 minutes; otherwise it is a failure (stop, notify).
10. **Record** (agent): SQLite at `<EM_DATA_DIR>/governor/governor.sqlite`: selections, tests (date, point, forecast, model prediction, outcome, cut short by what), writes (time, entity, value, result). Rows are added, never changed; a test's outcome is a row of its own. The shadow service mounts the folder read-only to mark test days on its two views.
11. **Notifications** through the notify group `energymanager`, with the "back to the unit" action; an automation runs the script when the action is tapped (agent). Selecting the money-saving governor before it exists writes nothing and notifies (principal, 2026-12-19).
14. **After the independent review (2026-12-19)** (agent; reversible): a stop is kept in the record and holds across restarts; only a new selection ends it, stamped by Home Assistant in `input_datetime.heat_pump_research_selected` (the selector's `last_changed` moves at each restart of Home Assistant). After a new selection only its own writes count, so a test resumes after an intervention. The shift follows the outdoor temperature's mean over the last hour; a new step's leaving water is written at once only by the step's first write. The selector is read again just before each write. Within a schedule step's window, a shift that is neither the schedule's nor the governor's stops it. Selecting the money-saving governor goes back to the unit's own control. Only `EM_GOVERNOR_DRY_RUN=0` writes. Tests chosen in a dry run, or not finished, do not count for the choice of point.
15. **Choosing at once** (principal, 2026-12-19: "create a new plan immediately whenever the service is restarted/reloaded, and whenever the governor is switched, or if no plan exists … regular update stays of course"): the choice for tomorrow is made when the service starts, when the research governor is selected, whenever tomorrow has none, and once more at 18:30. Each choice is a new row; the newest counts, a later "no test" included. A notification goes out only when the test changes. A choice that fails for a missing input records no decision and is tried again after 10 minutes. A record whose `test` table still has one row per day is replaced while empty.
12. **A dry run** (agent; reversible): `EM_GOVERNOR_DRY_RUN=1` records the writes it would make and makes none. After the review, the first days run dry with the research governor selected; the principal compares the record with what they expect before switching it off.
13. **Panel reminder in Home Assistant** (agent): the efficiency endpoint gains the newest complete day in the panel figures; an automation at 19:00 notifies on Sundays and on any day it is more than 7 days old.

## Risks / Trade-offs

- [The schedule premise is wrong, e.g. a written shift replaces the schedule's value until the principal changes it] → in the Onecta app the schedule resets a shift set by hand, and Home Assistant uses the same API (principal, 2026-12-19); checked live in the first test day, over a schedule step (task 4.4). If wrong, the fallback by construction needs a new design before the next test.
- [The house model is off above the curve] → the principal watches the first tests and steps in; the record shows prediction against measurement.
- [Onecta's quota is shared with the integration's reads; a test could exhaust it] → a failed write stops the governor; the principal decides whether the second application is needed.
- [The host or Home Assistant fails during an off window] → accepted by the principal for the pilot (2026-12-19); heating stays off until switched on in the Onecta app.
- [A bug writes a wrong value] → limits checked before each write (shift range, 25–37 °C, the write budget), the dry run, and the independent review.

## Migration Plan

Deploy with `tools/deploy.sh --test` after the review and the principal's OK; the selector starts at the unit's own control, so nothing is written until the principal selects the research governor. Rollback: select the unit's own control, or stop the service; the unit's schedule takes over the shift at its next step.

## Open Questions

- Whether the minimum running timer [8-00] delays the restart after an off window; seen in the record of the first test with a window.

## Blocking questions

None. The schedule premise is checked in the first live test (principal, 2026-12-19).
