# Room-heating plan: first replay and scenarios

Question: with the house model fitted in December, the agreed cost figures (requirements S3) and a small family of plans, how much would an advice-only 48 h plan for room heating save against the hand-tuned curve and schedule, at what comfort, and how much do the cost figures matter (change plan-room-heating, examples E3, E4)?

Provenance: run on 2026-12-09 with `tools/house_model/` on the development machine, from data recorded 2026-11-21 to 2026-12-09, the forecasts as issued (forecast archive), and for the scenarios Open-Meteo's historical weather with the inverter's daily PV totals. The ETA of 0.403 is the provisional one; the re-test from 2026-12-19 replaces it (task 2.3). The code was reviewed by an agent that did not write it; its ten findings were fixed before these runs. Not reviewed by a person.

## For people

**Replay, 30 November to 9 December 2026** (a plan every 6 h on the forecasts as issued, its first 6 h run on what happened; your settings run through the same model from the same state):

| | Plan | Your settings |
|---|---|---|
| Total cost | 67.96 € | 69.75 € |
| of which energy | 66.68 € | 67.44 € |
| Heat pump electricity | 127.6 kWh | 130.0 kWh |
| Hours below the comfort edge | 61 | 73 |
| Restarts | 0 | 5 |

The plan saves 1.79 € (2.6 %) over nine days with almost no sun (1–7 kWh PV a day): it lowers the leaving water by the hour and never switches off.

**The comfort edge comes from your settings.** The curve and schedule were tuned by hand, so they should be cheapest within their own freedom. Moving the whole schedule up or down, and day against night, puts that point at an edge of 18.8 °C on the model's dining room value, about 19.2 °C on the thermometer; the votes put it at 19.0 °C. How steeply the cost grows below the edge cannot be told apart yet: edge and steepness trade along a ridge (18.85 °C at the starting shares, 18.7 °C at twice, 18.6 °C at four times).

**What the cost figures change** (each halved and doubled, over the same days): only the price of import and the rent move the plan. Doubling the import price, or halving the rent, saves 13.5 kWh more and puts 56–57 more hours below the edge. Feed-in, the night offset, the too-warm cost and floor wear change nothing in these days: there was no feed-in, the rooms never came near the night edge or 21 °C, and the leaving water stayed low.

**Scenarios on other seasons**, 16 days each: see the table in "For agents". They are not replays: the house was not recorded then, the forecasts are perfect, and your settings run always on, without the off windows you use. March and April show what the plan is for: it heats in the sunny hours and cuts import by a third or more.

