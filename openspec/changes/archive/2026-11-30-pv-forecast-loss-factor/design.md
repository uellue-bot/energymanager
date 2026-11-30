# Design

## Context

`archive/headroom.py`, `hourly_pv`: forecast.solar's hourly energy where it has values (today and tomorrow), otherwise Open-Meteo's global tilted irradiance × kWp, scaled by forecast.solar ÷ Open-Meteo over their shared hours. On 2026-11-29 (16:02 UTC issues) that ratio was 3.62 over 17 hours; today's production was 2.1 kWh against forecast.solar's 4.0 and Open-Meteo's 1.3.

Measured ÷ Open-Meteo (the issue fetched last before each hour, hours with complete records), 2026-11-21 to 29: 0.71 over 71 daylight hours, 0.77 over the 9 hours with irradiance of 400 W/m² or more. The first look over 90 days (design/research/pv-forecast-first-look.md) found the named models 10–35 % above production, the excess growing towards winter.

## Goals / Non-Goals

**Goals:** a solar forecast beyond forecast.solar's hours near what the array delivers (E30); never above the peak power.

**Non-Goals:** choosing between forecast sources or combining them (E18, the analyses due 2027-01-31); changing forecast.solar's hours; the correction from today's production (decision 8 of `solar-headroom`), which stays as it is.

## Decisions

1. **Scale Open-Meteo by its own recorded error, not by another service** (agent, at the principal's request to fix it properly, 2026-11-29; reversible). Factor = Σ measured ÷ Σ Open-Meteo estimate over the hours of the last 14 days that have complete records (12 five-minute entries of PV input A) and an estimate above 0. 14 days: long enough that cloudy and clear days average out (about 100 daylight hours in winter), short enough to follow the seasonal drift. Alternative: a fixed factor from the 90-day first look (0.85); rejected, since that note shows the excess changing with the season.
2. **The factor is at most 1** (agent; reversible). The estimate counts no losses, so a ratio above 1 means the estimate missed sun, not that the array gains energy.
3. **Each hour at most `EM_KWP` × 1 h** (principal's bound, 2026-11-29; reversible). Applies to both sources.
4. **Too few hours: Missing** (agent; reversible). Fewer than 24 hours with an estimate in the window raises `Missing`, as a missing forecast does now; the chart then shows no headroom rather than an unscaled one.
5. **One factor per UTC hour of day** (principal, 2026-11-29: trees shade the array in the afternoon all year, "we should do hourly"; reversible). Decision 1's sums are taken per hour of day; an hour of day whose estimates over the window sum to less than 2 kWh (dawn and dusk, about two clear hours' worth at 7.92 kWp in winter) takes the factor over all hours (agent's threshold). The 14-day window follows the sun's path, so the shaded hours move with the season.

## Risks / Trade-offs

- [The 14 days are mostly cloudy, the coming day clear] → the factor then also carries the clouds Open-Meteo missed; measured 0.71 overall against 0.77 in clear hours, a difference of under 10 %.
- [An hour of day's factor rests on 14 values, most of them cloudy] → a ratio of sums, so the sunnier hours weigh most; below 2 kWh of summed estimate the overall factor is used (decision 5).
- [The array's tilt and azimuth are estimated by eye (principal, 2026-11-29)] → the hourly factor absorbs part of an orientation error; measuring them from a photo and a plan is a separate step, and changing them splits the forecast archive's comparisons at that date.
- [Cost] → one Open-Meteo issue parsed per hour of the window (336), every run; measured on the PC in the tasks.

## Open Questions

None blocking.
