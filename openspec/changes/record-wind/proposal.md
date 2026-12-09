# Proposal: record the wind at the site

## Why

The house model (requirements S2, examples E3) loses heat through draughty walls, and air exchange grows with wind (principal, 2026-12-09). The first fits (`design/research/house-model-first-look.md`) keep a wind term, but wind is not recorded anywhere: it was fetched by hand once, and the two windy days so far are too few to pin the term down. Each windy day the archive misses is a test case the model cannot use, so recording should start before the house model is fitted properly at the check-in from 2026-12-19.

Persona: P1, the pilot operator, who compares house models before one controls the heat pump in 2027.

The request named wind speed, direction and gusts at 10 m from Open-Meteo, which the archive already fetches; that is the whole need for now. Airing, the other heat loss the model cannot see, is a separate request (requirements, airing item, E31).

## What Changes

- The daily fetch of Open-Meteo's history, which keeps the site's hourly temperature today, also asks for wind speed, wind direction and gusts at 10 m. Nothing else about that fetch changes: up to the previous UTC day, starting 14 days before the last successful fetch.
- The hourly weather forecast also asks for the same three wind variables, so that the hours since the history's end, and later the 48 h ahead, have wind as forecast.
- Wind speeds are requested in m/s.
- The current behaviour of the daily history fetch is specified first, since it has no spec yet.
- Behaviour towards the user: none. No card, no sensor; the headroom and the strategy comparison read only the temperature, which stays as it is.

## Capabilities

### New Capabilities
- `site-weather-history`: keeping the site's hourly weather as it happened (temperature, and from this change wind), fetched once a day from Open-Meteo's history.

### Modified Capabilities
None in `openspec/specs/`. The hourly weather forecast is specified in the change `collect-and-view` (spec `forecast-archive`, not yet archived); its requirements stay as they are, since they cover every response the archive keeps, whatever variables it asks for. This change adds a requirement for the wind variables in `site-weather-history`.

## Premises nobody has confirmed

- Open-Meteo's history delivers wind at 10 m for the site for past days, as its forecast API did for 2026-11-19 to 12-09 (fetched 2026-12-09). Not probed against the history API itself.
- Wind at 10 m from a weather model on a grid of a few kilometres is close enough to what drives the house's air exchange; the house's own surroundings (trees, neighbouring houses) are not modelled.
- Wind before the deployment (from 2026-11-21, the house model's burn-in) is not filled in by this change: the first daily fetch after it reaches back 14 days. `tools/house_model/extract_weather.py` fetches the earlier days by hand, as on 2026-12-09.

## Examples

Serves E3 (must) as an input to the house model; E3's scenario is the model's comparison, not part of this change, so the scenarios here are assumed.

## Impact

- `archive/forecast_archive.py`: three more variables in two existing queries; no new service or table.
- `tests/test_forecast_archive.py`: the two queries.
- README: the archive section names wind.
- `tools/house_model/extract_weather.py` can read wind from the archive once it holds it; not part of this change.
