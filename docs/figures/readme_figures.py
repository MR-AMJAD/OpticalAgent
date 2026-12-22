"""Workflow figure of the README, calculated with the installed package.   python docs/figures/readme_figures.py   (needs matplotlib)

One request goes through the whole program.  The faults of step 3 are put in on purpose; everything after them is calculated.
"""
import textwrap
from pathlib import Path

from opticalagent.components import Catalog
from opticalagent.gui.selection import figures
from opticalagent.redesign import redesign, replay
from opticalagent.selection import bill_of_materials, make_request, read_request, select
from opticalagent_core import gaussian as g
from style import BAD, GOOD, INK, LINE, MUTED, PANEL, SERIES, figure, plt, save

OUT = Path(__file__).resolve().parents[1] / "images"
ACCENT = "#338ced"
REQUEST = "Design a 4x beam expander at 1064 nm with a 2 mm input beam and a maximum length of 300 mm."
NAMES = {"magnification": "magnification", "defocus_waves": "defocus (waves)", "divergence_mrad": "divergence (mrad)",
         "clip_loss_max": "clipping loss", "length_mm": "length (mm)"}


def calculate():
    catalog, asked = Catalog.load(), read_request(REQUEST)
    result = select(catalog, make_request(**asked["values"]))
    pair = result["accepted"][0]
    f1, f2 = (f["efl_mm"] for f in pair["focal_lengths"])
    case = {"kind": "expander",
            "design": {"wavelength_nm": 1064.0, "input_diameter_mm": 2.0, "f1_mm": f1, "f2_mm": f2,
                       "spacing_mm": pair["thin_lens_spacing_mm"] + 6.0, "ca1_mm": 21.6, "ca2_mm": 11.4},      # the two faults
            "adjustable": {"spacing_mm": {"min": 100.0, "max": 250.0}, "ca2_mm": {"values": [11.4, 15.0, 21.6]}},
            "requirements": [{"id": "R1", "metric": "magnification", "min": 3.8, "max": 4.2}, {"id": "R2", "metric": "defocus_waves", "max": 0.25},
                             {"id": "R3", "metric": "divergence_mrad", "max": 0.11}, {"id": "R4", "metric": "clip_loss_max", "max": 0.001},
                             {"id": "R5", "metric": "length_mm", "max": 300.0}]}
    return catalog, asked, result, pair, case, redesign(case)


def card(fig, spec, number, title):
    """Background, number and title of one step; returns an empty axes in card coordinates 0 to 1."""
    ax = fig.add_subplot(spec)
    ax.set(xlim=(0, 1), ylim=(0, 1), xticks=[], yticks=[])
    for s in ax.spines.values():
        s.set_visible(True)
    ax.text(0.045, 0.93, str(number), fontsize=15, fontweight="bold", color=ACCENT, va="top")
    ax.text(0.125, 0.915, title, fontsize=11, fontweight="bold", va="top")
    return ax


def inner(ax, x, y, w, h, **labels):
    a = ax.inset_axes((x, y, w, h))
    a.set(**labels)
    return a


def table(ax, rows, y, step, columns):
    for row in rows:
        for (x, align), cell in zip(columns, row):
            text, color = cell if isinstance(cell, tuple) else (cell, INK)
            ax.text(x, y, text, ha=align, va="center", fontsize=9, color=color)
        y -= step


def value(v):
    return f"{v:.2g}" if abs(v) < 0.1 else f"{v:.3g}"


def far_beam(design, distances):
    lam = g.nm_to_mm(design["wavelength_nm"])
    q = g.lens(g.q_at_waist(design["input_diameter_mm"] / 2, lam), design["f1_mm"])
    q = g.lens(g.propagate(q, design["spacing_mm"]), design["f2_mm"])
    return [2 * g.radius(g.propagate(q, 1000.0 * d), lam) for d in distances]


