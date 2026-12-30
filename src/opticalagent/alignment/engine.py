"""Alignment study: sweeps of every hardware property -> required accuracy -> verification with new random numbers -> alternatives.

Three sets of random numbers never mix: ``alignment_selection`` ranks designs, ``alignment_sweep`` draws the curves and finds the required accuracy,
``alignment_verification`` gives the numbers that are reported as yield.  All points of one set see the same parts (common random numbers)."""
from __future__ import annotations

import math

import numpy as np
from opticalagent_core.digest import digest

from ..coupled.schema import _copy
from ..robust import statistics as st
from ..robust import study as robust_study
from ..robust.engine import _Study
from .decision import RULE, classify_levels, decide, shared
from .simulate import CENTRATION, CONDITIONS, USE, Line, simulate
from .study import MEANING, AlignmentError, prepare

RESULT = "opticalagent.alignment_result/2"                        # /2: PASS, FAIL or INCONCLUSIVE for every condition and every level
UM = 1e-3
LIMITS_OF_MODEL = (
    "all adjusters, instruments and tolerances are invented for the demonstration; none is a product",
    "the ideal compensation knows the true errors and is an upper bound, not a prediction",
    "the practical yield is a prediction for the stated procedure and hardware only; nothing was built or measured",
    "confidence bounds cover the finite number of samples, not wrong assumptions",
    "rigid parts; no friction, no slow drift, no temperature, no tilt of the cell when it is moved",
    "the errors of hardware and instruments are normal, uniform or constant as stated; real screws and sensors can behave differently",
    "first-order optics; the aberration is that of the centred lenses on the axis")
# name: (title, unit, levels, meaning).  A level is written into the hardware by ``_apply``.
SWEEPS = {
    "lateral_accuracy": ("Lateral setting error, without a procedure", "um", (5, 10, 20, 50, 80, 100, 110, 120, 150, 200, 300), "three standard deviations of the final error per axis, added to the exact compensation"),
    "lateral_grade": ("Lateral adjuster grade", "um", (1, 2, 5, 10, 20, 30, 40, 50, 60, 70, 80, 100, 150, 200, 300), "resolution g with backlash 2 g, repeatability 0.3 g and lock shift 0.5 g"),
    "lateral_resolution": ("Lateral resolution alone", "um", (1, 2, 5, 10, 20, 50, 100, 125, 150, 160, 175, 200, 300), "step of the lateral setting"),
    "lateral_backlash": ("Lateral backlash", "um", (0, 10, 20, 50, 100, 200, 500), "approach from one side"),
    "lateral_backlash_both_sides": ("Lateral backlash, approach from both sides", "um", (0, 10, 20, 50, 100, 200, 500), "the procedure ignores the play and relies on repeated observation"),
    "lateral_repeatability": ("Lateral repeatability", "um", (0, 3, 10, 20, 30, 40, 50, 75), "standard deviation per movement"),
    "lateral_lock_shift": ("Shift when the lateral adjuster is locked", "um", (0, 5, 10, 20, 30, 40, 50, 75), "standard deviation per axis"),
    "pointing_reference": ("Residual pointing uncertainty of the reference axis", "mrad", (0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3), "standard deviation per axis, never visible to the procedure"),
    "pointing_noise": ("Pointing noise", "mrad", (0, 0.02, 0.05, 0.1, 0.2, 0.4), "standard deviation of one reading"),
    "coupling": ("Coupling of the adjusters", "times", (0, 1, 5, 10, 20), "factor on all three coupling terms"),
    "axial_resolution": ("Axial resolution", "um", (5, 20, 50, 100, 200, 300, 400, 600), "step of the axial setting"),
    "axial_backlash": ("Axial backlash", "um", (0, 50, 200, 500, 1000), "approach from one side"),
    "curvature_bias": ("Constant error of the wavefront sensor", "1/m", (0, 0.0005, 0.001, 0.0015, 0.002, 0.003, 0.004), "standard deviation"),
    "lateral_travel": ("Lateral travel", "mm", (0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.43), "largest displacement of the cell from the housing axis"),
    "axial_travel": ("Axial travel, half range", "mm", (0.25, 0.5, 1, 1.5, 2, 3, 5), "around the middle of the adjuster")}
