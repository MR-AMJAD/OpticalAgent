"""Engineering report of a design session (Markdown and self-contained HTML).

Values are grouped by provenance: user requirements, measured values supplied by the user, assumptions (editable),
synthetic or catalogue references, calculated quantities, and commercial verification (always "not performed" here,
because the assistant never launches commercial software).
"""
from __future__ import annotations

import html
import json

from .. import __version__
from .spec import ASM, CAT, MEAS, REQ, SYN, TASKS

STATE_TEXT = {
    "refused": "REFUSED: nothing was computed",
    "unsupported": "UNSUPPORTED: nothing was computed",
    "needs_input": "NEEDS INPUT: questions below must be answered before any calculation",
    "infeasible_request": "INFEASIBLE REQUEST: the stated requirements cannot be met; nothing was optimised",
    "needs_confirmation": "AWAITING CONFIRMATION: review requirements and assumptions, then confirm",
    "confirmed": "CONFIRMED: ready to run",
}
RESULT_TEXT = {
    "feasible": "FEASIBLE: every requirement is met and independent verification passed",
    "infeasible": "INFEASIBLE: no candidate meets every requirement (exhaustive search); requirements were not relaxed",
    "requirements_not_met": "REQUIREMENTS NOT MET: see constraint checks",
    "no_feasible_within_budget": "NO FEASIBLE CANDIDATE WITHIN BUDGET: search not exhaustive; infeasibility not shown",
    "verification_failed": "VERIFICATION FAILED: results must not be used",
}


def _f(v, unit: str = "") -> str:
    if isinstance(v, float):
        s = f"{v:.6g}"
    elif isinstance(v, (list, tuple)):
        s = ", ".join(_f(x) for x in v)
    else:
        s = str(v)
    return f"{s} {unit}".strip()


def _status_line(sess) -> str:
    if sess.result is not None:
        return RESULT_TEXT[sess.result["status"]]
    if sess.error:
        return "NOT RUN: " + sess.error
    return STATE_TEXT[sess.state]


def sections(sess) -> list[tuple[str, list]]:
    """Report content as (heading, rows) where rows are lists of strings (first row = header) or plain lines."""
    s, r = sess.spec, sess.result
    title = TASKS[s.task].title if s.task else "Unrecognised request"
    out = [("Status", [_status_line(sess)]), ("Request (verbatim)", [s.text])]

    def table(statuses, empty):
        rows = [["quantity", "value", "source", "note"]]
        rows += [[i.name, _f(i.value, i.unit), i.source, i.note] for i in s.items.values() if i.status in statuses]
        return rows if len(rows) > 1 else [empty]
    out.append(("User requirements", table((REQ,), "none stated")))
    out.append(("Measured quantities supplied by the user", table((MEAS,), "none")))
    out.append(("Assumptions (editable; not requirements)", table((ASM,), "none")))
    refs = table((CAT, SYN), "")
    lib = []
    if s.task == "beam_expander":
        lib = ["lens focal lengths and clear apertures: synthetic reference library (not a vendor catalogue)"]
    elif s.task in ("three_photon_microscope", "relay_optimization"):
        lib = ["relay focal lengths: synthetic reference list; clear-aperture diameters 22 mm (f < 150 mm) or 45 mm"]
    elif s.task == "assembly_yield":
        lib = ["microscope nominal parameters: synthetic reference scan microscope of this package"]
    out.append(("Catalogue and synthetic references", (refs if refs != [""] else []) + lib or ["none"]))
    if s.conversions:
        out.append(("Unit conversions and interpretations", list(s.conversions)))
    probs = ([f"question: {q}" for q in sess.questions()] + [f"unsupported: {u}" for u in s.unsupported]
             + [f"refused: {x}" for x in s.refused] + [f"infeasible: {x}" for x in s.infeasible])
    if probs:
        out.append(("Open issues", probs))
    if r is not None:
        out.append(("Engine selection and method", [f"task: {title}", f"engine: {r['engine']} ({r['origin']})",
                                                    f"method: {r['method']}",
                                                    f"evaluations: {r['evaluations']} of budget {r['budget']}"
                                                    f" ({'exhaustive' if r['exhaustive'] else 'NOT exhaustive'})"]))
        rows = [["check", "value", "limit", "limit origin", "pass"]]
        rows += [[c["name"], _f(c["value"], c.get("unit", "")), c["limit"], c.get("limit_origin", ""),
                  "PASS" if c["pass"] else "FAIL"] for c in r["checks"]]
        out.append(("Constraint checks", rows if len(rows) > 1 else ["no constraint applies"]))
        if r["candidates"]:
            keys = [k for k in r["candidates"][0] if k not in ("reasons", "failed")]
            rows = [keys] + [[_f(c[k]) for k in keys] for c in r["candidates"]]
            out.append(("Candidate comparison (ranked)", rows))
        if r["reasons"]:
            out.append(("Why requirements are not met", list(r["reasons"])))
        rows = [["calculated quantity", "value"]] + [[k, _f(v[0], v[1])] for k, v in r["calculated"].items()]
        out.append(("Calculated quantities (selected design)", rows if len(rows) > 1 else ["none (no feasible design)"]))
        rows = [["independent check", "detail", "pass"]]
        for c in r["verification"]["checks"]:
            det = {k: v for k, v in c.items() if k not in ("name", "pass")}
            rows.append([c["name"], json.dumps(det, sort_keys=True, default=str)[:160], "PASS" if c["pass"] else "FAIL"])
        out.append(("Independent numerical verification", rows if len(rows) > 1 else ["not applicable (no design)"]))
        out.append(("Commercial verification", ["not performed: no commercial application was launched or queried"]))
        out.append(("Model validity and limitations", list(r["validity"])))
        out.append(("References", list(r["references"])))
    out.append(("Reproducibility", [f"package opticalagent {__version__}", f"spec digest {s.digest()}",
                                    f"result digest {(r or {}).get('result_digest')}",
                                    f"provider: {sess.provider}; budget {sess.budget}",
                                    "re-run: python -m opticalagent.assistant replay <project folder>"]))
    return [(title, [])] + out


