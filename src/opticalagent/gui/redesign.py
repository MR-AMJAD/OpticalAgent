"""Diagnosis and redesign for the application: worked examples, before-and-after figures, acceptance and report.

The calculations are those of ``opticalagent.diagnosis`` and ``opticalagent.redesign``, unchanged.  This module only prepares
their results for the page and the report, and draws every figure from the same engine functions.
"""
from __future__ import annotations

import json
import math
import platform
import re
import sys
import time
from pathlib import Path

from optomechanicaldesigner.assembly import Element, build
from opticalagent_core import figure as fg
from opticalagent_core import gaussian as g
from opticalagent_core.figure import SERIES, Figure

from .. import __version__
from ..diagnosis import METRICS, PARAMETERS, evaluate, validate_case
from ..diagnosis.systems import SEAT_LIP_MM, unit_of
from ..redesign import accept, redesign
from ..redesign.search import failed, margin
from . import reporting
from .modules import MODULES, ViewError, resolve

EXAMPLES = json.loads((Path(__file__).resolve().parent / "static" / "redesign_examples.json").read_text(encoding="utf-8"))
KINDS = {"beam_focus": "Focused Gaussian beam", "expander": "Gaussian beam expander or relay",
         "expander_tube": "Beam expander in a lens tube", "expander_tol": "Beam expander with manufacturing tolerances",
         "scan": "Scanning microscope relay"}
PARAMETER_TITLES = {
    "wavelength_nm": "wavelength", "input_diameter_mm": "input beam diameter", "waist_to_lens_mm": "beam waist to lens",
    "f_mm": "focal length", "lens_to_target_mm": "lens to target", "ca_mm": "lens aperture", "f1_mm": "focal length 1",
    "f2_mm": "focal length 2", "spacing_mm": "lens spacing", "ca1_mm": "aperture 1", "ca2_mm": "aperture 2",
    "lens1_diameter_mm": "lens 1 diameter", "lens2_diameter_mm": "lens 2 diameter", "edge1_mm": "lens 1 edge thickness",
    "edge2_mm": "lens 2 edge thickness", "wall_mm": "cell wall", "tube_wall_mm": "tube wall",
    "focal_tolerance_rel": "relative focal length tolerance", "spacing_tolerance_mm": "spacing tolerance",
    "decentre_tolerance_mm": "decentre tolerance", "focus_adjusted": "focus adjusted after assembly",
    "max_defocus_waves": "defocus limit", "max_pointing_mrad": "pointing limit", "objective_NA": "objective NA",
    "objective_magnification": "objective magnification", "tube_reference_mm": "reference tube lens",
    "n_medium": "immersion index", "beam_diameter_galvo_mm": "beam at scanner", "scan_lens_f_mm": "scan lens focal length",
    "tube_lens_f_mm": "tube lens focal length", "scan_lens_ca_mm": "scan lens aperture", "tube_lens_ca_mm": "tube lens aperture",
    "scan_half_angle_deg": "scan half-angle", "galvo_separation_mm": "mirror separation",
    "galvo_to_scan_lens_mm": "scanner to scan lens", "relay_spacing_mm": "scan lens to tube lens",
    "tube_to_objective_mm": "tube lens to objective"}
METRIC_TITLES = {
    "spot_diameter_um": "spot diameter", "waist_offset_mm": "target to waist distance", "clip_loss_max": "largest clipping loss",
    "magnification": "magnification", "output_diameter_mm": "output beam diameter", "defocus_waves": "output defocus",
    "divergence_mrad": "output divergence", "length_mm": "lens spacing", "buildable": "parts fit without interference",
    "tube_length_mm": "tube length", "tube_outer_diameter_mm": "tube outer diameter",
    "min_beam_clearance_mm": "smallest beam clearance", "yield": "manufacturing yield", "na_margin": "immersion index minus NA",
    "pupil_fill": "pupil fill", "fov_full_um": "full field of view", "pupil_walk_pct": "pupil walk",
    "transmission": "transmission, scan corner", "exit_defocus_waves": "defocus at the objective",
    "pupil_conjugate_shift_mm": "scanner image to back aperture", "telecentricity_mrad": "chief-ray angle behind scan lens",
    "relay_length_mm": "relay length"}
CONFLICT_NOTE = ("The requirements conflict, so no change can meet all of them. The causes below are shown by the requirements outside "
                 "the conflict alone. Correcting them does not remove the conflict.")
FIXED_NOTE = "Fixed parts or stated ranges block every solution. The cause below stays supported by recalculation."
_PLAIN = {"magnification", "yield", "transmission", "buildable"}           # already words of the sentences
_TITLES = {k: v for k, v in {**METRIC_TITLES, **PARAMETER_TITLES}.items() if k not in _PLAIN}
_NAMES = re.compile(r"\b(" + "|".join(sorted(_TITLES, key=len, reverse=True)) + r")\b")


