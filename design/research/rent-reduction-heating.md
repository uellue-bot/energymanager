# Rent reduction when rooms stay too cold

Question: how do German courts grant rent reduction (Mietminderung, § 536 BGB) when the heating fails or the rooms stay too cold, as a function of room temperature, time of day and duration? The answer prices discomfort in the optimizer's plan (requirements S3, first version: an assumed rent of 1500 € a month times a reduction share).

Provenance: a source search by a sub-agent on 2026-12-09; every page below was accessed on that date. Labels: **text** = the decision text was read on an official court portal; **reproduced text** = the decision text was read as reproduced on a law firm's or publisher's site, not checked against an official copy; **secondary** = only a headnote, excerpt or table entry by a tenant association, a consumer magazine or a legal publisher, which names the decision; **unverified** = mentioned somewhere, neither text nor a reliable summary found. Figures were extracted by a summarising fetch tool. Spot-checked by the main agent against the NRWE texts on the same day: AG Bonn 206 C 18/19 (16–17 °C at night, threshold 22 °C with an infant, 10 %), AG Köln 201 C 481/10 (20 % January–February, 10 % March–April), AG Neuss 94 C 3252/15 (18 °C at night, "annähernd 70%"); all as stated. The other figures have not been re-checked. Not reviewed by a person. Not legal advice.

## For people

What courts treat as owed, when the lease says nothing else:

| What | Figure | Basis |
|---|---|---|
| Living rooms, 6–23 h | at least 20 °C | AG Neuss 2016, AG Schöneberg 2015 (text), both following LG Berlin 1998 (secondary) |
| Bathroom and toilet, 6–23 h | at least 21 °C | same |
| All rooms, 23–6 h | at least 18 °C | AG Köln 2016 (reproduced text), AG Neuss, AG Schöneberg |
| Night, lenient view | 16–17 °C from about 24 to 6 h, if the day temperature is back within 30–60 min | AG Bonn 2021 (text) |
| Comfort range used by some courts | 20–22 °C main rooms, 18–20 °C side rooms | AG Köln 2012, AG Bonn 2021 (text) |
| Heating period | 1 October to 30 April (AG Köln 2016, AG Schöneberg); 1 October to 1 April (AG Neuss) | |

Reduction shares granted (share of the monthly rent, for the months the defect lasted):

| Shortfall | Share | Source |
|---|---|---|
| Rooms reach 18–19 °C | 5 % | LG Berlin 2012 (secondary) |
| Rooms reach at most 20 °C where 22 °C was owed (infant), November | 10 % | AG Bonn 2021 (text) |
| Rooms reach about 19–20 °C, no room control: Jan–Feb / Mar–Apr / Oct | 20 % / 10 % / 5 % | AG Köln 2012 (text) |
| Rooms reach 16–18 °C | 20 % (headnote: "lower limit"), 30 % | AG Köln 1976, AG Görlitz 1997 (secondary) |
| Repeated short outages over a heating period | 20 % accepted, more refused | AG Bonn 2020 (text) |
| Storage heaters partly dead, 16–18 °C reachable, heating periods | 25 % | AG Bergheim 2011 (text) |
| Gas boiler keeps switching off (heating and hot water), winter / summer | 15 % / 10 % | LG Düsseldorf 2008 (text) |
| No heating at all, winter months | 50 % | LG Bonn 1981, AG Düsseldorf 2024 (text) |
| No heating and no hot water: Oct / Nov, Mar / Dec–Feb | 20 % / 30 % / 50 % | AG Mitte 2022 (secondary) |
| No heating and no hot water, whole month | about 45 % for a part month, "nearly 70 %" for a full month | AG Neuss 2016 (text) |
| No heating, winter | 70 % of the net rent | LG Berlin 2002 (secondary) |
| System unsafe and not run, Dec–Jun, scaled by the month's share of heating degree days | 80 % (Dec), 85 % (Jan), 40 % (Apr), 20 % (May) | AG Dortmund 2013 (text) |
| No heating, Sep–Feb | 100 % | LG Berlin 1992 (secondary) |

Duration and short interruptions:

