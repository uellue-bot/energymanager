# Recorded data for the house model, and a proxy for the heat pump's power

Question: is the data recorded since the install enough to fit the house model (requirements, heat pump and floor items; examples E3), at what resolution and with what gaps? And can the household load per phase stand in for the heat pump's power?

Provenance: `tools/check_hp_proxy.py` and read-only queries on 2026-11-29 against the Home Assistant recorder database and the collector database on the automation PC, data from 2026-11-21 to 2026-11-29. Not reviewed by a person.

## For people

| Quantity | Source | Resolution | State on 2026-11-29 |
|---|---|---|---|
| Room temperature | Zigbee thermometer, upper corridor | 0.1 °C, sent on change (median 7.5 min) | since 2026-11-28 15:00; 17.5–19.6 °C |
| Leaving water | Onecta | whole °C; every 10 min by day, 30 min at night | complete; stretches without a new value are unchanged readings (the recorder's "last reported" time confirms the polls) |
| Outdoor temperature | Onecta | whole °C, about 30 min | complete; −4 to +3 °C since 2026-11-28 |
| Room heating on/off | Onecta climate entity | 10 min | "heat" almost throughout, 4 "off" states since 2026-11-21 |
| Heat pump energy | Onecta, 2-hour periods per management point | whole kWh, mostly 1–3 per period | complete; daily counters also whole kWh |
| Household load per phase | inverter via Home Assistant | about 30 s | complete apart from short dropouts |

- **Usable as it is:** room, leaving-water and outdoor temperature.
- **Heat pump energy is coarse:** rounding to whole kWh on about 2 kWh per period is up to 25 % per period, too coarse for the house's response within hours.
- **The house has not been excited:** the heating ran almost all the time and the room moved by tenths of a degree. Hence the switching schedule below.

**Proxy for the heat pump's power: 3 × the smallest of the three household phase powers.** It assumes the three-phase outdoor unit draws all phases evenly and other household loads are mostly single-phase (requirements, [assumed] three-phase item).

| Comparison with Onecta | n | Correlation | Proxy ÷ Onecta | Difference |
|---|---|---|---|---|
| Daily totals | 6 full days | 0.98 | 1.01 | within ±1.2 kWh per day of 22–30 kWh |
| 2-hour periods | 84 | 0.75 (total household load: 0.56) | 0.92 | mean −0.17 kWh, sd 0.49 kWh, of which rounding alone is about 0.29 |

- **On daily totals the proxy matches** the unit's own counters to the rounding of those counters.
- **The unit's 2-hour periods add up to more than its daily counters:** 1–3 kWh more on each of the 6 days (24–33 against 22–30 kWh). So the periods' whole kWh are not plain rounding, and most of the periods' −0.17 kWh difference to the proxy lies with the periods, not the proxy.
- **The difference is larger while the tank heats:** −0.41 kWh per period with hot-water heating (n = 10), −0.12 without (n = 74). Candidates, none checked: a period with tank heating carries two values in whole kWh, one per management point, so twice the excess of the periods; a single-phase part of the unit (pump, backup heater, electronics); a household load on all three phases is not one, since it would raise the proxy, not lower it.
- **Household load on the weakest phase** is small: the smallest phase drops to 0–90 W in the lowest 5 % of the time (the compressor presumably stopped, e.g. defrost), median 290 W while it runs.
- So the proxy is a candidate input at 30 s for the model, with the daily counters as its check. One week of late-November data.

## Switching schedule (excitation)

Room heating off on weekdays, once or as two short pulses, between 06:30 and 14:00 while nobody is at home, so that the house re-settles by the time people are back (principal, 2026-11-29). 2026-11-30 to 2026-12-18, 19 windows of 60–240 minutes at varied times, generated with a fixed seed. The principal switches by hand with a calendar reminder; the analysis reads the switching times from the climate entity's states and the phase-power drop, never from the calendar. To check that detection, the principal's own switching times are also recorded by hand, in local time, in `heating-switching-manual.tsv` in the PC's data folder (since 2026-11-30; kept out of git, since the times show when the house is empty). Hot water keeps running, which keeps the proxy above zero during a tank heating (seen between 12:00 and 16:00).

## Caveats

- One week, mild winter weather, almost no switching: the proxy has not been seen across a cold spell, a long off period or a restart.
- The room thermometer sits in a sheltered spot out of the floor's radiation; it measures air temperature there, not what a person in a room feels. A second one sits in the ground floor dining room since 2026-11-29 14:00 local, where the old heating's room sensor was, exposed to the floor heating (uellue-bot/energymanager#19). Side by side next to the corridor one beforehand, for 92 minutes on 2026-11-29: the dining-room thermometer read +0.06 K higher on average over the last hour (+0.01 to +0.15 K), below the corridor thermometer's resolution of 0.1 K, so no correction is applied.
- Leaving water during tank heating is the tank coil's inlet, not the floor supply (requirements, leaving-water item).

## For agents

- Entities (Home Assistant recorder, `states`/`states_meta`): household load per phase `sensor.rct_power_storage_consumer_power_p1`..`p3`, total `sensor.rct_power_storage_consumer_power`; `climate.altherma_leaving_water_temperature` (on/off; until daikin_onecta v6, 2026-12-19, also `climate.altherma_leaving_water_offset`, with the same history); `sensor.altherma_climatecontrol_austrittswasser_temperatur`, `..._aussentemperatur`; daily counters `sensor.altherma_climatecontrol_taglicher_stromverbrauch_heizung` and `sensor.altherma_domestichotwatertank_taglicher_stromverbrauch_heizung`; `sensor.upper_corridor_temperature`.
- 2-hour periods: collector table `energy_period` (`period_start_utc`, `management_point`, `kwh`).
- Method: the phase series on a 30 s grid, last numeric value held for at most 15 min ("unavailable" otherwise); periods with less than 90 % coverage skipped; days with less than 90 % coverage skipped (leaves 2026-11-23 to 2026-11-28). Daily Onecta value: the last value of each counter in the local day, both management points summed.
- The inverter's own 5-minute log (collector `log_entry`, `logger.minutes_eload_log_ts`) has total household load only, no phases, so it cannot check the proxy.
- Reproduce with `ssh automation 'python3 -I -' < tools/check_hp_proxy.py` (databases opened read-only, aggregates only).
