"""Write an HTML report of a house model fit: diagram, parameters, plausibility, heat balance.

Runs on the development machine after fit_two_zone.py, in the same environment:

    python report.py DATA/out

reads DATA/out.npz and DATA/out.png and writes DATA/out.html. The report shows when the
heating was off (the house empty), like the data: keep it outside the repository and do
not publish it. Rerun it after each refit, to compare fits side by side.

The construction estimates and conversions below use typical material values and the
assumptions in ASSUMED; they are for judging plausibility, not inputs to the fit.
"""
import base64
import datetime as dt
import html
import os
import sys
from zoneinfo import ZoneInfo

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fit_two_zone as model  # noqa: E402

TZ = ZoneInfo("Europe/Berlin")
STEP_H = model.STEP_H
AIR = 0.335  # Wh/(m³ K), volumetric heat capacity of air (1.2 kg/m³ × 1.005 kJ/(kg K))
ASSUMED = {
    "air_volume_m3": (250, "heated air volume: 103 m² heated floor × about 2.4 m (upper floor partly under the roof)"),
    "ceiling_m2": (88, "two 15 cm concrete ceilings, 8 × 11 m (design calculation)"),
    "pumice_outer_m2": (160, "inner shell of the outer walls, 196 m² minus about 36 m² of windows and doors"),
    "pumice_outer_m": (0.175, "thickness of the pumice inner shell"),
    "pumice_inner_m2": (100, "inner walls"),
    "pumice_inner_m": (0.115, "thickness of the inner walls"),
    "pumice_density": (900, "kg/m³, concrete-bonded pumice block"),
}
DESIGN_UA = 0.19      # kW/K, conduction only (design calculation)
DESIGN_LOAD = 5.48    # kW at −10 °C outside, 20 °C inside (design calculation)


def a(key):
    return ASSUMED[key][0]


def construction_estimates():
    """kWh/K and kW/K from typical material values: (value, how)."""
    ceilings = 2 * a("ceiling_m2") * 0.15 * 2400 * 0.88 / 3600
    pumice = (a("pumice_outer_m2") * a("pumice_outer_m") + a("pumice_inner_m2") * a("pumice_inner_m")) \
        * a("pumice_density") * 1.0 / 3600
    screed = 103 * 0.05 * 2000 * 1.0 / 3600
    # ceiling between the floors, per m²: surfaces 0.2, covering 0.05, screed 0.036, rockwool 1 cm 0.29,
    # concrete 0.065 (m² K/W)
    ceiling_u = 1 / (0.2 + 0.05 + 0.036 + 0.29 + 0.065)
    return {
        "mass": (ceilings + pumice + screed,
                 f"concrete ceilings {ceilings:.1f} + pumice walls {pumice:.1f} + screed {screed:.1f} kWh/K"),
        "ceiling_g": (ceiling_u * a("ceiling_m2") / 1000,
                      f"conduction through the ceiling, U about {ceiling_u:.1f} W/(m² K) over {a('ceiling_m2')} m²"),
    }


