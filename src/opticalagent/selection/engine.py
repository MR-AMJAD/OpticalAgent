"""Search, ranking and explanation.

All ordered lens pairs of the catalogue are considered.  Pairs outside the magnification tolerance are counted, the others are
evaluated completely; every accepted or conditional pair is then recalculated by ``verify.py`` and dropped when that disagrees.
The search is exhaustive and deterministic: the same catalogue and request give the same result and digest in any order.

Real and synthetic components are never compared in one result.  "No pair found" is a statement about this catalogue only.
"""
from __future__ import annotations

from opticalagent_core.digest import digest

from ..components import CLASSES, component_id, coating_at, focal_length_at, value
from ..components.schema import KINDS, LENSES
from .evaluate import NEGLIGIBLE, evaluate_pair
from .request import CRITERIA, EQUAL_WEIGHTS, OBJECTIVES
from .verify import verify_pair

SCHEMA = "opticalagent.selection/2"
UNKNOWN_ABERRATION = 0.5     # neutral value for lenses without usable surface data
CONVENTIONS = ["light travels to the right; lengths in mm along the axis from the first surface of lens 1",
               "f > 0 converging, f < 0 diverging; M = -f2/f1; M < 0 means an inverted beam (Keplerian), M > 0 an upright one (Galilean)",
               "beam sizes are 1/e^2 intensity diameters; the input beam has its waist at the first surface",
               "the flat (or flatter) sides of both lenses face each other; the length runs between the outer surfaces",
               "first-order optics and Gaussian beams: no statement about aberration correction or diffraction-limited performance"]
OUTCOMES = {"recommended": "at least one pair meets every checked requirement",
            "conditional_only": "no pair is confirmed; the listed pairs fail nothing, but data are missing",
            "none": "no pair of this catalogue meets the request; that does not show that none exists elsewhere"}


def _classes(catalog, req: dict) -> list[str]:
    """Requested classes, else all real ones that are loaded, else the synthetic ones."""
    if req["classes"]:
        return req["classes"]
    loaded = {f["record_class"] for f in catalog.files if f["ids"]}
    return sorted(loaded - {"synthetic"}) or ["synthetic"]


def _screen(items: list, req: dict) -> tuple[list, list, list]:
    """Usable input lenses, usable output lenses, and the rejected ones with reasons (single-lens conditions only)."""
    first, second, gone = [], [], []
    for c in items:
        s, f = coating_at(c, req["wavelength_nm"]), focal_length_at(c, req["wavelength_nm"])
        why = []
        if s["state"] == "out_of_range" or (s["state"] == "uncoated" and not req["allow_uncoated"]):
            why.append(f"coating: {s['reason']}")
        if not f["efl_mm"]:
            why.append("focal length: " + ("withheld or not published, so the lens cannot be evaluated" if c["fields"]["efl_mm"]["status"] != "unknown" else "not known, so the lens cannot be evaluated"))
        if why:
            gone.append({"id": component_id(c), "reasons": why})
            continue
        first.append((c, f["efl_mm"]))
        if f["efl_mm"] > 0:
            second.append((c, f["efl_mm"]))
    return first, second, gone


def _aberration(e: dict) -> float | None:
    """Aberration angle of the exact edge ray divided by the diffraction angle; None when the surfaces are not usable."""
    r = (e["verification"] or {}).get("real_rays")
    return r["ratio"] if r and r["traced"] else None