def words(text: str) -> str:
    """Engine sentences with readable names instead of parameter identifiers."""
    return _NAMES.sub(lambda m: _TITLES[m[0]], text)


def bounds() -> dict:
    """Search bounds per system kind, taken from the first example of that kind."""
    out = {}
    for e in EXAMPLES:
        for k, b in e["case"]["adjustable"].items():
            out.setdefault(e["case"]["kind"], {}).setdefault(k, b)
    return out


def description() -> dict:
    """What the page needs to build its forms."""
    return {"examples": EXAMPLES, "bounds": bounds(),
            "kinds": {k: {"title": t, "parameters": {p: {"title": PARAMETER_TITLES[p], "unit": unit_of(p)} for p in PARAMETERS[k]},
                          "metrics": {m: {"title": METRIC_TITLES[m], "unit": u, "meaning": d} for m, (u, d) in METRICS[k].items()}}
                      for k, t in KINDS.items()}}


# ------------------------------------------------------------------ the case of a project
def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _plain(x):
    """Numbers as float: a browser sends 1300 for 1300.0, and the digest of a result must not depend on that."""
    return float(x) if isinstance(x, int) and not isinstance(x, bool) else x


def _bound(name: str, b) -> dict:
    title = PARAMETER_TITLES[name]
    if not isinstance(b, dict):
        raise ViewError(f"{title}: bounds are missing")
    if "values" in b:
        v = b["values"]
        if not isinstance(v, list) or not 1 <= len(v) <= 60 or not all(_number(x) or (name == "focus_adjusted" and isinstance(x, bool)) for x in v):
            raise ViewError(f"{title}: list one to sixty numbers")
        return {"values": sorted(_plain(x) for x in v)}
    lo, hi = b.get("min"), b.get("max")
    if not (_number(lo) and _number(hi) and lo <= hi):
        raise ViewError(f"{title}: give a lower and an upper bound")
    return {"min": _plain(lo), "max": _plain(hi)}


def check_case(case) -> dict:
    """Normalised copy of a case; raises ViewError with the reason."""
    if not isinstance(case, dict):
        raise ViewError("the redesign case must be an object")
    try:
        validate_case(case)
    except (ValueError, TypeError, AttributeError) as e:
        raise ViewError(words(str(e))) from e
    kind, adj = case["kind"], case.get("adjustable") or {}
    unknown = [q["metric"] for q in case["requirements"] if q["metric"] not in METRICS[kind]]
    unknown += [] if isinstance(adj, dict) and set(adj) <= set(PARAMETERS[kind]) else ["adjustable parameter"]
    if unknown:
        raise ViewError(f"unknown name in the case: {unknown[0]}")
    reqs = [{"id": str(q["id"])[:20], "metric": q["metric"], "min": _plain(q.get("min")), "max": _plain(q.get("max")),
             "units": METRICS[kind][q["metric"]][0], "hard": bool(q.get("hard", True))} for q in case["requirements"]]
    if not any(q["hard"] for q in reqs):
        raise ViewError("at least one requirement must be mandatory")
    return {"kind": kind, "design": {k: _plain(case["design"][k]) for k in PARAMETERS[kind]}, "requirements": reqs,
            "adjustable": {k: _bound(k, adj[k]) for k in PARAMETERS[kind] if k in adj}}


def check_block(b) -> dict | None:
    """The ``redesign`` part of a project file: the case with the original design, and the accepted design beside it."""
    if b is None:
        return None
    if not isinstance(b, dict):
        raise ViewError("the redesign part of the project is not an object")
    case, a = check_case(b.get("case")), b.get("accepted")
    if a is not None:
        names = PARAMETERS.get(a.get("kind"), ()) if isinstance(a, dict) else ()
        if not names or not isinstance(a.get("design"), dict) or set(a["design"]) != set(names):
            raise ViewError("the accepted design of the project is incomplete")
        if not all(_number(v) or isinstance(v, bool) for v in a["design"].values()):
            raise ViewError("the accepted design of the project has a value that is not a number")
        rel = a.get("relaxed_requirement")
        a = {"kind": a["kind"], "proposal": str(a.get("proposal", ""))[:8], "label": str(a.get("label", ""))[:200],
             "design": {k: a["design"][k] for k in names}, "case_sha256": str(a.get("case_sha256", ""))[:64],
             "result_sha256": str(a.get("result_sha256", ""))[:64],
             "relaxed_requirement": {k: rel.get(k) for k in ("id", "metric", "unit", "limit", "required", "needed")}
             if isinstance(rel, dict) else None}
    return {"title": str(b.get("title", ""))[:120], "case": case, "accepted": a}


