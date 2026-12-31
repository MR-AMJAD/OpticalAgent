"""Charts of an alignment result as SVG, and the curves as CSV.  Every mark is a number of the result; details appear when the pointer rests on it."""
from __future__ import annotations

import csv
import io
import math

from ..robust.plot import GRID, INK, MUTED, _bar, _line, _svg, _text

BLUE, ORANGE, GREEN = "#1f6fb2", "#c2571a", "#2c8a57"


def _panel(x, y, w, h, series, target, title, unit, log=False, low=0.0, label=None) -> list[str]:
    """One plot of yield against a level.  series: (name, colour, levels, points with yield and bounds).  The line at the target is dashed."""
    xs = sorted({v for _, _, a, _ in series for v in a})
    if log:
        first = min(v for v in xs if v > 0)
        f = lambda v: math.log10(v if v > 0 else first / 2)                                                   # noqa: E731
    else:
        f = float
    a, b = f(xs[0]), f(xs[-1])
    X = lambda v: x + (f(v) - a) / (b - a) * w                                                               # noqa: E731
    Y = lambda v: y + h - (max(v, low) - low) / (1 - low) * h                                                # noqa: E731
    out = [_text(x, y - 14, title, 12.5, extra=" font-weight='600'")]
    ticks = [low + (1 - low) * i / 4 for i in range(5)]
    for t in ticks:
        out += [_line(x, Y(t), x + w, Y(t)), _text(x - 7, Y(t) + 4, f"{100 * t:g}", 10.5, "end", MUTED)]
    last = -math.inf
    for v in xs:
        half = 3.1 * len(f"{v:g}") + 3                                       # labels never touch each other
        if X(v) - half >= last:
            out.append(_text(X(v), y + h + 15, f"{v:g}", 10.5, "middle", MUTED))
            last = X(v) + half
    out += [_text(x + w / 2, y + h + 31, unit, 11, "middle", MUTED), _line(x, Y(target), x + w, Y(target), INK, 1.1, " stroke-dasharray='5 4'")]
    for name, color, levels, pts in series:
        out.append(f"<path d='M" + "L".join(f"{X(v):.1f} {Y(p['yield']):.1f}" for v, p in zip(levels, pts)) + f"' fill='none' stroke='{color}' stroke-width='2' stroke-linejoin='round'/>")
        for v, p in zip(levels, pts):
            out += [_line(X(v), Y(p["lower_bound"]), X(v), Y(p["upper_bound"]), color, 1.4) if "upper_bound" in p else "",
                    f"<circle cx='{X(v):.1f}' cy='{Y(p['yield']):.1f}' r='4' fill='{color}' stroke='#ffffff' stroke-width='1.5'><title>{name}: {v:g} {unit}, {100 * p['yield']:.2f} %"
                    + (f" ({p['passed']} of {p['samples']})" if "passed" in p else "") + "</title></circle>"]
    return out


def _legend(x, y, rows) -> list[str]:
    out = []
    for name, color in rows:
        out += [_line(x, y - 4, x + 20, y - 4, color, 2), f"<circle cx='{x + 10}' cy='{y - 4}' r='4' fill='{color}'/>", _text(x + 27, y, name, 12)]
        x += 44 + 6.6 * len(name)
    return out


def accuracy_svg(r: dict) -> str:
    """Yield against the lateral accuracy, for three meanings of the word."""
    s, k = r["sweeps"], (("lateral_resolution", "only the resolution changes", GREEN), ("lateral_grade", "all errors of the adjuster grow together", BLUE), ("lateral_accuracy", "final setting error alone (3 sigma per axis), no procedure", ORANGE))
    series = [(t, c, s[n]["levels"], s[n]["points"]) for n, t, c in k]
    body = [_text(24, 28, "Which lateral accuracy does the expander need?", 16, extra=" font-weight='600'"),
            _text(24, 48, f"Design {r['design']}. Simulated yield in %, invented adjusters and instruments, assumed tolerances. Bounds: see the table.", 12, color=MUTED)]
    for i, (_, t, c) in enumerate(k):
        body += _legend(24, 74 + 19 * i, [(t, c)])
    body += _panel(64, 150, 680, 270, series, r["required_yield"], "", "um, logarithmic scale", True)
    body.append(_text(66, 150 + 270 * (1 - r["required_yield"]) + 15, f"required {100 * r['required_yield']:g} %", 11))
    return _svg(780, 470, r["name"] + ", yield against accuracy", body)