def _score(e: dict, req: dict, longest: float) -> dict:
    """Penalties (0 = best), the values they come from, and their weighted contributions to the total.

    They compare the pairs of one result and are not a quality measure."""
    lim = req["max_length_mm"] or longest
    clip = e["clipping"]["sum"] if e["clipping"] else None
    p = {"magnification": abs(e["magnification_error"]) / req["magnification_tolerance"], "length": e["length_mm"] / lim if e["length_mm"] is not None else 1.0,
         "clipping": 1.0 if clip is None else 0.0 if clip < NEGLIGIBLE else clip / req["max_clipping"],
         "evidence": sum(f["basis"] != "calculated" for f in e["focal_lengths"]) / 2}
    ab = _aberration(e)
    p["aberration"] = UNKNOWN_ABERRATION if ab is None else min(ab, 1.0)
    p = {k: round(p[k], 9) for k in CRITERIA}
    parts = {k: round(req["weights"][k] * v, 9) for k, v in p.items()}
    basis = {"magnification": [abs(e["magnification_error"]), req["magnification_tolerance"]], "length": [e["length_mm"], lim],
             "clipping": [clip, req["max_clipping"]], "aberration": [ab, 1.0], "evidence": [sum(f["basis"] != "calculated" for f in e["focal_lengths"]), 2]}
    return {"penalties": p, "contributions": parts, "total": round(sum(parts.values()), 9),
            "basis": {k: {"value": v, "limit": n} for k, (v, n) in basis.items()}}


def _key(e: dict, goal: str):
    s, clip = e["score"], e["clipping"]["sum"] if e["clipping"] else None
    first = {"balanced": 0.0, "length": round(e["length_mm"] if e["length_mm"] is not None else 1e9, 6),
             "magnification": s["penalties"]["magnification"],
             "clipping": 1.0 if clip is None else 0.0 if clip < NEGLIGIBLE else round(clip, 12)}[goal]
    return first, s["total"], e["id"]


def _compare(e: dict, best: dict) -> dict:
    """What an alternative does better and worse than the recommended pair."""
    out = {"better": [], "worse": [], "different": []}

    def row(a, b, text, eps):
        if a is not None and b is not None and abs(a - b) > eps:
            out["better" if a < b else "worse"].append(text(a, b))
    row(e["length_mm"], best["length_mm"], lambda a, b: f"{abs(a - b):.1f} mm {'shorter' if a < b else 'longer'}", 0.5)
    row(abs(e["magnification_error"]), abs(best["magnification_error"]), lambda a, b: f"magnification error {100 * a:.1f} % instead of {100 * b:.1f} %", 5e-4)
    c = [x["clipping"]["sum"] if x["clipping"] else None for x in (e, best)]
    if None not in c and max(c) >= NEGLIGIBLE:
        row(*c, lambda a, b: f"clipping {a:.1e} instead of {b:.1e}", 0.05 * max(c))
    row(_aberration(e), _aberration(best), lambda a, b: f"aberration angle of the edge ray {a:.2f} instead of {b:.2f} of the diffraction angle", 0.05)
    n = [sum(f["basis"] != "calculated" for f in x["focal_lengths"]) for x in (e, best)]
    row(*n, lambda a, b: f"{a} instead of {b} focal lengths taken as stated, without recalculation at this wavelength", 0)
    if e["configuration"] != best["configuration"]:
        out["different"].append("Keplerian: inverted beam with a real focus between the lenses, where a pinhole can be placed" if e["configuration"] == "keplerian"
                                else "Galilean: upright beam without a real focus, usually shorter")
    out["worse"] += [f"not confirmed: {k['text']}" for k in e["checks"] if k["state"] == "unknown"]
    return out


def _why(group: list, goal: str) -> str:
    n, same = len(group), [x["id"] for x in group[1:] if _key(x, goal)[:2] == _key(group[0], goal)[:2]]
    if n == 1:
        return "It is the only pair that meets every checked requirement."
    tie = f" Same ranking score: {', '.join(same)}." if same else ""
    if goal == "clipping" and _tiny(group[0]):
        return (f"Its clipping loss is below one part per million. {sum(map(_tiny, group))} of {n} pairs that meet every checked requirement are below that value and "
                f"count as equal; of these it has the lowest weighted sum of penalties. It is not claimed to have the lowest loss.{tie}")
    first = {"balanced": "It has the lowest weighted sum of penalties", "clipping": "It has the lowest calculated clipping loss",
             "length": "It is the shortest", "magnification": "Its magnification is the closest"}[goal]
    return f"{first} among {n} pairs that meet every checked requirement.{tie}"