def case_from_page(page: str, inputs: dict) -> dict:
    """A case from the inputs of another page.  Bounds are those of the example of the same kind, widened to the present values."""
    if page == "microscope":
        x, kind, title = resolve(MODULES["microscope"], inputs), "scan", "From Microscope designer"
        d = {k: x[k] for k in PARAMETERS["scan"] if k in x}
        d |= {"galvo_to_scan_lens_mm": x["scan_lens_f_mm"], "relay_spacing_mm": x["scan_lens_f_mm"] + x["tube_lens_f_mm"],
              "tube_to_objective_mm": x["tube_lens_f_mm"]}
        limits = {"pupil_fill": (x["fill_min"], x["fill_max"]), "fov_full_um": (x["min_fov_um"], None),
                  "pupil_walk_pct": (None, x["max_walk_pct"]), "transmission": (x["min_transmission_pct"] / 100, None),
                  "exit_defocus_waves": (None, 0.25)}
    elif page == "beam":
        x, kind, title = resolve(MODULES["beam"], inputs), "expander", "From Beam propagation"
        if len(x["lenses"]) != 2:
            raise ViewError("Beam propagation must have exactly two lenses for this")
        a, b = x["lenses"]
        d = {"wavelength_nm": x["wavelength_nm"], "input_diameter_mm": x["input_diameter_mm"], "f1_mm": a["f_mm"], "f2_mm": b["f_mm"],
             "spacing_mm": a["gap_after_mm"], "ca1_mm": a["clear_aperture_mm"], "ca2_mm": b["clear_aperture_mm"]}
        t = x["target_diameter_mm"]
        limits = {"output_diameter_mm": (0.95 * t, 1.05 * t), "defocus_waves": (None, 0.25), "clip_loss_max": (None, 0.001)}
    else:
        raise ViewError(f"no redesign case can be made from {page!r}")
    adj = {k: {"values": sorted({*b["values"], d[k]})} if "values" in b else {"min": min(b["min"], d[k]), "max": max(b["max"], d[k])}
           for k, b in bounds()[kind].items()}
    reqs = [{"id": f"R{i}", "metric": m, "min": lo, "max": hi} for i, (m, (lo, hi)) in enumerate(limits.items(), 1)]
    return {"title": title, "case": check_case({"kind": kind, "design": d, "requirements": reqs, "adjustable": adj}), "accepted": None}


# ------------------------------------------------------------------ figures: one description for the page and the report
def _curve(q, z0, length, lam, n=90):
    zs = [length * i / n for i in range(n + 1)]
    return [z0 + z for z in zs], [g.radius(g.propagate(q, z), lam) for z in zs]


def _both(x, w, role="beam"):
    return [{"x": x, "y": [s * v for v in w], "role": role} for s in (1, -1)]


def _bar(z, semi, role="lens"):
    return {"x": [z, z], "y": [-semi, semi], "role": role, "width": 2.4}


def _fig(title, xlabel, ylabel, series, note="", vlines=(), equal=False):
    return {"title": title, "note": note, "xlabel": xlabel, "ylabel": ylabel, "series": series, "vlines": [list(v) for v in vlines],
            "equal": equal, "xlim": None, "ylim": None}


def _two_lens(d, apertures):
    lam, s = g.nm_to_mm(d["wavelength_nm"]), d.get("spacing_mm", d["f1_mm"] + d["f2_mm"])
    q0 = g.q_at_waist(d["input_diameter_mm"] / 2, lam)
    q1 = g.lens(q0, d["f1_mm"])
    q2 = g.lens(g.propagate(q1, s), d["f2_mm"])
    lead = 0.25 * s
    parts = [_curve(g.propagate(q0, -lead), -lead, lead, lam, 4), _curve(q1, 0.0, s, lam), _curve(q2, s, 2 * lead, lam, 8)]
    x, w = ([v for p in parts for v in p[i]] for i in (0, 1))
    radii = (d["input_diameter_mm"] / 2, g.radius(q2, lam))
    semi = [a / 2 if a else 1.25 * r for a, r in zip(apertures, radii)]
    near = _fig("Beam through the lenses", "z (mm)", "radius (mm)", _both(x, w) + [_bar(0.0, semi[0]), _bar(s, semi[1])],
                "Beam: 1/e2 radius. Bars: " + ("clear apertures." if apertures[0] else "lens positions; this model has no apertures."),
                [(0.0, "lens 1"), (s, "lens 2")])
    far = _curve(q2, 0.0, 10000.0, lam, 40)
    return [near, _fig("Output beam over 10 m", "distance behind lens 2 (m)", "radius (mm)",
                       _both([v / 1000 for v in far[0]], far[1]), "A collimated beam keeps its size.")]


