"""Deterministic diagnosis of an optical or optomechanical design.

1. Bring the case into its canonical form (``canonical``), so that the order of a file cannot influence the result.
2. Evaluate the design and list the failed requirements: these are symptoms.
3. Test the specification for contradictions (``consistency``), before any physical cause is considered.
4. Test every candidate cause with a controlled change (``causes``) and a full recalculation.
5. A cause is supported only if its change restores every failed requirement without breaking another one.  If no single
   change does, sets of two and then three are tested; every member of the smallest sufficient set is necessary.
   Candidate causes are derived again after each change, because one fault can hide another.
6. All sufficient sets of that size are reported.  The requirements alone cannot separate them, so the order rests on
   the stated evidence.  Two causes are also reported when a cause with stronger evidence needs a second one.
7. Contradictory requirements are no evidence for a faulty part.  Beside a contradiction a cause is supported only if the
   requirements outside the contradiction show it on their own, and if the failure is not a by-product of a design that was
   driven towards one of the contradictory requirements.  Everything else is a possible contributing factor.
8. If nothing is sufficient, the report says so; single changes that restore some requirements are listed as partial.

The design is never modified.  The same input gives the same report.
"""
from __future__ import annotations

import math

from . import consistency
from .canonical import canonical_case
from .causes import Context, hypotheses
from .margins import margin_table
from .systems import KINDS, METRICS, PARAMETERS, evaluate, unit_of

SCHEMA = "opticalagent.diagnosis/2"
MAX_CAUSES = 3
DEPARTURE = 3.0               # evidence of a design that breaks a condition of its own type
DIRECT = 1.5                  # weakest evidence that supports a cause beside a contradiction
CONFLICT_SHARE = 40           # evaluations for possible factors beside a contradiction
CLOSE_EVIDENCE = 0.5          # sufficient sets nearer than this in evidence are called ambiguous
_NOT_EVALUATED = 10.0         # violation measure of a metric that does not exist for a rejected design

LAWS = {
    "magnification": "The afocal magnification of a lens pair is |f2 / f1|.",
    "output_diameter_mm": "The output diameter is the input diameter times the ray-height ratio 1 - spacing / f1 at lens 2, "
                          "which is |f2 / f1| only at the afocal spacing.",
    "defocus_waves": "A spacing error leaves the output beam converging or diverging; its curvature is about "
                     "error / f2^2 and the wavefront sag grows with the square of the beam radius.",
    "divergence_mrad": "The far-field angle is lambda / (pi w0): it grows when the output waist is smaller, through a "
                       "smaller beam or a residual curvature.",
    "clip_loss_max": "A centred aperture of radius a blocks exp(-2 a^2 / w^2) of a Gaussian beam of radius w.",
    "length_mm": "The spacing of an afocal pair is the sum of its focal lengths.",
    "buildable": "Every lens, cell, retaining ring and spacer needs its own space without overlap.",
    "tube_length_mm": "The tube spans the lens spacing plus the outer parts of both cells.",
    "tube_outer_diameter_mm": "The largest lens, the cell wall, the tube wall and the radial clearances add up.",
    "min_beam_clearance_mm": "The beam envelope (1.5 times the 1/e2 radius) must stay clear of seats, rings and spacers.",
    "yield": "An assembly passes when its random errors keep defocus and pointing inside their limits.",
    "na_margin": "The numerical aperture is n sin(alpha) and stays below the immersion index n.",
    "pupil_fill": "The pupil fill is the scanner beam diameter times f_tube / f_scan, over the back-aperture diameter.",
    "fov_full_um": "The field is 2 f_obj tan(scan angle) times f_scan / f_tube.",
    "pupil_walk_pct": "A mirror away from the imaged plane moves the beam at the back aperture by magnification x "
                      "distance x tan(scan angle); a pupil imaging error adds to it.",
    "transmission": "Scan lens, tube lens and back aperture each block part of the displaced beam in the scan corner.",
    "exit_defocus_waves": "The beam at the back aperture is collimated only if scan and tube lens are f_scan + f_tube apart.",
    "pupil_conjugate_shift_mm": "The scanner is imaged onto the back aperture only at the focal-plane distances.",
    "telecentricity_mrad": "Chief rays are parallel behind the scan lens only if the scanner is in its front focal plane.",
    "relay_length_mm": "At the ideal distances the relay is twice the sum of both focal lengths long.",
    "spot_diameter_um": "The beam is smallest at its waist and grows as sqrt(1 + (z / z_R)^2) away from it.",
    "waist_offset_mm": "The waist lies close to the back focal plane, shifted by the finite Rayleigh range.",
}
ASSUMPTIONS = {
    "all": ["Thin ideal lenses and first-order (paraxial) optics: no aberrations, thickness or dispersion.",
            "Gaussian TEM00 beam; clipping losses are power fractions without diffraction behind the aperture."],
    "expander": ["The input waist is at lens 1."],
    "expander_tube": ["The input waist is at lens 1.", "Lenses are equi-curved envelopes of index 1.5; the seat covers "
                      "1 mm of the lens radius.", "Threads, stress and thermal effects are not modelled."],
    "expander_tol": ["Independent normal errors, tolerance = 3 sigma.", "2000 samples with a fixed seed: the yield has a "
                     "statistical uncertainty, given as a 95 % interval in the engine details."],
    "scan": ["Losses of the three apertures are independent.", "Mirror outlines and lens aberrations are not modelled."],
    "beam_focus": ["The input beam has its waist at the stated distance before the lens."],
}

