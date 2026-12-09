# House model: a first look

Question: can a small physical model of the house, driven by the recorded heat pump power, household load and weather, predict the room temperatures for days ahead (requirements S2, examples E3)? Which structure and which parameters do the data support after the first switching windows?

Provenance: fitted on 2026-12-09 with `tools/house_model/` from data recorded 2026-11-21 to 2026-12-09 (inputs) and 2026-11-28 to 2026-12-09 (room temperatures), on the development machine. Construction, design figures and the unit's COP from the principal (2026-12-09). Not reviewed by a person.

## For people

**Fitted up to and including 6 December, then run on the inputs alone until 9 December** (root-mean-square error against the thermometer):

| Room | While fitted | In the free run |
|---|---|---|
| Dining room (ground floor) | 0.21 K | 0.21 K |
| Upper corridor | 0.14 K | 0.12 K |

| Fitted parameter | Fitted to 6 Dec | Fitted to all | Expected from construction and design |
|---|---|---|---|
| Heat store, ground floor | 16 kWh/K | 13 kWh/K | about 12 (concrete ceilings, pumice walls) |
| Heat store, upper floor | 17 kWh/K | 18 kWh/K | about 12 |
| Conduction outdoors | 0.168 kW/K | 0.169 kW/K | 0.19 (design calculation, conduction only) |
| Between the floors | 0.47 kW/K | 0.45 kW/K | about 0.25 |
| Draught air, no wind | 0.005 kW/K | 0.005 kW/K | about 0.04 |
| Draught air, per m/s of wind | 0.006 kW/K | 0.006 kW/K | about 0.01 |
| Solar gain per kW of PV | 0.04 | 0.05 | unknown |
| Dining thermometer's share of floor radiation | 15 % | 13 % | placed to see it |

- **The model predicts both rooms within about 0.2 K over 2½ days** it was not fitted on, which include an off window and the first windy days. It uses 8 free parameters; the rest is fixed from the construction and from the unit's own figures.
- **What made it work, in order of effect:**
  - a week of burn-in: the model runs from 21 November on the inputs alone, so the house's mass carries the cold spell of 27 November (−4 °C) into the fitted period. Without it, the upper floor's slow warming in the first week was misread as a huge heat store, and every model drifted by 0.6–0.8 K in the free run;
  - a COP that follows the leaving-water and outdoor temperatures, scaled to the unit's measured 3.3 for November, instead of a constant;
  - two zones, one per floor, rather than one room.
- **Fitted freely, the data cannot separate everything**: with 9–20 free parameters the fits matched the fitted period about as well, with COPs from 2.4 to 24 and constant gains from −9 to +1 kW depending on the structure and the period. Hence the fixed values.
- **Wind matters less than it first seemed.** The drop on 8 December looked like wind; most of it was the walls lagging behind colder days. The wind term stays in, and two windy days are too few to rule it out.
- **Next check, from 19 December** (all 19 switching windows done): fit up to about 15 December, run freely until 19 December, and compare the parameters with the table above.

## Caveats

- Eleven days of room data (28 November to 9 December), two thermometers, one off window in the test period. The heat stores and the coupling between floors are the least certain.
- Room temperatures at the start of the burn-in (2026-11-21) are a guess; a week of burn-in makes their effect small but not zero.
- The thermometers read 0.1 K (corridor) and 0.01 K (dining room); the dining room shows people as short rises and drops, which the model does not try to follow.
- Airing is not recorded (requirements, airing item, example E31), nor wind continuously; the wind comes from Open-Meteo's forecast API with past days, fetched once.
- The COP is fixed from the unit's panel for November 2026 (3.32 for space heating up to 23 November); it is not checked for December.
- Each 5-minute residual is weighted as 0.5 K, since successive residuals hang together for hours; the priors' weight depends on that choice.

## For agents

- **Inputs** (`extract_inputs.py`, on the PC, read-only): heat pump power = 3 × the smallest household phase power (research note `house-model-data.md`); space heating = that power outside tank heating, which is taken as leaving water ≥ 40 °C or the tank warming by ≥ 1 K within 30 minutes. This split matches the unit's daily counters for space heating and hot water to their whole-kWh rounding on each of 10 days (2026-11-29 to 12-08). Household gains = total load − heat pump power. Gaps in the inverter's record are interpolated, not read as "heating off" (before that fix the dining room's free-run error was 0.28 K). Outdoor temperature: Open-Meteo's history from the forecast archive, then the forecast fetched within the hour; it runs 0.6 K colder than the unit's own sensor on average (sd 1.0 K).
- **Model** (`fit_two_zone.py`): per floor a top layer (pipes milled into the top of a 5 cm floating screed, under terrazzo or parquet) and a room with the building's mass. Draught air enters through the basement, takes up the basement ceiling's loss (the two lose max(UA_basement, m) together), is warmed on the ground floor and leaves upstairs. COP = 0.403 × Carnot (condenser 5 K above leaving water, evaporator 5 K below outdoor). Fixed: top layers 0.45 kWh/K and 0.29 kW/K to the room per floor, people 0.15 kW, household electricity counted entirely as heat, the split of conduction between floors from the design calculation. Fit: optimistix Levenberg–Marquardt through diffrax (Tsit5, 5-minute steps, forward-mode adjoint), log-normal priors.
- **Left out of the fit**: the hour after each thermometer was placed (corridor 2026-11-28 16:00, dining room 2026-11-29 14:00, local) and the dining thermometer's reset on 2026-12-05 03:00–06:15 local (battery fault; values warmed by handling).
- **Ruled out on the way** (scratch fits, not kept): one room; a screed node with its own mass (the data put it near zero); a constant COP; household gains and a constant gain as free parameters.
- Reproduce: see the docstrings of the three scripts. The extracted data show when the house was empty (heating switched off by hand): keep them outside the repository.
