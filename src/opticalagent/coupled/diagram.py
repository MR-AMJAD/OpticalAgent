"""Section drawing of a result as SVG: parts, beam and reference planes, all taken from the calculated positions.

Both axes have the same scale.  The beam outline is the calculated 1/e^2 radius around the calculated beam centre; nothing is sketched."""
from __future__ import annotations

import html

FILL = {"tube": "#c9cdd4", "cell": "#8fa3bf", "ring": "#e2954a", "spacer": "#aab7a4", "adjuster": "#6fae8f", "stop": "#555b66", "lens": "#a9d3f5"}
NAME = {"tube": "housing", "cell": "cell", "ring": "retaining ring", "spacer": "spacer", "adjuster": "adjuster", "stop": "aperture stop", "lens": "lens"}
INK, MUTED, BEAM = "#1d232b", "#5c6673", "#d13438"
W, PAD = 1120.0, 40.0


def _text(x, y, s, size=12, anchor="start", color=INK, weight=400):
    return f"<text x='{x:.1f}' y='{y:.1f}' font-size='{size}' text-anchor='{anchor}' fill='{color}' font-weight='{weight}'>{html.escape(str(s))}</text>"


def _line(x1, y1, x2, y2, color=MUTED, width=1.0, dash=""):
    d = f" stroke-dasharray='{dash}'" if dash else ""
    return f"<line x1='{x1:.2f}' y1='{y1:.2f}' x2='{x2:.2f}' y2='{y2:.2f}' stroke='{color}' stroke-width='{width}'{d}/>"


def _poly(tag: str, points, style: str) -> str:
    where = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
    return f"<{tag} points='{where}' {style}/>"


def _dimensions(result: dict) -> list[tuple[str, float, float]]:
    """Lengths drawn below the section: (label, from z, to z)."""
    lay, out = result["layout"], []
    for p in lay["parts"]:
        if p["kind"] in ("spacer", "adjuster"):
            out.append((f"{p['kind']} {p['id']}", p["z_front_mm"], p["z_rear_mm"]))
    for a, b in zip(lay["lenses"], lay["lenses"][1:]):
        out.append((f"air gap {a['id']} to {b['id']}", a["vertices_z_mm"][-1], b["vertices_z_mm"][0]))
    v1, vn = lay["lenses"][0]["vertices_z_mm"][0], lay["lenses"][-1]["vertices_z_mm"][-1]
    out.append(("first to last vertex", v1, vn))
    o = result["optics"]
    if o and o["system"]["cardinal"]:
        c = o["system"]["cardinal"]
        f = c["rear_focus_z_mm"]
        if vn < f:
            out += [("effective focal length", c["rear_principal_z_mm"], f), ("back focal length", vn, f), ("optical track length", v1, f)]
    out.append(("mechanical envelope", lay["envelope"]["z_min_mm"], lay["envelope"]["z_max_mm"]))
    return out