class EvaluationLimit(RuntimeError):
    pass


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def validate_case(case: dict) -> None:
    """Raises ValueError with every problem of a case at once."""
    kind = case.get("kind")
    if kind not in KINDS:
        raise ValueError(f"unknown system kind {kind!r}; supported: {', '.join(KINDS)}")
    design, errors, reqs = case.get("design") or {}, [], case.get("requirements") or []
    for k in PARAMETERS[kind]:
        v = design.get(k)
        if k == "focus_adjusted":
            if not isinstance(v, (bool, int)):
                errors.append(f"{k} must be true or false")
        elif not _number(v):
            errors.append(f"{k} must be a finite number")
    errors += [f"unknown parameter {k}" for k in sorted(set(design) - set(PARAMETERS[kind]))]
    ids, metrics = [q.get("id") for q in reqs], [q.get("metric") for q in reqs]
    if not ids or None in ids or len(set(ids)) != len(ids):
        errors.append("requirements need unique ids")
    if None in metrics or len(set(metrics)) != len(metrics):
        errors.append("give one requirement per metric (min and max together)")
    for q in reqs:
        lo, hi = q.get("min"), q.get("max")
        given = [x for x in (lo, hi) if x is not None]
        if not given or not all(map(_number, given)):
            errors.append(f"{q.get('id')}: min or max must be a finite number")
        elif len(given) == 2 and lo > hi:
            errors.append(f"{q.get('id')}: min is above max")
        unit = METRICS[kind].get(q.get("metric"), (None,))[0]
        if unit is not None and q.get("units", q.get("unit")) not in (None, unit):
            errors.append(f"{q.get('id')}: units must be {unit!r}")
    for k, a in (case.get("adjustable") or {}).items():
        if k not in PARAMETERS[kind]:
            errors.append(f"unknown adjustable parameter {k}")
        elif not isinstance(a, dict) or not all(_number(v) or (k == "focus_adjusted" and isinstance(v, bool)) for v in a.get("values") or ()):
            errors.append(f"{k}: values must be finite numbers")
        elif not (a.get("values") or (_number(a.get("min")) and _number(a.get("max")) and a["min"] <= a["max"])):
            errors.append(f"{k}: give values, or min and max")
    if errors:
        raise ValueError("; ".join(errors))


def violation(req: dict, value) -> dict | None:
    """None if the requirement is met, else its size; relative to the limit (absolute only when the limit is zero)."""
    if value is None or not math.isfinite(value):
        return {"direction": "not evaluable", "limit": None, "absolute": None, "relative": None, "measure": _NOT_EVALUATED}
    lo, hi = req.get("min"), req.get("max")
    for limit, amount, word in ((lo, 0.0 if lo is None else lo - value, "below"),
                                (hi, 0.0 if hi is None else value - hi, "above")):
        if amount > 0:
            rel = amount / abs(limit) if limit else None
            return {"direction": word, "limit": limit, "absolute": amount, "relative": rel,
                    "measure": min(_NOT_EVALUATED, amount if rel is None else rel)}
    return None