def sweeps_svg(r: dict) -> str:
    """One small plot for every property of the hardware."""
    names = ("lateral_backlash", "lateral_repeatability", "lateral_lock_shift", "pointing_reference", "pointing_noise", "coupling", "axial_resolution", "axial_backlash", "curvature_bias", "lateral_travel", "axial_travel")
    body = [_text(24, 28, "One property at a time, everything else as stated", 16, extra=" font-weight='600'"),
            _text(24, 48, f"Design {r['design']}. Simulated yield in %; the dashed line is the required {100 * r['required_yield']:g} %. Simulation with invented hardware.", 12, color=MUTED)]
    for i, n in enumerate(names):
        s, x, y = r["sweeps"][n], 56 + 300 * (i % 3), 100 + 205 * (i // 3)
        title = {"pointing_reference": "Pointing error of the reference axis", "lateral_lock_shift": "Shift when locked, lateral", "curvature_bias": "Constant wavefront sensor error"}.get(n, s["title"])
        body += _panel(x, y, 230, 120, [(s["title"], BLUE, s["levels"], s["points"])], r["required_yield"], title, s["unit"])
    return _svg(920, 100 + 205 * 4 - 20, r["name"] + ", hardware properties", body)


def conditions_svg(r: dict) -> str:
    """Yield of the verified conditions, with the upper bound marked as such."""
    rows = [(k, t, c) for k, t, c in (("nothing adjusted", "nothing adjusted", MUTED), ("ideal, axial only", "ideal, axial only", MUTED), ("practical, axial only", "practical, axial only", BLUE), ("ideal compensation", "ideal compensation (upper bound)", MUTED),
                                      ("practical alignment", "practical alignment (prediction)", BLUE), ("reference, practical", "fixed cell, practical", ORANGE)) if k in r["verified"]]
    left, right, top, step = 250, 700, 84, 36
    X = lambda v: left + v * (right - left)                                                                  # noqa: E731
    h = top + step * len(rows) + 40
    out = [_text(24, 28, "Upper bound and prediction", 16, extra=" font-weight='600'"), _text(24, 48, f"{r['verified'][rows[0][0]]['samples']} new simulated assemblies each. Invented hardware, assumed tolerances.", 12, color=MUTED)]
    for i in range(6):
        out += [_line(X(i / 5), top - 8, X(i / 5), h - 34), _text(X(i / 5), h - 16, f"{20 * i} %", 11, "middle", MUTED)]
    for i, (k, t, c) in enumerate(rows):
        v, y = r["verified"][k], top + step * i
        out += [_text(left - 10, y + 13, t, 12, "end"), _bar(X(0), y, X(v["yield"]) - X(0), 18, c, f"{t}: {v['passed']} of {v['samples']}"), _text(X(v["yield"]) + 8, y + 13, f"{100 * v['yield']:.2f} %", 12)]
    t = r["required_yield"]
    out += [_line(X(t), top - 8, X(t), h - 34, INK, 1.1, " stroke-dasharray='5 4'"), _text(X(t), top - 13, f"required {100 * t:g} %", 11, "middle")]
    return _svg(790, h, r["name"] + ", conditions", out)


def designs_svg(r: dict) -> str:
    """Practical yield of the design and of the best alternative with fixed cells, against the grade of the adjuster."""
    t, d, f = r["designs"]["by_grade"], str(r["design"]), str(r["reference_design"])
    g = [x["lateral_grade_um"] for x in t]
    body = [_text(24, 28, "When does the sideways adjustment stop paying off?", 16, extra=" font-weight='600'"), _text(24, 48, "Simulated yield in % against the grade of the lateral adjuster (resolution; its other errors grow with it).", 12, color=MUTED)]
    body += _legend(24, 76, [(f"design {d}, second cell adjustable", BLUE), (f"design {f}, fixed cells", ORANGE)])
    body += _panel(64, 120, 660, 230, [(f"design {d}", BLUE, g, [x["verified"][d] for x in t]), (f"design {f}", ORANGE, g, [x["verified"][f] for x in t])], r["required_yield"], "", "um")
    return _svg(760, 400, r["name"] + ", designs", body)


def charts(r: dict) -> dict:
    out = {"accuracy.svg": accuracy_svg(r), "properties.svg": sweeps_svg(r), "conditions.svg": conditions_svg(r)}
    return out | ({"designs.svg": designs_svg(r)} if r["reference_design"] else {})


def curves_csv(r: dict) -> str:
    """All curves as a table."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["curve", "unit", "level", "pointing_limit_mrad", "passed", "samples", "yield", "lower_bound_95", "upper_bound_95", "lateral_error_median_mm", "lateral_error_95_percentile_mm", "classification", "classified_by"])
    for n, s in r["sweeps"].items():
        c = s["classification"]
        for v, p, state, source in zip(s["levels"], s["points"], c["states"], c["source"]):
            q = p["lateral_error_mm"]["quantiles"]
            w.writerow([n, s["unit"], v, "", p["passed"], p["samples"], p["yield"], f"{p['lower_bound']:.6f}", f"{p['upper_bound']:.6f}", f"{q['0.5']:.6f}", f"{q['0.95']:.6f}", state, source])
    for x in r["pointing_limits"]:
        for v, k, y, lo, state in zip(x["levels"], x["passed"], x["yield"], x["lower_bound"], x["classification"]["states"]):
            w.writerow(["lateral_grade", "um", v, x["pointing_limit_mrad"], k, x["samples"], y, f"{lo:.6f}", "", "", "", state, "curve"])
    return out.getvalue()


__all__ = ["accuracy_svg", "charts", "conditions_svg", "curves_csv", "designs_svg", "sweeps_svg"]