def render_markdown(sess) -> str:
    secs = sections(sess)
    lines = [f"# Design report: {secs[0][0]}", ""]
    for head, rows in secs[1:]:
        lines += [f"## {head}", ""]
        if rows and isinstance(rows[0], list):
            lines.append("| " + " | ".join(rows[0]) + " |")
            lines.append("|" + "---|" * len(rows[0]))
            lines += ["| " + " | ".join(str(c).replace("|", "/") for c in row) + " |" for row in rows[1:]]
        else:
            lines += [f"- {x}" for x in rows]
        lines.append("")
    return "\n".join(lines)


CSS = ("body{font-family:system-ui,Segoe UI,Arial,sans-serif;max-width:1000px;margin:2em auto;color:#1d2433}"
       "h1{font-size:1.45em}h2{font-size:1.1em;border-bottom:1px solid #d5dae3;padding-bottom:.2em;margin-top:1.4em}"
       "table{border-collapse:collapse;margin:.4em 0;font-size:.92em}td,th{border:1px solid #d5dae3;"
       "padding:.25em .55em;text-align:left;font-variant-numeric:tabular-nums;vertical-align:top}th{background:#f2f4f8}"
       ".st{font-weight:600}")


def render_html(sess) -> str:
    secs = sections(sess)
    e = html.escape
    parts = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{e(secs[0][0])}</title>"
             f"<style>{CSS}</style></head><body><h1>Design report: {e(secs[0][0])}</h1>"]
    for head, rows in secs[1:]:
        parts.append(f"<h2>{e(head)}</h2>")
        if rows and isinstance(rows[0], list):
            parts.append("<table><tr>" + "".join(f"<th>{e(str(c))}</th>" for c in rows[0]) + "</tr>"
                         + "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in row) + "</tr>" for row in rows[1:])
                         + "</table>")
        else:
            cls = " class='st'" if head == "Status" else ""
            parts.append("<ul>" + "".join(f"<li{cls}>{e(str(x))}</li>" for x in rows) + "</ul>")
    parts.append("</body></html>\n")
    return "".join(parts)