FALLING = {k for k in SWEEPS if k not in ("lateral_travel", "axial_travel")}                        # a larger value is worse
GRADES = (10, 50, 70, 100, 150, 200, 250, 300)                                                          # um, for the comparison of designs
TIGHTER = (0.1, 0.15, 0.2, 0.3, 0.5, 0.7)                                                               # mrad
CAUSES = {
    "as stated": {},
    "all quantities independent": {"lens diameter": None, "cell bore": None, "cell outer diameter": None},
    "both focal lengths err together": {"focal length": {"cause": "lens production run", "loading": 0.95}},
    "both cells made in the same chuck": {"mount runout": {"cause": "chuck", "loading": 1.0}},
    "both lenses decentred to the same side": {"lens centration": {"cause": "centring machine", "loading": 1.0}},
    "strong common causes everywhere": {"focal length": {"cause": "lens production run", "loading": 0.95}, "lens thickness": {"cause": "lens production run 2", "loading": 0.95},
                                        "lens diameter": {"cause": "lens edging batch", "loading": 0.95}, "lens centration": {"cause": "centring machine", "loading": 0.95},
                                        "cell bore": {"cause": "boring tool setting", "loading": 0.95}, "cell outer diameter": {"cause": "turning tool setting", "loading": 0.95},
                                        "cell seat thickness": {"cause": "facing tool setting", "loading": 0.95}, "mount runout": {"cause": "chuck", "loading": 0.95}}}


def grade(hw: dict, um: float) -> dict:
    """Lateral adjuster whose four errors grow together."""
    h = _copy(hw)
    h["lateral"] = {"resolution_mm": um * UM, "backlash_mm": 2 * um * UM, "repeatability_mm": 0.3 * um * UM, "lock_shift_mm": 0.5 * um * UM}
    return h


def _apply(name: str, v: float, base: dict) -> dict:
    p = _copy(base)
    h = p["hardware"]
    if name == "lateral_accuracy":
        return p | {"condition": "stated", "setting_scale": v / 20.0, "scale_axial": False}      # the robust study states 20 um for three standard deviations
    if name == "lateral_grade":
        p["hardware"] = grade(h, v)
    elif name.startswith("lateral_backlash"):
        h["lateral"]["backlash_mm"] = v * UM
        p["procedure"]["one_sided"] = p["procedure"]["one_sided"] and name == "lateral_backlash"
    elif name in ("lateral_resolution", "lateral_repeatability", "lateral_lock_shift", "axial_resolution", "axial_backlash"):
        part, key = name.split("_", 1)
        h[part][key + "_mm"] = v * UM
    elif name == "pointing_reference":
        h["observation"]["pointing_reference_mrad"] = v
    elif name == "pointing_noise":
        h["observation"]["pointing_noise_mrad"] = v
    elif name == "curvature_bias":
        h["observation"]["curvature_bias_per_m"] = v
    elif name == "coupling":
        h["coupling"] = {k: v * x for k, x in h["coupling"].items()}
    else:
        p[{"lateral_travel": "lateral_travel_mm", "axial_travel": "axial_half_travel_mm"}[name]] = v
    return p


