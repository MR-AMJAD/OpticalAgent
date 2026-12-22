"""Plain-text form of a diagnosis (the dictionary holds everything, this is the readable summary)."""
from __future__ import annotations

STATUS = {
    "compliant": "All requirements are met.",
    "identified": "The failed requirements are explained by the causes below.",
    "ambiguous": "Several explanations restore all requirements; the calculation alone cannot separate them.",
    "requirements_conflict": "The requirements conflict: no design inside the stated bounds can meet them.",
    "not_identified": "The cause is not identified: no tested change restores all requirements.",
    "not_evaluable": "The evaluated requirements are met, but the model cannot calculate the ones listed below.",
}

SCOPE = {"requirements": "for any parts", "ranges": "with the stated ranges and lists of parts"}


def _changes(c: dict) -> str:
    return ", ".join(f"{k} {v['from']:.6g} -> {v['to']:.6g} {v['unit']}".rstrip() for k, v in c["changes"].items())


def render_text(r: dict) -> str:
    out = [f"Diagnosis of a {r['kind']} design: {r['status']}", STATUS[r["status"]]]
    if not r["search_complete"]:
        out.append("The evaluation limit was reached before every candidate cause was tested.")
    if r["not_evaluable"]:
        out.append("Not evaluable with this model: " + ", ".join(r["not_evaluable"]))
    f = r.get("findings") or {}
    for x in f.get("contradictory_specifications", []):
        out.append(f"Contradictory specification ({', '.join(x['requirements'])}; {SCOPE[x['scope']]}): {x['explanation']}")
    for x in f.get("possible_contributing_factors", []):
        out.append(f"Possible contributing factor, not supported: {x['title']} ({', '.join(x['parameters'])}): {x['reason']}")
    for x in f.get("unresolved_causes", []):
        if x["reason"] != "belongs to a contradictory specification" or r["root_causes"]:
            out.append(f"Unresolved: {x['requirement']} {x['metric']}, {x['reason']}.")
    for d in r["diagnoses"]:
        v = d["violation"]
        size = "" if v["absolute"] is None else f": {v['absolute']:.4g} {v['unit']}".rstrip() + f" {v['direction']} the limit"
        size += f" ({100 * v['relative']:.1f} %)" if v["relative"] is not None else ""
        out += ["", f"{d['requirement']} {d['metric']}{size}", "  " + d["explanation"]]
        s = d["evidence"]["sensitivities"][:3]
        if s:
            out.append("  Sensitivity (% per %): " + ", ".join(f"{x['parameter']} {x['elasticity']:+.3g}" for x in s))
    if r["alternative_explanations"]:
        out += ["", "Other explanations that are also sufficient:"]
        out += [f"  {' + '.join(a['titles'])}: {_changes(a)} ({'; '.join(a['basis'])})" for a in r["alternative_explanations"]]
    if r["corrective_candidates"]:
        out += ["", "Corrective candidates (recalculated):"]
        for c in r["corrective_candidates"]:
            state = "meets all requirements" if c["sufficient"] else "not sufficient"
            out.append(f"  {_changes(c)}: {state}"
                       + ("" if c["allowed"] else f"; not allowed: {'; '.join(c['not_allowed_because'])}"))
    if r["partial_changes"]:
        out += ["", "Changes that restore only a part:"]
        out += [f"  {_changes(c)}: restores {', '.join(c['restores'])}; still failed {', '.join(c['still_failed']) or 'none'}"
                f"; breaks {', '.join(c['breaks']) or 'none'}" for c in r["partial_changes"]]
    if r["departures_without_effect"]:
        out += ["", "Departures from the ideal layout that do not explain a failure:"]
        out += [f"  {d['title']}: {d['value']:+.4g} {d['unit']}" for d in r["departures_without_effect"]]
    return "\n".join(out + ["", "Assumptions:"] + ["  " + a for a in r["assumptions"]] + [f"Evaluations: {r['evaluations']}"]) + "\n"
