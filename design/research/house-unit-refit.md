# House model refit and a unit model with a minimum power

Question: refitted on the record from 21 November with the test days of 20–27 December, and with a unit model that has a minimum power and a settling point, does the house and unit model reproduce the rooms and the panel's daily heat and electricity, above all in the warm-ups after off periods at mild outdoor temperatures; and does the money-saving plan (requirements S4b) then choose off periods, ramps and targets by itself?

Provenance: run on 2026-12-28 with `tools/house_model/refit.py` and `refit_replay.py` in the image `em-shadow-test` (jax, numpy, scipy; diffrax is not in the image, so the fit uses scipy's least squares on jax's derivatives). Data: Home Assistant's recorder from 2026-11-21 12:00 UTC to 2026-12-28 07:00 UTC (`extract_inputs.py`, `extract_unit_extra.py`), Open-Meteo's history (`extract_weather.py`), the forecasts as issued for 24–27 December (`extract_forecasts.py`), and the unit's panel figures per day. Fitted figures: `tools/house_model/house_fit_refit.toml`; `house_fit.toml` is unchanged and stays the shadow run's. Written by an agent. Not reviewed by a person; the code was not reviewed by a second agent either.

## For people

**Second round, 2026-12-28** (the session's main agent; `refit.py`, `unit_model.py`, `plan.py` and `refit_replay.py` as committed after it; figures in `house_fit_refit.toml`). It replaces the first round's fitted values, warm-up table and replay further down; the "second look" below it gives the reasons.

What changed:
- **House fit:** each hourly room value is weighted at 1.5 K, the priors are those from the construction, and the solar gain is held near the early-December value.
- **The floor's top layer** is the whole screed with the pipes (1.4 kWh/K per floor), not its top 1.5 cm (0.45). The model's power after an off period was 15–20 % low before; the unit fit's hourly heat error fell from 0.76 to 0.62 kW.
- **COP:** fitted on the 28 panel days after the unit's restart of 23 November, with 0.10 kW set for pump and controls and a loss per stop (shape B of the second look; the principal, 2026-12-28: "when it is cycling, COP drops significantly").
- **Stops:** per hour 6.2 × the share of the minimum heat the floor does not take × 2 K / overshoot. In the record that is about 3.7 an hour at 45 % of the minimum heat with the 2 K overshoot, and about half as many at 4 K.
- **The plan's search** covers any target from 25 to 37 °C by the hour and off windows of any length and number (principal, 2026-12-28).

| Fitted | Second round | Early December |
|---|---|---|
| C_l, ground floor: air, walls, furniture, slab (kWh/K) | 12.8 | 13.1 |
| C_u, upper floor: the same; stands for the building's slow mass | 104 | 18.2 |
| UA, conduction outdoors (kW/K) | 0.149 | 0.169 |
| m0 + m1 × wind, air exchange (kW/K at 3 m/s) | 0.043 + 0.027 | 0.005 + 0.017 |
| G_lu, between floors (kW/K) | 0.63 | 0.45 |
| g, solar gain per kW PV | 0.054 | 0.05 |
| Unit: minimum heat at 7 °C, per K outdoors | 4.08 kW, +0.12 kW/K | none |
| Unit: leaving water to screed K | 0.44 kW/K | 0.29 kW/K × (target − floor) |
| COP | 0.67 × Carnot with 11.3 K between water and air in all, defrost loss up to 18 %, 0.10 kW while on, 0.030 kWh per stop | 0.403 × Carnot (5 K + 5 K) |

| Check | Dining room | Upper corridor |
|---|---|---|
| House on the measured heat, fitted to 25 Dec | 0.33 K | 0.29 K |
| The same, free run 26–28 Dec | 0.20 K | 0.35 K |
| Unit and house together, to 25 Dec | 0.48 K | 0.58 K |
| The same, 26–28 Dec | 0.19 K | 0.39 K |

Daily heat / electricity, unit and house together against the panel: 20 Dec 69/14.3 (73/15), 21 Dec 61/13.0 (64/13), 22 Dec 52/11.0 (55/12), 23 Dec 68/14.0 (71/13), 24 Dec 69/13.4 (74/15), 25 Dec 18/3.3 (18/3), 26 Dec 27/5.1 (29/5), 27 Dec 61/12.8 (64/14). The model's heat is 0–7 % low and its electricity within 1.6 kWh.

Warm-ups after long off periods, model against data, hour by hour since switching on (heat in kW; COP with the panel's rounding range):

| Warm-up | Heat, data | Heat, model | COP, data | COP, model |
|---|---|---|---|---|
| 25 Dec, 11 °C, 17 h off | 4.4, 4.7, 4.4 | 4.7, 5.1, 4.7 | 6.5, 5.9, 5.8 (4.8–8.0) | 5.8, 5.6, 5.5 |
| 26 Dec, 9 °C, 18 h off | 5.3, 5.4, 4.9, 5.2, 5.3 | 4.5, 5.3, 5.0, 4.9, 4.5 | 6.2, 5.9, 5.9, 5.7, 5.5 (4.9–7.0) | 5.6, 5.5, 5.3, 5.2, 5.0 |
| 27 Dec, 6 °C, 14 h off | 6.3, 5.3, 4.7, 4.9, 3.9, 4.5 | 5.6, 5.2, 4.4, 4.7, 4.2, 4.2 | 4.5–4.7 (4.3–4.9) | 4.8–4.9 |

Too-warm edge on this model: 20.55 °C at the dining thermometer, 0.45 K below the 21 °C of `plan_costs.toml` (69 points; not changed in the cost figures).

**Replay with the wide search** (48 h plans from 01:00 local, forecasts as issued, comfort edge 19.2 °C on the thermometer's scale, as the shadow run uses):

| Plan from | Start, dining (model) | On hours of 48 | What it chooses | Heat pump kWh, plan / six-step | Cost, plan / six-step |
|---|---|---|---|---|---|
| 24 Dec | 20.9 °C | 4 | coasts a day, then 4 h at 28–30 °C | 3.0 / 21.9 | 9.12 / 11.21 € |
| 25 Dec | 21.2 °C | 2 | coasts | 1.6 / 21.1 | 9.75 / 11.83 € |
| 26 Dec | 20.3 °C | 8 | off to 15 h, 4 h at 29–30 °C, 2 h off, 4 h at 29 °C | 5.8 / 25.7 | 11.07 / 12.59 € |
| 27 Dec | 19.9 °C | 8 | 3 h in the night, 5 h the next morning, 28–30 °C | 6.2 / 26.8 | 10.88 / 12.99 € |
| 24 Dec, house cooled to 19.5 °C | 19.5 °C | 19 | six runs of 1–6 h at 26–30 °C | 13.3 / 23.8 | 9.35 / 10.54 € |
| 27 Dec, house cooled to 19.5 °C | 19.5 °C | 12 | 2 h in the night and 3 h in the morning at 29–31 °C, 18 h off, then runs in the mildest hours | 9.4 / 27.5 | 11.00 / 12.77 € |

- **The plan heats in runs of a few hours and stays off in between.** No rule asks for it.
- **The targets come out near 2 K below the model's settling point:** day means between −3.2 and +1.0 K around it; the water runs about 2 K above the target at 3.5–4.5 kW.
- **The plans let the dining room sit a little below the edge** for 5–11 of the 48 hours (comfort cost 0.02–0.20 €), and end with the house cooler than they found it, which the stored-heat term prices (2–3 € in the plans from the real state).
- **How far the house can coast rests on the large C_u.** The free run over 24–28 December, with room heating off for 14–18 h at a time, supports it for a day; two days off in a row were not in the record.
- One plan takes about 80 s on the development machine with the wide search.
- The code of both rounds was reviewed by an agent that did not write it (2026-12-28): no change in the running shadow plan's or the governor's behaviour; its findings in the new code were fixed before these figures were made, except two left for the principal: whether the screed's limit of 10 K in 2 h applies to the target or to the water (the water can settle up to about 3 K above a capped target), and that `house.load_figures` cannot read this fit (use `refit.load_refit`).

**Second look, 2026-12-28** (by the session's main agent, on the same data; scripts not kept in the repository). It corrects three conclusions below:

- **The house refit's implausible values came from the fit's weights, not from the house.** The fit treated about 1250 hourly room values as independent readings of 0.3 K each. They hang together over a day or more, so tiny gains in fit outweighed the building's priors, and the fit pushed solar gain to 3.3 and the upper store to 61 kWh/K. The fit was repeated with each hourly value weighted at 1.5 K (as if one independent reading per day) and the priors centred on the early-December fit:

  | | Refit below | Second look, fitted to 25 Dec | Second look, fitted to 18 Dec |
  |---|---|---|---|
  | UA (kW/K) | 0.243 | 0.189 | 0.187 |
  | C_l (kWh/K) | 24.0 | 16.6 | 18.5 |
  | C_u (kWh/K) | 61.3 | 92.7 | 98.9 |
  | g, solar gain per kW PV | 3.3 | 0.075 | 0.074 |
  | RMSE while fitted, dining / corridor | 0.30 / 0.22 K | 0.34 / 0.29 K | 0.33 / 0.30 K |
  | RMSE after the fit's end | 0.75 / 0.60 K (26–28 Dec) | 0.36 / 0.39 K (26–28 Dec) | 0.36 / 0.27 K (19–28 Dec, all test days unseen) |

  - With the panel's heat taken as true, the loss comes out at 0.19 kW/K, the design calculation's value.
  - The upper floor's store stays implausibly large (93–99 kWh/K). The model has no node for the walls, which lag the weather by days (requirements 2.11), and this parameter takes that role.
  - Days the model misses: 24 and 25 December read 0.3–0.6 K too cold, 27 December 0.3–0.5 K too warm.
- **"The panel's heat is about 40 % more than house.py's COP gave" holds for single days only.** The ratio is 1.2–1.5 on cold days and on the test days, and 1.03–1.15 on the mild days of 13–19 December.
- **The COP fit has two shapes the data cannot tell apart.** Both were fitted on the 28 panel days from 30 November; the sum of squared errors in units of the rounding is given for each:

  | Shape | Fitted | Error sum | What it says to the plan |
  |---|---|---|---|
  | A, as below: electricity per hour switched on | 0.70 × Carnot, 0.27 kW while on | 115 | every hour on costs; short runs at higher power are best |
  | B: electricity per stop | 0.54 × Carnot, 0.10 kW while on (set, for pump and controls), 0.037 kWh per stop | 126 | stops cost; a steady run is as good as a short one |
  | Neither term (0.10 kW while on, no stop cost) | 0.48 × Carnot | 450 | does not fit: too little electricity on the days with 50–70 stops, too much on the steady days |

  - Shape B has the more plausible figures for a heat pump (shape A needs 0.70 of Carnot and 0.27 kW of auxiliaries).
  - Stops counted here are drops of the phase-power proxy below 0.3 kW at 5-minute resolution, 1–73 a day.
- **With the 4 K overshoot, the COP shows no trend over targets of 28–34 °C** within the panel's rounding: 4.6–5.5 on 20–27 December at 6–10 °C outdoors. The days of 13–18 December (2 K overshoot, water at 27–28 °C, 55–73 stops a day) had 3.8–4.5.
- **The replay's reading "every choice sits at a bound because stops are free" is not established.** On 24–27 December the house was above the comfort band (the principal switched heating off as too warm), so a plan that heats as little as allowed is what the cost function asks for. A replay from a state at the comfort edge was not run.
- **27 December, stops the principal heard:** the 5-minute record shows two short drops in power while heating was on, at about 10:10 and 16:xx local, each with the leaving water 1 K lower and more power for some minutes after. That fits a defrost, but the data cannot show which. Finer data (30 s phase powers) were not looked at.

**In short.** The unit model works for the warm-ups: from 25 to 27 December it gives the hourly heat within about 10 % and the COP within the panel's rounding, except on 27 December, where it is about 10 % too optimistic. The house refit is weaker than the one of early December: 0.30 K and 0.22 K while fitted, but 0.75 K and 0.60 K in the free run over 26–27 December, and 0.5–0.6 K when unit and house run together. On that model the plan does choose off periods by itself, but every choice sits at a bound of the plan family: two off windows of 6 h, the lowest shift, the 25 °C floor of the target. The targets come out 4–5.5 K below the "2 K below the settling point" check. The likely cause is that the model makes stopping and starting nearly free (see the last item).

**Fit quality**, RMSE of the hourly room values against the thermometers:

| | Dining room | Upper corridor |
|---|---|---|
| House on the measured heat, fitted (29 Nov – 25 Dec) | 0.30 K | 0.22 K |
| House on the measured heat, free run (26 Dec – 28 Dec morning) | 0.75 K | 0.60 K |
| Unit and house together on the recorded on/off and target, to 25 Dec | 0.50 K | 0.62 K |
| The same, 26 Dec – 28 Dec morning | 0.50 K | 0.43 K |

The free run goes wrong on 27 December: the model is 0.9 K (dining room) and 0.7 K (corridor) too warm on the day mean. Even when 26–27 December are fitted too, the model reads 0.4–0.5 K too cold on 24–25 December and 0.45 K too warm on 27 December. Two zones with these inputs cannot follow those days. Possible causes are extra gains over Christmas (guests, cooking), airing, or heat that the panel counts but that does not show in the two rooms measured. The data cannot tell them apart.

**Daily heat and electricity against the panel** (whole kWh). "COP model" uses the measured operation; "together" means unit and house model on the recorded on/off and target:

| Day | Panel heat / electricity | COP model, electricity | Together, heat / electricity |
|---|---|---|---|
| 20 Dec | 73 / 15 | 14.9 | 67.9 / 14.2 |
| 21 Dec | 64 / 13 | 13.7 | 58.8 / 12.7 |
| 22 Dec | 55 / 12 | 11.8 | 51.0 / 11.0 |
| 23 Dec | 71 / 13 | 14.3 | 64.8 / 13.3 |
| 24 Dec | 74 / 15 | 13.9 | 65.2 / 12.3 |
| 25 Dec | 18 / 3 | 3.4 | 16.1 / 3.0 |
| 26 Dec | 29 / 5 | 5.2 | 23.6 / 4.5 |
| 27 Dec | 64 / 14 | 12.8 | 55.8 / 11.6 |

The COP model gets the panel's electricity within 1.2 kWh on every day from 30 November. Run together with the house, the unit gives 5–12 % less heat than the panel on the test days, because the house model's floor runs warmer than the heat would need.

**Fitted values** next to `house_fit.toml` (fit of early December, on house.py's COP):

| | Refit | Early December | Prior centre |
|---|---|---|---|
| C_l, ground floor (kWh/K) | 24.0 | 13.1 | 12 |
| C_u, upper floor (kWh/K) | 61.3 | 18.2 | 12 |
| UA, conduction outdoors (kW/K) | 0.243 | 0.169 | 0.19 (design) |
| G_lu, between floors (kW/K) | 0.75 | 0.45 | 0.25 |
| m0, draught air at no wind (kW/K) | 0.011 | 0.005 | 0.04 |
| m1, draught air per m/s of wind (kW/K) | 0.0076 | 0.0057 | 0.01 |
| g, solar gain per kW PV | 3.3 | 0.05 | 1 |
| w, floor's share in the dining thermometer | 0.13 | 0.13 | 0.5 |
| Unit | minimum power model, below | K = 0.29 kW/K × (target − floor) | |
| COP | 0.74 × Carnot, approach 3.7 K, + 0.28 kW while on | 0.403 × Carnot (5 K + 5 K) | |

The panel's heat is about 40 % more than house.py's COP gave for December (for example 74 against 53 kWh on 1 December). The losses rise to match: UA is now 0.24 kW/K, above the design's 0.19, so it probably includes air exchange. The upper floor's store went to 61 kWh/K, more than three prior widths out, and solar gain to 3.3 kW per kW of PV. Both are poorly identified: these weeks had little sun, and fits from other starting points traded the two stores against each other.

**Unit model** (fitted on 503 clean hours from 29 November on; hourly heat RMSE 0.81 kW, leaving water 1.06 K):
- Minimum heat: 3.78 kW at 7 °C outdoors, rising 0.10 kW per K, so 4.1 kW at 10 °C and 4.3 kW at 12 °C. This is below Daikin's part-load figures for a similar unit (about 4.5 kW at 7 °C, 5.3 kW at 12 °C).
- Leaving water to floor: K = 0.47 kW/K, so the water settles 8–9 K above the floor's top layer. That is about 32–34 °C at the usual floor temperatures, 1–3 K below the settling points read on 23 and 24 December.
- Most heat: 7.8 kW at 7 °C. While the unit stops and starts, the water averages the target plus 0.77 × the overshoot.
- COP: 0.74 × Carnot, with 3.7 K between leaving water and outdoor in all and a defrost loss of up to 28 % below 3 °C. On top come 0.28 kW of electricity whenever room heating is on, and 0.13 kWh per start after at least 20 minutes off.
- The 0.28 kW is what lets short runs reach COP 6: at a high power the fixed part weighs less. It also makes every hour off save about 8 ct in the plan. It came out of the data, not from a prior, and is the figure to question first.

**Warm-ups, hour by hour since switching on.** The data columns are the panel's day spread by the phase powers. The ± is the panel's rounding (±0.5 kWh on the day) carried to the hour; for the COP the range covers both roundings. The model starts from the fitted house state and runs on the recorded target.

| Warm-up | Hour | Data heat (kW) | Data COP | Model heat | Model COP | Leaving water, data / model |
|---|---|---|---|---|---|---|
| 25 Dec, 11 °C, about 17 h off | 1 | 4.56 ± 0.13 | 6.7 (5.6–8.2) | 5.27 | 6.6 | 35.2 / 34.0 |
| | 2 | 4.66 ± 0.13 | 5.9 (4.9–7.3) | 4.89 | 5.9 | 33.8 / 34.4 |
| | 3 | 4.33 ± 0.12 | 5.7 (4.7–7.0) | 4.74 | 5.7 | 34.7 / 35.5 |
| 26 Dec, 9 °C, about 18 h off | 1 | 5.37 ± 0.09 | 6.3 (5.6–7.1) | 4.93 | 6.3 | 37.7 / 34.0 |
| | 2 | 5.46 ± 0.09 | 6.0 (5.3–6.8) | 4.91 | 5.7 | 34.0 / 34.2 |
| | 3 | 4.93 ± 0.09 | 5.9 (5.2–6.6) | 4.58 | 5.5 | 34.2 / 35.0 |
| | 4 | 5.18 ± 0.09 | 5.7 (5.1–6.5) | 4.52 | 5.3 | 34.2 / 35.5 |
| | 5 | 5.25 ± 0.09 | 5.5 (4.9–6.2) | 4.36 | 5.1 | 34.9 / 35.5 |
| 27 Dec, 6 °C, about 14 h off | 1 | 6.27 ± 0.05 | 4.4 (4.2–4.6) | 6.05 | 5.3 | 33.8 / 33.4 |
| | 2 | 5.23 ± 0.04 | 4.4 (4.2–4.6) | 4.70 | 4.9 | 33.5 / 34.0 |
| | 3 | 4.66 ± 0.04 | 4.6 (4.4–4.8) | 4.06 | 4.9 | 32.9 / 33.6 |
| | 4–6 | 3.95–4.92 | 4.6–4.8 | 4.16–4.42 | 5.0 | 33.9–34.3 / 34.4–34.8 |
| 20–24 Dec, after each 6 h night off, 5–10 °C | 1 | 3.6–4.3 | 4.3–5.5 | 4.0–4.7 | 5.1–6.2 | 31–33 / 29–30 |
| | 2–6 | 3.1–5.2 | 4.2–5.5 | 2.9–4.5 | 4.5–5.7 | 29.5–36.5 / 30–35.6 |

On the short days the model's COP lies inside the rounding range in every hour but the last of 25 December (4.2 against 4.8–7.2). On 27 December and after the night off windows it is 0.3–0.9 too high in the first hours: there the water ran 2–3 K above the model's, which settles too low.

**Too-warm edge.** The model's dining-room value at the 12 warm votes (+1, +2) and at the three evenings switched off as too warm, against the 0 and −1/−2 votes, with a logistic fit: 50 % "warm" at **20.7 °C**, 0.3 K below the 21 °C in `plan_costs.toml`. All +2 votes and all three switch-offs lie between 20.96 and 21.74 °C on the model; the +1 votes spread from 19.9 to 20.9 °C. So 21 °C fits where "warm" begins; an edge of 20.7 °C would describe where "slightly warm" begins.

**Replay of 24–27 December** (a 48 h plan from 01:00 local each day, forecasts as issued, the refit's state; `plan_costs.toml` as it is, edge 18.8 °C on the model):

| Plan from | Off periods chosen | Shift, target | Plan cost | Six-step schedule | Shift 0 all day |
|---|---|---|---|---|---|
| 24 Dec | 01–07 h, 19–01 h | −2, −5 by day; target 25 °C throughout | 11.01 € | 12.23 € | 12.15 € |
| 25 Dec | 01–13 h (two windows back to back) | as above | 11.65 € | 12.87 € | 12.73 € |
| 26 Dec | 27 Dec 05–11 h, 17–23 h | as above | 12.33 € | 13.66 € | 13.62 € |
| 27 Dec | 05–11 h, 17–23 h | as above | 12.46 € | 14.09 € | 14.03 € |

- The plan saves 1.2–1.6 € over 48 h (9–12 %): 17–19 kWh against 23–28 kWh for the heat pump. It keeps no hour below the edge, and none above 21 °C; the six-step schedule spends 2–38 hours above 21 °C.
- Every off period is 6 h long, and there are two in each plan: the most the plan family allows (see the rules below).
- The targets are 25 °C, the unit's lowest, in every hour on. Against 2 K below the model's settling point, the targets sit lower by 5.0 K (24 Dec), 5.3–5.5 K (25 Dec), 5.4–5.6 K (26 Dec) and 3.9–4.3 K (27 Dec) on the day mean, between 2.1 and 5.8 K in single hours.
- There are no ramps: with the target at the floor, the restart limit never binds.
- The model lets the unit stop and start at no cost. Starts after 20 minutes off are almost never seen while it cycles (0.009 an hour), and shorter stops are not counted. Below the settling point, then, a lower target only means less heat at the same COP, and the plan goes as low as it may. Whether stopping and starting costs more than this model says decides whether "2 K below the settling point" or "as low as allowed" is right.

**Rules in plan.py and costs.py that restrict the control inputs beyond the safety limits** (10 K in 2 h after a restart; 25–37 °C). None was changed.

| Rule | Where | What it excludes |
|---|---|---|
| Target = the unit's curve + shift, shift in whole K from −5 to +5 | plan.py `SHIFTS`, `Planner.drive` | Any target more than 5 K above or below the curve; at 6–12 °C outdoors (curve 25–28 °C) no target above 30–33 °C, so not the 34 °C of the tests. Targets between whole kelvins. |
| Shift chosen in 3 h blocks from the plan's start | `BLOCK_H` | Ramps and changes within 3 h; a block boundary at any other hour. |
| At most two off windows, each 1–6 h, whole hours | `MAX_OFF_WINDOWS`, `OFF_LENGTHS` | Off periods longer than 6 h (except two placed back to back), a third off period, off periods not on the hour. |
| Off windows chosen with the shifts fixed, then the shifts again (greedy) | `Planner.make` | Combinations found only by moving both at once. |
| Coordinate descent from two starting profiles (the six-step schedule, shift 0), at most 3 sweeps | `make`, `_descend`, `SWEEPS` | Profiles not reached one block at a time from those starts. |
| No tank heating in the plan | `Planner.drive` (tank = 0) | The tank's own timing. |
| Stored heat at the end valued at the COP for 30 °C leaving water and the last day's mean outdoor | `stored_heat_cost` | A cost function term rather than a restriction; it sets how much a plan may leave the house cooler. |
| Restart limit applied to the target, not to the water | `unit.simulate`, `unit_model.simulate` | Nothing more than the safety limit, but the unit may go up to the overshoot above the capped target. |
| Comfort and too-warm cost on the dining-room value only; night edge 2 K lower from 21:30 to 05:30 | costs.py | Not a restriction on the inputs: cost function. |

## Caveats

- The panel's heat is taken as true, as agreed. If it is an estimate by the unit rather than a meter reading, the COP of 6 on the short days and the house's higher losses both inherit its error.
- The house's free run misses 27 December by 0.7–0.9 K. The plan's comfort on mild days with long runs rests on that.
- The minimum heat is about 0.5–1 kW below Daikin's part-load figures, and the settling points 1–3 K below those read in the tests. The leaving water is recorded in whole °C, and the floor temperature is the model's, not measured.
- The 0.28 kW while on and the 0.13 kWh per start are separated only by the short days. Fitting them from other starting points or other priors could share the electricity differently.
- The part-load loss of stopping and starting is not modelled beyond starts after 20 minutes off. A standard form for it exists (EN 14825's degradation coefficient); it was not checked against the standard's text and was not used.
- Comfort edges: the too-warm votes are 12, and the three switch-offs were by feel; the edge carries at least ±0.3 K.
- The plan replay uses the model for both plan and schedule, so model errors largely cancel in the comparison of costs, not in the absolute figures.

## For agents

Reproduce (DATA outside the repository; it shows when the house was occupied):

```
ssh automation 'python3 -I - 2026-11-21T12:00' < tools/house_model/extract_inputs.py > DATA/grid.csv
ssh automation 'python3 -I - 2026-11-20 45' < tools/house_model/extract_weather.py > DATA/weather.csv
ssh automation 'python3 -I - 2026-11-21T12:00' < tools/house_model/extract_unit_extra.py > DATA/extra.csv
ssh automation 'python3 -I - 2026-12-24T00:00 2026-12-27T18:00 6' < tools/house_model/extract_forecasts.py > DATA/forecasts.csv
ssh automation 'cat /srv/energymanager-data/unit/unit-panel-figures.csv' > DATA/panel.csv
docker run --rm -v "$PWD":/src -v DATA:/data -w /src/tools/house_model em-shadow-test \
  python3 refit.py /data 2026-12-26 SWITCH_OFF_UTC...
docker run --rm -v "$PWD":/src -v DATA:/data -w /src/tools/house_model em-shadow-test \
  python3 refit_replay.py /data 2026-12-24T00:00 2026-12-25T00:00 2026-12-26T00:00 2026-12-27T00:00
```

SWITCH_OFF_UTC: the times the governor's `selection` table shows "Unit's own control" on the evenings switched off as too warm (24, 25 and 27 December); private, pass them on the command line only.

Method, as refit.py's docstring has it:
- COP model: H = (E − aux × hours on − starts × start_kwh) × the proxy-weighted mean COP of the day, on 29 panel days. Residuals are scaled by the rounding (uniform ±0.5 kWh). This needs no scale for the phase proxy.
- Heat per 5 minutes: the panel's day heat × proxy × COP, normalised over the day. The burn-in days of late November, which have no panel figure, use house.py's COP (the panel's November figure). Using the new COP there put 80–115 kWh a day into the burn-in and spoiled the fit.
- House fit: hourly means, σ = 0.3 K, log-normal priors as in fit_two_zone.py, Levenberg–Marquardt starting from house_fit.toml. On 5-minute residuals, or from the prior centre, the fit wandered (C_u up to 290 kWh/K, G_lu 31 kW/K) at 0.35–0.58 K.
- Unit heat fit: hours with room heating on and no tank heating throughout, from 29 November. Each hour has its overshoot (2 K before 19 December 08:00, 4 K after), and the heat and leaving-water residuals are scaled by 0.5 kW and 1 K. Fitted on the hours from 19 December only, the run together with the house drifted to 0.83–0.95 K.
- The plan on the new model: `plan.Planner(p, u, cfg, simulate=unit_model.simulate, stored_heat_cop=...)`. Both arguments are new and default to the shadow run's behaviour.

What the shadow plan on the Home Assistant dashboard would need, to use the refit (not done; it needs a deploy, which only the principal can approve):
- shadow/shadow.py loads `house_fit.toml` through `house.load_figures` and builds `plan.Planner(p, k, cfg)`. It would load `house_fit_refit.toml` (`refit.load_refit`) and pass `simulate=unit_model.simulate` and `stored_heat_cop`.
- It would report the model's leaving water (the fourth output of `unit_model.simulate`) where it now reports the target.
- Its edge on the thermometer's scale (`shadow_edge_c`) would need a check against the refit's offset between model and thermometer.
- Then `tools/deploy.sh --test BRANCH REASON` with the principal's OK.

Tests: `tests/test_unit_model.py` (the regimes of the settling point, the heat cap, gradients, off, and a 48 h plan on the new model).