class _Tester:
    """Cached, counted access to the engines."""

    def __init__(self, case, evaluate_design, maximum):
        self.kind, self.reqs, self.maximum, self.count = case["kind"], case["requirements"], maximum, 0
        self.call = evaluate_design or (lambda d: evaluate(self.kind, d))
        self.cache = {}

    def view(self, reqs):
        """The same cache and counter, judged by other requirements."""
        v = _View()
        v.__dict__ = {"base": self, "kind": self.kind, "reqs": reqs}
        return v

    def __call__(self, design):
        key = tuple(sorted(design.items()))
        if key not in self.cache:
            if self.count >= self.maximum:
                raise EvaluationLimit
            self.count += 1
            r = self.call(dict(design))
            self.cache[key] = {"valid": r["valid"], "errors": list(r["errors"]), "metrics": dict(r["metrics"]),
                               "details": r.get("details") or {}}
        return self.cache[key]

    def failed(self, result):
        out = {}
        for q in self.reqs:
            if q["metric"] in METRICS[self.kind]:
                v = violation(q, result["metrics"].get(q["metric"]))
                if v:
                    out[q["id"]] = v
        return out


class _View(_Tester):
    def __init__(self):
        pass

    def __call__(self, design):
        return self.base(design)


def _trial(tester, ctx, base_failed, members, change):
    r = tester(ctx.design | change)
    left = tester.failed(r)
    ok, why = ctx.allowed({k: v for k, v in change.items() if v != ctx.design[k]})
    return {"members": members, "change": change, "result": r, "left": left, "allowed": ok, "not_allowed_because": why,
            "restored": [k for k in base_failed if k not in left], "broken": [k for k in left if k not in base_failed],
            "clears": not left, "measure": sum(v["measure"] for v in left.values())}


def _order(t):
    return (not t["clears"], len(t["left"]), not t["allowed"], t["measure"])


def _apply(tester, ctx, base_failed, members, start):
    """Trials of the last member on top of ``start`` (a change dictionary); stops at the first allowed clearing one."""
    design, out = ctx.design | start, []
    for c in members[-1].trials(design, tester(design)):
        out.append(_trial(tester, ctx, base_failed, members, start | c))
        if out[-1]["clears"] and out[-1]["allowed"]:
            break
    return sorted(out, key=_order)


def _key(members):
    return frozenset((h.id, h.parameters) for h in members)


def _singles(tester, ctx, base_failed, hyps):
    return [t for t in (_apply(tester, ctx, base_failed, (h,), {}) for h in hyps) if t]


def _helps(trial, before):
    """The change removes or reduces at least one of the failures ``before`` by more than 1 %."""
    return any(k not in trial["left"] or trial["left"][k]["measure"] < 0.99 * v["measure"] for k, v in before.items())


def _extend(tester, ctx, base_failed, states, sufficient):
    """Adds one cause to every partial explanation in ``states``.

    The candidate causes are derived again for the partly corrected design, so a fault that the first one hid is found.
    Sets that contain a sufficient smaller set are skipped: one of their members would be unnecessary."""
    out = {}
    try:
        for t in sorted(states, key=lambda t: t["measure"]):
            by_id = {q["id"]: q["metric"] for q in ctx.req.values()}
            here = Context(ctx.case | {"design": ctx.design | t["change"]}, t["result"], {by_id[k] for k in t["left"]}, tester)
            for h in hypotheses(here):
                members = t["members"] + (h,)
                key = _key(members)
                if len(key) < len(members) or any(k <= key for k in sufficient):
                    continue
                trials = _apply(tester, ctx, base_failed, members, t["change"])
                if trials and (key not in out or _order(trials[0]) < _order(out[key][0])):
                    out[key] = [x for x in trials[:2] if _helps(x, t["left"])]
                    if not out[key]:
                        del out[key]
    except EvaluationLimit:
        return out, False
    return out, True