def _tiny(e: dict) -> bool:
    return bool(e["clipping"]) and e["clipping"]["sum"] is not None and e["clipping"]["sum"] < NEGLIGIBLE


def _equivalence(group: list) -> dict:
    """How the clipping threshold acts in this result, and which pair has the lowest calculated loss."""
    known = [e for e in group if e["clipping"] and e["clipping"]["sum"] is not None]
    low = min(known, key=lambda e: (e["clipping"]["sum"], e["id"]), default=None)
    return {"threshold": NEGLIGIBLE, "pairs_below": sum(map(_tiny, group)), "lowest_calculated": low and {"id": low["id"], "loss": low["clipping"]["sum"]},
            "note": "losses below the threshold count as equal: they are far below reflection and alignment losses, which are not modelled"}


def select(catalog, request: dict, keep_rejected: int = 40) -> dict:
    """Ranked result for a ``Catalog`` and a request from ``make_request``."""
    req = request["values"]
    classes = _classes(catalog, req)
    everything = sorted((catalog.get(i) for f in catalog.files for i in f["ids"]), key=component_id)
    usable = [c for c in everything if c["record_class"] in classes and (not req["manufacturer"] or c["manufacturer"] == req["manufacturer"])]
    lenses = [c for c in usable if c["kind"] in LENSES]
    tubes = [c for c in usable if c["kind"] == "mounting_tube"]
    sold = {(value(c, "lens_1"), value(c, "lens_2")): component_id(c) for c in usable if c["kind"] == "beam_expander_pair"}
    first, second, gone = _screen(lenses, req)
    done, off = [], []
    for c1, f1 in first:
        for c2, f2 in second:
            err = f2 / abs(f1) / req["magnification"] - 1
            if abs(err) > req["magnification_tolerance"] + 1e-12:
                off.append((abs(err), component_id(c1), component_id(c2), -f2 / f1))
                continue
            e = evaluate_pair(c1, c2, request, tubes)
            e["catalogue_pair"] = sold.get((e["lens_1"], e["lens_2"]))
            e["verification"] = None
            if e["status"] != "rejected" and e["beam"]:
                e["verification"] = v = verify_pair(c1, c2, e, request)
                if v["verdict"] == "failed":
                    e["checks"].append({"check": "verification", "state": "fail", "excess": None, "text": "the independent calculation disagrees: "
                                        + ", ".join(r["quantity"] for r in v["comparisons"] if not r["ok"])})
                    e["status"] = "rejected"
                rays = v["real_rays"]
                if rays and rays["traced"] and rays["ratio"] > 0.5:
                    e["cautions"].append(f"spherical aberration bends the edge ray by {rays['ratio']:.1f} times the diffraction angle of the output beam")
            done.append(e)
    groups = {s: [e for e in done if e["status"] == s] for s in ("accepted", "conditional", "rejected")}
    longest = max((e["length_mm"] for s in ("accepted", "conditional") for e in groups[s] if e["length_mm"]), default=1.0)
    for s in ("accepted", "conditional"):
        for e in groups[s]:
            e["score"] = _score(e, req, longest)
        groups[s].sort(key=lambda e: _key(e, req["objective"]))
        for i, e in enumerate(groups[s], 1):
            e["rank"] = i
    outcome = "recommended" if groups["accepted"] else "conditional_only" if groups["conditional"] else "none"
    best = (groups["accepted"] or groups["conditional"] or [None])[0]
    for e in groups["accepted"] + groups["conditional"]:
        e["compared_with_best"] = _compare(e, best) if e is not best else None
    fails = lambda e: [k for k in e["checks"] if k["state"] == "fail"]                          # noqa: E731
    lost = sorted(groups["rejected"], key=lambda e: (len(fails(e)), sum(min(k["excess"] if k["excess"] is not None else 1.0, 1e6) for k in fails(e)), e["id"]))
    reasons: dict[str, int] = {}
    for e in lost:
        for k in fails(e):
            reasons[k["check"]] = reasons.get(k["check"], 0) + 1
    ranked = groups["accepted"] + groups["conditional"]
    out = {"schema": SCHEMA, "request": req, "assumptions": request["assumptions"], "conventions": CONVENTIONS, "classes": classes,
           "class_note": "Invented demonstration components: nothing here can be bought." if classes == ["synthetic"] else
                         " and ".join(CLASSES[c].lower() for c in classes) + ("; user entries are not checked" if "user_entered" in classes else ""),
           "contains_local_only_data": any(not catalog.may_redistribute(component_id(c)) for c in usable),
           "outcome": outcome, "outcome_text": OUTCOMES[outcome],
           "recommendation": None if outcome != "recommended" else {"id": best["id"], "why": _why(groups["accepted"], req["objective"])},
           "best_of_each_configuration": {c: next((e["id"] for e in ranked if e["configuration"] == c), None) for c in ("keplerian", "galilean")},
           "ranking": {"objective": req["objective"], "meaning": OBJECTIVES[req["objective"]], "weights": req["weights"], "equal_weights": req["weights"] == EQUAL_WEIGHTS,
                       "criteria": {k: {"measures": a, "penalty_1_means": b} for k, (a, b) in CRITERIA.items()}, "clipping_equivalence": _equivalence(groups["accepted"]),
                       "note": ("equal weights, the default" if req["weights"] == EQUAL_WEIGHTS else "weights chosen in the request") + "; penalties compare pairs of this result only"},
           "counts": {"lenses": len(lenses), "lenses_rejected": len(gone), "tubes": len(tubes), "pairs": len(first) * len(second),
                      "outside_magnification": len(off), "evaluated": len(done), **{s: len(g) for s, g in groups.items()}},
           "accepted": groups["accepted"], "conditional": groups["conditional"],
           "rejected": [{"id": e["id"], "configuration": e["configuration"], "magnification": e["magnification"], "length_mm": e["length_mm"],
                         "reasons": [k["text"] for k in fails(e)]} for e in lost[:keep_rejected]],
           "rejected_by_check": dict(sorted(reasons.items())), "rejected_not_listed": max(0, len(lost) - keep_rejected),
           "nearest_other_magnifications": [{"id": f"{a} + {b}", "magnification": m, "reasons": [f"{abs(m):.3f}x is {100 * d:.1f} % away from {req['magnification']:g}x"]}
                                            for d, a, b, m in sorted(off)[:5]],
           "rejected_lenses": gone}
    out["result_sha256"] = digest(out)
    return out


