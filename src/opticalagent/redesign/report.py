"""Plain-text form of a redesign (the dictionary holds everything, this is the readable summary)."""
from __future__ import annotations


def _v(x):
    return "-" if x is None else str(x) if isinstance(x, bool) else f"{x:.5g}"


def _limit(q):
    lo, hi = q["min"], q["max"]
    return f"{_v(lo)} to {_v(hi)}" if lo is not None and hi is not None else f">= {_v(lo)}" if hi is None else f"<= {_v(hi)}"


def _proposal(title, p):
    out = ["", f"{title}: {p['changed_parameters']} changed parameter(s), {p['exchanged_parts']} exchanged part(s)"]
    out += [f"  {k}: {_v(c['from'])} -> {_v(c['to'])} {c['unit']}".rstrip() + f" ({c['kind']})" for k, c in p["changes"].items()]
    out.append("  requirement                          limit                  before        after")
    for q, r in zip(p["verification"]["requirements"], p["performance"]):
        name = f"{q['id']} {q['metric']}" + (f" ({q['unit']})" if q["unit"] else "")
        out.append(f"  {name:<36} {_limit(q):<20} {_v(r['before']):>10}{' ' if r['met_before'] else '!'} "
                   f"{_v(r['after']):>10}{' ' if r['met_after'] else '!'}")
    s = p["verification"]["second_monte_carlo"]
    if s:
        out.append(f"  Second Monte Carlo ({s['samples']} samples, other seed): yield {s['yield']:.4f}, "
                   f"95 % interval {s['wilson95'][0]:.4f} to {s['wilson95'][1]:.4f}")
    m = p["smallest_margin"]
    if m:
        out.append(f"  Smallest margin: {m['id']} {m['metric']}, {100 * m['margin']:.1f} %")
    out += [f"  Note: {n}" for n in p["notes"]]
    if p["unmet_preferences"]:
        out.append("  Preferences not met: " + ", ".join(p["unmet_preferences"]))
    return out


def render_text(r: dict) -> str:
    out = [f"Redesign of a {r['kind']} design: {r['status']}", r["statement"]]
    if r["diagnosis"]["failed"]:
        out.append("Failed requirements of the original design: " + ", ".join(r["diagnosis"]["failed"]))
    out += [f"Supported cause: {c['title']} ({', '.join(c['parameters'])})" for c in r["diagnosis"]["root_causes"]]
    out += [f"Conflict ({', '.join(x['requirements'])}): {x['explanation']}" for x in r["limits"]]
    if r["original_outside_bounds"]:
        out.append("The original design is outside its own bounds: " + "; ".join(r["original_outside_bounds"]))
    if r["recommended"]:
        out += _proposal("Recommended correction", r["recommended"])
    for i, p in enumerate(r["alternatives"], 1):
        out += _proposal(f"Alternative {i}", p) + [f"  Trade-off: {t}" for t in p["trade_offs"]]
    for i, p in enumerate(r["relaxed_alternatives"], 1):
        out += ["", f"Relaxed alternative {i}. {p['label']}. Your acceptance is required."] + _proposal("Design", p)[1:]
    if r["rejected_by_verification"]:
        out += ["", f"Designs that the search proposed and the final verification rejected: {len(r['rejected_by_verification'])}"]
    stages = {}
    for t in r["trace"]:
        stages[t["stage"]] = stages.get(t["stage"], 0) + 1
    out += ["", "Calculated designs: " + ", ".join(f"{k} {n}" for k, n in stages.items()) + f". Evaluations: {r['evaluations']}"]
    if r["stopped_by"]:
        out.append(f"The search was stopped by the {r['stopped_by']}.")
    return "\n".join(out + ["An exclamation mark shows a requirement that is not met. The original design is unchanged.",
                            "Assumptions:"] + ["  " + a for a in r["diagnosis"]["assumptions"]]) + "\n"