def _focus(d):
    lam, t = g.nm_to_mm(d["wavelength_nm"]), d["lens_to_target_mm"]
    q0 = g.propagate(g.q_at_waist(d["input_diameter_mm"] / 2, lam), d["waist_to_lens_mm"])
    q1 = g.lens(q0, d["f_mm"])
    lead = 0.2 * t
    a, b = _curve(g.propagate(q0, -lead), -lead, lead, lam, 4), _curve(q1, 0.0, 1.2 * t, lam, 200)
    near = _curve(g.propagate(q1, 0.97 * t), -0.03 * t, 0.06 * t, lam, 160)
    return [_fig("Beam to the target", "z (mm)", "radius (mm)", _both(a[0] + b[0], a[1] + b[1]) + [_bar(0.0, d["ca_mm"] / 2)],
                 "Beam: 1/e2 radius. Bar: lens aperture.", [(0.0, "lens"), (t, "target")]),
            _fig("Close to the target", "distance from the target (mm)", "radius (um)", _both(near[0], [1e3 * v for v in near[1]]),
                 "", [(0.0, "target")])]


def _circle(cx, cy, r, role, width):
    a = [2 * math.pi * i / 72 for i in range(73)]
    return {"x": [cx + r * math.cos(t) for t in a], "y": [cy + r * math.sin(t) for t in a], "role": role, "width": width}


def _scan(d):
    fs, ft, a, s, b = (d[k] for k in ("scan_lens_f_mm", "tube_lens_f_mm", "galvo_to_scan_lens_mm", "relay_spacing_mm",
                                      "tube_to_objective_mm"))
    t, w, half = math.tan(math.radians(d["scan_half_angle_deg"])), d["beam_diameter_galvo_mm"] / 2, d["galvo_separation_mm"] / 2
    pupil = d["objective_NA"] * d["tube_reference_mm"] / d["objective_magnification"]          # radius
    z = [0.0, a, a + s, a + s + b]

    def ray(y, u, first=a):
        ys = [y]
        for distance, f in ((first, fs), (s, ft), (b, None)):
            y += distance * u
            ys.append(y)
            u -= y / f if f else 0.0
        return ys
    rays = [{"x": z, "y": ray(o * w, k * t), "role": "beam" if k == 0 else "scan", "width": 1.6 if o == 0 else 0.8}
            for k in (-1, 0, 1) for o in (-1, 0, 1)]
    dx, dy, wp = ray(0.0, t, a + half)[-1], ray(0.0, t, a - half)[-1], abs(ray(w, 0.0)[-1])
    bars = [_bar(z[1], d["scan_lens_ca_mm"] / 2), _bar(z[2], d["tube_lens_ca_mm"] / 2), _bar(z[3], pupil, "aperture")]
    return [_fig("Scan relay", "z (mm)", "y (mm)", rays + bars,
                 "One scan axis: centre of the field and both scan extremes. Bars: clear apertures.",
                 [(z[1], "scan lens"), (z[2], "tube lens"), (z[3], "objective")]),
            _fig("Beam at the back aperture", "x (mm)", "y (mm)",
                 [_circle(0, 0, pupil, "aperture", 2.4), _circle(0, 0, wp, "beam", 1.6), _circle(dx, dy, wp, "scan", 1.6)],
                 "Outer circle: aperture. Inner circles: 1/e2 beam at the field centre and in the scan corner.", equal=True)]


def optics(kind: str, d: dict) -> list:
    if kind == "beam_focus":
        return _focus(d)
    if kind == "scan":
        return _scan(d)
    if kind == "expander_tube":
        return _two_lens(d, (d["lens1_diameter_mm"] - 2 * SEAT_LIP_MM, d["lens2_diameter_mm"] - 2 * SEAT_LIP_MM))
    return _two_lens(d, (d.get("ca1_mm"), d.get("ca2_mm")))


