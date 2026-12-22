"""Automatic constrained redesign: diagnose, propose changes, recalculate, verify, and report what remains impossible.

The original design and the requirements are never modified.  A design that needs a relaxed requirement is never a
correction: it is listed under ``relaxed_alternatives``, names the requirement it misses, and needs the user's acceptance.
"""
from __future__ import annotations

import hashlib
import json
import math

from ..diagnosis import METRICS, canonical_case, diagnose, margin, margin_table, semantic_digest, validate_case
from ..diagnosis.systems import unit_of
from .search import Engine, Exhausted, Search, failed
from .verify import COST, verify

SCHEMA = "opticalagent.redesign/2"
RANKINGS = ("fewest_changes", "robust")
ROBUST_STARTS = 3                                   # feasible designs whose margins are enlarged
FIRST_SHARE = 0.2                                   # share of the evaluations for the diagnosis before the search
DIAGNOSIS_LIMIT = 150                               # largest number of evaluations of the diagnosis
INPUT_BEAM = ("input_diameter_mm", "beam_diameter_galvo_mm")
RELAXATIONS = (0.02, 0.05, 0.1, 0.2, 0.4, 0.8)      # tried in this order beyond the limit or the best reachable value
STATUS = {
    "compliant": "The original design meets every requirement. Nothing was changed.",
    "corrected": "A verified correction meets every requirement inside the stated bounds.",
    "infeasible": "The requirements exclude each other or a physical law inside the stated bounds. No correction exists in this model.",
    "unresolved": "No correction was found. This is not a proof that none exists.",
    "not_evaluable": "A requirement uses a metric that the model does not have, so no design can be called compliant.",
}