- **The reduction applies by law for the time of the defect**; the tenant need not claim it (§ 536 (1) BGB; BGH 2005: "die Minderung automatisch eintritt"). It is computed on the gross rent, including heating and service charges (BGH 2005).
- **An insignificant defect is ignored** (§ 536 (1) sentence 3). For heating, one court set this as a rule of thumb: 0–4 days of outage in a month are insignificant, 5–9 days 5 %, 10–14 days 10 %, 15–19 days 15 %, 20 and more 20 % (LG Saarbrücken 2018, a shop, not a home; reproduced text). Brief outages of a few hours are called acceptable by consumer guides, without a named decision.
- **Most courts set a share per month**, often scaled by season (AG Köln 2012, AG Mitte 2022, AG Dortmund 2013, LG Düsseldorf 2008). Daily proration appears too: AG Neuss deducted 10 € per calendar day for heating and 10 € for hot water; AG Bonn prorated another defect over 19 of 28 days.
- No decision found prices a shortfall per hour, or by time of day beyond the day and night minimums.

What this means for the optimizer (options, not a decision): at 1500 € a month, 1 % of the rent is 0.21 € a day or 0.021 € an hour (1500 × 12 / 8760 = 2.05 € an hour for the whole rent).

| Share | € per hour | € per day |
|---|---|---|
| 5 % | 0.10 | 2.5 |
| 10 % | 0.21 | 4.9 |
| 20 % | 0.41 | 9.9 |
| 30 % | 0.62 | 14.8 |
| 50 % | 1.03 | 24.7 |
| 70 % | 1.44 | 34.5 |

- **Option A, shortfall below the owner's band.** Read the court figures as "kelvin below what is owed" and apply them to the owner's lower edge, 18.5 °C instead of 20 °C: up to about 2 K below → 5–10 %; about 2–4 K below → 20–30 %; heating off long enough for rooms to fall further → 50 %, up to 70 % in midwinter. As a smooth curve: roughly 5 % per kelvin for the first 2 K, then steeper.
- **Option B, the courts' absolute temperatures.** Cost below 20 °C by day. This prices the owner's normal state (18.5–21 °C is comfortable for them), so it does not fit the house.
- **Night.** Courts accept 2 K less from 23 to 6 h (some 3–4 K from 24 to 6 h if the day level returns within an hour). Option: lower the threshold by 2 K at night.
- **Season.** Courts scale by month, largely because colder months make rooms colder. The hourly room temperature already carries that, so an extra seasonal factor would count it twice.
- **Short shortfalls.** Courts ignore brief, chance outages. A free allowance would invite the plan to use it every day; the plan's off windows are deliberate. Option: no allowance, or one small enough not to matter (e.g. within the 0.2 °C that S3 counts as "good enough" for the room temperature).
- For scale: the too-warm cost in S3 reaches 5 € for a full day at 23 °C, 2 K above the band. A 10 % share for 2 K below costs 4.9 € a day, so the two sides would be about symmetric.

## Caveats

- **The analogy is loose.** Rent reduction compensates a tenant for lost use of a home, set by the judge's estimate for the case at hand. It is not a tariff, and the shares are monthly lump sums for a condition that lasted weeks or months. Prorating them per hour below a band is our modelling choice; no court does it.
- **Owed temperatures are measured differently.** Courts mean the air temperature reachable in the middle of the room with valves fully open (AG Schöneberg, AG Neuss). The owner's band is read from one thermometer and, with floor heating, is closer to an operative temperature (requirements 2.11).
- **Most cases combine defects** (heating with hot water, draughty windows, building works); the heating share is not always separable.
- **Net or gross.** LG Berlin 2002 granted 70 % of the net rent; the BGH sets the gross rent as the base. Whether the assumed 1500 € is gross or net changes a share's meaning by the size of the service charges.
- **Secondary figures differ in places.** test.de gives AG Bonn 206 C 18/19 as of 16.01.2021, the court portal as of 26.01.2021; AG Neuss cites an AG Görlitz decision of 15.05.1997 (3 C 1347/96), test.de one of 03.11.1997 (1 C 1320/96). Possibly two decisions; not resolved.
- The search found only free sources. Commentaries (Schmidt-Futterer, Blank/Börstinghaus) and databases (juris, beck-online) were not accessible.

