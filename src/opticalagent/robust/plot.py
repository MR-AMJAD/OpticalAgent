"""Charts of a robust result as SVG.  Every mark is a number of the result; details appear when the pointer rests on a mark."""
from __future__ import annotations

import html
import math

INK, MUTED, GRID, LOSS = "#22303c", "#5b6b78", "#dfe5ea", "#f6ece8"
COLOR = {"nominal": "#1f6fb2", "baseline": "#c2571a", "robust": "#2c8a57", "robust_fixed": "#7a4bb0"}
SHORT = {"nominal": "nominal only", "baseline": "simple baseline", "robust": "robust", "robust_fixed": "robust, no lateral adjustment"}
CONDITION = {"as_assembled": "not adjusted", "axial": "axial adjustment", "adjusted": "all adjustments"}


def _text(x, y, t, size=12, anchor="start", color=INK, extra=""):
    return f"<text x='{x:.1f}' y='{y:.1f}' font-size='{size}' text-anchor='{anchor}' fill='{color}'{extra}>{html.escape(t)}</text>"


def _line(x1, y1, x2, y2, color=GRID, width=1.0, extra=""):
    return f"<line x1='{x1:.1f}' y1='{y1:.1f}' x2='{x2:.1f}' y2='{y2:.1f}' stroke='{color}' stroke-width='{width}'{extra}/>"


def _bar(x, y, w, h, color, title):
    """Horizontal bar from the base line at ``x``, with a round far end."""
    r = min(4.0, abs(w))
    s = 1 if w >= 0 else -1
    return (f"<path d='M{x:.1f} {y:.1f}h{w - s * r:.1f}q{s * r:.1f} 0 {s * r:.1f} {min(r, h / 2):.1f}v{h - 2 * min(r, h / 2):.1f}q0 {min(r, h / 2):.1f} {-s * r:.1f} {min(r, h / 2):.1f}h{-(w - s * r):.1f}z' "
            f"fill='{color}'><title>{html.escape(title)}</title></path>")


def _svg(w, h, name, body):
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {w} {h}' width='{w}' height='{h}' role='img' aria-label='{html.escape(name, quote=True)}' "
            f"font-family='Segoe UI, Helvetica, Arial, sans-serif'><rect width='100%' height='100%' fill='#ffffff'/>{''.join(body)}</svg>\n")


def _methods(result: dict) -> list[tuple[str, str]]:
    return [(k, str(m["design"])) for k, m in result["methods"].items() if m["design"] is not None]


def yield_svg(result: dict) -> str:
    """Yield of every method in the three conditions; the thin line is the 95 % interval, the dashed line the required yield."""
    rows, left, right, top, step = _methods(result), 330, 740, 78, 78
    X = lambda v: left + v * (right - left)                                                                      # noqa: E731
    h = top + step * len(rows) + 46
    out = [_text(24, 28, result["name"], 16, extra=" font-weight='600'"), _text(24, 48, "Passing fraction of new simulated assemblies. Simulation with assumed tolerances.", 12, color=MUTED)]
    for i in range(6):
        out += [_line(X(i / 5), top - 8, X(i / 5), h - 40), _text(X(i / 5), h - 22, f"{20 * i} %", 11, "middle", MUTED)]
    for n, (k, d) in enumerate(rows):
        y, c = top + n * step, result["verified"][d]["conditions"]
        out += [_text(24, y + 20, SHORT[k], 13, extra=" font-weight='600'"), _text(24, y + 37, f"design {d}, {result['designs'][d]['metrics']['envelope_length_mm']:g} mm long", 11, color=MUTED)]
        for j, (name, t) in enumerate(CONDITION.items()):
            r, yy = c[name], y + 20 * j
            lo, hi = r["wilson95"]
            tip = f"{SHORT[k]}, {t}: {r['passed']} of {r['samples']}, 95 % interval {100 * lo:.2f} to {100 * hi:.2f} %"
            out += [f"<g opacity='{1 if name == 'adjusted' else 0.45}'>{_bar(X(0), yy, X(r['yield']) - X(0), 14, COLOR[k], tip)}</g>", _line(X(lo), yy + 7, X(hi), yy + 7, INK, 2),
                    _text(X(0) - 8, yy + 11, t, 11, "end", MUTED), _text(max(X(hi), X(r["yield"])) + 8, yy + 11, f"{100 * r['yield']:.1f} %", 11)]
    t = result["acceptance"]["min_yield"]
    out += [_line(X(t), top - 8, X(t), h - 40, INK, 1.2, " stroke-dasharray='5 4'"), _text(X(t), top - 13, f"required {100 * t:g} %", 11, "middle")]
    return _svg(820, h, result["name"] + ", yield", out)