def _explanations(tester, ctx, base_failed, singles):
    """All sufficient sets of the smallest size, plus larger ones that start from a cause with stronger evidence."""
    found = [t[0] for t in singles if t[0]["clears"]]
    states = [x for t in singles for x in t[:2] if not x["clears"] and _helps(x, base_failed)]
    if found:
        strongest = max(t["members"][0].evidence for t in found)
        states = [x for x in states if x["members"][0].evidence >= strongest + CLOSE_EVIDENCE]
        sizes = (2,)
    else:
        sizes = range(2, MAX_CAUSES + 1)
    for _ in sizes if states else ():
        level, complete = _extend(tester, ctx, base_failed, states, [_key(t["members"]) for t in found])
        found += [t[0] for t in level.values() if t[0]["clears"]]
        if found or not complete:
            return found, complete
        states = [x for t in level.values() for x in t]
    return found, True


def _evidence(t):
    return min(h.evidence for h in t["members"]), sum(h.evidence for h in t["members"])


def _describe(ctx, t):
    """Before-and-after evidence of one controlled change."""
    by_id = {q["id"]: q["metric"] for q in ctx.req.values()}
    shown = [k for k in by_id if k in t["restored"] or k in t["left"]]
    return {"causes": [h.id for h in t["members"]], "titles": [h.title for h in t["members"]],
            "changes": {k: {"from": ctx.design[k], "to": v, "unit": unit_of(k)} for k, v in t["change"].items()
                        if v != ctx.design[k]},
            "allowed": t["allowed"], "not_allowed_because": t["not_allowed_because"], "sufficient": t["clears"],
            "restores": t["restored"], "breaks": t["broken"],
            "still_failed": [k for k in t["left"] if k not in t["broken"]],
            "metrics": {k: {"metric": by_id[k], "before": ctx.value(by_id[k]), "after": t["result"]["metrics"].get(by_id[k])}
                        for k in shown},
            "engine_errors": t["result"]["errors"]}


def _loosest_tolerance(tester, ctx, base_failed, t):
    """The controlled change sets a tolerance to zero; bisection finds the loosest value that still passes."""
    names = [h.parameters[0] for h in t["members"] if h.id == "tolerance_too_loose"]
    lo, hi, best = 0.0, 1.0, t
    if names:
        for _ in range(7):
            mid = 0.5 * (lo + hi)
            c = _trial(tester, ctx, base_failed, t["members"], t["change"] | {n: mid * ctx.design[n] for n in names})
            lo, hi, best = (mid, hi, c) if c["clears"] else (lo, mid, best)
    return best


def _levers(tester, ctx, base_failed):
    """Corrective parameters that are not causes: they compensate the effect."""
    d, out = ctx.design, []
    if "yield" in ctx.failed:
        changes = [({"input_diameter_mm": d["input_diameter_mm"] * k}, "a smaller beam is less sensitive to defocus")
                   for k in (0.8, 0.6)]
        if not d["focus_adjusted"]:
            changes.insert(0, ({"focus_adjusted": True}, "refocusing every assembly compensates focal and spacing errors"))
        for c, note in changes:
            out.append(_describe(ctx, _trial(tester, ctx, base_failed, (), c)) | {"note": note})
    return out


def _sensitivities(tester, ctx, names):
    """Relative change of a failed metric per relative change of a parameter (central difference, step 0.1 %)."""
    rows, step = [], 1e-3
    metrics = sorted(m for m in ctx.failed if m not in ("yield", "buildable") and ctx.value(m) not in (None, 0))
    for p in names if metrics else ():
        v = ctx.design[p]
        if isinstance(v, bool) or not v:
            continue
        up, dn = (tester(ctx.design | {p: v * (1 + s)})["metrics"] for s in (step, -step))
        rows += [{"metric": m, "parameter": p, "elasticity": (up[m] - dn[m]) / (2 * step * ctx.value(m))}
                 for m in metrics if up.get(m) is not None and dn.get(m) is not None]
    return sorted((r for r in rows if abs(r["elasticity"]) > 1e-6), key=lambda r: (r["metric"], -abs(r["elasticity"])))