def workflow():
    catalog, asked, result, pair, case, fixed = calculate()
    best, before = fixed["recommended"], fixed["diagnosis"]
    again = replay(fixed)
    if not (fixed["status"] == "corrected" and best["verification"]["ok"] and pair["verification"]["verdict"] == "verified" and again["identical"]):
        raise SystemExit("the example no longer gives a verified correction")
    fig = figure(6.9, "From a sentence to a verified optical design",
                 "One request through the whole program, with synthetic catalogue parts. The two faults of step 3 are put in on purpose", ACCENT)
    grid = fig.add_gridspec(2, 3, left=0.02, right=0.98, top=0.875, bottom=0.025, wspace=0.045, hspace=0.06)

    ax = card(fig, grid[0, 0], 1, "Requirement")
    ax.text(0.05, 0.77, textwrap.fill(f"“{REQUEST}”", 43), va="top", fontsize=10, style="italic", linespacing=1.4)
    v = asked["values"]
    table(ax, [(("magnification", MUTED), f"{v['magnification']:g}x"), (("wavelength", MUTED), f"{v['wavelength_nm']:g} nm"),
               (("input beam, 1/e²", MUTED), f"{v['input_diameter_mm']:g} mm"), (("maximum length", MUTED), f"{v['max_length_mm']:g} mm")],
          0.40, 0.095, ((0.05, "left"), (0.95, "right")))

    ax = card(fig, grid[0, 1], 2, "Component selection")
    a, f = inner(ax, 0.05, 0.37, 0.90, 0.42), figures(catalog, pair)[0]
    for s in f["series"]:
        a.plot(s["x"], s["y"], color={"beam": BAD, "lens": "#8cc7ff", "aperture": MUTED}[s["role"]], lw=1.8)
    a.set(ylim=(-15, 15), xlim=(-22, 190))
    a.axis("off")
    names = [pair[k].split("/")[-1] for k in ("lens_1", "lens_2")]
    n = result["counts"]
    ax.text(0.05, 0.32, f"{names[0]}  +  {names[1]}", fontsize=9, fontweight="bold", va="center")
    ax.text(0.05, 0.205, f"best of {n['accepted']} valid pairs out of {n['pairs']}", fontsize=9, color=MUTED, va="center")
    ax.text(0.05, 0.105, f"M {pair['magnification']:+.2f}, length {pair['length_mm']:.1f} mm, clipping {pair['clipping']['sum']:.1e}", fontsize=9, color=MUTED, va="center")

    ax = card(fig, grid[0, 2], 3, "Diagnosis of a faulty build")
    limits = {q["id"]: (f"≤ {q['max']:g}" if "min" not in q else f"{q['min']:g} to {q['max']:g}") for q in case["requirements"]}
    after = {q["id"]: q for q in best["verification"]["requirements"]}
    rows = [((NAMES[q["metric"]], MUTED), (limits[q["id"]], MUTED), value(before["metrics"][q["metric"]]),
             ("✗ fails", BAD) if q["id"] in before["failed"] else ("✓ met", INK)) for q in case["requirements"]]
    table(ax, rows, 0.755, 0.082, ((0.05, "left"), (0.60, "right"), (0.76, "right"), (0.95, "right")))
    y = 0.305
    ax.text(0.05, y, "Causes found by recalculation", fontsize=9, color=MUTED, va="center")
    for c in before["findings"]["supported_root_causes"]:
        y -= 0.095
        ax.text(0.05, y, "• " + c["title"], fontsize=9, va="center")

    ax = card(fig, grid[1, 0], 4, "Automatic correction")
    a = inner(ax, 0.13, 0.46, 0.80, 0.33, xlim=(0, 10), xlabel="distance behind lens 2 (m)")
    a.set_ylabel("beam (mm)")
    d = [i / 5 for i in range(51)]
    for design, color, label in ((case["design"], SERIES[1], "faulty"), (best["design"], SERIES[0], "corrected")):
        y = far_beam(design, d)
        a.plot(d, y, color=color)
        a.text(0.4 if label == "corrected" else 3.4, 8.7 if label == "corrected" else 2.6, label, ha="left" if label == "corrected" else "right", fontsize=9)
    a.set(ylim=(0, 11.5), yticks=[0, 5, 10])
    a.grid()
    old, new = case["design"], best["design"]
    table(ax, [(("lens spacing", MUTED), f"{old['spacing_mm']:g} → {new['spacing_mm']:g} mm"),
               (("clear aperture, lens 2", MUTED), f"{old['ca2_mm']:g} → {new['ca2_mm']:g} mm")], 0.185, 0.095, ((0.05, "left"), (0.95, "right")))

    ax = card(fig, grid[1, 1], 5, "Verification")
    rows = [((NAMES[q["metric"]], MUTED), (limits[q["id"]], MUTED), value(after[q["id"]]["value"]),
             ("✓ met", GOOD) if after[q["id"]]["met"] else ("✗ fails", BAD)) for q in case["requirements"]]
    table(ax, rows, 0.755, 0.082, ((0.05, "left"), (0.60, "right"), (0.76, "right"), (0.95, "right")))
    comps = pair["verification"]["comparisons"]
    ax.text(0.05, 0.27, textwrap.fill("Correction: new calculation, not taken from the search.", 50), fontsize=9, color=MUTED, va="center")
    ax.text(0.05, 0.13, f"Selected pair: {sum(c['ok'] for c in comps)} of {len(comps)} quantities confirmed\nby a separate surface-by-surface calculation.",
            fontsize=9, color=MUTED, va="center", linespacing=1.4)

    ax = card(fig, grid[1, 2], 6, "Report")
    ax.text(0.05, 0.765, "Bill of materials", fontsize=9, color=MUTED, va="center")
    parts = bill_of_materials(result, catalog, tube_id=pair["mounting"]["compatible"][0]["id"])
    table(ax, [((r["role"], MUTED), r["part_number"]) for r in parts], 0.675, 0.085, ((0.05, "left"), (0.95, "right")))
    ax.plot([0.05, 0.95], [0.43, 0.43], color=LINE, lw=1)
    table(ax, [(("assumptions listed", MUTED), str(len(result["assumptions"]) + len(asked["assumptions"]))), (("result digest", MUTED), fixed["result_sha256"][:12] + "…"),
               (("replay of the correction", MUTED), ("✓ identical", GOOD))], 0.36, 0.09, ((0.05, "left"), (0.95, "right")))
    save(fig, OUT / "workflow.png")


if __name__ == "__main__":
    workflow()