def margin_svg(result: dict) -> str:
    """Distribution of the smallest relative margin of every assembly, one panel for every method on the same axis."""
    rows, left, right, top, step = _methods(result), 210, 740, 76, 96
    hist = {d: result["verified"][d]["conditions"]["adjusted"]["smallest_relative_margin"]["histogram"] for _, d in rows}
    known = [q for q in hist.values() if q]
    lo, hi = min(q["edges"][0] for q in known), max(q["edges"][-1] for q in known)
    hi = hi if hi > 0 else -0.05 * lo
    X, h = (lambda v: left + (min(max(v, lo), hi) - lo) / (hi - lo) * (right - left)), top + step * len(rows) + 58
    out = [_text(24, 28, "Smallest margin of every simulated assembly", 16, extra=" font-weight='600'"), _text(24, 48, result["name"] + ". All adjustments made. Left of 0 a limit is violated. Own height scale in every panel.", 12, color=MUTED),
           f"<rect x='{left}' y='{top - 6}' width='{max(0.0, X(0) - left):.1f}' height='{h - top - 46}' fill='{LOSS}'/>"]
    raw = (hi - lo) / 6
    mag = 10 ** math.floor(math.log10(raw))
    tick = next(k * mag for k in (1, 2, 2.5, 5, 10) if k * mag >= raw * 0.999)
    for i in range(math.ceil(lo / tick - 1e-9), math.floor(hi / tick + 1e-9) + 1):
        out += [_line(X(i * tick), top - 6, X(i * tick), h - 52), _text(X(i * tick), h - 36, f"{i * tick:.4g}", 11, "middle", MUTED)]
    for n, (k, d) in enumerate(rows):
        base, q, r = top + n * step + 74, hist[d], result["verified"][d]["conditions"]["adjusted"]
        out += [_text(24, base - 34, SHORT[k], 13, extra=" font-weight='600'"), _text(24, base - 17, f"{100 * r['yield']:.1f} % pass", 12, color=MUTED), _line(left, base, right, base, MUTED)]
        if q:
            e, c = q["edges"], q["counts"]
            if q["below"]:
                out.append(_text(left + 6, base - 56, f"{100 * q['below'] / r['samples']:.1f} % lie further left", 11, color=MUTED))
            for a, b, m in zip(e, e[1:], c):
                if m:
                    y = 52 * m / max(c)
                    out.append(f"<rect x='{X(a):.2f}' y='{base - y:.2f}' width='{max(0.6, X(b) - X(a) - 0.6):.2f}' height='{y:.2f}' fill='{COLOR[k]}'><title>{m} assemblies between {a:.3g} and {b:.3g}</title></rect>")
    out += [_line(X(0), top - 6, X(0), h - 52, INK, 1.4), _text((left + right) / 2, h - 14, "smallest margin divided by its limit (or per mm)", 12, "middle")]
    return _svg(780, h, result["name"] + ", margins", out)


def sensitivity_svg(result: dict, method: str = "nominal", count: int = 8) -> str:
    """Yield gained when one variation is removed, for the design of one method."""
    d = str(result["methods"][method]["design"])
    s = result["sensitivity"][d]
    rows, left, right, top = s["without_one_variation"][:count], 250, 690, 74
    hi = max(0.01, *(r["interval95"][1] for r in rows))
    lo = min(0.0, *(r["interval95"][0] for r in rows))
    X, h = (lambda v: left + (v - lo) / (hi - lo) * (right - left)), top + 28 * len(rows) + 48
    out = [_text(24, 28, f"What costs yield: {SHORT[method]}, design {d}", 16, extra=" font-weight='600'"),
           _text(24, 48, f"Change of the yield of {100 * s['yield']:.1f} % when one variation is removed, {s['samples']} assemblies, same random numbers.", 12, color=MUTED)]
    for i, r in enumerate(rows):
        y, (a, b) = top + 28 * i, r["interval95"]
        out += [_text(left - 34, y + 13, r["variation"], 12, "end"), _bar(X(0), y, X(r["difference"]) - X(0), 16, COLOR[method], f"{r['variation']}: {100 * r['difference']:+.1f} points, 95 % interval {100 * a:+.1f} to {100 * b:+.1f}"),
                _line(X(a), y + 8, X(b), y + 8, INK, 2), _text(X(max(b, 0.0)) + 8, y + 13, f"{100 * r['difference']:+.1f}", 12)]
    out += [_line(X(0), top - 6, X(0), h - 40, MUTED), _text((left + right) / 2, h - 16, "percentage points; the thin line is the 95 % interval", 12, "middle", MUTED)]
    return _svg(780, h, result["name"] + ", sensitivity", out)