def svg_diagram(p, fx):
    """The model as a thermal network, with the parameters at the links."""
    ua_l, ua_u = p["UA"] * model.UA_SHARE_L, p["UA"] * (1 - model.UA_SHARE_L)
    ua_b = p["UA"] * model.UA_SHARE_BASEMENT
    m3h = lambda g: g * 1000 / AIR
    node = lambda x, y, w, h, title, sub, fill: (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="#444"/>'
        f'<text x="{x + w / 2}" y="{y + 22}" text-anchor="middle" font-weight="600">{title}</text>'
        f'<text x="{x + w / 2}" y="{y + 40}" text-anchor="middle" font-size="12">{sub}</text>')
    line = lambda x1, y1, x2, y2, label, lx, ly, dash="": (
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#444" stroke-width="2" {dash}/>'
        f'<text x="{lx}" y="{ly}" font-size="12">{label}</text>')
    arrow = lambda x1, y1, x2, y2, label, lx, ly, color: (
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="3" marker-end="url(#ah)"/>'
        f'<text x="{lx}" y="{ly}" font-size="12" fill="{color}">{label}</text>')
    blue, green = "#1f5fa8", "#2a7a2a"
    share_u = 1 - model.SHARE_L
    parts = [
        '<svg viewBox="0 0 800 500" xmlns="http://www.w3.org/2000/svg" font-family="sans-serif" font-size="14">',
        '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
        '<path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>',
        node(20, 40, 140, 410, "Outdoors", "Open-Meteo, hourly", "#e8f1fb"),
        # each floor: room with its mass, and beside it the top layer the heat goes into
        node(300, 70, 200, 60, "Upper room + mass", f"C = {p['C_u']:.1f} kWh/K", "#fdf3e1"),
        node(600, 70, 180, 60, "Upper top layer", f"{fx['C_s']} kWh/K (fixed)", "#fbe3d6"),
        node(300, 270, 200, 60, "Ground room + mass", f"C = {p['C_l']:.1f} kWh/K", "#fdf3e1"),
        node(600, 270, 180, 60, "Ground top layer", f"{fx['C_s']} kWh/K (fixed)", "#fbe3d6"),
        node(300, 410, 200, 50, "Basement", "not a node of its own", "#eeeeee"),
        node(620, 170, 140, 60, "Heat pump", f"COP {fx['ETA']} × Carnot", "#e3f4e3"),
        arrow(690, 170, 690, 133, f"{share_u:.0%} of the heat", 700, 158, green),
        arrow(690, 230, 690, 267, f"{model.SHARE_L:.0%}", 700, 255, green),
        line(500, 100, 600, 100, f"{fx['G_s']} kW/K", 515, 92),
        line(500, 300, 600, 300, f"{fx['G_s']} kW/K", 515, 292),
        f'<text x="515" y="116" font-size="11">(fixed)</text><text x="515" y="316" font-size="11">(fixed)</text>',
        line(440, 130, 440, 270, f"between floors {p['G_lu']:.2f} kW/K", 450, 205),
        line(160, 118, 300, 118, f"conduction {ua_u:.3f} kW/K", 168, 112),
        f'<text x="168" y="140" font-size="11">walls, roof</text>',
        line(160, 318, 300, 318, f"conduction {ua_l - ua_b:.3f} kW/K", 168, 312),
        f'<text x="168" y="340" font-size="11">walls</text>',
        # the draught air's path
        arrow(160, 440, 298, 440, "draught air in", 168, 432, blue),
        f'<text x="168" y="478" font-size="11" fill="{blue}">{p["m0"]:.3f} + {p["m1"]:.4f} × wind (m/s) kW/K</text>'
        f'<text x="168" y="492" font-size="11" fill="{blue}">≈ {m3h(p["m0"]):.0f} m³/h at no wind,'
        f' {m3h(p["m0"] + p["m1"] * 5):.0f} m³/h at 5 m/s</text>',
        arrow(340, 410, 340, 333, "", 0, 0, blue),
        arrow(340, 270, 340, 133, "", 0, 0, blue),
        arrow(300, 84, 162, 84, "warm air out", 168, 78, blue),
        f'<text x="510" y="432" font-size="11">basement ceiling {ua_b:.3f} kW/K:</text>'
        f'<text x="510" y="446" font-size="11">its loss warms the incoming air</text>',
        # thermometers
        f'<text x="352" y="150" font-size="12">◉ corridor thermometer: room air</text>',
        f'<text x="352" y="352" font-size="12">◉ dining thermometer: {p["w"] * 100:.0f} % top layer,'
        f' {100 - p["w"] * 100:.0f} % room</text>',
        '</svg>',
    ]
    return "".join(parts)


