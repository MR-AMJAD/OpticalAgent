"""Pareto plot as SVG, drawn from the calculated designs of a result."""
from __future__ import annotations

import html
import math

W, H, L, R, T, B = 760, 470, 84, 24, 64, 118
INK, MUTED, GRID = "#22303c", "#5b6b78", "#dfe5ea"
MARK = {"optical": ("#1f6fb2", "best optical"), "compact": ("#c2571a", "most compact"), "robust": ("#2c8a57", "most robust"), "preferred": ("#7a4bb0", "preferred"), "alternative": ("#8a7a1c", "further")}


def _ticks(lo: float, hi: float) -> list[float]:
    raw = (hi - lo) / 5
    mag = 10 ** math.floor(math.log10(raw))
    step = next(k * mag for k in (1, 2, 2.5, 5, 10) if k * mag >= raw * 0.999)
    return [step * i for i in range(math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9) + 1)]


def front_svg(result: dict, x: str | None = None, y: str | None = None) -> str:
    """All feasible designs, those of the front filled, recommendations ringed.  Default axes: the first two objectives."""
    names = [o["metric"] for o in result["objectives"]]
    x, y = x or names[0], y or names[1]
    pts = [(d["number"], d["costs"].get(x), d["costs"].get(y)) for d in result["feasible"]]
    pts = [p for p in pts if None not in p]
    on = {d["number"] for d in result["front"]}
    rated = {d["number"] for d in result["feasible"] if d["compared"]}

    def axis(v):
        lo, hi = min(v), max(v)
        pad = 0.07 * (hi - lo) or 0.05 * abs(hi) or 1.0
        return lo - pad, hi + pad
    (x0, x1), (y0, y1) = axis([p[1] for p in pts]), axis([p[2] for p in pts])
    X, Y = (lambda v: L + (v - x0) / (x1 - x0) * (W - L - R)), (lambda v: H - B - (v - y0) / (y1 - y0) * (H - T - B))

    def text(a, b, t, size=12, anchor="start", color=INK, extra=""):
        return f"<text x='{a:.1f}' y='{b:.1f}' font-size='{size}' text-anchor='{anchor}' fill='{color}'{extra}>{html.escape(t)}</text>"

    def label(n):
        m = result["metrics"][n]
        unit = f" ({m['unit']})" if m["unit"] else ""
        return n.removesuffix("_mm").removesuffix("_pct").removesuffix("_um").removesuffix("_mrad").replace("_", " ") + unit + {"low": ", lower is better", "high": ", higher is better", "zero": ", 0 is best"}[m["better"]]
    out = [text(L, 26, result["name"], 16, extra=" font-weight='600'"),
           text(L, 45, f"{len(pts)} feasible designs, {len(on)} on the front of all {len(names)} objectives. Simulation.", 12, color=MUTED)]
    for v in _ticks(x0, x1):
        out += [f"<line x1='{X(v):.1f}' y1='{T}' x2='{X(v):.1f}' y2='{H - B}' stroke='{GRID}'/>", text(X(v), H - B + 17, f"{v:.6g}", 11, "middle", MUTED)]
    for v in _ticks(y0, y1):
        out += [f"<line x1='{L}' y1='{Y(v):.1f}' x2='{W - R}' y2='{Y(v):.1f}' stroke='{GRID}'/>", text(L - 7, Y(v) + 4, f"{v:.6g}", 11, "end", MUTED)]
    out += [text((L + W - R) / 2, H - B + 37, label(x), 12, "middle"), text(0, 0, label(y), 12, "middle", extra=f" transform='translate(18 {(T + H - B) / 2:.1f}) rotate(-90)'")]
    for n, a, b in sorted(pts, key=lambda p: (p[0] in on, p[0] in rated)):
        if n not in rated:
            out.append(f"<path d='M{X(a) - 2.4:.1f} {Y(b) - 2.4:.1f}l4.8 4.8m0 -4.8l-4.8 4.8' stroke='#b9c5cf' fill='none'><title>design {n}</title></path>")
            continue
        fill = "#1f3b57' fill-opacity='0.85" if n in on else "#ffffff"
        out.append(f"<circle cx='{X(a):.1f}' cy='{Y(b):.1f}' r='{3.6 if n in on else 2.8}' fill='{fill}' stroke='{'#1f3b57' if n in on else '#9fb0bd'}'><title>design {n}</title></circle>")
    where = {n: (a, b) for n, a, b in pts}
    size: dict = {}
    for r in result["recommendations"]:
        if r["design"] in where:
            a, b = where[r["design"]]
            size[r["design"]] = size.get(r["design"], 4) + 3
            out.append(f"<circle cx='{X(a):.1f}' cy='{Y(b):.1f}' r='{size[r['design']]}' fill='none' stroke='{MARK[r['category']][0]}' stroke-width='2'/>")
    px, py = L, H - 48
    out += [f"<circle cx='{px + 5}' cy='{py - 4}' r='3.6' fill='#1f3b57'/>", text(px + 15, py, "on the front"), f"<circle cx='{px + 115}' cy='{py - 4}' r='2.8' fill='#ffffff' stroke='#9fb0bd'/>", text(px + 125, py, "feasible, dominated")]
    if len(rated) < len(result["feasible"]):
        out += [f"<path d='M{px + 262} {py - 7}l5 5m0 -5l-5 5' stroke='#9fb0bd' fill='none'/>", text(px + 275, py, "feasible, not compared: robustness not calculated")]
    py += 22
    for r in result["recommendations"]:
        if r["design"] in where:
            c, t = MARK[r["category"]]
            t = f"{t}: {r['design']}"
            out += [f"<circle cx='{px + 5}' cy='{py - 4}' r='5' fill='none' stroke='{c}' stroke-width='2'/>", text(px + 15, py, t)]
            px += 34 + 6.3 * len(t)
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {H}' width='{W}' height='{H}' role='img' aria-label='{html.escape(result['name'], quote=True)}, Pareto plot' "
            f"font-family='Segoe UI, Helvetica, Arial, sans-serif'><rect width='100%' height='100%' fill='#ffffff'/>{''.join(out)}</svg>\n")