def mechanics(kind: str, d: dict) -> dict:
    """Parts, clearances and section of the lens tube, built with the same call as the diagnosis model."""
    if kind != "expander_tube":
        return {"supported": False, "reason": "This system model has no mechanical parts. Its lengths and apertures are checked "
                                              "as requirements."}
    try:
        a = build([Element("L1", d["f1_mm"], d["lens1_diameter_mm"], d["edge1_mm"], d["spacing_mm"]),
                   Element("L2", d["f2_mm"], d["lens2_diameter_mm"], d["edge2_mm"], 0.0)], d["wavelength_nm"],
                  d["input_diameter_mm"], wall_mm=d["wall_mm"], tube_wall_mm=d["tube_wall_mm"], seat_lip_mm=SEAT_LIP_MM)
    except ValueError as e:
        return {"supported": True, "buildable": False, "reason": str(e), "rows": [], "metrics": {}, "section": None}
    m, series = a["metrics"], []
    for p in a["parts"]:
        pts = p["profile"] + p["profile"][:1]
        series += [{"x": [q[1] for q in pts], "y": [s * q[0] for q in pts], "role": p["kind"], "fill": True, "width": 1.2,
                    "name": p["label"]} for s in (1, -1)]
    env, factor = a["beam"]["envelope"], a["beam"]["factor"]
    series += _both([q[0] for q in env], [factor * q[1] for q in env], "scan")
    rows = [{"name": c["name"], "distance_mm": c["distance_mm"], "state": c["state"]} for c in a["clearances"]
            if c["kind"] == "beam" or c["state"] == "interference"]
    keys = ("length_mm", "outer_diameter_mm", "min_beam_clearance_mm", "interferences", "mass_total_g")
    return {"supported": True, "buildable": m["interferences"] == 0, "reason": "", "rows": rows[:8], "metrics": {k: m[k] for k in keys},
            "section": _fig("Lens tube section", "z (mm)", "r (mm)", series,
                            f"Calculated part profiles. Orange line: beam envelope, {factor:g} times the 1/e2 radius.")}


def manufacturing(kind: str, d: dict, second: dict | None = None) -> dict:
    if kind != "expander_tol":
        return {"supported": False, "reason": "This system model has no tolerances, so no yield is stated."}
    r = evaluate(kind, d)
    if r["metrics"]["yield"] is None:
        return {"supported": True, "yield": None, "reason": "; ".join(r["errors"]), "second": None}
    x = r["details"]
    return {"supported": True, "yield": r["metrics"]["yield"], "wilson95": x["yield_wilson95"], "samples": x["samples"],
            "failure_counts": x["failure_counts"], "second": second}


def _pair(before, after):
    """Common axes for the two states, so that a difference in the picture is a difference in the design."""
    if not before or not after:
        return
    for axis, lim in (("x", "xlim"), ("y", "ylim")):
        v = [q for f in (before, after) for s in f["series"] for q in s[axis]]
        pad = 0.04 * ((max(v) - min(v)) or 1.0)
        before[lim] = after[lim] = [min(v) - pad, max(v) + pad]


# ------------------------------------------------------------------ result for the page and the report
def _state(kind, design, reqs, second=None) -> dict:
    r = evaluate(kind, design)
    left = failed(kind, reqs, r["metrics"])
    try:
        figs = optics(kind, design)
    except (ValueError, ZeroDivisionError):
        figs = []
    return {"design": design, "errors": r["errors"], "optics": figs, "mechanics": mechanics(kind, design),
            "manufacturing": manufacturing(kind, design, second),
            "requirements": [{"id": q["id"], "metric": q["metric"], "title": METRIC_TITLES[q["metric"]],
                              "unit": METRICS[kind][q["metric"]][0], "min": q["min"], "max": q["max"], "hard": q["hard"],
                              "value": r["metrics"][q["metric"]], "met": q["id"] not in left,
                              "margin": margin(q, r["metrics"][q["metric"]])} for q in reqs]}


