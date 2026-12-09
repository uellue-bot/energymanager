# Design

## Context

The archive (`archive/forecast_archive.py`) keeps two Open-Meteo responses that matter here: the hourly forecast (service `open-meteo`, asks for temperature, cloud cover and tilted irradiance) and the daily history (service `open-meteo-history`, asks for temperature only, from Open-Meteo's archive API). Readers of both pick variables by name from the kept JSON: the solar headroom reads `temperature_2m` from the history, nothing reads the forecast's other variables by position.

## Goals / Non-Goals

**Goals:** wind in both responses from the next fetch on, with no change to what existing readers get.

**Non-Goals:** filling in wind before the deployment through the archive; a reader for wind in the archive's Python module (the house model's tools read the JSON themselves for now); wind on a dashboard.

## Decisions

- **Extend the two existing queries rather than add a wind service.** One request each, as today; the responses stay one per hour and one per day. Alternative: a separate daily service `open-meteo-history-wind` with its own first fetch from 2025-01-01, which would fill in the past at once. Not taken: nobody needs wind before 2026-11-21, and those days are fetched by hand. Decided by the agent from the principal's request (2026-12-09); reversible: a later change can add such a service.
- **No back-fill beyond the existing 14-day overlap.** The first history fetch after the deployment covers the 14 days before the last successful fetch, which reaches about 2026-11-26 if deployed by 2026-12-10. Earlier days come from `tools/house_model/extract_weather.py`. Decided by the agent; reversible.
- **Wind speed and gusts in m/s** (`wind_speed_unit=ms`), not Open-Meteo's default km/h, matching the house model and SI. Applies to both queries. Decided by the agent; reversible for new responses only, since kept responses are never changed.
- **No new reader function.** The spec requires that the hours can be read back, which the kept JSON allows; a reader is written when a second user needs one (the house model is the first). Decided by the agent.

## Risks / Trade-offs

- [Open-Meteo's archive API has no wind for the site, or only from a coarser model] → task 1.1 probes it before the change is built; if it fails, the change stops and the principal decides.
- [Older history responses have no wind] → readers treat a missing variable as missing hours, as they already do for null values.

## Migration Plan

Deploy with `tools/deploy.sh` (test deploy needs the principal's OK). Rollback: deploy the previous main; responses kept meanwhile stay, with the extra variables unused.

## Blocking questions

None. The build may start on the premises listed in the proposal; task 1.1 checks the first.