def balance(d, p, fx, train):
    """Mean heat flows in kW over the period `train` (a mask), from the model's states."""
    st = d["states"]
    ts_l, tr_l, ts_u, tr_u = (st[:, i] for i in range(4))
    to, lw = d["outdoor"], d["leaving_water"]
    t_hot = lw + 5 + 273.15
    cop = fx["ETA"] * t_hot / np.maximum(t_hot - (to - 5 + 273.15), 10)
    heat = cop * d["space_heating"]
    ua_l, ua_u = p["UA"] * model.UA_SHARE_L, p["UA"] * (1 - model.UA_SHARE_L)
    ua_b = p["UA"] * model.UA_SHARE_BASEMENT
    m = p["m0"] + p["m1"] * d["wind"]
    flows = {
        "in: heat pump (space heating)": heat,
        "in: household electricity": d["household"],
        "in: people": np.full_like(heat, fx["PEOPLE"]),
        "in: sun": p["g"] * d["pv"],
        "out: conduction, walls and roof": (ua_l - ua_b) * (tr_l - to) + ua_u * (tr_u - to),
        "out: basement ceiling and draught air": np.maximum(ua_b, m) * (tr_l - to) + m * (tr_u - tr_l),
    }
    stored = (p["C_l"] * (tr_l[train][-1] - tr_l[train][0]) + p["C_u"] * (tr_u[train][-1] - tr_u[train][0])
              + fx["C_s"] * (ts_l[train][-1] - ts_l[train][0] + ts_u[train][-1] - ts_u[train][0]))
    hours = train.sum() * STEP_H
    rows = {k: float(v[train].mean()) for k, v in flows.items()}
    rows["stored in the house (change over the period)"] = stored / hours
    w = d["space_heating"][train] > 0.05
    # how far the ground floor's top layer runs above its room while space heating runs
    excess = float(np.mean((ts_l - tr_l)[train][w])) if w.any() else float("nan")
    return rows, cop[train][w], excess


