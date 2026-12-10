# Design: heat pump efficiency

## Decisions

1. **Computed by the shadow service** once per local day, written to `efficiency.json` next to its record and served at `/heat-pump-efficiency` (agent; principal agreed to the proposal, 2026-12-10). It reads the same stores read-only, plus the unit's panel figures (`<EM_DATA_DIR>/unit/unit-panel-figures.csv`, mounted read-only).
2. **Electricity from the phase powers, heat from the panel.** On a warm day the panel shows 2–3 kWh of electricity in whole kWh, ±20 %; the phase powers are good to a few percent. The panel's own COP is shown too. A day gets a COP only if at least 95 % of its 5-minute steps have a measured phase power; otherwise its electricity would be interpolated.
3. **Data book** points from `design/research/heat-pump-model.md`, at 35 °C, moved to the day's leaving water by the ratio of Carnot COPs with the house model's convention (condenser 5 K above the leaving water, evaporator 5 K below outdoors).
4. **Starts** as in `unit.measured_starts`: running (above 0.3 kW) after at least 20 minutes off. Cause, in this order: tank heating at the start → tank; room heating off at the start → while off; room heating off at any time since the previous run ended → after an off window; otherwise cycling. Only the last two are starts of room heating. Days run from local midnight, also across a change of summer time.
5. **COP after a start**: heat K × (measured leaving water − the model's floor temperature), over the measured electricity, over the model's COP at that moment; relative to the mean of the same ratio two hours or more after a start. The first 12 hours of the record are left out, since the floor estimate starts from a guess there; the run already going at its start counts as just started. A failed computation, as while Home Assistant restarts with a deploy, is tried again after 5 minutes three times, then hourly. Only measured steps count, and no cost per start is given below 10 starts of room heating: on the record to 2026-12-09, 2 starts gave −0.2 kWh per start, which is noise. The heating and tank states come from the cloud and are reported up to 30 and 10 minutes after the compressor starts (seen on the host), so the cause looks that far ahead. Extra electricity per start: the sum over the two hours of the mean electricity × (1 − ratio / steady), weighted by the share of starts still running.
6. **View** with plotly-graph-card (COP over outdoor temperature is not a time series).

## Risks

- Few starts of room heating so far (2 in 8 days in December; the restarts after off windows were for tank heating): the cost per start is withheld until the warm days bring at least 10.
- The model's ETA is provisional (re-test 2026-12-19); the measured COP of 4.1–5.1 in early December is well above the model's 3.0–3.8.