def _row(r: dict, confidence: float) -> dict:
    """Numbers of one simulated point."""
    k, n, use = int(r["ok"].sum()), len(r["ok"]), {q: r["use"][:, i] for i, q in enumerate(USE)}
    fails: dict = {}
    for f in r["failed"]:
        for q in f:
            fails[q] = fails.get(q, 0) + 1
    out = {"passed": k, "samples": n, "yield": k / n, "lower_bound": st.lower_bound(k, n, confidence), "upper_bound": st.upper_bound(k, n, confidence), "failure_modes": dict(sorted(fails.items(), key=lambda q: (-q[1], q[0]))),
           "pointing_mrad": st.spread(np.hypot(use["pointing_x_mrad"], use["pointing_y_mrad"]))}
    if np.isfinite(use["lateral_error_mm"]).any():
        out["lateral_error_mm"] = st.spread(use["lateral_error_mm"])
    if np.isfinite(use["moves"]).any():
        acc = use["accepted"] > 0
        out |= {"moves_mean": float(use["moves"].mean()), "rounds_mean": float(use["rounds"].mean()), "reworked": int((use["rework"] > 0).sum()), "stop_felt": int((use["stop_felt"] > 0).sum()),
                "test": {"accepted": int(acc.sum()), "accepted_but_bad": int((acc & ~r["ok"]).sum()), "rejected_but_good": int((~acc & r["ok"]).sum())},
                "path_broken": int((use["path_ok"] == 0).sum()), "axial_change_mm": st.spread(use["axial_change_mm"])}
        if np.isfinite(use["lateral_place_mm"]).any():
            out |= {"lateral_place_mm": st.spread(use["lateral_place_mm"]), "smallest_gap_mm": st.spread(use["smallest_gap_mm"])}
    return out


def crossing(levels, yields, target: float) -> float | None:
    """Level at which the curve passes the target, linear between the simulated levels; for information, never a proof."""
    for a, b, p, q in zip(levels, levels[1:], yields, yields[1:]):
        if (p - target) * (q - target) <= 0 and p != q:
            return a + (b - a) * (target - p) / (q - p)
    return None


def required(name: str, levels, rows: list[dict], target: float) -> dict:
    """Search on one curve: the least demanding level whose own lower bound reaches the target, provided that every more demanding one does too.

    It only chooses the two levels that are simulated again with new samples.  The statement about a level is its classification (``decision``).

    A travel can also be too large, because the cell then needs room that the bore does not have; such levels are listed and not used."""
    order, too_large = list(range(len(levels))), []
    if name not in FALLING:
        order = order[::-1]
        while len(order) > 1 and rows[order[0]]["lower_bound"] < target:
            too_large.append(levels[order.pop(0)])
        if rows[order[0]]["lower_bound"] < target:
            too_large = []
    keep = sorted(order)
    cross = crossing([levels[i] for i in keep], [rows[i]["yield"] for i in keep], target)
    good, bad = None, None
    for i in order:
        if rows[i]["lower_bound"] < target:
            bad = levels[i]
            break
        good = levels[i]
    return {"level": good, "next_level": bad, "crossing": cross} | ({"too_large": too_large} if too_large else {})


def _locate(q: _Study, d: dict) -> dict:
    arch = next(((i, a) for i, a in enumerate(q.run.archs) if a.name == d["architecture"]), None)
    if arch is None:
        raise AlignmentError([f"no architecture {d['architecture']!r}"])
    i, a = arch
    try:
        pick = tuple([o["label"] for o in v["options"]].index(d["options"][v["name"]]) for v in a.choices)
        x = q.search.at(i, pick, tuple(float(v) for v in d.get("values", ())))
    except (KeyError, ValueError, IndexError) as exc:
        raise AlignmentError([f"design: {exc}"]) from exc
    if x["state"] != "feasible" or not q.usable(x):
        raise AlignmentError(["the design does not meet the nominal requirements, or a tolerance is not known"])
    return x


def trace(line: Line, i: int) -> dict:
    """One alignment step by step, for a demonstration.  Observations and hidden truth are kept apart by name."""
    from .bench import observables
    from .procedure import align
    b, x = line.bench(i)
    start, first = _copy(b.c), observables(b.c)
    r = align(b.port(), line.known, line.p["procedure"])
    steps, at = [], [float(v) for v in b.start]
    for s in b.log:
        c = _copy(start)
        at = s["hidden_position_mm"]
        next(p for p in c["stack"] if p.get("id") == b.part["id"])["length_mm"] = at[0]
        e = next(e for e in c["lenses"] if e["id"] == b.lens["id"])
        e["decenter_mm"], e["decenter_y_mm"] = b.base[0] + at[1], b.base[1] + at[2]
        k, px, py = observables(c)
        steps.append({"call": s["call"], "seen_by_the_procedure": s["answer"], "hidden_truth": {"position_mm": at, "curvature_per_m": k, "pointing_mrad": [px, py]}})
    return {"assembly": i, "purpose": line.purpose, "seed": line.seed, "note": "synthetic; the hidden truth is recorded for display only and was never given to the procedure", "known_to_the_procedure": line.known,
            "before": {"curvature_per_m": first[0], "pointing_mrad": list(first[1:]), "config": start}, "steps": steps, "after": {"config": b.c, "passes": bool(line.one(i)["ok"])}, "procedure_result": r}