def _fmt(v, unit=""):
    return "not evaluable" if v is None else f"{v:.4g} {unit}".strip()


def _range_text(q, unit):
    lo, hi = q.get("min"), q.get("max")
    if lo is not None and hi is not None:
        return f"{_fmt(lo)} to {_fmt(hi, unit)}"
    return f">= {_fmt(lo, unit)}" if hi is None else f"<= {_fmt(hi, unit)}"


def _cause_text(ctx, h, t, scope="every failed requirement"):
    parts, together = [h.title + "."], len(t["members"]) > 1
    if h.departure:
        parts.append(f"{h.departure['quantity']} is {h.departure['value']:+.4g} {h.departure['unit']} instead of 0.")
    changed = {k: v for k, v in t["change"].items() if v != ctx.design[k]}
    named = {k: v for k, v in changed.items() if k in h.parameters or not together} or changed
    parts.append("Test: changing " + ", ".join(f"{k} from {_fmt(ctx.design[k], unit_of(k))} to {_fmt(v, unit_of(k))}"
                                              for k, v in named.items())
                 + (" together with the other causes" if together else "")
                 + f" restores {scope} in the recalculation.")
    return " ".join(parts) + f" Basis: {h.basis}."


def _explains(h, top, singles, failed):
    """Requirements linked to one member of a set: those it restores alone, or that no other member restores alone."""
    if len(top["members"]) == 1:
        return list(failed)
    restored = {_key(t["members"]): set(t["restored"]) for t in singles}
    others = set().union(*(restored.get(_key((m,)), set()) for m in top["members"] if m is not h))
    return [k for k in failed if k in restored.get(_key((h,)), set()) or k not in others]


def _explain(tester, case, reqs, base):
    """Tests the candidate causes of the failures of ``reqs``; nothing else enters."""
    view = tester.view(reqs)
    failed = view.failed(base)
    by_id = {q["id"]: q["metric"] for q in reqs}
    ctx = Context(case | {"requirements": reqs}, base, {by_id[k] for k in failed}, view)
    x = {"view": view, "ctx": ctx, "failed": failed, "hyps": [], "singles": [], "found": [], "levers": [], "complete": True}
    try:
        x["hyps"] = hypotheses(ctx)
        if failed:
            tests = _singles(view, ctx, failed, x["hyps"])
            x["singles"] = [t[0] for t in tests]
            x["found"], x["complete"] = _explanations(view, ctx, failed, tests)
            x["found"] = [_loosest_tolerance(view, ctx, failed, t) for t in x["found"]]
            x["levers"] = _levers(view, ctx, failed)
    except EvaluationLimit:
        x["complete"] = False
    x["found"].sort(key=lambda t: (len(t["members"]), *(-e for e in _evidence(t))))     # ties keep the order of causes.py
    return x


# metric of a contradictory requirement -> parameter that a designer turns to approach it
DRIVERS = {"fov_full_um": "scan_half_angle_deg", "pupil_fill": "beam_diameter_galvo_mm", "output_diameter_mm": "input_diameter_mm",
           "divergence_mrad": "input_diameter_mm", "spot_diameter_um": "input_diameter_mm"}


def _by_product(tester, ctx, failed, conflict, base, several):
    """A parameter driven towards a contradictory requirement that alone explains ``failed``, or None.

    One such parameter is a simpler explanation than several faults at once.  Against a single fault it counts only if turning
    it back does not move a contradictory requirement further out of its range."""
    def outside(r):
        return sum((violation(q, r["metrics"].get(q["metric"])) or {"measure": 0.0})["measure"] for q in conflict
                   if violation(q, base["metrics"].get(q["metric"])))
    for name in dict.fromkeys(DRIVERS[q["metric"]] for q in conflict if q["metric"] in DRIVERS):
        if name not in ctx.design:
            continue
        for k in (0.9, 0.75, 0.6, 0.4, 1.1, 1.35, 1.7):
            change = {name: ctx.design[name] * k}
            t = _trial(tester, ctx, failed, (), change)
            if t["clears"] and (several or outside(t["result"]) <= outside(base)):
                return change
    return None


