# Which target delta T for room heating?

Question: which target delta T in heating (leaving minus return water, setting [1-0B], now 5 K, range 3–10 K) suits this installation, a single zone of underfloor heating in screed, and what does a smaller or larger value cost? The principal wants the compressor at its lowest speed for long stretches, with the power set by timed off windows; the leaving water then settles where the floor takes up the compressor's lowest output. Also: why can the water after the tank (R7T) be warmer than after the plate heat exchanger (R1T) and the backup heater (R2T), and what delta T and heat flow does one display reading show?

Provenance: research by a sub-agent on 2026-12-24. Daikin documents read locally in full text: installer reference guide 4P663482-1C (2023.05), indoor unit installation manual 4P663483-1C (2023.05), ERLA data book EEDEN23 (retailer copy); the piping diagram was read as an image. Web sources read where named below; standards themselves (EN 1264, VDI 4645) were not read. Figures marked "computed here" or "estimate" are this note's own. Not reviewed by a person.

## For people

Recommendation: keep [1-0B] at 5 K for now. Change it only after a measurement shows the unit holds the set value at its lowest output, which the readings below suggest it does not.

- 5 K is what Daikin designs this unit for: "The recommended leaving water temperature for underfloor loops is 35°C. In such case, the unit will realize a temperature difference of 5°C" (guide p. 189). Daikin rates its capacities for a water delta T of 3–8 K (data book, EN 14511 tables).
- Underfloor design practice puts the design room at 2–5 K (edge zone 3 K); other rooms then get a larger delta T from the same flow temperature (Uponor planning guide, citing EN 1264-3). For a single zone in screed, 3–5 K is within design practice; 10 K is not.
- The trade-off for this operating mode:

| Smaller delta T (3 K) | Larger delta T (7–10 K) |
|---|---|
| For the same mean floor temperature the leaving water is lower (by half the change in delta T), so the condensing temperature and the compressor's lift are lower | Leaving water higher for the same floor; at the lowest compressor speed the water settles higher and comes closer to the stop at setpoint + overshoot ([9-04] = 4 K) |
| Return warmer, so less subcooling in the plate heat exchanger | Return cooler, more subcooling |
| More flow: more pump electricity, more flow noise | Less flow; uneven floor temperature along each loop |

