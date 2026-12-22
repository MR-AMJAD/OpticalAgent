"""Files of docs/TUTORIAL_BEAM_EXPANDER.md: selection, Galilean and Keplerian comparison, figures and bill of materials.

  python examples/tutorial/beam_expander_tutorial.py OUT                             synthetic components, no network needed
  python examples/tutorial/beam_expander_tutorial.py OUT --catalog my_parts.json     your own component file

OUT must not exist.  With your own file the results contain your data; they are marked for local use.
"""
import argparse
from pathlib import Path

from opticalagent.components import Catalog
from opticalagent.gui.selection import figures
from opticalagent.selection import bill_of_materials, bom_csv, make_request, read_request, select, to_text
from opticalagent_core.figure import INK, MUTED, SERIES, Figure, SvgCanvas

REQUEST = "Design a 4x beam expander at 1064 nm with a 2 mm input beam and a maximum length of 300 mm."
COLOR = {"beam": SERIES[0], "lens": "#666666", "aperture": INK}


def save_svg(path, canvas):
    """A file that also shows outside a web page: XML namespace and white background."""
    head, body = canvas.result().split(">", 1)
    path.write_text(f"{head} xmlns='http://www.w3.org/2000/svg' width='{2 * canvas.w:g}'><rect width='100%' height='100%' fill='#ffffff'/>{body}\n",
                    encoding="utf-8", newline="\n")


def short(e):
    return " + ".join(e[k].split("/", 1)[1] for k in ("lens_1", "lens_2"))


def comparison(pairs):
    """Rows of the comparison; every value is taken from the result."""
    def tubes(e):
        m = e["mounting"]
        return ", ".join(t["id"].split("/", 1)[1] for t in m["compatible"]) or ("not confirmed" if m["unknown"] else "none recorded that fits")

    def tolerance(e):
        t = e["tolerances"]
        return f"{t['magnification_range'][0]:.2f} to {t['magnification_range'][1]:.2f}" if t["known"] else "not known"

    def aberration(e):
        r = e["verification"]["real_rays"]
        return f"{r['ratio']:.2f}" if r and r["traced"] else "not known"
    rows = [("lenses", short), ("rank", lambda e: str(e["rank"])), ("signed magnification", lambda e: f"{e['magnification']:+.3f}"),
            ("air gap (mm)", lambda e: f"{e['air_gap_mm']:.1f}"), ("length (mm)", lambda e: f"{e['length_mm']:.1f}"),
            ("output beam (mm)", lambda e: f"{e['beam']['output_diameter_mm']:.2f}"),
            ("output half divergence (mrad)", lambda e: f"{e['beam']['output_half_divergence_mrad']:.3f}"),
            ("internal focus (um)", lambda e: f"{e['beam']['internal_focus']['diameter_um']:.0f}" if e["beam"]["internal_focus"] else "none"),
            ("clipping, both lenses", lambda e: ("at most " if e["clipping"]["upper_limit"] else "") + f"{e['clipping']['sum']:.1e}"),
            ("edge ray / diffraction angle", aberration), ("magnification with tolerances", tolerance), ("one tube for both", tubes),
            ("ranking score", lambda e: f"{e['score']['total']:.3f}")]
    return [[name, *(f(e) for e in pairs)] for name, f in rows]


def layout(cat, e, zmax, mark):
    f = figures(cat, e)[0]
    series = [{"x": s["x"], "y": s["y"], "color": COLOR[s["role"]], "width": s.get("width", 1.8)} for s in f["series"]]
    marks = [(z, "" if t == "lens 2" else t) for z, t in f["vlines"]]
    c = SvgCanvas(560, 220)
    Figure(f"{e['configuration'].capitalize()}: {short(e)}{mark}", "z from the first surface (mm)", "height (mm)", series=series, vlines=marks,
           xlim=(-25, zmax), ylim=tuple(f["ylim"]), width=c.w, height=c.h).draw(c)
    return c