def _out_of_range(t):
    """The change needs a value outside the stated range or list (a fixed part is another matter: it can be the fault)."""
    return any(not w.endswith("is fixed") for w in t["not_allowed_because"])


def _possible(ctx, t, reason, given_up=()):
    return [{"cause": h.id, "title": h.title, "parameters": list(h.parameters), "evidence": h.evidence, "basis": h.basis,
             "changes": {k: {"from": ctx.design[k], "to": v, "unit": unit_of(k)} for k, v in t["change"].items() if v != ctx.design[k]},
             "reason": reason, "if_given_up": list(given_up)} for h in t["members"]]


def _findings(case, failed, base, spec, causes, possible, compensating, by_id):
    """The six kinds of statement, kept apart."""
    disputed = {i for x in spec for i in x["core"]}
    kind = case["kind"]

    def shown(rid):
        q, v = by_id[rid], failed[rid]
        return {"requirement": rid, "metric": q["metric"], "value": base["metrics"].get(q["metric"]), "min": q["min"], "max": q["max"],
                "unit": METRICS[kind][q["metric"]][0], "relative": v["relative"], "direction": v["direction"]}
    explained = {i for c in causes for i in c["explains"]}
    return {
        "contradictory_specifications": [{"requirements": x["core"], "scope": x["scope"], "law": x["law"], "depends_on": x["depends_on"],
                                          "explanation": x["explanation"]} for x in spec],
        "demonstrated_violations": [shown(i) for i in failed if i not in disputed] + [{"requirement": None, "engine": e} for e in base["errors"]],
        "supported_root_causes": [{k: c[k] for k in ("id", "cause", "title", "parameters", "evidence", "certainty", "explains")} for c in causes],
        "possible_contributing_factors": possible,
        "unresolved_causes": [{"requirement": i, "metric": by_id[i]["metric"], "reason": "belongs to a contradictory specification"
                               if i in disputed else "no tested cause is supported"} for i in failed if i not in explained],
        "compensating_adjustments": compensating}


def _unique(rows):
    out = []
    for r in rows:
        if not any((r["cause"], r["parameters"]) == (o["cause"], o["parameters"]) for o in out):
            out.append(r)
    return out


