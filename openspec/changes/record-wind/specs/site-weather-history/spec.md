# Spec Delta

## Purpose

Keeps the site's hourly weather as it happened, exactly as fetched, so that weeks can be compared at like weather (requirements S4, the strategy comparison) and the house model can be driven by the outdoor temperature and the wind it actually met (requirements S2, E3).

## ADDED Requirements

### Requirement: Daily fetch of the past days
The archive SHALL fetch Open-Meteo's historical hourly weather for the site once per day, up to the previous UTC day. The first successful fetch SHALL reach back to 2025-01-01; each later one SHALL start 14 days before the last successful fetch, so that days Open-Meteo revises, and days missed while fetches failed, are fetched again. It SHALL run independently of Home Assistant, like the forecast fetches. (Current behaviour, specified here first.)

#### Scenario: Days missed while the service was down (assumed)
- **WHEN** the daily fetch fails for three days and then succeeds
- **THEN** the successful response covers the three missed days as well as the days before them back to 14 days before the last successful fetch

### Requirement: Temperature and wind
Each daily fetch SHALL ask for the hourly air temperature at 2 m and, from this change on, the hourly wind speed at 10 m in m/s, the wind direction at 10 m and the wind gusts at 10 m in m/s.

#### Scenario: A windy day can be read back (assumed)
- **WHEN** a day has passed and the next daily fetch has succeeded
- **THEN** that day's 24 UTC hours can be read back from the archive with temperature, wind speed, wind direction and gusts, or marked missing where the service had no value

#### Scenario: Readers of the temperature unaffected (assumed)
- **WHEN** the solar headroom and the strategy comparison read the history after this change
- **THEN** they get the same temperatures as from the same responses before it

### Requirement: Wind in the hourly weather forecast
The hourly weather forecast the archive keeps SHALL also ask for wind speed, wind direction and gusts at 10 m, in the same units as the history, so that the hours since the history's last day and the hours ahead have wind as forecast.

#### Scenario: The last hours before the history (assumed)
- **WHEN** the house model needs the wind of the current UTC day, which the history does not cover yet
- **THEN** the hourly forecast fetched within each of that day's hours holds the wind for that hour

### Requirement: Kept as fetched
The archive SHALL keep each history response unchanged, with the time it was fetched, in the same store as the forecasts and distinguishable from them. It SHALL never overwrite or delete a kept response. A later response's value for an hour SHALL take precedence over an earlier one when read, since Open-Meteo revises its most recent days. (Current behaviour.)

#### Scenario: A revised hour (assumed)
- **WHEN** two responses give different temperatures for the same hour
- **THEN** both are kept, and a reader of the history gets the later one
