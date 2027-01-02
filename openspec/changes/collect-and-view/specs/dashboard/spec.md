# Spec Delta

## Purpose

Home Assistant shows a site's heat pump, electricity and forecasts together, replacing the vendors' separate apps: the site's dashboard for room heating, its plan and the heat pump's efficiency, and Home Assistant's energy dashboard for the electricity.

## ADDED Requirements

### Requirement: The site's dashboard and the energy dashboard
The site's dashboard SHALL have the views "Heating", "Efficiency" and "House model" (capabilities `room-heating-shadow` and `heat-pump-efficiency`; principal, 2027-01-02, requirements 2.1, dashboard rework). Its view "Heating" SHALL show the outdoor, dining room, leaving water and hot-water tank temperature, the heat pump's power, the solar power, and the solar and temperature forecast for the next 48 h. Battery state of charge, household load, grid import and export and the energy totals SHALL be shown by Home Assistant's energy dashboard and not repeated on the site's dashboard.

#### Scenario: E1 values visible
- **WHEN** the person opens the site's dashboard and the energy dashboard with all sources connected (E1)
- **THEN** every value of E1 is visible on one of the two

### Requirement: Gaps shown as gaps
The dashboard's history charts SHALL show a period of unavailable data as a gap, not as a line drawn across it.

#### Scenario: Outage on the chart
- **WHEN** a source was unreachable for an hour (E2, E8)
- **THEN** that source's charts show a gap for that hour

### Requirement: Production against both forecasts
The forecast archive SHALL serve the measured solar production per hour next to the solar forecast and a production estimate derived from the weather forecast, over several days. The site's dashboard no longer charts them (principal, 2027-01-02: the overview's charts of electricity, battery and solar are removed, and the forecasts are judged from statistics over the recorded days, not from a chart); its view "Heating" shows the measured solar power against the forecast the plan was made on.

#### Scenario: Judging the forecasts
- **WHEN** several days of production and both forecasts have been recorded (E5)
- **THEN** the archive's endpoint gives hourly production, the solar forecast and the weather-based estimate for those days

### Requirement: Dashboard kept in the repository
The dashboard definition SHALL be kept in the repository and SHALL refer only to entities, never to site-specific values.

#### Scenario: Moving to the mini PC (assumed)
- **WHEN** the stack is set up on a second machine with the same integrations
- **THEN** the same dashboard appears without being edited in the user interface