def main(base):
    d = dict(np.load(base + ".npz", allow_pickle=False))
    p = dict(zip(d["param_names"].tolist(), d["param_values"].tolist()))
    fx = dict(zip(d["fixed_names"].tolist(), d["fixed_values"].tolist()))
    est = construction_estimates()
    when = [dt.datetime.fromtimestamp(x, TZ) for x in d["t"]]
    train = d["train"]
    fit_end = str(d["fit_end"])
    first_room = next(i for i in range(len(when)) if not np.isnan(d["Y"][i, 1]))
    # the fitted period proper: from the first room temperature, without the burn-in
    fitted = train & (np.arange(len(when)) >= first_room)
    rows, cop_run, excess = balance(d, p, fx, fitted)

    def rmse(j, m):
        ok = m & ~np.isnan(d["Y"][:, j])
        return float(np.sqrt(np.mean((d["pred"][ok, j] - d["Y"][ok, j]) ** 2))) if ok.any() else float("nan")

    ua_b = p["UA"] * model.UA_SHARE_BASEMENT
    total_c = p["C_l"] + p["C_u"] + 2 * fx["C_s"]
    wind_mean = float(d["wind"][fitted].mean())
    m_mean = p["m0"] + p["m1"] * wind_mean
    m_5 = p["m0"] + p["m1"] * 5
    loss_mean = p["UA"] + max(m_mean - ua_b, 0)
    stair = max(p["G_lu"] - est["ceiling_g"][0], 0)
    ach = m_mean * 1000 / AIR / a("air_volume_m3")
    ach_text = "below" if ach < 0.5 else "within" if ach <= 1 else "above"
    load = (p["UA"] + max(p["m0"] + p["m1"] * 3 - ua_b, 0)) * 30

    fixed_rows = [
        ("Top layer, per floor", f"{fx['C_s']} kWh/K", "1.5 cm terrazzo or tile adhesive over half of 103 m²,"
         " pipes milled into the top of the screed (construction, as the owner describes it)"),
        ("Top layer to room, per floor", f"{fx['G_s']} kW/K", "about 6 W/(m² K) through the covering over half"
         " of 103 m²; parquet 0.15 m² K/W in the dining room (heating design)"),
        ("COP", f"{fx['ETA']} × Carnot", "space-heating COP 3.3 in November 2026 from the unit's panel,"
         " scaled with leaving water and outdoor temperature (condenser +5 K, evaporator −5 K)"),
        ("People", f"{fx['PEOPLE']} kW", "estimate, averaged over the day"),
        ("Household electricity", "all of it heat", "appliances and lights end up as heat inside"),
        ("Split of conduction", f"{model.UA_SHARE_L:.0%} ground floor (of which basement ceiling"
         f" {model.UA_SHARE_BASEMENT:.0%}), {1 - model.UA_SHARE_L:.0%} upper floor",
         "design calculation: walls by storey height, roof upstairs, basement ceiling downstairs"),
        ("Heat to each floor", f"{model.SHARE_L:.0%} ground", "heated floor area per floor (heating design)"),
    ]
    # the comparison column is computed from the numbers; the judgement is the reader's
    fitted_rows = [
        ("Heat store, both floors", f"{p['C_l']:.1f} + {p['C_u']:.1f} kWh/K",
         f"house cools by 1 K for every {total_c:.0f} kWh it lacks; time constant"
         f" {total_c / loss_mean / 24:.1f} days", f"{est['mass'][0]:.0f} kWh/K: {est['mass'][1]}",
         f"{total_c / est['mass'][0]:.2f} × the estimate"),
        ("Conduction outdoors", f"{p['UA']:.3f} kW/K",
         f"design heat load at −10 °C: {load:.1f} kW (wind 3 m/s)",
         f"{DESIGN_UA} kW/K; design load {DESIGN_LOAD} kW",
         f"{p['UA'] / DESIGN_UA:.2f} × the design's conduction; load {load / DESIGN_LOAD:.2f} × the design's"),
        ("Draught air", f"{p['m0']:.3f} + {p['m1']:.4f} × wind kW/K",
         f"{m_mean * 1000 / AIR:.0f} m³/h at the mean wind {wind_mean:.1f} m/s ({ach:.2f} air changes per"
         f" hour), {m_5 * 1000 / AIR:.0f} m³/h at 5 m/s ({m_5 * 1000 / AIR / a('air_volume_m3'):.2f} per hour)",
         "a draughty house: often 0.5–1 air changes per hour (typical, not measured here)",
         f"{ach_text} that range. While the draught is below the basement ceiling's loss"
         f" ({ua_b:.3f} kW/K), it costs the model little, so the data hardly see it"),
        ("Between the floors", f"{p['G_lu']:.2f} kW/K",
         f"ceiling at most {est['ceiling_g'][0]:.2f} kW/K; the rest, at least {stair:.2f} kW/K, would be"
         f" {stair * 1000 / AIR:.0f} m³/h of air exchanged through the stairwell",
         est["ceiling_g"][1] + " (gross footprint, so an upper bound)",
         f"{p['G_lu'] / est['ceiling_g'][0]:.1f} × the ceiling alone"),
        ("Solar gain", f"{p['g']:.3f} kW per kW of PV",
         f"{p['g'] * 3:.2f} kW into the house at 3 kW of PV", "no estimate", "–"),
        ("Dining thermometer", f"{p['w'] * 100:.0f} % top layer",
         f"reads {p['w'] * excess:.1f} K above the room's air while the floor heats (the ground floor's top"
         f" layer runs {excess:.1f} K above the room then, in the model)",
         "placed to see the floor's radiation", "–"),
    ]

    def table(head, body):
        th = "".join(f"<th>{html.escape(h)}</th>" for h in head)
        trs = "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in r) + "</tr>" for r in body)
        return f"<table><tr>{th}</tr>{trs}</table>"

    # gains positive; losses and heat going into storage negative; they should sum to about zero
    signed = {k: (v if k.startswith("in") else -v) for k, v in rows.items()}
    bal_rows = [(k, f"{v:+.2f} kW") for k, v in signed.items()]
    residual = sum(signed.values())
    png = base64.b64encode(open(base + ".png", "rb").read()).decode()
    if fit_end == "all":
        period_text = f"Fitted from {when[first_room]:%d %b} to {when[-1]:%d %b %H:%M}, all data; no free run"
    else:
        last = dt.datetime.fromisoformat(fit_end) - dt.timedelta(days=1)
        period_text = (f"Fitted from {when[first_room]:%d %b} up to and including {last:%d %b}, then run on"
                       f" the inputs alone until {when[-1]:%d %b %H:%M}")
    free_run = (lambda j: "–") if fit_end == "all" else (lambda j: f"{rmse(j, ~train):.2f} K")
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>House model fit, {html.escape(fit_end)}</title>
<style>body{{font-family:sans-serif;max-width:1000px;margin:2em auto;line-height:1.45;color:#222}}
table{{border-collapse:collapse;margin:1em 0;font-size:14px}}td,th{{border:1px solid #ccc;padding:4px 8px;vertical-align:top}}
th{{background:#f3f3f3;text-align:left}}h2{{margin-top:2em}}.note{{color:#666;font-size:13px}}</style></head><body>
<h1>House model fit</h1>
<p>Two zones, one per floor. {html.escape(period_text)}.
The model runs from {when[0]:%d %b} on the inputs alone, so that the house's mass starts the fitted period
in a state the weather before it left. Private: the plot shows when the heating was off.</p>
{table(("Thermometer", "RMSE while fitted", "RMSE in the free run"),
       [("Dining room (ground floor)", f"{rmse(0, train):.2f} K", free_run(0)),
        ("Upper corridor", f"{rmse(1, train):.2f} K", free_run(1))])}
<h2>The model</h2>{svg_diagram(p, fx)}
<p class="note">Air enters through the basement, takes up the basement ceiling's loss, is warmed on the
ground floor, rises and leaves upstairs. In the model, the basement ceiling and the incoming air lose
max(basement ceiling, draught) together.</p>
<h2>Fixed values and where they come from</h2>
{table(("Quantity", "Value", "Source"), fixed_rows)}
<h2>Fitted values, and are they plausible?</h2>
{table(("Quantity", "Fitted", "In tangible terms", "Expected", "Comparison"), fitted_rows)}
<p class="note">Assumed for the conversions (not fitted, not measured): {html.escape('; '.join(f'{v[1]}: {v[0]}' for v in ASSUMED.values()))}.
Air: {AIR} Wh/(m³ K). Concrete 2400 kg/m³ and 0.88 kJ/(kg K); pumice 1.0 kJ/(kg K); screed 5 cm, 2000 kg/m³.
The basement ceiling counts fully in the mass, though only its upper side faces heated rooms.</p>
<h2>Heat balance over the fitted period (without the burn-in)</h2>
{table(("Flow", "Mean"), bal_rows + [("rest (numerical)", f"{residual:+.2f} kW")])}
<p>COP while space heating ran: median {np.median(cop_run):.2f}, 10–90 % range
{np.percentile(cop_run, 10):.2f}–{np.percentile(cop_run, 90):.2f}.</p>
<h2>Measured and modelled</h2><img src="data:image/png;base64,{png}" style="width:100%">
<p class="note">Generated {dt.datetime.now(TZ):%Y-%m-%d %H:%M} by tools/house_model/report.py from
{html.escape(os.path.basename(base))}.npz. Method and caveats: design/research/house-model-first-look.md.</p>
</body></html>"""
    open(base + ".html", "w").write(page)
    print("wrote", base + ".html")


if __name__ == "__main__":
    main(sys.argv[1])