def run_alignment(study: dict, log=None, mapper=map) -> tuple[dict, dict]:
    """(result, samples).  The result is plain JSON data."""
    s, log = prepare(study), log or (lambda text: None)
    rs = robust_study(s["study"])
    q, b = _Study(rs, None, lambda text: None, mapper), s["budget"]
    target, confidence = q.s["acceptance"]["min_yield"], q.s["acceptance"]["confidence"]
    complete = q.search.run()
    pool = [d for d in q.search.archive if d["state"] == "feasible" and q.usable(d)]
    d, ref = _locate(q, s["design"]), _locate(q, s["reference"]) if "reference" in s else None
    var, arch = q.s["variation"], lambda x: q.run.archs[x["arch"]]                                              # noqa: E731
    base = {"condition": "practical", "hardware": s["hardware"], "procedure": s["procedure"]}
    moves = any(p.get("lateral_travel_mm") for p in d["config"]["stack"])
    if not moves:
        raise AlignmentError(["the design has no lateral adjustment"])
    run = lambda asked, n, purpose: simulate([(arch(x), x, p) for x, p in asked], var, n, b["seed"], purpose, mapper)              # noqa: E731
    row = lambda r: _row(r, confidence)                                                                         # noqa: E731

    log("sweeps")
    asked, where = [], []
    for name, (_, _, levels, _) in SWEEPS.items():
        for v in levels:
            asked.append((d, _apply(name, v, base)))
            where.append(name)
    res, sweeps = run(asked, b["sweep_samples"], "alignment_sweep"), {}
    for name, (title, unit, levels, meaning) in SWEEPS.items():
        rows = [row(r) for w, r in zip(where, res) if w == name]
        sweeps[name] = {"title": title, "unit": unit, "meaning": meaning, "levels": list(levels), "points": rows, "required": required(name, levels, rows, target)}

    log("tighter and looser direction limits")
    levels = SWEEPS["lateral_grade"][2]
    grid = [(t, g) for t in TIGHTER for g in levels]
    res = [row(r) for r in run([(d, _apply("lateral_grade", g, base) | {"pointing_limit_mrad": t}) for t, g in grid], b["sweep_samples"], "alignment_sweep")]
    limits = [{"pointing_limit_mrad": t, "levels": list(levels), "passed": [r["passed"] for (u, _), r in zip(grid, res) if u == t], "samples": b["sweep_samples"], "yield": [r["yield"] for (u, _), r in zip(grid, res) if u == t], "lower_bound": [r["lower_bound"] for (u, _), r in zip(grid, res) if u == t],
               "required": required("lateral_grade", levels, [r for (u, _), r in zip(grid, res) if u == t], target),
               "classification": classify_levels(levels, [r for (u, _), r in zip(grid, res) if u == t], target, shared(confidence, len(grid)))} for t in TIGHTER]

    log("procedures")
    full = s["procedure"]
    ways = {"one round, no test": full | {"cycles": 1, "rework": 0}, "two rounds": full | {"cycles": 2, "rework": 0}, "five rounds, both sides": full | {"one_sided": False, "rework": 0},
            "five rounds": full | {"rework": 0}, "five rounds and one rework": full | {"rework": 1}}
    asked = [(d, base | {"procedure": w, "hardware": h}) for h in (s["hardware"], grade(s["hardware"], 50)) for w in ways.values()]
    res = [row(r) for r in run(asked, b["sweep_samples"], "alignment_sweep")]
    procedures = [{"procedure": k, "lateral_grade": g, **r} for (g, k), r in zip([(g, k) for g in ("as stated", "50 um") for k in ways], res)]

    log("definitions of the centration angle")
    pair = {"design": d} | ({"reference": ref} if ref else {})
    combos = [(w, k, z) for w in pair for k in CENTRATION for z in ("as_stated", "at_limit")]
    res = run([(pair[w], base | {"centration": k, "centration_size": z}) for w, k, z in combos], b["sweep_samples"], "alignment_sweep")
    centration = [{"which": w, "definition": k, "size": z, **row(r)} for (w, k, z), r in zip(combos, res)]

    log("shared causes")
    combos = [(w, k) for w in pair for k in CAUSES]
    res = run([(pair[w], base | ({"common": CAUSES[k]} if CAUSES[k] else {})) for w, k in combos], b["sweep_samples"], "alignment_sweep")
    causes = [{"which": w, "assumption": k, "changed": CAUSES[k], **row(r)} for (w, k), r in zip(combos, res)]
    batch = [(name, key, size, k) for name, key, sizes in (("pointing reference", "pointing_reference_mrad", (0.05, 0.15)), ("wavefront sensor", "curvature_bias_per_m", (0.0005, 0.0015))) for size in sizes for k in (0, 1, 2, 2.5, 3)]
    asked = []
    for name, key, size, k in batch:
        p = _copy(base)
        p["hardware"]["observation"][key] = size
        asked.append((d, p | {"bias": [0, k, 0] if name == "pointing reference" else [k, 0, 0]}))
    batches = [{"instrument": name, "standard_deviation": size, "error_in_standard_deviations": k, **row(r)} for (name, _, size, k), r in zip(batch, run(asked, b["sweep_samples"], "alignment_sweep"))]

    log(f"{len(pool)} designs with {len(GRADES)} adjuster grades")
    side = {x["number"]: any(p.get("lateral_travel_mm") for p in x["config"]["stack"]) for x in pool}
    combos = [(x, g) for x in pool for g in (GRADES if side[x["number"]] else GRADES[:1])]
    res = run([(x, _apply("lateral_grade", g, base)) for x, g in combos], b["selection_samples"], "alignment_selection")
    seen = {(x["number"], g): int(r["ok"].sum()) for (x, g), r in zip(combos, res)}
    order = lambda x, g: (-seen[(x["number"], g if side[x["number"]] else GRADES[0])], *q.nominal_key(x))                      # noqa: E731
    lead = {g: {t: min((x for x in pool if side[x["number"]] == (t == "adjustable")), key=lambda x: order(x, g), default=None) for t in ("adjustable", "fixed")} for g in GRADES}
    mine = {x["number"]: x for x in [d, *([ref] if ref else []), *(x for v in lead.values() for x in v.values() if x)]}
    combos = [(x, g) for x in mine.values() for g in (GRADES if side[x["number"]] else GRADES[:1])]
    res = run([(x, _apply("lateral_grade", g, base)) for x, g in combos], b["sweep_samples"], "alignment_verification")
    got = {(x["number"], g): r for (x, g), r in zip(combos, res)}
    table = []
    for g in GRADES:
        rows = {n: got[(n, g if side[n] else GRADES[0])] for n in mine}
        best = max(rows, key=lambda n: (int(rows[n]["ok"].sum()), n == d["number"]))
        table.append({"lateral_grade_um": g, "chosen_in_selection": {t: x and {"design": x["number"], "passed": seen[(x["number"], g if side[x["number"]] else GRADES[0])], "samples": b["selection_samples"]} for t, x in lead[g].items()},
                      "verified": {str(n): {k: v for k, v in row(r).items() if k in ("passed", "samples", "yield", "lower_bound", "upper_bound")} for n, r in rows.items()}, "best": best,
                      "best_minus_design": st.paired(rows[best]["ok"], rows[d["number"]]["ok"])})
    designs = {"feasible": len(pool), "with_lateral_adjustment": sum(side.values()), "search_complete": complete, "by_grade": table,
               "described": {str(n): {"architecture": x["architecture"], "options": arch(x).describe(x["pick"]), "optical_figure": q.figure(x), "envelope_length_mm": x["metrics"]["envelope_length_mm"], "lateral": side[n]} for n, x in mine.items()}}

    log("verification")
    points = {"nothing adjusted": (d, base | {"condition": "none"}), "ideal, axial only": (d, base | {"condition": "ideal", "lateral": False}), "ideal compensation": (d, base | {"condition": "ideal"}),
              "stated setting errors": (d, base | {"condition": "stated"}), "practical, axial only": (d, base | {"lateral": False}), "practical alignment": (d, base | {"check_path": True})}
    again: dict = {}
    for name in ("lateral_accuracy", "lateral_grade", "lateral_resolution", "pointing_reference"):
        r = sweeps[name]["required"]
        for tag, v in (("required", r["level"]), ("next coarser", r["next_level"])):
            if v is not None:
                key = f"{SWEEPS[name][0]}: {tag}, {v:g} {SWEEPS[name][1]}"
                points[key] = (d, _apply(name, v, base))
                again.setdefault(name, {})[v] = key
    if ref:
        points |= {"reference, ideal": (ref, base | {"condition": "ideal"}), "reference, practical": (ref, base)}
    res = dict(zip(points, run(list(points.values()), b["verify_samples"], "alignment_verification")))
    each = shared(confidence, len(points))
    verified = {k: {**_row(r, each), "design": points[k][0]["number"], "condition": points[k][1]["condition"], "decision": decide(int(r["ok"].sum()), b["verify_samples"], target, each)} for k, r in res.items()}
    n_curve = sum(len(s["points"]) for s in sweeps.values())
    for name, w in sweeps.items():
        w["classification"] = classify_levels(w["levels"], w["points"], target, shared(confidence, n_curve), name in FALLING, {v: verified[k]["decision"] for v, k in again.get(name, {}).items()})
    ideal, real = res["ideal compensation"], res["practical alignment"]
    gap = st.paired(ideal["ok"], real["ok"])
    line = Line(arch(d), d, var, base, b["seed"], "alignment_verification", 200)
    size = [math.hypot(*_direction(line, i)) for i in range(200)]
    show = int(np.argsort(size)[150])                                                                      # a clearly misaligned assembly, not the worst
    samples = {f"{k.replace(' ', '_').replace(',', '').replace(':', '')}_{t}": (r["ok"] if t == "pass" else r["use"].astype(np.float32)) for k, r in res.items() for t in ("pass", "use")} | {"use_names": np.array(USE)}
    v = verified["practical alignment"]
    return {"schema": RESULT, "name": s["name"], "description": s.get("description", ""), "study": s, "study_sha256": digest(study), "robust_study": s["study"], "design": d["number"], "reference_design": ref and ref["number"], "config": d["config"],
            "hardware_class": s["hardware"]["class"], "status": v["decision"]["state"], "rule": list(RULE),
            "summary": f"practical alignment: {v['passed']} of {v['samples']} new simulated assemblies pass ({100 * v['yield']:.2f} %); {v['decision']['text']}", "required_yield": target, "conditions": CONDITIONS, "confidence_each": each,
            "simultaneous": f"{len(points)} statements were verified; each bound has the confidence {each:.5f}, so all of them hold together with {confidence:g}",
            "curve_confidence_each": shared(confidence, n_curve), "limit_confidence_each": shared(confidence, len(grid)),
            "curve_simultaneous": f"the {n_curve} points of the property curves are a family of their own, each bound with the confidence {shared(confidence, n_curve):.5f}; so are the {len(grid)} points for other direction limits, with {shared(confidence, len(grid)):.5f}", "verified": verified,
            "ideal_minus_practical": gap, "known_to_the_procedure": line.known, "sweeps": sweeps, "pointing_limits": limits, "procedures": procedures, "centration": centration, "centration_definitions": CENTRATION, "shared_causes": causes, "same_bench_for_a_batch": batches,
            "designs": designs, "trace": trace(line, show), "meaning": MEANING, "limits_of_model": list(LIMITS_OF_MODEL), "seeds": b}, samples


def _direction(line: Line, i: int) -> tuple[float, float]:
    from .bench import observables
    return observables(line.bench(i)[0].c)[1:]


__all__ = ["CAUSES", "GRADES", "RESULT", "SWEEPS", "crossing", "grade", "required", "run_alignment", "trace"]