def view(result: dict) -> dict:
    """Everything the page and the report show.  Values come from the result or from a new engine calculation."""
    case, kind, dg = result["case"], result["kind"], result["diagnosis"]
    reqs = case["requirements"]
    options = [("0", "Recommended", result["recommended"])] if result["recommended"] else []
    options += [(str(i), f"Alternative {i}", p) for i, p in enumerate(result["alternatives"], 1)]
    options += [(f"r{i}", f"Relaxed design {i}", p) for i, p in enumerate(result["relaxed_alternatives"], 1)]
    proposals = []
    for key, name, p in options:
        v, tight = p["verification"], p["smallest_margin"]
        before, after = _state(kind, case["design"], reqs), _state(kind, p["design"], reqs, v["second_monte_carlo"])
        for a, b in zip(before["optics"], after["optics"]):
            _pair(a, b)
        _pair(before["mechanics"].get("section"), after["mechanics"].get("section"))
        proposals.append({
            "key": key, "name": name, "relaxed": key.startswith("r"), "label": words(p.get("label", "")), "basis": p["basis"],
            "relaxed_requirement": p.get("relaxed_requirement"), "verified": v["ok"],
            "changes": [{"name": k, "title": PARAMETER_TITLES[k], **c} for k, c in p["changes"].items()],
            "changed_parameters": p["changed_parameters"], "exchanged_parts": p["exchanged_parts"],
            "smallest_margin": tight and tight | {"title": METRIC_TITLES[tight["metric"]]},
            "trade_offs": [words(t) for t in p.get("trade_offs", [])], "notes": [words(n) for n in p["notes"]],
            "before": before, "after": after})
    stages = {}
    for t in result["trace"]:
        stages[t["stage"]] = stages.get(t["stage"], 0) + 1
    return {"kind": kind, "kind_title": KINDS[kind], "status": result["status"], "statement": result["statement"],
            "case_sha256": result["case_sha256"], "result_sha256": result["result_sha256"], "evaluations": result["evaluations"],
            "stages": stages, "stopped_by": result["stopped_by"], "rejected": len(result["rejected_by_verification"]),
            "original": _state(kind, case["design"], reqs), "diagnosis_status": dg["status"],
            "original_outside_bounds": [words(t) for t in result["original_outside_bounds"]],
            "conflicts": [{"requirements": x["core"], "scope": x["scope"], "law": x["law"], "explanation": x["explanation"], "unit": x["unit"],
                           "title": METRIC_TITLES.get(x["quantity"], words(x["quantity"])), "best_reachable": x["best_reachable"],
                           "required": x["required"]} for x in result["limits"]],
            "causes": [{"title": c["title"], "parameters": [PARAMETER_TITLES[k] for k in c["parameters"]], "explains": c["explains"],
                        "explanation": words(c["explanation"])} for c in dg["root_causes"]],
            "causes_note": "" if not (result["limits"] and dg["root_causes"]) else CONFLICT_NOTE if dg["status"] == "requirements_conflict" else FIXED_NOTE,
            "other_explanations": [{"titles": x["titles"], "allowed": x["allowed"]} for x in dg["alternative_explanations"]],
            "symptoms": [{"id": x["requirement"], "title": METRIC_TITLES[x["metric"]], "explanation": words(x["explanation"])}
                         for x in dg["diagnoses"]],
            "proposals": proposals, "assumptions": dg["assumptions"]}


def run(case: dict) -> dict:
    """The complete, replayable result for a case."""
    try:
        return redesign(check_case(case))
    except ViewError:
        raise
    except ValueError as e:
        raise ViewError(words(str(e))) from e


def accepted_block(result: dict, key: str, acknowledged: str = "") -> dict:
    """The accepted design.  A design that misses a requirement needs that requirement named by the user."""
    relaxed = key.startswith("r")
    if not key[relaxed:].isdigit():
        raise ViewError("choose a proposal first")
    n = int(key[relaxed:])
    try:
        design = accept(result, n, relaxed)
    except ValueError as e:
        raise ViewError(str(e)) from e
    rel = result["relaxed_alternatives"][n - 1]["relaxed_requirement"] if relaxed else None
    if rel and acknowledged != rel["id"]:
        raise ViewError(f"this design does not meet {rel['id']} ({METRIC_TITLES[rel['metric']]}); confirm that you accept this")
    label = words(result["relaxed_alternatives"][n - 1]["label"]) if relaxed else f"Alternative {n}" if n else "Recommended"
    return {"kind": result["kind"], "proposal": key, "label": label, "design": design, "case_sha256": result["case_sha256"],
            "result_sha256": result["result_sha256"], "relaxed_requirement": rel}


# ------------------------------------------------------------------ report
COLORS = {"beam": SERIES[0], "scan": SERIES[1], "lens": fg.INK, "aperture": fg.MUTED, "cell": SERIES[0], "ring": SERIES[3],
          "spacer": SERIES[6], "tube": fg.MUTED}


def _figure(f, title, w=300.0, h=210.0, section=False):
    s = [{"name": "", "x": q["x"], "y": q["y"], "width": q.get("width", 1.2),
          "color": SERIES[2] if section and q["role"] == "lens" else COLORS[q["role"]]} for q in f["series"]]
    xlim = f["xlim"] and tuple(f["xlim"])
    if xlim and any(v[0] > xlim[1] - 0.2 * (xlim[1] - xlim[0]) for v in f["vlines"]):      # room for the last label
        xlim = (xlim[0], xlim[1] + 0.15 * (xlim[1] - xlim[0]))
    return Figure(title, f["xlabel"], f["ylabel"], s, vlines=[tuple(v) for v in f["vlines"]], equal=f["equal"],
                  xlim=xlim, ylim=f["ylim"] and tuple(f["ylim"]), caption=f["note"], width=w, height=h)


def limit_text(q: dict) -> str:
    lo, hi = q["min"], q["max"]
    t = f"{lo:.4g} to {hi:.4g}" if lo is not None and hi is not None else f">= {lo:.4g}" if hi is None else f"<= {hi:.4g}"
    return f"{t} {q['unit']}".strip()


def _v(v, unit=""):
    return reporting.value(float(v) if isinstance(v, int) and not isinstance(v, bool) else v, unit)


def _bound_text(b, unit):
    if b is None:
        return "fixed"
    return (f"{len(b['values'])} listed values, {b['values'][0]:g} to {b['values'][-1]:g} {unit}" if "values" in b
            else f"{b['min']:g} to {b['max']:g} {unit}").strip()


