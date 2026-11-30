# Proposal

## Why

On 2026-11-29 the headroom chart forecast 12.2 kW of solar power for 1 December from a 7.92 kWp array (E30). Beyond forecast.solar's two days, the chart uses Open-Meteo's irradiance × kWp, multiplied by forecast.solar ÷ Open-Meteo over the hours both cover (design decision 2 of the archived change `solar-headroom`). That ratio was meant as a loss factor below 1, but it measures how much the two services disagree about the clouds of today and tomorrow: 3.62 that day, applied to a sunny day after.

Serves P1, the pilot operator: the chart is for deciding which day to run the oven's self-cleaning or charge the car (E28, E29). The request named the symptom, a forecast above the array's peak power; the need is a forecast for the third day that is near what the array delivers.

## What Changes

- Open-Meteo's estimate is multiplied by measured ÷ Open-Meteo over the last 14 days, per hour of day: the inverter's recorded production against the Open-Meteo issue fetched last before each hour. The factor is at most 1, since the estimate counts no losses. Per hour of day because trees shade the array in the afternoon, all year (principal, 2026-11-29).
- No hour of the solar forecast exceeds the array's peak power (`EM_KWP`).
- forecast.solar's own hours are unchanged.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `solar-headroom`: a requirement for the solar forecast beyond forecast.solar's hours. The spec has none for the solar forecast yet; the new one states the behaviour after this change.

## Impact

- `archive/headroom.py` (`hourly_pv`, `forecast`), `tests/test_headroom.py`.
- Behaviour towards the user: the chart's solar forecast and headroom from the third day on, and wherever forecast.solar is stale, are lower and capped at the peak power.
- Premises nobody has confirmed: Open-Meteo's bias over the last 14 days holds for the next two days (the first look at 90 days, design/research/pv-forecast-first-look.md, shows the bias growing towards winter, which a 14-day window follows); the inverter's AC limit (10 kW) is above the array's peak power, so the peak power is the bound.
- Must-examples: E30 (new), with a scenario. E23, E24 and E26 depend on the solar forecast and keep their tests.
