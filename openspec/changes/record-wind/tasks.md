# Tasks

## 1. Probe

- [ ] 1.1 One request to Open-Meteo's archive API for the site, 2026-11-20 to two days ago, with the three wind variables in m/s (design, first risk). Verify: every hour has a wind speed, direction and gust value; the speeds agree with the forecast API's past days fetched on 2026-12-09 within a few tenths of m/s on most hours; output in the hand-over. If the archive has no wind, stop and ask the principal.

## 2. Fetch

- [ ] 2.1 Add `wind_speed_10m,wind_direction_10m,wind_gusts_10m` and `wind_speed_unit=ms` to the history query (design 1–3). Verify: a test in `tests/test_forecast_archive.py` checks the history URL's variables and unit, and that the daily range is unchanged (scenario "Days missed while the service was down").
- [ ] 2.2 Add the same to the hourly forecast query. Verify: a test checks the forecast URL's variables and unit (scenario "The last hours before the history").
- [ ] 2.3 Readers of the temperature unchanged. Verify: a test feeds a history response with wind variables to the temperature reader and gets the same temperatures as without them (scenario "Readers of the temperature unaffected").

## 3. Documentation

- [ ] 3.1 README, forecast archive section: the history and the hourly forecast keep wind, in m/s, from the deployment on. Verify: reread as a newcomer.
- [ ] 3.2 Research note `design/research/house-model-first-look.md`: wind is recorded from the deployment date. Verify: reread.

## 4. On the PC

- [ ] 4.1 Test deploy (principal's OK first); after the next daily history fetch and one hourly forecast, both responses hold the wind variables for every hour they cover. Verify: a query on the archive's database, output in the hand-over (scenarios "A windy day can be read back", "A revised hour").

## 5. Hallway test

- [ ] 5.1 Hallway test (kaizen hallway-test) of the README section: can a newcomer tell from it that wind is archived, from when, in which unit, and how to read one hour back out, covering the spec's scenarios. Deferred by the principal (2026-11-28) until the project goes beyond a one-off research deployment; the change may be archived with this task open.