def digest(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _manufacturing(case, check):
    """What is known about manufacturing.  A nominal margin is never presented as robustness against real errors."""
    y = check["second_monte_carlo"]
    if y:
        return {"state": "demonstrated for the stated tolerances" if y["met"] else "not reached for the stated tolerances", "yield": y["yield"],
                "wilson95": y["wilson95"], "basis": "Monte Carlo with the tolerances of the case; they are not manufacturer data"}
    return {"state": "not assessed", "yield": None, "wilson95": None,
            "basis": "no manufacturing tolerances are part of this case; the margins are distances of the nominal design to its limits"}


def _proposal(case, search, design, check, basis):
    before = search.engine(case["design"])["metrics"]
    changes = {k: {"from": case["design"][k], "to": design[k], "unit": unit_of(k),
                   "kind": "exchanged part" if search.space.catalogue(k) is not None else "adjusted value"}
               for k in search.space.changed(design)}
    tight = next((q for q in check["margins"] if q["applicable"] and q["normalized_margin"] >= 0), None)
    return {"design": dict(design), "changes": changes, "basis": basis, "verification": check,
            "performance": [{"id": q["id"], "metric": q["metric"], "unit": q["unit"], "before": before.get(q["metric"]),
                             "after": q["value"], "met_before": q["id"] not in failed(case["kind"], case["requirements"], before),
                             "met_after": q["met"]} for q in check["requirements"]],
            "changed_parameters": len(changes), "exchanged_parts": sum(c["kind"] == "exchanged part" for c in changes.values()),
            "smallest_margin": tight and {"id": tight["id"], "metric": tight["metric"], "margin": tight["normalized_margin"]},
            "nominal_feasibility": check["ok"], "manufacturing": _manufacturing(case, check),
            "unmet_preferences": list(search.unmet(design)),
            "notes": [f"{k} belongs to the beam that enters the system: another part of the setup must provide the new value."
                      for k in changes if k in INPUT_BEAM]}


def _text(v, unit):
    return "none" if v is None else f"{v:.4g} {unit}".strip()


def _trade_offs(first, other):
    """What the alternative costs and gains against the recommended design, from the verified values only."""
    out = []
    for key, word in (("changed_parameters", "changed parameters"), ("exchanged_parts", "exchanged parts")):
        if first[key] != other[key]:
            out.append(f"{other[key]} instead of {first[key]} {word}")
    a, b = ({q["id"]: q for q in p["verification"]["requirements"]} for p in (first, other))
    for i in a:
        x, y = a[i]["margin"], b[i]["margin"]
        if abs(y - x) > 0.02:
            out.append(f"{'more' if y > x else 'less'} margin in {i} {a[i]['metric']}: {_text(b[i]['value'], b[i]['unit'])} "
                       f"instead of {_text(a[i]['value'], a[i]['unit'])}")
    return out


def _dominated(i, proposals):
    """Another proposal needs no more changes or parts and has practically the same or more margin everywhere."""
    def cost(x):
        return x["changed_parameters"], x["exchanged_parts"]

    def margins(x):
        return [q["margin"] for q in x["verification"]["requirements"]]
    p = proposals[i]
    return any(all(u <= v for u, v in zip(cost(o), cost(p))) and all(u >= v - 0.02 for u, v in zip(margins(o), margins(p)))
               and (cost(o) != cost(p) or j < i) for j, o in enumerate(proposals) if j != i)


def _relax(case, engine, search, targets):
    """Designs that meet everything except one requirement.  ``targets``: {requirement id: best reachable value or None}."""
    out, by_id = [], {q["id"]: q for q in case["requirements"]}
    for rid, reachable in targets.items():
        q = by_id[rid]
        now = engine(case["design"])["metrics"].get(q["metric"])
        side = "min" if q.get("max") is None or (q.get("min") is not None and now is not None and now < q["min"]) else "max"
        limit = q[side]
        start = limit if reachable is None else reachable
        if q["metric"] in ("na_margin", "buildable") or not limit:
            continue                                                    # a physical law, or nothing to give away

        def solve(r):
            value = start * (1 + r) if side == "max" else start * (1 - r)
            if q["metric"] in ("yield", "transmission") and not 0 < value < 1:
                return None
            trial = case | {"requirements": [x | {side: value} if x["id"] == rid else x for x in case["requirements"]]}
            s = Search(trial, engine, search.preferences)
            found = s.enumerate()
            return (trial, min(found, key=s.key)) if found else None
        best, low, high = None, 0.0, None
        for r in RELAXATIONS:
            best = solve(r)
            if best:
                high = r
                break
            low = r
        for _ in range(3) if best and low else ():                      # smallest relaxation, to an eighth of the last step
            r = 0.5 * (low + high)
            nearer = solve(r)
            best, low, high = (nearer, low, r) if nearer else (best, r, high)
        if not best:
            continue
        check = verify(*best, engine)
        unmet = failed(case["kind"], case["requirements"], check["metrics"])
        if check["ok"] and set(unmet) == {rid}:
            unit, needed = METRICS[case["kind"]][q["metric"]][0], check["metrics"][q["metric"]]
            p = _proposal(case, search, best[1], verify_view(case, check, unmet), "relaxed requirement")
            out.append(p | {"requires_acceptance": True, "relaxed_requirement": {
                "id": rid, "metric": q["metric"], "unit": unit, "limit": side, "required": limit, "needed": needed},
                "label": f"NOT A CORRECTION: needs {rid} {q['metric']} relaxed from {_text(limit, unit)} to {_text(needed, unit)}"})
    return out


def verify_view(case, check, unmet):
    """The verification of a relaxed design, stated against the original requirements."""
    by_id = {q["id"]: q for q in case["requirements"]}
    rows = [r | {k: by_id[r["id"]].get(k) for k in ("min", "max")}
            | {"met": r["id"] not in unmet, "margin": margin(by_id[r["id"]], r["value"])} for r in check["requirements"]]
    return check | {"requirements": rows, "margins": margin_table(case["requirements"], check["metrics"], METRICS[case["kind"]]), "violated": list(unmet), "ok": False}


def redesign(case: dict, evaluate_design=None, max_evaluations: int = 300, alternatives: int = 3, relax: bool = True,
             time_limit_s: float | None = None, ranking: str = "fewest_changes") -> dict:
    """Diagnose ``case`` and search for corrections; see docs/REDESIGN.md.

    ``requirements`` with ``"hard": false`` are preferences: they rank solutions and never decide feasibility.
    ``alternatives`` is the number of further corrections to report, ``relax`` adds designs with one relaxed requirement
    when no correction exists.  Neither changes the recommendation.  ``ranking`` = "fewest_changes" recommends the correction
    with the fewest changes; "robust" recommends the one with the largest smallest normalised margin that was found."""
    validate_case(case)
    if max_evaluations < 1:
        raise ValueError("max_evaluations must be at least 1")
    if ranking not in RANKINGS:
        raise ValueError(f"ranking must be one of {', '.join(RANKINGS)}")
    given = json.loads(json.dumps({k: case[k] for k in ("kind", "design", "requirements")} | {"adjustable": case.get("adjustable") or {}}))
    before, canonical = digest(given), canonical_case(given)
    hard = [q for q in canonical["requirements"] if q["hard"]]
    soft = [q for q in canonical["requirements"] if not q["hard"]]
    if not hard:
        raise ValueError("at least one requirement must be hard")
    work = canonical | {"requirements": hard}
    engine = Engine(work["kind"], work["design"], hard, evaluate_design, max_evaluations, time_limit_s)
    # Diagnosis gets a share, and one final verification is always kept in reserve.
    cost = COST.get(work["kind"], 1)
    search_limit = max(1, max_evaluations - cost)
    engine.limit = search_limit
    stopped, rejected, proposals, relaxed = None, [], [], []
    diagnosis = diagnose(work, engine, max(1, min(DIAGNOSIS_LIMIT, int(FIRST_SHARE * search_limit))), sensitivities=False)
    search = Search(work, engine, soft)
    out_of_bounds, proof = search.space.errors(work["design"]), []

    def present(designs, basis, wanted, key=search.key):
        """Verifies designs in order of preference and keeps those that pass, one per set of changed parameters."""
        for x in sorted(designs, key=key):
            if len(proposals) >= wanted:
                return
            if any(p["design"] == x or set(p["changes"]) == set(search.space.changed(x)) for p in proposals):
                continue
            engine.stage, engine.limit = "verification", max_evaluations
            try:
                check = verify(work, x, engine)
            finally:
                engine.stage, engine.limit = "search", search_limit
            if check["ok"]:
                proposals.append(_proposal(work, search, x, check, basis))
            else:
                rejected.append({"changes": {k: x[k] for k in search.space.changed(x)}, "violated": check["violated"],
                                 "bounds_and_fixed": check["bounds_and_fixed"], "second_monte_carlo": check["second_monte_carlo"]})

    compliant = diagnosis["status"] == "compliant" and not out_of_bounds
    impossible = bool(diagnosis["limits"])
    engine.stage = "search"
    if not (compliant or impossible or diagnosis["not_evaluable"]):
        first, second = [], []
        try:
            first = search.from_diagnosis(diagnosis)
            present(first, "diagnosis", 1)
            if not proposals or proposals[0]["changed_parameters"] > 1 or proposals[0]["unmet_preferences"]:
                # Fewer changes than the diagnosis proposes, or the first solution at all.
                few = min((p["changed_parameters"] for p in proposals), default=None)
                second = search.enumerate(found=[] if few is None else first, levels=(0, 1, 2) if few is None else (0, 1))
                better = [x for x in second if x not in first and (few is None or search.key(x) < search.key(proposals[0]["design"]))]
                if better:
                    kept, proposals[:] = list(proposals), []
                    present(better, "search", 1)
                    if not proposals:
                        proposals[:] = kept
            if not proposals:
                engine.stage = "coordinate search"
                present(search.from_near_misses(max(0, 2 * (search_limit - engine.count) // 3)), "coordinate search", 1)
            if not proposals:
                engine.stage = "parameter sweeps"
                present(search.sweep() or search.from_near_misses(max(0, 4 * (search_limit - engine.count) // 5)), "coordinate search", 1)
            if not proposals and work["kind"] != "expander_tol":
                engine.stage = "complete enumeration"
                every, complete = search.everything(search_limit - engine.count)
                present(every, "complete enumeration", 1)
                if complete and not every:
                    proof = [{"law": "complete enumeration", "requirements": [q["id"] for q in hard], "core": [q["id"] for q in hard],
                              "scope": "ranges", "depends_on": list(work["adjustable"]), "quantity": hard[0]["metric"], "best_reachable": None,
                              "required": None, "unit": "", "explanation": "Every combination of the listed values was calculated and none "
                              "meets all requirements."}]
        except Exhausted as exc:
            stopped = str(exc)
        if not diagnosis["search_complete"] and engine.count < search_limit:
            # The rest of the budget completes the diagnosis; what is calculated already costs nothing.
            diagnosis = _finish_diagnosis(work, engine, diagnosis, search_limit)
            try:
                engine.stage = "search"
                late = [x for x in search.from_diagnosis(diagnosis) if not proposals or search.key(x) < search.key(proposals[0]["design"])]
                if late:
                    kept, proposals[:] = list(proposals), []
                    try:
                        present(late, "diagnosis", 1)
                    finally:
                        proposals[:] = proposals or kept
                    first = first + late
            except Exhausted as exc:
                stopped = stopped or str(exc)
        if proposals and ranking == "robust" and not stopped:
            simple = list(proposals)
            try:
                engine.stage = "robustness ranking"
                pool = [p["design"] for p in simple] + first + second + search.enumerate(stop=0, levels=(0, 1))
                starts = sorted(pool, key=search.robust_key)[:ROBUST_STARTS]
                share = max(1, (search_limit - engine.count) // (2 * len(starts)))
                wide = [search.robust(x, share) for x in starts]
                proposals[:] = []
                present(wide + starts, "robustness ranking", 1, search.robust_key)
            except Exhausted as exc:
                stopped = str(exc)
            same = [p for p in simple if proposals and p["design"] == proposals[0]["design"]]
            proposals += [p for p in simple if p not in same]
        if proposals and alternatives and not stopped:
            wanted = 1 + alternatives
            try:
                present(first + second, "further solution", wanted)
                engine.stage = "alternatives"
                present([search.widen(proposals[0]["design"])], "more margin", len(proposals) + 1)
                if len(proposals) < wanted:
                    present(search.enumerate(stop=0, levels=(0, 1)), "further solution", wanted)
            except Exhausted as exc:
                stopped = str(exc)
    if relax and not (compliant or proposals or diagnosis["not_evaluable"]):
        engine.stage = "relaxed requirement"
        targets = {i: (x["best_reachable"] if by == x["quantity"] else None) for x in diagnosis["limits"] for i in x["requirements"]
                   for by in [next(q["metric"] for q in hard if q["id"] == i)]}
        if not impossible and search.near:
            x = min(search.near, key=lambda t: t[:2])[2]
            targets = {i: None for i in failed(work["kind"], hard, engine(x)["metrics"])}
        try:
            relaxed = _relax(work, engine, search, targets)
        except Exhausted as exc:
            stopped = stopped or str(exc)
    status = ("not_evaluable" if diagnosis["not_evaluable"] else "compliant" if compliant else "infeasible" if impossible
              else "corrected" if proposals else "unresolved")
    recommended = proposals[0] if proposals else None
    others = [p | {"trade_offs": _trade_offs(recommended, p)} for i, p in enumerate(proposals) if i and not _dominated(i, proposals)][:alternatives]
    limits = diagnosis["limits"] + proof
    if proof:
        status = "infeasible"
    if digest(given) != before:
        raise RuntimeError("the original case was modified during the search")
    result = {"schema": SCHEMA, "kind": work["kind"], "status": status, "statement": STATUS[status], "case": given,
              "case_sha256": semantic_digest(canonical),
              "settings": {"max_evaluations": max_evaluations, "alternatives": alternatives, "relax": relax, "ranking": ranking},
              "diagnosis": diagnosis, "recommended": recommended, "alternatives": others, "relaxed_alternatives": relaxed,
              "unresolved": [] if status in ("compliant", "corrected") else diagnosis["failed"], "limits": limits,
              "search": _outcome(status, proposals, limits, stopped, diagnosis),
              "original_outside_bounds": out_of_bounds, "rejected_by_verification": rejected, "stopped_by": stopped,
              "trace": engine.trace, "evaluations": engine.count, "reproducible": not engine.timed_out}
    result["semantic_sha256"] = semantic_digest(result | {"case": canonical})      # independent of the order of the case file
    return result | {"result_sha256": digest(result)}


def _finish_diagnosis(work, engine, first, limit):
    """The diagnosis again with everything that is left; the engine cache repeats its first part without new evaluations."""
    engine.stage, engine.limit = "diagnosis", limit
    return diagnose(work, engine, max(1, min(DIAGNOSIS_LIMIT, first["evaluations"] + limit - engine.count)), sensitivities=False)


def _outcome(status, proposals, limits, stopped, diagnosis):
    """Why the search ended.  Only a proof makes a case infeasible; an exhausted budget never does."""
    if status in ("compliant", "not_evaluable"):
        return {"ended_by": "no search was needed" if status == "compliant" else "a metric is missing", "infeasibility_proven": False}
    if status == "infeasible":
        return {"ended_by": "proof", "infeasibility_proven": True, "laws": [x["law"] for x in limits]}
    if proposals:
        return {"ended_by": "solution found", "infeasibility_proven": False}
    return {"ended_by": stopped or ("evaluation limit of the diagnosis, then the end of the search" if not diagnosis["search_complete"] else
                                    "all search stages finished without a solution"), "infeasibility_proven": False}


def accept(result: dict, number: int = 0, relaxed: bool = False) -> dict:
    """A new design dictionary for the chosen proposal.  0 is the recommendation, 1... are the alternatives.

    ``relaxed=True`` chooses from the relaxed alternatives (from 1) and is the explicit acceptance of the missed requirement."""
    options = result["relaxed_alternatives"] if relaxed else [result["recommended"]] + result["alternatives"]
    i = number - 1 if relaxed else number
    if not 0 <= i < len(options) or options[i] is None:
        raise ValueError("no such proposal" + ("" if relaxed or not result["relaxed_alternatives"] else
                                               "; designs that miss a requirement need relaxed=True"))
    return dict(options[i]["design"])


def _close(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_close(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_close, a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    return a == b


def replay(result: dict, evaluate_design=None) -> dict:
    """Runs a stored result again and compares every calculated design, not only the final one."""
    stored = {k: v for k, v in result.items() if k != "result_sha256"}
    intact = digest(stored) == result.get("result_sha256") and (
        semantic_digest(canonical_case(result["case"])) == result["case_sha256"])
    again = redesign(result["case"], evaluate_design, **result["settings"])
    a, b = result["trace"], again["trace"]
    first = next((i + 1 for i, (x, y) in enumerate(zip(a, b)) if not _close(x, y)), None)
    if first is None and len(a) != len(b):
        first = min(len(a), len(b)) + 1
    same = all(_close(result[k], again[k]) for k in ("status", "recommended", "alternatives", "relaxed_alternatives"))
    if result.get("schema") != SCHEMA:
        first, same = first or 1, False                                 # another version of the method wrote this file
    return {"file_intact": intact, "schema": result.get("schema"), "identical": intact and again["result_sha256"] == result["result_sha256"],
            "semantically_identical": intact and again["semantic_sha256"] == result.get("semantic_sha256"),
            "equal_within_1e-9": first is None and same, "first_different_evaluation": first, "evaluations": again["evaluations"]}