def bill_of_materials(result: dict, catalog, pair_id: str | None = None, tube_id: str | None = None) -> list[dict]:
    """Parts of a ranked pair (default: the recommended one), with the source of each record.  Prices are not in the catalogue."""
    want = pair_id or (result["recommendation"] or {}).get("id")
    e = next((x for x in result["accepted"] + result["conditional"] if x["id"] == want), None)
    if e is None:
        raise ValueError("no such pair in the ranked results")
    if tube_id and tube_id not in [t["id"] for k in ("compatible", "unknown") for t in (e["mounting"] or {}).get(k, [])]:
        raise ValueError(f"{tube_id} is not listed as compatible or unknown for this pair")
    rows = []
    for role, cid in (("input lens", e["lens_1"]), ("output lens", e["lens_2"]), *([("tube", tube_id)] if tube_id else [])):
        c = catalog.get(cid)
        rows.append({"role": role, "quantity": 1, "id": cid, "manufacturer": c["manufacturer"], "part_number": c["part_number"], "kind": KINDS[c["kind"]],
                     "class": CLASSES[c["record_class"]], "sources": [{"url": s.get("url"), "retrieved": s["retrieved"]} for s in c["provenance"].get("sources", {}).values()],
                     "may_redistribute": catalog.may_redistribute(cid)})
    return rows