**How much of the gain a fixed daily schedule gets** (principal's question, 2026-12-09). Gain over your settings in € per 16 days (9 in December), totals evened out for the heat left in the house; the fixed schedules are one shift per 3 hours, the same every day, chosen with hindsight for each period, optionally with one daily off window under the same restart limit as the plan:

| Period | Best fixed schedule | With a daily off window | Optimizer | Share of the optimizer's gain |
|---|---|---|---|---|
| Dec (replay) | 0.17 | 0.17 | 1.75 | 10 % |
| Feb | 2.11 | 2.11 (no window pays) | 3.71 | 57 % |
| Mar | 2.55 | 3.48 (off 05:00 for 2 h) | 7.22 | 48 % |
| Apr | 1.99 | 6.00 (off 00:00 for 8 h) | 6.94 | 86 % |
| Oct | 5.12 | 11.75 (off 01:00 for 8 h) | 13.60 | 86 % |

In the mild periods a fixed day plan, low at night or off, with a midday boost, gets most of the gain. In variable March the optimizer gets twice as much: telling a sunny day from a cloudy one is worth there. The curve without your daily schedule is worse than your settings in every period but October. The December row is partly circular, since the comfort edge was calibrated on your settings. A fixed schedule would need adjusting a few times a season; the scenarios give the optimizer perfect forecasts, which flatters it.

**E4, a sunny day after a cloudy one:** on 4 and 7 December the plan put 0.6 and 1.1 kWh more into the PV hours than your settings; on 1 December it did not, since the day's 7 kWh of PV went to the household and the battery. December has too little sun for E4; the March and April scenarios show it.

## Caveats

- The model reads about 0.4 K below the dining thermometer from 3 December on; it delivers about 1 kWh a day too little heat there, consistent with the panel's higher COP. Plan and baseline share the model, so the comparison holds better than either absolute value; the edge calibration absorbs the bias.
- The unit model has one fitted figure (K = 0.286 kW/K), from three weeks of one curve in December.
- Household load counts as heat in the house; the vehicles' charging (single-phase, about 450 and 800 W) does not warm it. About 20 h of lasting single-phase load of 0.35–1 kW were found in the record, at most 5–8 % of the gains.
- Scenarios: sun through the windows is fitted on December's low sun (g = 0.05 per kW of PV), so spring overheating may be underestimated; the October baseline overheats (your December settings, always on) and inflates that saving; no tank heating.
- Gains in the replay come only from the shift; with no sun, off windows did not pay once the stored heat was priced.

## For agents

Reproduce (DATA outside the repository; the record shows when the house was empty):

```
ssh automation 'python3 -I - 2026-11-21T12:00' < tools/house_model/extract_inputs.py > DATA/grid.csv
ssh automation 'python3 -I - 2026-11-20 20' < tools/house_model/extract_weather.py > DATA/weather.csv
ssh automation 'python3 -I - 2026-11-30T00:00 2026-12-09T00:00 6' < tools/house_model/extract_forecasts.py > DATA/forecasts.csv
ssh automation 'python3 -I - 2026-03-01 2026-03-21' < tools/house_model/extract_scenario.py > DATA/scen_mar.csv   # likewise oct, feb, apr
python fit_two_zone.py DATA/grid.csv DATA/weather.csv DATA/fit all
python unit.py DATA/fit.npz DATA/unit
python replay.py DATA/fit.npz DATA/unit.json DATA/forecasts.csv DATA/replay --calibrate --sensitivity --schedules
python scenario.py DATA/fit.npz DATA/unit.json DATA/scenarios DATA/scen_oct.csv DATA/scen_feb.csv DATA/scen_mar.csv DATA/scen_apr.csv
```

Run time: replay about 2 min; with calibration and sensitivity about 35 min; four scenarios about 15 min.

Unit model against the record, 2026-11-21 to 12-08 (recorded schedule through unit and house model): electricity per hour RMSE 0.144 kWh, per day 1.51 kWh, 300 against 304 kWh in all; leaving water, target against measured while heating the floor, −0.04 K mean, RMSE 2.23 K; rooms RMSE 0.40 K (dining) and 0.40 K (corridor), against 0.20 and 0.13 K for the house model on measured heat. The unit's panel counted 147 kWh for room heating 30 Nov to 8 Dec, the phase proxy 134 kWh, the model 126 kWh.

Starts: 271 off-to-on changes in the phase proxy, but only 37 after a pause of 20 minutes or more (29 right after tank heating, the rest after off windows); the short dips are defrost or the measurement. No cycling, so a plan's starts are its restarts.

Scenarios (plan / your settings, plan − settings):

| Period | Mean outdoor, PV | Total € | Import kWh | h below edge | h above 21 °C | Restarts |
|---|---|---|---|---|---|---|
| Oct 2026, 4–20 | 13.0 °C, 376 kWh | 7.72 / 25.65, −17.93 | 42.6 / 71.4 | 0 / 0 | 159 / 379 | 17 / 0 |
| Feb 2026, 4–20 | 4.8 °C, 203 kWh | 77.31 / 81.18, −3.87 | 256.6 / 271.0 | 69 / 5 | 0 / 0 | 0 / 0 |
| Mar 2026, 4–20 | 8.8 °C, 537 kWh | 11.35 / 20.65, −9.30 | 69.4 / 106.8 | 11 / 0 | 1 / 0 | 18 / 0 |
| Apr 2026, 4–20 | 10.3 °C, 640 kWh | −12.74 / −4.59, −8.15 | 6.1 / 37.2 | 0 / 0 | 88 / 119 | 18 / 0 |

February: the plan accepts many hours just below the edge, because the starting shape makes a small shortfall cheap; that is the shape the December days could not pin down.

Design changes while building (design.md decisions 1, 5, 9, 10): no cycling model; household load as an hour-of-day profile of the 7 days before; a fifth cost term for stored heat, without which every off window sat at the plan's end and never came due; the edge calibrated on the hand-tuned settings.