def svg(result: dict) -> str:
    """The drawing, or ValueError when the parts could not be placed."""
    lay, o = result["layout"], result["optics"]
    if lay is None:
        raise ValueError("no drawing: " + result["checks"][0]["text"])
    env = lay["envelope"]
    zs = [env["z_min_mm"], env["z_max_mm"]] + ([p["z_mm"] for p in o["beam"]["profile"]] if o else [])
    z0, z1, r = min(zs), max(zs), env["diameter_mm"] / 2
    if o:
        r = max([r] + [min(abs(p["center_mm"]) + p["radius_mm"], 1.2 * r) for p in o["beam"]["profile"]])
    s = min((W - 2 * PAD) / (z1 - z0), 330.0 / (2 * r))
    left, mid = (W - s * (z1 - z0)) / 2, 96 + s * r
    X, Y = (lambda z: left + s * (z - z0)), (lambda y: mid - s * y)
    p = [_text(PAD, 28, result["name"], 17, weight=600),
         _text(PAD, 47, f"Section through the axis, equal scales. z = 0 at datum A. Status: {result['status']}. Simulation; all positions calculated.", 12, color=MUTED)]
    for part in sorted(lay["parts"], key=lambda q: q["kind"] == "lens"):
        up = [(X(z), Y(y)) for y, z in part["profile"]]
        down = [(x, 2 * mid - y) for x, y in up]
        fill = "fill='" + FILL[part["kind"]] + "' stroke-width='0.8' stroke="
        if part["kind"] == "lens":
            p.append(_poly("polygon", up + down[::-1], fill + "'#2f6fa8'"))
        else:
            p += [_poly("polygon", q, fill + f"'{INK}'") for q in (up, down)]
    if o:
        prof = o["beam"]["profile"]
        edge = [[(X(q["z_mm"]), Y(q["center_mm"] + k * q["radius_mm"])) for q in prof] for k in (1, 0, -1)]
        p.append(_poly("polygon", edge[0] + edge[2][::-1], f"fill='{BEAM}' fill-opacity='0.28' stroke='{BEAM}' stroke-width='0.8'"))
        p.append(_poly("polyline", edge[1], f"fill='none' stroke='{BEAM}' stroke-width='0.7' stroke-dasharray='5 3'"))
    p.append(_line(X(z0), mid, X(z1), mid, MUTED, 0.6, "10 3 2 3"))
    top, bottom = mid - s * r, mid + s * r
    p += [_line(X(0), top - 14, X(0), bottom + 8, INK, 1), _text(X(0), top - 18, "A", 12, "middle", weight=600)]
    marks = []
    for x in lay["lenses"]:
        marks.append((sum(x["vertices_z_mm"][::len(x["vertices_z_mm"]) - 1]) / 2, x["id"]))
    if o and o["system"]["cardinal"] and z0 <= o["system"]["cardinal"]["rear_focus_z_mm"] <= z1:
        marks.append((o["system"]["cardinal"]["rear_focus_z_mm"], "F'"))
    for z, name in marks:
        p += [_line(X(z), top - 8, X(z), top - 2), _text(X(z), top - 12, name, 12, "middle", weight=600)]
    y = bottom + 30
    for label, a, b in _dimensions(result):
        xa, xb = X(a), X(b)
        p += [_line(xa, y - 5, xa, y + 5, INK), _line(xb, y - 5, xb, y + 5, INK), _line(xa, y, xb, y, INK, 1.2)]
        t = f"{label} {b - a:.3f} mm"
        right = xb + 8 + 6.4 * len(t) < W - 8
        p.append(_text(xb + 8, y + 4, t) if right else _text(xa - 8, y + 4, t, anchor="end") if xa - 8 - 6.4 * len(t) > 8 else
                 f"<rect x='{(xa + xb) / 2 - 3.4 * len(t):.1f}' y='{y - 8:.1f}' width='{6.8 * len(t):.1f}' height='16' fill='#ffffff'/>" + _text((xa + xb) / 2, y + 4, t, anchor="middle"))
        y += 21
    x = PAD
    for k in ("lens", "tube", "cell", "spacer", "adjuster", "ring", "stop"):
        if any(q["kind"] == k for q in lay["parts"]):
            p += [f"<rect x='{x:.1f}' y='{y:.1f}' width='12' height='12' fill='{FILL[k]}' stroke='{INK}' stroke-width='0.5'/>", _text(x + 17, y + 10, NAME[k])]
            x += 34 + 6.6 * len(NAME[k])
    if o:
        p += [f"<rect x='{x:.1f}' y='{y:.1f}' width='12' height='12' fill='{BEAM}' fill-opacity='0.35'/>", _text(x + 17, y + 10, "beam, 1/e\u00b2 diameter")]
    h = y + 26
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W:g} {h:.0f}' width='{W:g}' height='{h:.0f}' role='img' "
            f"aria-label='{html.escape(result['name'], quote=True)}' font-family='Segoe UI, Helvetica, Arial, sans-serif'>"
            f"<rect width='100%' height='100%' fill='#ffffff'/>{''.join(p)}</svg>\n")