- Size of the effect (estimate): the floor needs a mean water temperature; going from 5 to 3 K lowers the leaving water by 1 K. At 1.5–4 % COP per kelvin of condensing temperature (BINE, below) that is at most a few per cent, partly cancelled by less subcooling, and against more pump power. No measured study was found that compares delta T settings at a fixed mean water temperature.
- The condensing temperature moves less than the leaving water (estimate, added 2026-12-24 from the principal's remark): the refrigerant does not give off its heat at one temperature, as in a Carnot cycle. It is compressed first, roughly adiabatically, then in the plate heat exchanger the gas cools, condenses at constant temperature, and the liquid cools further. Water and refrigerant run in counterflow: the return meets the liquid end, the leaving water the hot gas. The tightest point is usually where condensation starts, where the water is still below its leaving temperature: condensation and liquid cooling carry roughly 75–85 % of the heat, the gas cooling the rest (R32; not checked against Daikin data). So the condensing temperature is about leaving water − 0.2 × delta T + a few kelvin, and for a fixed mean floor temperature (leaving water = mean + delta T/2) about mean + 0.3 × delta T + a few kelvin. Going from 5 to 3 K then lowers the condensing temperature by about 0.6 K, not 1 K: about 1–2 % COP, before the loss of subcooling and the extra pump power. This supports keeping 5 K. The house model's COP uses the leaving water as the hot side with a fitted correction (heat-pump-model.md), a proxy that holds as long as it is calibrated in this operating range.
- The tank's share is smaller than one reading suggests (computed here): the 500 l tank (0.58 kWh/K) lost about 1 K in 4–5 h on 22–24 December, with room heating on or off, so about 130 W in all; a steady 1 K pickup at 13.6 l/min (about 1 kW) would drain it by 1.7 K an hour, which the record does not show. The R7T − R1T row below is mostly sensor offset and rounding.
- What two readings of 24 December show, a few minutes apart, compressor near its lowest speed (computed here; each difference ±1 K from the display's 1 K steps; heat flow 0.93 kW/K at 13.4 l/min, 0.96 kW/K at 13.8 l/min):

| Difference | Reading 1 (10 °C outdoor, 13.4 l/min) | Reading 2 (11 °C, 13.8 l/min) |
|---|---|---|
| Plate heat exchanger: R1T − R4T | 37 − 33 = 4 K → 3.7 kW (2.8–4.6) | 37 − 33 = 4 K → 3.8 kW (2.9–4.8) |
| After backup heater: R2T − R4T | 36 − 33 = 3 K → 2.8 kW (1.9–3.7) | 36 − 33 = 3 K → 2.9 kW (1.9–3.8) |
| To the floor: R7T − R4T | 38 − 33 = 5 K → 4.6 kW (3.7–5.6) | 37 − 33 = 4 K → 3.8 kW (2.9–4.8) |
| From the tank: R7T − R1T | 1 K → 0.9 kW (0–1.9) | 0 K → 0 kW (0–1.0) |

  - With the backup heater off, R2T should equal R1T but reads 1 K lower in both readings: that is the offset between the two sensors plus rounding, not heat loss. So R2T is the wrong reference for the tank's share; against R1T the tank adds 0–1 K, which a single reading cannot tell from sensor noise. Against R2T it would look like 1–2 K, an overestimate.
  - The heat pump delivers about 3.7 kW (2.8–4.8 kW over both readings) at a delta T of 3–4 K, below the set 5 K. The heat picked up from the tank is somewhere between zero and about 1 kW; the readings do not show more. A tighter figure needs finer temperatures than the display gives, or the tank's cooling rate (next steps).
- Why R7T can be above R1T/R2T: in the indoor unit's piping diagram (installation manual p. 45), the tank valve M1S sits after the backup heater and sends the water either straight to the heating outlet or through the coil in the tank. The coil's outlet joins the heating supply line before R7T ("tank – water OUT"); R7T measures the water after both paths meet. So the space heating water can pass through the tank: deliberately when the valve is (partly) on the tank side, and in "continuous heating" during defrost ([F-08] = 1: "Space heating is provided from energy stored in the tank while the heat pump is in defrost operation", guide p. 241). With the tank at 45 °C, any of that warms the water above R1T. In the two readings R7T was 1 K and 0 K above R1T, so the effect, if present, is at most about 1 kW and within the sensor noise of a single reading.
- Principal's observation (2026-12-24, not from a source): the heating water does pick up heat from the tank; the tank cools faster while room heating runs than while the pump is off. The principal suspects conduction through a manifold where the unit switches between tank and heating. What the diagram shows: no shared manifold or valve body is drawn, but the tank coil's outlet is connected by a tee to the heating supply line just upstream of R7T, with no valve on that side; the only valve on the coil path is M1S at the coil's inlet. The diagram is schematic, so it says nothing about how close the parts sit physically. It therefore supports heat reaching the supply line at that tee, by conduction, by convection into the open end of the coil, or by flow through M1S if it is not fully closed; it does not tell these apart and does not support or rule out a manifold as such. A check that would tell them apart: the tank valve position (b4, in %) on the piping diagram screen [8.B] while room heating runs.
- Settings asked about (guide):
  - [9-0D] = 2: pump limited to 80 % speed in all conditions; "The required delta T control and comfort are NOT guaranteed" (p. 203). The field settings table lists 6 (80 % only during sampling, delta T control kept) as the default. The guide: "In normal conditions, the default setting should NOT be modified." Worth asking the installer why 2 was chosen.
  - [9-0E] = 6: pump limitation for the main zone, shown only with a bizone kit; without one it has no effect (default 6).
  - [2-0E] = 50: maximum allowed current over the heat pump, 50 A (default, range 20–50 A).
- Open point on minimum flow: the guide and manual state 22 l/min for heating/defrost and that "When the flow is lower, the indoor unit will stop operation and display error 7H". The unit runs at 13.4 l/min without that error. The commissioning checklist ties 22 l/min to backup heater and defrost operation, which may be what is meant; not verified.

Next steps, if wanted: read the tank valve position (b4) and the bypass valve position (b5) on screen [8.B] during steady room heating; compare the tank's cooling rate (R5T) with room heating on and off over a few hours each (a 500 l tank losing 1 kW cools about 0.5 K/h, estimate); ask the installer about [9-0D] = 2.

## Caveats

- Display resolution 1 K; whether the display rounds or truncates is not documented. If it rounds, each difference of two readings is off by up to ±1 K (standard deviation 0.41 K, computed here); if it truncates, differences still carry ±1 K. Sensor offsets add to this: R1T reads 1 K above R2T in both readings with the backup heater off, which is offset plus rounding, not heat loss. The offset of R7T and R4T against R1T is unknown; an offset of the same size would hide or fake a 1 K gain from the tank.
- The flow sensor's accuracy is not stated in the documents read; the heat flows take 13.4 l/min as exact.
- Which sensor the unit uses as leaving water for its delta T control (R1T or R2T) is not stated in the guide.
- The guide warns that "In some special cases, the measured delta T can differ from the set value" and that the target is reached only after some operation time. Why the unit runs at 3–4 K instead of 5 K at its lowest output is not documented; a lower limit of the pump's speed or of the flow is a guess.
- The heat-pump-model note found no minimum capacity for this unit in Daikin's documents; whether 3–4 kW is its lowest output at 10 °C outdoor is not confirmed.
- No measured study comparing delta T settings at a fixed mean water temperature was found; the COP effect above is an estimate from the per-kelvin rule.

## For agents

Daikin sources (local, /home/weber/energymanager-refs/daikin/):
- Installer reference guide 4P663482-1C: p. 185–186 emitter type [2-0C], delta T by emitter, "Average emitter temperature = Leaving water temperature – (Delta T)/2"; p. 188–189 delta T definition, 35 °C / 5 K recommendation, [1-0B] 3–10 K; p. 202–203 pump limitation [9-0D]/[9-0E]; p. 204 overshoot [9-04] ("The compressor will start up again when the leaving water temperature drops below the desired leaving water temperature"); p. 216–217 piping diagram screen [8.B] with tank valve (b4) and bypass valve (b5) positions and sensors R1T–R7T; p. 241 continuous heating [F-08]; p. 252–253 minimum flow 22 l/min heating/defrost; field settings table (text lines ~16847, ~17085) for defaults of [2-0E], [9-0D], [9-0E].
- Installation manual 4P663483-1C p. 45: piping diagram 3D136151 A (plate heat exchanger n → R1T → backup heater f → R2T → M1S; M1S to supply line or tank coil; coil outlet tees into supply line upstream of R7T; M2S bypass valve on the return before flow sensor B2L and pump e; R4T after the pump). p. 19: tank valve positions on the fill drawing, 0 % = CH, 100 % = DHW.
- Data book EEDEN23 capacity tables: "valid for heated water range ΔT = 3~8°C".

Web sources:
- Uponor, "Fußbodenheizung/-kühlung – Planungshinweise", 07-2020, p. 22: design room 2–5 K (edge zone 3 K), other rooms larger; EN 1264-3 logarithmic mean excess temperature. Cooling section: design the heating case with "möglichst geringen Spreizung (σ ≤ 5 K)". https://brandportal.uponor.com/m/19769cf862d8a19a/original/Uponor-TI-planning-principles-UFHC-GER.pdf
- BINE-Themeninfo I/2013 (Wärmepumpen, with Fraunhofer ISE field data), p. 4: COP gain of 1.5–4 % per kelvin of higher evaporating or lower condensing temperature in usual operation (iced air evaporators excluded); p. 7: NTB Buchs EN 14511 tests, air/water heat pumps on average 7 % lower COP at 35/30 than at 35/25 (same flow, larger delta T better); mean heating circuit temperature is a better single figure than flow temperature. https://www.energieinstitut.at/tools/machvier/doc/BINE_WP_Effizienz_reale_Bedingungen.pdf
- OpenEnergyMonitor docs, "Basics": condensing ≈ flow + 2 K, evaporating ≈ outdoor − 6 K, practical COP ≈ 0.5 × Carnot (community rule of thumb). https://docs.openenergymonitor.org/heatpumps/basics.html

Not verified:
- EN 1264 and VDI 4645 texts (not read; Uponor's statement is the only source for 2–5 K).
- The German heat pump association (BWP) "Leitfaden Hydraulik": a consumer site (42watt) attributes 5–7 K to it; the guide itself was not found or read.
- Danish Teknologisk Institut report on light underfloor systems and heat pump efficiency (flow fluctuations): only the table of contents was seen in a search snippet.
- Daikin's pump control (minimum pump speed, which sensor the delta T control uses): not found in the documents read.

Computations: water at 35 °C, density 994 kg/m³, specific heat 4.178 kJ/(kg K), so 4.15 kJ/(l K); 13.4 l/min = 0.223 l/s, 0.93 kW per kelvin of delta T; 13.8 l/min, 0.96 kW/K. Readings (display, 1 K steps, pressure 1.6 bar both times): 1) outdoor 10 °C, R1T 37, R2T 36, R4T 33, R7T 38, R5T 45, 13.4 l/min; 2) outdoor 11 °C, R1T 37, R2T 36, R4T 33, R7T 37, R5T 45, 13.8 l/min. Ranges are ±1 K per difference. Pump power at a 5 → 3 K change: flow × 5/3; with the affinity laws on a fixed system curve, pump power up to × 4.6 (estimate, real circulators less); this unit's pump power was not found.