def _percent(m):
    return "" if m is None else "> 999 %" if m > 9.99 else f"{100 * m:.1f} %"


def _yield_text(m):
    if m["yield"] is None:
        return m["reason"]
    return f"{100 * m['yield']:.1f} % [{100 * m['wilson95'][0]:.1f}, {100 * m['wilson95'][1]:.1f}], {m['samples']} samples"


def _name(q):
    return q["title"] + ("" if q["hard"] else " (preference)")


def _before_and_after(main, proposals):
    b = [("h2", f"4. Proposed changes: {main['name'].lower()}")]
    if main["relaxed"]:
        b.append(("p", main["label"] + "."))
    b.append(("table", (["parameter", "from", "to", "kind"],
                        [[c["title"], _v(c["from"], c["unit"]), _v(c["to"], c["unit"]), c["kind"]] for c in main["changes"]])))
    b += [("p", n) for n in main["notes"]]
    b.append(("h2", "5. Optical diagrams before and after"))
    for x, y in zip(main["before"]["optics"], main["after"]["optics"]):
        b.append(("figs", [_figure(x, x["title"] + ", before"), _figure(y | {"note": ""}, y["title"] + ", after")]))
    b += [("h2", "6. Performance"), ("table", (["", "requirement", "limit", "before", "after", "result", "margin"], [
        [q["id"], _name(q), limit_text(q), _v(p["value"], p["unit"]), _v(q["value"], q["unit"]), "met" if q["met"] else "NOT MET",
         _percent(q["margin"])]
        for p, q in zip(main["before"]["requirements"], main["after"]["requirements"])]))]
    x, y = main["before"]["mechanics"], main["after"]["mechanics"]
    b.append(("h2", "7. Mechanical compatibility"))
    if x["supported"]:
        names = (("length_mm", "tube length", "mm"), ("outer_diameter_mm", "tube outer diameter", "mm"),
                 ("min_beam_clearance_mm", "smallest beam clearance", "mm"), ("interferences", "interfering part pairs", ""),
                 ("mass_total_g", "mass with lenses", "g"))
        b.append(("table", (["quantity", "before", "after"],
                            [[t, _v(x["metrics"].get(k), u), _v(y["metrics"].get(k), u)] for k, t, u in names])))
        b += [("p", f"Before the change the parts cannot be built: {x['reason']}")] if x["reason"] else []
        b += [("figs", [_figure(f, f"{f['title']}, {t}", 460, 200, True)]) for f, t in ((x["section"], "before"), (y["section"], "after")) if f]
        b.append(("table", (["clearance after the change", "distance", "state"],
                            [[c["name"], _v(c["distance_mm"], "mm"), c["state"]] for c in y["rows"]])))
    else:
        b.append(("p", x["reason"]))
    x, y = main["before"]["manufacturing"], main["after"]["manufacturing"]
    b.append(("h2", "8. Manufacturing yield"))
    if x["supported"]:
        rows, s = [["before", _yield_text(x)], ["after", _yield_text(y)]], y["second"]
        if s:
            rows.append(["after, second run", _yield_text(s) + ", other seed"])
        b += [("table", (["", "yield with 95 % interval"], rows)), ("p", "The tolerances are assumptions, not supplier data.")]
    else:
        b.append(("p", x["reason"]))
    b += [("h2", "9. Alternatives and trade-offs"),
          ("table", (["proposal", "changes", "new parts", "smallest margin", "against the recommendation"], [
              [p["name"], str(p["changed_parameters"]), str(p["exchanged_parts"]),
               f"{100 * p['smallest_margin']['margin']:.1f} % ({p['smallest_margin']['title']})" if p["smallest_margin"] else "",
               p["label"] if p["relaxed"] else "; ".join(p["trade_offs"]) or ("reference" if p["key"] == "0" else "no notable difference")]
              for p in proposals]))]
    if any(p["relaxed"] for p in proposals):
        b.append(("p", "A relaxed design is not a correction. It misses the named requirement and is used only if the user accepts that."))
    return b


