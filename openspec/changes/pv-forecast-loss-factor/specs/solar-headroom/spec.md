# Spec Delta

## ADDED Requirements

### Requirement: Solar forecast within the array's reach
The solar forecast SHALL be forecast.solar's for the hours it covers. For other hours it SHALL be Open-Meteo's lossless estimate (irradiance on the roof plane × peak power) multiplied by the ratio of measured production to that estimate over the last 14 days at the same hour of day, the ratio at most 1. No hour SHALL exceed the array's peak power.

#### Scenario: Shaded in the afternoon
- **WHEN** trees shade the array in the afternoon, so that it produces a smaller share of the estimate then than in the morning (principal, 2026-11-29; E30)
- **THEN** the forecast's afternoon hours are scaled down more than its morning hours

#### Scenario: Services disagree about the clouds
- **WHEN** forecast.solar expects three times as much sun for today and tomorrow as Open-Meteo, and Open-Meteo expects the day after to be sunny (E30)
- **THEN** the forecast for the day after is Open-Meteo's estimate times the measured ratio, at most the array's peak power in any hour, and does not depend on forecast.solar

#### Scenario: Production above the estimate (assumed)
- **WHEN** over the last 14 days the array produced more than Open-Meteo's lossless estimate
- **THEN** the estimate is used unscaled