def diagnose(case: dict, evaluate_design=None, max_evaluations: int = 150, sensitivities: bool = True) -> dict:
    """Diagnose ``case`` = {"kind", "design", "requirements", "adjustable" (optional)}; see docs/DIAGNOSIS.md.

    ``evaluate_design(design) -> {"valid", "errors", "metrics"[, "details"]}`` replaces the built-in engines, for example
    to count evaluations in one place.  At most ``max_evaluations`` designs are calculated."""
    validate_case(case)
    if max_evaluations < 1:
        raise ValueError("max_evaluations must be at least 1")
    case = canonical_case(case)
    kind, reqs, tester = case["kind"], case["requirements"], _Tester(case, evaluate_design, max_evaluations)
    base = tester(case["design"])
    failed = tester.failed(base)
    unknown = [q["id"] for q in reqs if q["metric"] not in METRICS[kind]]
    by_id = {q["id"]: q for q in reqs}
    limits = consistency.check(case) if case["adjustable"] else [x for x in consistency.check(case) if x["scope"] != "fixed_parts"]
    spec = [x for x in limits if x["scope"] != "fixed_parts"]
    possible, compensating, words = [], [], "every failed requirement"
    contradictory = any(x["scope"] == "requirements" for x in spec)
    x = _explain(tester, case, [] if contradictory else reqs, base)
    ctx, complete, supported = Context(case, base, {by_id[k]["metric"] for k in failed}, tester), x["complete"], []
    found, weak = x["found"], False
    if found:
        # One tested design meets everything, so the requirements do not contradict each other as such.
        top = found[0]
        weak = _out_of_range(top) and any(h.evidence < DEPARTURE for h in top["members"])
        if weak:
            possible += _possible(ctx, top, "sufficient only with a value outside the stated range or list, so the requirements may "
                                  "ask for more than the system offers")
        else:
            supported = [top]
    if spec and failed and not supported:
        disputed = {i for y in spec for i in y["requirements"]}
        rest = [q for q in reqs if q["id"] not in disputed and q["metric"] in METRICS[kind]]
        words = "every failed requirement outside the contradiction"
        x = _explain(tester, case, rest, base)
        complete &= x["complete"]
        if x["found"]:
            top, strong = x["found"][0], all(h.evidence >= DEPARTURE for h in x["found"][0]["members"])
            lever = None
            try:
                lever = None if strong else _by_product(x["view"], x["ctx"], x["failed"], [q for q in reqs if q["id"] in disputed], base,
                                                               len(top["members"]) > 1)
            except EvaluationLimit:
                complete, lever = False, {}
            rival = next((t for t in x["found"][1:] if _evidence(t)[0] >= max(DIRECT, _evidence(top)[0] - CLOSE_EVIDENCE)), None)
            if not strong and (rival or _evidence(top)[0] < DIRECT):
                possible += _possible(ctx, top, "the requirements outside the contradiction do not single it out")
                possible += _possible(ctx, rival, "another explanation with similar evidence") if rival else []
            elif _out_of_range(top) and not strong:
                possible += _possible(ctx, top, "sufficient only with a value outside the stated range or list")
            elif lever is not None:
                name = next(iter(lever), None)
                possible += _possible(ctx, top, "the failure can be a by-product of the contradictory requirements" + (
                    f": {name} = {lever[name]:.4g} alone removes it" if name else " (evaluation limit reached)"))
            else:
                supported = [top]
        stop, tester.maximum = tester.maximum, min(tester.maximum, tester.count + CONFLICT_SHARE)
        for group in consistency.removals(case, spec):
            y = _explain(tester, case, [q for q in reqs if q["id"] not in group and q["metric"] in METRICS[kind]], base)
            if not y["found"]:
                continue
            other = y["found"][0]
            possible += _possible(ctx, other, f"sufficient only if {' and '.join(group)} is given up", group)
            if supported and not strong and not _key(top["members"]) <= _key(other["members"]):
                supported = []                            # another cause explains these failures and more
                possible += _possible(ctx, top, f"another cause explains more if {' and '.join(group)} is given up")
        tester.maximum = stop
    causes, alternatives = [], []
    top = supported[0] if supported else None
    if top:
        rivals = [t for t in x["found"] if t is not top]
        close = [t for t in rivals if _evidence(top)[0] - _evidence(t)[0] < CLOSE_EVIDENCE]
        certainty = "ambiguous" if close else "identified"
        causes = [{"id": f"C{i}", "cause": h.id, "title": h.title, "parameters": list(h.parameters), "evidence": h.evidence,
                   "basis": h.basis, "departure": h.departure, "certainty": certainty,
                   "explains": _explains(h, top, x["singles"], x["failed"]),
                   "explanation": _cause_text(ctx, h, top, words)} for i, h in enumerate(top["members"], 1)]
        for t in close:
            possible += _possible(ctx, t, "another explanation with similar evidence")
    if found:
        first = found[0]
        alternatives = [_describe(ctx, t) | {"evidence": _evidence(t)[0], "basis": [h.basis for h in t["members"]],
                                             "ambiguous_with_primary": first is top and _evidence(first)[0] - _evidence(t)[0] < CLOSE_EVIDENCE}
                        for t in found[1:]]
        compensating = [_describe(ctx, t) | {"reason": "restores the requirements, but the evidence points to another cause"} for t in found[1:]
                        if first is top and _evidence(top)[0] - _evidence(t)[0] >= CLOSE_EVIDENCE]
    levers = [_describe(ctx, _trial(tester, ctx, failed, (), {k: v["to"] for k, v in c["changes"].items()})) | {"note": c["note"]}
              for c in x["levers"]] if x["levers"] else []
    compensating += [c | {"reason": c["note"]} for c in levers if c["restores"]]
    partial = [t for t in x["singles"] if t["restored"]]
    if not found and not top and not spec:
        possible += [p for t in partial for p in _possible(ctx, t, "its change restores " + ", ".join(t["restored"]) + ", but not every requirement")]
    named = {(c["cause"], tuple(c["parameters"])) for c in causes}
    possible = _unique([p for p in possible if (p["cause"], tuple(p["parameters"])) not in named])
    if not failed:
        status = "not_evaluable" if unknown else "compliant"
    elif spec and not (found and found[0] is top):
        status = "requirements_conflict"
    else:
        status = causes[0]["certainty"] if causes else "not_identified"
    sens = []
    if failed and sensitivities:
        used = [k for c in causes for k in c["parameters"]]
        names = used + [k for k in PARAMETERS[kind] if k not in used and (not ctx.adjustable or k in ctx.adjustable)]
        try:
            sens = _sensitivities(tester, ctx, names)
        except EvaluationLimit:
            pass
    correctives = [_describe(ctx, t) for t in found] + levers
    harmless = [h.departure | {"title": h.title} for h in x["hyps"] if h.departure and (h.id, h.parameters) not in named]
    diagnoses = []
    for rid, v in failed.items():
        q = by_id[rid]
        unit, meaning = METRICS[kind][q["metric"]]
        mine = [c for c in causes if rid in c["explains"]]
        proven = [y for y in limits if rid in y["requirements"]]
        text = [f"{meaning[0].upper()}{meaning[1:]}: {_fmt(ctx.value(q['metric']), unit)}, required {_range_text(q, unit)}.",
                LAWS[q["metric"]]]
        text += [c["explanation"] for c in mine]
        text += [("Conflict: " if y["scope"] != "fixed_parts" else "Blocked by fixed parts (" + ", ".join(y["depends_on"]) + "): ") + y["explanation"]
                 + ("" if y["best_reachable"] is None else f" Best reachable: {_fmt(y['best_reachable'], y['unit'])}.") for y in proven]
        if v["direction"] == "not evaluable":
            text.append("The engines reject this design: " + "; ".join(base["errors"]) + ".")
        if not mine and not proven:
            text.append("No tested cause explains this failure within the model; the cause is not identified.")
        diagnoses.append({
            "requirement": rid, "metric": q["metric"], "required": {"min": q["min"], "max": q["max"], "unit": unit},
            "calculated": {"value": ctx.value(q["metric"]), "unit": unit},
            "violation": {k: v[k] for k in ("direction", "limit", "absolute", "relative")} | {"unit": unit},
            "symptom": meaning, "root_cause_supported": bool(mine), "causes": [c["id"] for c in mine],
            "explanation": " ".join(text),
            "evidence": {"controlled_changes": [_describe(ctx, _trial(tester, ctx, failed, t["members"], t["change"])) for t in (
                             [top] if mine else [t for t in x["singles"] if rid in t["restored"]])],
                         "sensitivities": [s for s in sens if s["metric"] == q["metric"]], "limits": proven},
            "corrective_parameters": [{"changes": c["changes"], "sufficient": c["sufficient"], "allowed": c["allowed"],
                                       "breaks": c["breaks"]} for c in correctives if rid in c["restores"]],
            "assumptions": ASSUMPTIONS["all"] + ASSUMPTIONS[kind]})
    full = [_trial(tester, ctx, failed, t["members"], t["change"]) for t in x["singles"]]      # judged by all requirements
    return {"schema": SCHEMA, "kind": kind, "status": status, "design": case["design"], "valid": base["valid"],
            "engine_errors": base["errors"], "metrics": base["metrics"], "details": base["details"],
            "failed": list(failed), "not_evaluable": unknown,
            "findings": _findings(case, failed, base, spec, causes, possible, compensating, by_id),
            "margins": margin_table(reqs, base["metrics"], METRICS[kind]),
            "diagnoses": diagnoses, "root_causes": causes,
            "alternative_explanations": alternatives, "limits": limits,
            "partial_changes": [] if found else [_describe(ctx, t) for t in full if t["restored"]],
            "corrective_candidates": correctives, "departures_without_effect": harmless,
            "tested_causes": [_describe(ctx, t) | {"evidence": t["members"][0].evidence, "basis": t["members"][0].basis} for t in full],
            "sensitivities": sens, "assumptions": ASSUMPTIONS["all"] + ASSUMPTIONS[kind],
            "search_complete": complete, "evaluations": tester.count}