def content(title: str, result: dict, accepted: dict | None) -> dict:
    """Report blocks in the format of ``reporting.to_html`` and ``to_pdf``."""
    r = view(result)
    if accepted and accepted["result_sha256"] != r["result_sha256"]:
        raise ViewError("the accepted design belongs to an earlier version of the case; accept a proposal again or withdraw it")
    chosen = accepted["proposal"] if accepted else "0"
    main = next((p for p in r["proposals"] if p["key"] == chosen), r["proposals"][0] if r["proposals"] else None)
    if accepted and (main is None or accepted["design"] != main["after"]["design"]):
        raise ViewError("the accepted design differs from the proposal it names; accept a proposal again")
    o = r["original"]
    b = [("h1", title),
         ("p", f"Diagnosis and redesign report: {r['kind_title']}. All values are SIMULATIONS calculated by OpticalAgent from the "
               "inputs listed below. Nothing was measured and no commercial software was used."),
         ("h2", "Summary"), ("p", r["statement"]),
         ("table", (["item", "value"], [
             ["failed requirements of the original", ", ".join(q["id"] for q in o["requirements"] if not q["met"] and q["hard"]) or "none"],
             ["supported causes", "; ".join(c["title"] for c in r["causes"]) or "none identified"],
             ["design shown in this report", main["name"] if main else "original only"],
             ["accepted by the user", accepted["label"] if accepted else "no design was accepted"]])),
         ("h2", "1. Original design"), ("table", (["parameter", "value", "may change"], [
             [PARAMETER_TITLES[k], _v(v, unit_of(k)), _bound_text(result["case"]["adjustable"].get(k), unit_of(k))]
             for k, v in o["design"].items()])),
         ("h2", "2. Requirements of the original design"), ("table", (["", "requirement", "calculated", "limit", "result"], [
             [q["id"], _name(q), _v(q["value"], q["unit"]), limit_text(q), "met" if q["met"] else "NOT MET"] for q in o["requirements"]]))]
    if r["original_outside_bounds"]:
        b.append(("p", "The original design is outside its own bounds: " + "; ".join(r["original_outside_bounds"]) + "."))
    b.append(("h2", "3. Physical cause"))
    for c in r["conflicts"]:
        b += [("h3", f"{' and '.join(c['requirements'])} cannot be met" + (" together" if len(c["requirements"]) > 1 else "")),
              ("p", f"{c['explanation']} Law: {c['law']}. Best reachable {c['title']}: {_v(c['best_reachable'], c['unit'])}; "
                    f"required: {_v(c['required'], c['unit'])}.")]
    b += [("p", r["causes_note"])] if r["causes_note"] else []
    for c in r["causes"]:
        b += [("h3", c["title"]), ("p", c["explanation"] + (f" Explains: {', '.join(c['explains'])}." if c["explains"] else ""))]
    if not r["causes"] and not r["conflicts"]:
        b.append(("p", "The design meets its requirements, so there is no cause to find." if r["status"] == "compliant" else
                  "No tested change is sufficient, so no cause is named."))
    if r["other_explanations"]:
        b += [("p", "Other changes that would also be sufficient:"), ("list", [" and ".join(x["titles"]) + (
            "" if x["allowed"] else " (needs a fixed parameter or a value outside its bounds)") for x in r["other_explanations"]])]
    if main:
        b += _before_and_after(main, r["proposals"])
    else:
        b += [("h2", "4. Proposed changes"), ("p", "None. " + r["statement"])]
        b += [("figs", [_figure(f, f["title"]) for f in o["optics"]])] if o["optics"] else []
    b += [("h2", "Assumptions and limits"), ("list", r["assumptions"] + [
              "The final verification uses the same first-order models as the search. It finds search errors, not model errors."]),
          ("h2", "Reproducibility"), ("table", (["item", "value"], [
              ["package", f"opticalagent {__version__}"], ["Python / platform", f"{sys.version.split()[0]} / {platform.system()}"],
              ["case SHA-256", r["case_sha256"]], ["result SHA-256", r["result_sha256"]], ["calculated designs", str(r["evaluations"])]])),
          ("p", "The file result.json beside this report holds the case and every calculated design. Replay it in the application, or "
                "with: python -m opticalagent.redesign result.json --replay")]
    return {"title": title, "blocks": b, "digest": r["result_sha256"]}


def write(folder: Path, title: str, block: dict) -> dict:
    """Recalculates the case and writes the report, the replayable result and the designs into a new folder."""
    result = run(block["case"])
    c = content(title, result, block["accepted"])
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out, k = folder / f"{stamp}_{c['digest'][:8]}", 1
    while out.exists():
        k += 1
        out = folder / f"{stamp}_{c['digest'][:8]}_{k}"
    out.mkdir(parents=True)
    (out / "report.html").write_text(reporting.to_html(c), encoding="utf-8", newline="\n")
    (out / "report.pdf").write_bytes(reporting.to_pdf(c))
    files = {"result.json": result, "original_design.json": result["case"]["design"]}
    if block["accepted"]:
        files["accepted_design.json"] = block["accepted"]
    for name, x in files.items():
        (out / name).write_text(json.dumps(x, indent=1, allow_nan=False) + "\n", encoding="utf-8", newline="\n")
    return {"folder": out.name, "files": sorted(f.name for f in out.iterdir()), "digest": c["digest"]}
