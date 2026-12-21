# At which leaving water does the heat pump run without stopping?

Question: on mild days the unit stops and restarts dozens of times a day at its lowest power. Is there a leaving-water temperature above which it runs steadily, and does it rise with the outdoor temperature? The principal's hypothesis (2026-12-21): the compressor's lowest heat output rises with the outdoor temperature and the house's need falls, so the water settles higher on mild days; running steadily would then need warmer water for fewer hours, with an off window taking the surplus.

Provenance: read-only analysis of Home Assistant's record, 22 November to 20 December 2026, with the efficiency view's signals (shadow/efficiency.py): the heat pump's power from the phase powers in 5-minute steps (running above 0.3 kW), short stops (pauses under 20 minutes), tank heating, leaving water while running, outdoor temperature. Not reviewed by a person.

## For people

Hours with room heating on and no tank heating (485), by the outdoor temperature:

| Outdoor | Hours with a stop | Leaving water while running | Hours without a stop | Leaving water while running |
|---|---|---|---|---|
| −8 … 0 °C | 18 | 31–33 °C | 73 | 32–34 °C (0.8–1.3 kW) |
| 0 … 2 °C | 36 | 30.5 °C | 67 | 32.0 °C (0.8 kW) |
| 2 … 6 °C | 83 | 28–29 °C | 24 | 32 °C |
| 6 … 12 °C | 173 | 27–28 °C | 11 | 29–32 °C |

- Under the unit's heating curve, mild days run at 27–29 °C and cycle in nearly every hour.
- Where it ran a whole hour without stopping at mild temperatures, the water was at about 31–35 °C (mostly after steps of the unit's schedule, and the research governor's first test day, 20 December).
- Not shown yet: a rise of that temperature with the outdoor temperature. The steady hours from 2 to 10 °C all lie near 32 °C, but they are few and their water temperature was never chosen. The research governor's tests at 28–34 °C, counted per band of outdoor temperature, are meant to measure it (requirements S4a, 2026-12-21).

## Caveats

- Short stops include defrosts where the outdoor coil ices, below about 3 °C (principal); the cold rows overstate cycling. Home Assistant has no defrost signal.
- Onecta reports the leaving water in whole degrees.
- The power is the house's phase power during heating, so other loads add noise; "lowest power" could not be told apart reliably (median while running 0.76 kW, 10th percentile 0.52 kW).

## For agents

Per hour: all twelve 5-minute steps measured, room heating on, no tank heating, running at least once. "With a stop": any short stop (efficiency.short_stops) or not running in every step; "without": running in every step. Leaving water: mean over the running steps. Binned by the hour's mean outdoor temperature. The script was a one-off run in the shadow container (`docker compose exec -T shadow python3 -`), built from efficiency.compute's first lines (extract_inputs.grid, shadow.inputs.derive).