## For agents

All URLs accessed 2026-12-09.

### Statute

- § 536 BGB, [gesetze-im-internet.de](https://www.gesetze-im-internet.de/bgb/__536.html), **text**. Sentence 1: if a defect removes the property's fitness for the contractual use, the tenant owes no rent for that time. Sentence 2: "Für die Zeit, während der die Tauglichkeit gemindert ist, hat er nur eine angemessen herabgesetzte Miete zu entrichten." Sentence 3: "Eine unerhebliche Minderung der Tauglichkeit bleibt außer Betracht."

### BGH

- BGH, judgment of 06.04.2005, XII ZR 225/03 (commercial lease), [lexetius.com](https://lexetius.com/2005,661), **reproduced text**. Headnote: "Bemessungsgrundlage der Minderung nach § 536 BGB ist die Bruttomiete (Mietzins einschließlich aller Nebenkosten)." "Dabei ist unerheblich, ob die Nebenkosten als Pauschale oder Vorauszahlung geschuldet werden." Rn. 26: "… daß die Minderung automatisch eintritt …".
- BGH, judgment of 20.07.2005, VIII ZR 347/04 (residential lease), **secondary** ([Berliner Mieterverein](https://www.berliner-mieterverein.de/recht/bgh/minderung-von-der-warmmiete-minderung-und-kaution-bgh0547/), [IWW](https://www.iww.de/mk/archiv/minderung-bemessungsgrundlage-ist-die-bruttomiete-f17508)): adopts the gross rent as the base for homes. The BGH's own PDF was not reachable (connection reset).

### Decision texts on the NRW court portal (nrwe.justiz.nrw.de), **text**

- AG Neuss, judgment of 02.12.2016, 94 C 3252/15, [NRWE](https://nrwe.justiz.nrw.de/lgs/duesseldorf/ag_neuss/j2016/94_C_3252_15_Urteil_20161202.html).
  - Rn. 47: with no rule in the lease, from 1 October to 1 April, "eine Temperatur von mindestens 20°C in den Wohnräumen und mindestens 21°C in Bädern und Toiletten" reachable from 6 to 23 h with valves fully open, and "in der Zeit von 23:00 Uhr bis 6:00 Uhr in allen Räumen mindestens Raumtemperaturen von 18°C" (citing AG Schöneberg 104 C 85/15 and LG Berlin 64 S 266/97).
  - Rn. 47: on total failure, temperatures need not be shown ("Bei einem Totalausfall der Heizung und Warmwasserversorgung sind Ausführungen über die Höhe der erreichbaren Raumtemperaturen nicht erforderlich", citing BGH NJW-RR 2004, 1450).
  - Rn. 47, 49: October 2015, "kalendertäglich 10,00 €" each for heating and hot water, "mithin in Höhe von ca. 45% der Bruttomiete" (gross rent 840 €). The court kept the full deduction although heating ran on 12 days of the month, because the shut-off was deliberate. November 2015: 10 € a day each, 290 € each. Rn. 49: "Eine Mietminderung von annähernd 70% der Monatsmiete" for a whole month without heat and hot water matches "den zuerkannten Minderungsquoten in vergleichbaren Fällen", citing AG Görlitz 15.05.1997, 3 C 1347/96, WuM 1998, 315; LG Berlin 29.07.2002, 61 S 37/02; LG Berlin 10.01.1992, 64 S 291/91; LG Hamburg 15.05.1975, 7 O 80/74, WuM 1976, 10; LG Berlin 20.10.1992, 65 S 70/92, WuM 1993, 185 (no percentage per case given).
  - No minimum duration stated.
- AG Köln, judgment of 13.04.2012, 201 C 481/10, [NRWE](https://nrwe.justiz.nrw.de/ag_koeln/j2012/201_C_481_10_Urteil_20120413.html).
  - Para. 29: comfort temperature "20-22 Grad in den Haupträumen und 18-20 Grad in den Nebenräumen". Expert measured 19 °C at 7–8 °C outside; an average of 20 °C not reachable; no room-by-room control.
  - Para. 31–34: heating 20 % in January and February (citing AG Köln WuM 1978, 189), 10 % in March and April, none May–September, 5 % for the whole of October although the reduction ended on 17 October, none in November and December (heating repaired or the tenants refused the works). Plus 3 % for a bathroom defect.
- AG Bonn, judgment of 26.01.2021, 206 C 18/19, [NRWE](https://nrwe.justiz.nrw.de/lgs/bonn/ag_bonn/j2021/206_C_18_19_Urteil_20210126.html).
  - Rn. 57: comfort temperature "in den hauptsächlich benutzten Räumen 20–22 °Celsius", side rooms 18–20 °C; "Zur Nachtzeit (etwa zwischen 24 Uhr und 6 Uhr) kann diese Temperatur auf etwa 16–17 Grad abgesenkt werden", provided the day temperature is reached again within about 30 to 60 minutes. For the reduction, fault does not matter.
  - Rn. 58: with an infant in the flat, the threshold is at least 22 °C. Logs from 28 October to 8 December 2018: living rooms never above 20 °C. Rn. 53, 64: 10 % for November 2018, temperatures in part only "knapp unter der Behaglichkeitsschwelle". Reduction only from the first notice of the defect (Rn. 56).
  - Rn. 43: a water damage prorated over 19 days of a 28-day February.
- AG Bonn, judgment of 23.06.2020, 206 C 233/19, [NRWE](https://nrwe.justiz.nrw.de/lgs/bonn/ag_bonn/j2020/206_C_233_19_Urteil_20200623.html). Heating disrupted October 2015 to April 2016 during replacement works, with single short outages (e.g. two in December). Para. 54: the landlord's credit equals 20 % over the heating period; more refused, since individual short outages "mag im Winter lästig sein und zu einer Minderung berechtigen" but do not justify more. The tenant had not shown over which period and to what extent the heating failed. Whole months, no daily proration.
- AG Dortmund, judgment of 19.11.2013, 425 C 5019/12, [NRWE](https://nrwe.justiz.nrw.de/lgs/dortmund/ag_dortmund/j2013/425_C_5019_12_Urteil_20131119.html). Corroded, leaking radiators; the tenant need not run an unsafe system. Rn. 37: 80 % for December 2011, taken from the parties' position. Rn. 38–40: other months scaled with the heating-degree-day table of DIN 4713: January 85 %, February 75 %, March 65 %, April 40 %, May 20 %, June 10 %. The text does not state the conversion; it fits half the per-mille share for December to May (our reading). No temperatures established.
- LG Bonn, judgment of 02.11.1981, 6 S 396/81, [NRWE](https://nrwe.justiz.nrw.de/lgs/bonn/lg_bonn/j1981/6_S_396_81urteil19811102.html). Heating unusable from November 1980 after failed repairs; a reduction of "(mindestens) 50 %" for the winter months, as the use of the rooms was "ganz erheblich beeinträchtigt". No temperatures.
- AG Düsseldorf, judgment of 16.10.2024, 46 C 163/24, [NRWE](https://nrwe.justiz.nrw.de/lgs/duesseldorf/ag_duesseldorf/j2024/46_C_163_24_Urteil_20241016.html). Flat cut off from the central heating; offered infrared panels rejected as unsuitable. Rn. 21: 50 % of the gross rent; the lack of any heating is a defect "unabhängig von den konkret gemessenen Temperaturen"; the flat serves to store things, but one cannot stay in it for long in autumn and winter. Tenor: 50 % from 1 December 2023 to 31 March 2024, then each year 1 October to 31 March until remedied. No case law cited.
- LG Düsseldorf, judgment of 10.12.2008, 23 S 259/07, [NRWE](https://nrwe.justiz.nrw.de/lgs/duesseldorf/lg_duesseldorf/j2008/23_S_259_07urteil20081210.html). Gas boiler for heating and hot water regularly switched off (draught problem). 15 % for October–December 2005 and September 2006–May 2007; 10 % in summer, "da während der Sommermonate in der Regel nicht geheizt werden muss". Whole months. One period's total is inconsistent in the text.
- AG Bergheim, judgment of 24.11.2011, 26 C 526/09, [NRWE](https://nrwe.justiz.nrw.de/lgs/koeln/ag_bergheim/j2011/26_C_526_09_Urteil_20111124.html). Night storage heaters partly unconnected or with broken thermostats; even by the landlord's account 16–18 °C reachable. Rn. 19, 24: 25 % for the heating periods (October to April), the tenants had asked for 50 %. Rn. 25: counted in whole months.

### Decision texts reproduced elsewhere, **reproduced text**

- AG Köln, judgment of 05.07.2016, 205 C 36/16, [mietrechtsiegen.de](https://www.mietrechtsiegen.de/mietwohnung-beheizungspflicht-naechtliche-mindesttemperatur-von-18-grad/). Landlord ordered to keep "in den Nachtstunden zwischen 23:00 Uhr und 06:00 Uhr morgens eine Raumtemperatur von mindestens 18 Grad" in the heating period 1.10.–30.04. Measured 16–17 °C in the morning; 16 °C at night (landlord's own figure) "nicht ausreichend". No reduction share stated. Summary also at [test.de](https://www.test.de/Wohnungstemperatur-Auch-nachts-muessen-18-Grad-moeglich-sein-5250739-0/).
- AG Schöneberg (Berlin), judgment of 26.08.2015, 104 C 85/15, [mietrechtsiegen.de](https://www.mietrechtsiegen.de/mietminderung-bei-fahrstuhlausfall-und-undichten-fenstern/). Owed: from 6 to 23 h "mindestens 20° C in den Wohnräumen und mindestens 21° C in Bädern und Toiletten", from 23 to 6 h at least 18 °C, 1 October to 30 April, measured mid-room with valves open. The tenant's claimed 5 % (living room) and 10 % (bathroom) were refused: his own logs showed 20 °C and more, the period was unclear, late evidence was excluded.
- LG Saarbrücken, judgment of 24.02.2018, 6 O 103/14 (shop premises), [mietrechtsiegen.de](https://www.mietrechtsiegen.de/mietminderung-bei-heizungsmaengeln-bei-gewerberaummietvertrag/). 20 °C as the lowest limit; "Bei einer Tageanzahl von 0-4 stuft das Gericht den Mangel als unerheblich i.S.d. § 536 Abs. 1 S. 3 BGB ein", "bei 5-9 Tagen sind 5% Minderung angemessen; bei 10-14 Tagen 10%, bei 15-19 Tagen 15% und bei mehr als 20 Tagen 20%". The table of days per month is not reproduced. The page writes "ZPO" once where BGB is meant.

### Secondary only

- LG Berlin, judgment of 26.05.1998, 64 S 266/97 (NZM 1999, 1039), [dejure.org](https://dejure.org/dienste/vernetzung/rechtsprechung?Text=NZM+1999%2C+1039): no text; known through the courts above, which cite it for 20 °C / 21 °C from 6 to 23 h and 18 °C at night.
- LG Berlin, judgment of 08.06.2012, 63 S 423/11, [dejure.org](https://dejure.org/dienste/vernetzung/rechtsprechung?Gericht=LG+Berlin&Datum=08.06.2012&Aktenzeichen=63+S+423%2F11) (publisher's headnote: "Minderung von 5 % bei Beheizung auf 18° oder 19 °C"); test.de lists 5 % for "regular room temperature only 19 °C". Summaries conflict on 18 or 19 °C.
- AG Köln, judgment of 06.12.1976, 152 C 1249/74 (WuM 1978, 189), [dejure.org](https://dejure.org/dienste/vernetzung/rechtsprechung?Text=WuM+1978,+189): headnotes "Raumtemperatur von lediglich 16-18 °C" and "20 Prozent Mietminderung sind die Untergrenze bei mangelhafter Beheizbarkeit der Wohnung". Cited by AG Köln 201 C 481/10.
- LG Berlin, judgment of 07.07.1992, 63 S 142/92, [dejure.org](https://dejure.org/dienste/vernetzung/rechtsprechung?Gericht=LG+Berlin&Datum=07.07.1992&Aktenzeichen=63+S+142%2F92): 18 °C after a heating failure justifies a reduction; no share stated there (one search summary attributed 5 % to it, likely confused with 63 S 423/11).
- LG Berlin, judgment of 29.07.2002, 61 S 37/02, [Berliner Mieterverein](https://www.berliner-mieterverein.de/recht/mieturteile/02480a/) (headnotes and excerpts): "Der Ausfall der Heizungsanlage in der Wohnung berechtigt den Mieter zu einer Mietzinsminderung von 70 % der Nettokaltmiete." October 1999 to April 2000, until heating was restored in May 2000; the tenant used gas heaters. 10 % afterwards for unfinished repairs.
- AG Mitte (Berlin), judgment of 16.05.2022, 20 C 318/21, [Berliner MieterGemeinschaft](https://bmgev.de/mietrecht/urteile/minderungsquoten-bei-ausfall-von-heizung-und-warmwasser): total failure of heating and hot water, 20 % in October, 30 % in November and March, 50 % in December to February (2020/21). A search snippet gave 15.05.2022; the page says 16.05.2022.
- test.de, "Heizungsausfall: Ihre Rechte als Mieter" ([test.de](https://www.test.de/Wenn-die-Heizung-streikt-Was-Mieter-verlangen-duerfen-5107121-0/)), table, each entry names the decision; not checked further:
  - LG Berlin 20.10.1992, 65 S 70/92: total failure September–February, 100 %.
  - LG Berlin 10.01.1992, 64 S 291/91: total failure November–February, 75 %.
  - LG Berlin 18.08.2002, 67 T 70/02: failure in heating months, 70 %.
  - LG Berlin 25.01.1991, 64 S 273/90: failure in March and April except kitchen, 50 %.
  - AG Görlitz 03.11.1997, 1 C 1320/96: at most 16–18 °C, 30 %.
  - AG Frankfurt am Main 07.10.2011, 33 C 588/11-76: failure over Christmas, repeated within nine days, 25 %.
  - AG Spandau 19.06.1981, 3 C 209/81: total failure in October, 20 %.
  - LG Hannover 19.12.1979, 11 S 296/79: bedroom unheatable after a burst pipe, 20 %.
  - LG Hamburg 05.03.2009, 307 S 130/08: temperature not adjustable, 10 %.
  - The page also has a reader-comment reply by the magazine: outages of a few hours occur even with well-maintained systems and must be accepted; no decision named.

### Unverified

- LG Hamburg, 15.05.1975, 7 O 80/74 (WuM 1976, 10): 100 % for a winter failure according to ratgeber pages found by search; AG Neuss cites it without a share.
- LG Wuppertal, 04.04.2012, 16 S 46/10: cited for 18 °C at night (AG Köln 205 C 36/16); one source calls it a settlement. Not found on NRWE.
- A decision "3 U 10/07" (court unclear) quoted on a Q&A site: short outages on single days without inside and outside temperatures are a minor defect.
- Haufe, "Mietminderung bei Heizungsproblemen" ([haufe.de](https://www.haufe.de/immobilien/verwaltung/gruende-fuer-eine-mietminderung/mietminderung-bei-heizungsproblemen_258_528614.html)), per the search summary: an outage of a few hours is a trivial defect under § 536 (1) sentence 3; no decision named; page not opened.
- AG Potsdam 23 C 236/10: ratgeber pages attribute the day and night temperatures to it or mix it with LG Berlin 64 S 266/97.
- BGH NJW 2011, 514 (cited by AG Dortmund and LG Saarbrücken for reductions per month of a recurring defect) and BGH NJW-RR 2004, 1450 (cited by AG Neuss): file numbers not identified, texts not read.

### Count

- Decision texts read: 12 (9 on NRWE; 3 reproduced on a law firm's site) plus BGH XII ZR 225/03 reproduced on lexetius.
- Secondary only: 16 (BGH VIII ZR 347/04; LG Berlin 64 S 266/97, 63 S 423/11, 63 S 142/92, 61 S 37/02; AG Köln 152 C 1249/74; AG Mitte 20 C 318/21; the 9 test.de table entries listed).
- Unverified: 6 items above.