def beams(cat, pairs, zmax, mark):
    series = []
    for i, e in enumerate(pairs):
        s = figures(cat, e)[1]["series"][0]
        series.append({"name": e["configuration"].capitalize(), "x": s["x"], "y": s["y"], "color": SERIES[i], "width": 2, "dash": bool(i)})
    c = SvgCanvas(560, 260)
    Figure(f"Beam diameter along the axis{mark}", "z from the first surface (mm)", "1/e2 diameter (mm)", series=series, xlim=(-25, zmax),
           ylim=(0, 1.15 * max(max(s["y"]) for s in series)), width=c.w, height=c.h).draw(c)
    return c


def ranking(result, count, mark):
    """Weighted penalties of the first pairs as stacked bars; the segments add up to the score."""
    group, names = result["accepted"][:count], list(result["ranking"]["criteria"])
    left, row, c = 215, 22, SvgCanvas(560, 66 + 22 * min(count, len(result["accepted"])))
    c.text(8, 14, f"Ranking: weighted penalties, 0 is best{mark}", 10.5, INK, bold=True)
    x = 8
    for i, n in enumerate(names):
        c.rect(x, 26, 9, 9, SERIES[i])
        c.text(x + 13, 34, n, 8.5, MUTED)
        x += 30 + 5 * len(n)
    scale = (c.w - left - 50) / max(max(e["score"]["total"] for e in group), 1e-9)
    for j, e in enumerate(group):
        y, x = 46 + j * row, left
        c.text(left - 6, y + 11, f"{e['rank']}. {short(e)}", 8, INK, "end")
        for i, n in enumerate(names):
            w = scale * e["score"]["contributions"][n]
            if w > 0:
                c.rect(x, y, max(0.5, w - 1.5), 14, SERIES[i])
            x += w
        c.text(x + 4, y + 11, f"{e['score']['total']:.3f}", 8.5, INK)
    return c


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write the files of the beam expander tutorial.")
    ap.add_argument("out", type=Path)
    ap.add_argument("--catalog", type=Path, action="append", default=[])
    a = ap.parse_args(argv)
    if a.out.exists():
        ap.error(f"{a.out} exists already; choose a new folder")
    try:
        cat = Catalog.load(a.catalog)
    except (OSError, ValueError) as exc:
        ap.error(str(exc))
    asked = read_request(REQUEST)
    request = make_request(**asked["values"])
    request["assumptions"] = asked["assumptions"] + asked["notes"] + request["assumptions"]
    result = select(cat, request)
    if not result["accepted"]:
        print(to_text(result))
        return 1
    best = result["best_of_each_configuration"]
    pairs = [e for k in ("galilean", "keplerian") for e in result["accepted"] if e["id"] == best[k]]
    mark = " (synthetic parts)" if result["classes"] == ["synthetic"] else " (local use only)"
    a.out.mkdir(parents=True)
    zmax = max(e["length_mm"] for e in pairs) + 45
    for e in pairs:
        save_svg(a.out / f"layout_{e['configuration']}.svg", layout(cat, e, zmax, mark))
    save_svg(a.out / "beam_diameter.svg", beams(cat, pairs, zmax, mark))
    save_svg(a.out / "ranking.svg", ranking(result, 8, mark))
    (a.out / "report.txt").write_text(to_text(result), encoding="utf-8", newline="\n")
    tubes = result["accepted"][0]["mounting"]["compatible"]
    rows = bill_of_materials(result, cat, tube_id=tubes[0]["id"] if tubes else None)
    (a.out / "bill_of_materials.csv").write_text(bom_csv(result, rows), encoding="utf-8", newline="\n")
    table = comparison(pairs)
    head = ["quantity", *(e["configuration"].capitalize() for e in pairs)]
    lines = ["| " + " | ".join(r) + " |" for r in [head, ["---"] * len(head), *table]]
    (a.out / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("Components: " + result["class_note"])
    print("\n".join(lines))
    print(f"Recommended: {result['recommendation']['id']}")
    print(result["recommendation"]["why"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
