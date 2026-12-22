"""Candidate causes: physical mechanisms that can make a requirement fail, each with a controlled change that removes it.

A mechanism is only a hypothesis.  ``engine.diagnose`` applies its change to the design, recalculates everything and
keeps the mechanism only if the failed requirements are restored.  ``evidence`` ranks mechanisms that restore the same
requirements:

  3  departure: the design breaks a condition of its own type (afocal spacing, scanner in the front focal plane, ...)
  2  direct:    a requirement that this parameter controls is outside its range while its other controls are inside
  1  inferred:  the change is sufficient, but nothing else singles this parameter out

A fraction below 1 is added to order mechanisms of equal rank; its meaning is written in ``basis``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from .systems import BEAM_FACTOR, SEAT_LIP_MM


REFERENCE_WALL_MM = 2.5      # default cell and tube wall of optomechanicaldesigner.assembly.build
REFERENCE_EDGE_MM = 4.0      # default lens edge thickness of optomechanicaldesigner.assembly.Element
LIMIT_MARGIN = 0.02          # controlled changes aim 2 % inside a one-sided limit
GROW, SHRINK = (1.25, 1.5, 2.0, 3.0), (0.9, 0.75, 0.6)


@dataclass(frozen=True)
class Hypothesis:
    id: str
    title: str
    parameters: tuple
    trials: Callable                 # (design, result) -> list of parameter changes to test, preferred first
    evidence: float
    basis: str
    departure: dict | None = None    # {"quantity", "value", "expected", "unit"} for evidence 3


class Context:
    def __init__(self, case: dict, result: dict, failed: set, evaluate_design: Callable):
        self.case, self.kind, self.design, self.result, self.failed = case, case["kind"], case["design"], result, failed
        self.adjustable = case.get("adjustable") or {}
        self.req = {q["metric"]: q for q in case["requirements"]}
        self.evaluate = evaluate_design

    def value(self, metric):
        return self.result["metrics"].get(metric)

    def target(self, metric):
        """Middle of a two-sided range, or a point just inside a one-sided limit."""
        q = self.req.get(metric)
        if q is None:
            return None
        lo, hi = q.get("min"), q.get("max")
        if lo is not None and hi is not None:
            return 0.5 * (lo + hi)
        return hi * (1 - LIMIT_MARGIN) if lo is None else lo * (1 + LIMIT_MARGIN)

    def catalogue(self, name):
        a = self.adjustable.get(name)
        return sorted(a["values"]) if a and "values" in a else None

    def allowed(self, change: dict) -> tuple[bool, list]:
        """Whether a change respects the fixed parameters and bounds, with the reasons if not."""
        why = []
        for k, v in change.items():
            a = self.adjustable.get(k)
            if a is None:
                why.append(f"{k} is fixed")
            elif "values" in a:
                if v not in a["values"]:
                    why.append(f"{k} = {v:.6g} is not an available value")
            elif not a["min"] <= v <= a["max"]:
                why.append(f"{k} = {v:.6g} is outside {a['min']:.6g} to {a['max']:.6g}")
        return not why, why

    def bigger(self, name):
        values = self.catalogue(name)
        return lambda d, r: [{name: v} for v in (values if values else [d[name] * k for k in GROW]) if v > d[name]][:4]

    def smaller(self, name, factors=SHRINK):
        values = self.catalogue(name)
        return lambda d, r: [{name: v} for v in (values[::-1] if values else [d[name] * k for k in factors])
                             if v < d[name]][:4]


def _pair_trials(ctx, first, second, ratio, follow):
    """Focal length changes that bring |second / first| to ``ratio(d) -> (low, middle, high)``; one lens at a time."""
    def trials(d, r):
        lo, mid, hi = ratio(d)
        out = []
        for name in (second, first):
            other = d[first] if name == second else d[second]
            sign = math.copysign(1.0, d[name])
            exact = sign * (mid * abs(other) if name == second else abs(other) / mid)
            values = [v for v in ctx.catalogue(name) or () if v * sign > 0 and v != d[name]
                      and lo <= (abs(v / other) if name == second else abs(other / v)) <= hi]
            values = sorted(values, key=lambda v: abs(math.log(v / exact)))[:2] or [exact]
            out += [{name: v} | follow(d, name, v - d[name]) for v in values]
        return sorted(out, key=lambda c: not ctx.allowed(c)[0])
    return trials


def _afocal(ctx):
    d = ctx.design
    ideal = d["f1_mm"] + d["f2_mm"]
    return Hypothesis("relay_spacing_error", "Lens spacing departs from the afocal spacing", ("spacing_mm",),
                      lambda x, r: [{"spacing_mm": x["f1_mm"] + x["f2_mm"]}], 3.0,
                      "an afocal pair needs spacing = f1 + f2",
                      {"quantity": "spacing_mm - (f1_mm + f2_mm)", "value": d["spacing_mm"] - ideal, "expected": 0.0,
                       "unit": "mm"})


def _expander(ctx) -> list[Hypothesis]:
    d, bad, out, tube = ctx.design, ctx.failed, [], ctx.kind == "expander_tube"
    spaced = "spacing_mm" in d
    if spaced and abs(d["spacing_mm"] - d["f1_mm"] - d["f2_mm"]) > 1e-9:
        out.append(_afocal(ctx))

    def follow(x, name, change):                       # keeps an existing spacing error visible
        return {"spacing_mm": x["spacing_mm"] + change} if spaced else {}
    mag, size = ctx.req.get("magnification"), ctx.req.get("output_diameter_mm")
    if "magnification" in bad or (mag is None and "output_diameter_mm" in bad):
        def ratio(x):
            q, k = (mag, 1.0) if mag else (size, x["input_diameter_mm"])
            lo, hi = (q.get("min") or 1e-6) / k, (q.get("max") or 1e6) / k
            return lo, ctx.target("magnification" if mag else "output_diameter_mm") / k, hi
        out.append(Hypothesis("wrong_magnification", "Focal lengths give the wrong magnification", ("f1_mm", "f2_mm"),
                              _pair_trials(ctx, "f1_mm", "f2_mm", ratio, follow), 2.0 if mag else 1.0,
                              "the magnification itself is outside its range" if mag else
                              "no magnification requirement separates this from a wrong input beam"))
    apertures = {"clip_loss_max", "min_beam_clearance_mm"} & bad
    if "output_diameter_mm" in bad or apertures:
        def beam(x, r):
            v, t = r["metrics"].get("output_diameter_mm"), ctx.target("output_diameter_mm")
            exact = [{"input_diameter_mm": x["input_diameter_mm"] * t / v}] if v and t else []
            return exact + ([] if exact else [{"input_diameter_mm": x["input_diameter_mm"] * k} for k in SHRINK])
        direct = "output_diameter_mm" in bad and "magnification" in ctx.req and "magnification" not in bad
        out.append(Hypothesis("beam_diameter_error", "Input beam has the wrong diameter", ("input_diameter_mm",), beam,
                              2.0 if direct else 1.1, "the output diameter is outside its range while the magnification is "
                              "inside" if direct else "no requirement singles out the beam; it is the change of a single "
                              "parameter, a different lens also needs a different spacing"))
    if apertures:
        for i, name in enumerate(("lens1_diameter_mm", "lens2_diameter_mm") if tube else ("ca1_mm", "ca2_mm"), 1):
            loss = ctx.result["details"].get(f"clip_loss_lens{i}", 0.0)
            out.append(Hypothesis("aperture_undersized", f"Lens {i} is too small for the beam", (name,), ctx.bigger(name),
                                  1.5 + 0.4 * min(1.0, loss), "ordered by the power that this lens blocks"))
    long = {"length_mm", "tube_length_mm"} & bad
    if long:
        def shorter(x, r):
            f1s, f2s = ctx.catalogue("f1_mm"), ctx.catalogue("f2_mm")
            lo, hi = ((mag or {}).get("min") or 0.0), ((mag or {}).get("max") or math.inf)
            pairs = [(a, b) for a in f1s or [x["f1_mm"]] for b in f2s or [x["f2_mm"]] if a + b > 0
                     and lo <= abs(b / a) <= hi and a + b < x["f1_mm"] + x["f2_mm"]]
            pairs.sort(key=lambda p: -(p[0] + p[1]))
            limit = min(ctx.req[k]["max"] for k in long)
            pairs = [p for p in pairs if p[0] + p[1] <= limit][:3]
            return [{"f1_mm": a, "f2_mm": b} | follow(x, "", a + b - x["f1_mm"] - x["f2_mm"]) for a, b in pairs]
        out.append(Hypothesis("focal_lengths_too_long", "Focal lengths make the system too long", ("f1_mm", "f2_mm"),
                              shorter, 1.0, "a shorter pair with an allowed magnification is sufficient"))
    if tube:
        out += _mechanics(ctx)
    if "yield" in bad:
        out += _tolerances(ctx)
    return out


def _mechanics(ctx) -> list[Hypothesis]:
    d, bad, out = ctx.design, ctx.failed, []
    fault = "mechanical_dimension_error"
    if "tube_outer_diameter_mm" in bad and ctx.value("tube_outer_diameter_mm") is not None:
        limit = ctx.req["tube_outer_diameter_mm"]["max"]
        for name, label in (("wall_mm", "Cell wall"), ("tube_wall_mm", "Tube wall")):
            def thinner(x, r, name=name):
                od = r["metrics"]["tube_outer_diameter_mm"]
                if od is None or od <= limit:
                    return []
                v = x[name] - (od - limit) / 2 - 0.05
                return [{name: v}] if v > 0 else []
            over = 2 * (d[name] - REFERENCE_WALL_MM)
            out.append(Hypothesis(fault, f"{label} is too thick for the outer diameter", (name,), thinner,
                                  1.5 + max(-0.4, min(0.4, 0.05 * over)), f"ordered by the outer diameter this wall adds "
                                  f"beyond the engine's {REFERENCE_WALL_MM:g} mm reference wall ({over:+.2f} mm)"))
        for i in (1, 2):
            name, w = f"lens{i}_diameter_mm", (d["input_diameter_mm"], ctx.value("output_diameter_mm"))[i - 1] / 2
            gap = (ctx.req.get("min_beam_clearance_mm") or {}).get("min") or 0.0
            loss = (ctx.req.get("clip_loss_max") or {}).get("max") or 1.0
            need = 2 * SEAT_LIP_MM + 2 * max(BEAM_FACTOR * w + gap, w * math.sqrt(max(0.0, -math.log(loss)) / 2))
            need = min((v for v in ctx.catalogue(name) or () if v >= need), default=need)
            over = d[name] - need
            if over > 0:
                out.append(Hypothesis(fault, f"Lens {i} is larger than its beam needs", (name,), ctx.smaller(name),
                                      1.5 + min(0.4, 0.05 * over), "ordered by its diameter beyond the smallest one that "
                                      f"passes the beam ({over:+.2f} mm)"))
    if "buildable" in bad:
        text = " ".join(ctx.result["errors"])
        for i in (1, 2):
            edge, dia, label = f"edge{i}_mm", f"lens{i}_diameter_mm", f"L{i}:"
            thin = d[edge] < REFERENCE_EDGE_MM
            note = f"; its edge of {d[edge]:g} mm is {'below' if thin else 'not below'} the engine's {REFERENCE_EDGE_MM:g} mm reference"
            if f"{label} centre thickness" in text:
                out.append(Hypothesis(fault, f"Lens {i} has too little edge thickness", (edge,),
                                      lambda x, r, e=edge: [{e: v} for v in (2.0, 3.0, 4.0, 6.0, 10.0) if v > x[e]][:4],
                                      2.5 if thin else 2.0, "the mechanical engine rejects the centre thickness of this lens" + note))
            if any(f"{label} {t}" in text for t in ("centre thickness", "face radius", "only")):
                out.append(Hypothesis(fault, f"Lens {i} is too large for its focal length", (dia,), ctx.smaller(dia),
                                      2.0 if thin else 2.5, "the strongly curved faces of a large lens with a short focal length "
                                      "leave no room for its centre thickness, seat or ring" + note))
            if "for the spacer" in text or "interfere" in text or f"{label} only" in text:
                out.append(Hypothesis(fault, f"Edge of lens {i} leaves no room for the parts", (edge,),
                                      lambda x, r, e=edge: [{e: v} for v in (4.0, 3.0, 2.0, 1.5) if v < x[e]], 2.0,
                                      "the mechanical engine finds too little axial space"))
    elif "tube_length_mm" in bad:
        for i in (1, 2):
            edge = f"edge{i}_mm"
            out.append(Hypothesis(fault, f"Edge of lens {i} makes the tube too long", (edge,),
                                  lambda x, r, e=edge: [{e: v} for v in (4.0, 3.0, 2.0, 1.5) if v < x[e]],
                                  1.5 + min(0.4, 0.05 * d[edge]), "ordered by the edge thickness"))
    return out


TOLERANCES = ("focal_tolerance_rel", "spacing_tolerance_mm", "decentre_tolerance_mm")


def _tolerances(ctx) -> list[Hypothesis]:
    """One-at-a-time yields: every tolerance acting alone (two others set to zero)."""
    d, out = ctx.design, []
    for name, label in zip(TOLERANCES, ("Focal length", "Spacing", "Decentre")):
        alone = ctx.evaluate(d | {k: 0.0 for k in TOLERANCES if k != name})["metrics"]["yield"]
        out.append(Hypothesis("tolerance_too_loose", f"{label} tolerance is too loose", (name,),
                              lambda x, r, n=name: [{n: 0.0}], 1.0 + 0.9 * (1 - alone),
                              f"yield with this tolerance acting alone: {100 * alone:.1f} %"))
    return out


def _scan(ctx) -> list[Hypothesis]:
    d, bad, m, out = ctx.design, ctx.failed, ctx.result["metrics"], []
    if m.get("pupil_fill") is None:
        return []                                      # rejected before any beam was calculated: nothing to test
    ideal = (("relay_spacing_error", "Relay spacing departs from the afocal spacing", "relay_spacing_mm",
              ("scan_lens_f_mm", "tube_lens_f_mm"), "an afocal relay needs scan lens to tube lens = f_scan + f_tube"),
             ("pupil_conjugation_error", "Scanner is not in the front focal plane of the scan lens",
              "galvo_to_scan_lens_mm", ("scan_lens_f_mm",), "pupil conjugation and telecentricity need this distance = f_scan"),
             ("pupil_conjugation_error", "Back aperture is not in the back focal plane of the tube lens",
              "tube_to_objective_mm", ("tube_lens_f_mm",), "the scanner image lies f_tube behind the tube lens"))
    for cause, title, name, lenses, basis in ideal:
        gap = d[name] - sum(d[k] for k in lenses)
        if abs(gap) > 1e-9:
            out.append(Hypothesis(cause, title, (name,), lambda x, r, n=name, k=lenses: [{n: sum(x[i] for i in k)}], 3.0,
                                  basis, {"quantity": f"{name} - {' - '.join(lenses) if len(lenses) == 1 else '(' + ' + '.join(lenses) + ')'}",
                                          "value": gap, "expected": 0.0, "unit": "mm"}))

    def follow(x, name, change):                       # the distances move with the lens, departures are kept
        near = "galvo_to_scan_lens_mm" if name == "scan_lens_f_mm" else "tube_to_objective_mm"
        return {near: x[near] + change, "relay_spacing_mm": x["relay_spacing_mm"] + change}
    fill, fov = ctx.req.get("pupil_fill"), ctx.req.get("fov_full_um")
    if "pupil_fill" in bad:
        pupil = ctx.result["details"]["back_aperture_diameter_mm"] if ctx.result["details"] else (
            2 * d["objective_NA"] * d["tube_reference_mm"] / d["objective_magnification"])

        def ratio(x):
            k = pupil / x["beam_diameter_galvo_mm"]
            return (fill.get("min") or 1e-6) * k, ctx.target("pupil_fill") * k, (fill.get("max") or 1e6) * k
        r = m["pupil_fill"] / ctx.target("pupil_fill")
        relay, basis = 1.5, "no field requirement separates the relay from the beam diameter"
        if fov and fov.get("min"):
            # A wrong relay magnification changes fill and field by inverse factors, a wrong beam only the fill.
            q = m["fov_full_um"] / fov["min"]
            fits = abs(math.log(q * r)) < abs(math.log(q))
            relay = 2.5 if fits else 1.2
            basis = (f"pupil fill is {r:.2f} times its target and the field {q:.2f} times its minimum; "
                     + ("inverse factors point to the relay magnification" if fits else
                        "the field agrees with its requirement, which points to the beam and not to the relay"))
        out.append(Hypothesis("wrong_magnification", "Relay magnification is wrong", ("scan_lens_f_mm", "tube_lens_f_mm"),
                              _pair_trials(ctx, "scan_lens_f_mm", "tube_lens_f_mm", ratio, follow), relay, basis))
        out.append(Hypothesis("beam_diameter_error", "Beam at the scanner has the wrong diameter",
                              ("beam_diameter_galvo_mm",), lambda x, r: [{"beam_diameter_galvo_mm": x["beam_diameter_galvo_mm"]
                                                                          * ctx.target("pupil_fill") / r["metrics"]["pupil_fill"]}],
                              2.0, basis))
    if fov and fov.get("min") and (bad & {"fov_full_um", "transmission", "pupil_walk_pct", "telecentricity_mrad"}):
        def angle(x, r):
            v, t = r["metrics"]["fov_full_um"], ctx.target("fov_full_um")
            if v == t or ("fov_full_um" not in bad and v <= t):
                return []
            return [{"scan_half_angle_deg": math.degrees(math.atan(math.tan(math.radians(x["scan_half_angle_deg"])) * t / v))}]
        low = "fov_full_um" in bad
        spare = m["fov_full_um"] / fov["min"]
        direct = low and "pupil_fill" not in bad
        out.append(Hypothesis("scan_angle_error", "Scan angle is " + ("too small" if low else "larger than the field needs"),
                              ("scan_half_angle_deg",), angle, 2.0 if direct else 1.0 + min(0.9, max(0.0, spare - 1)),
                              "the field is too small while the pupil fill, and with it the relay, is right" if direct else
                              f"the field is {spare:.2f} times its minimum"))
    if bad & {"pupil_walk_pct", "transmission"}:
        def nearer(x, r):
            v, q = r["metrics"]["pupil_walk_pct"], ctx.req.get("pupil_walk_pct", {}).get("max")
            top = min(1.0, q / v) if q and v else 1.0
            return [{"galvo_separation_mm": x["galvo_separation_mm"] * top * k} for k in (0.95, 0.8, 0.6)]
        walk = "pupil_walk_pct" in bad
        out.append(Hypothesis("mirror_separation_excess", "Scan mirrors are too far apart", ("galvo_separation_mm",), nearer,
                              2.0 if walk else 1.1, "the walk is proportional to the mirror separation" if walk else
                              "the walk is within its limit, so its loss is only a possible contribution"))
    if "transmission" in bad:
        for name, key, label in (("scan_lens_ca_mm", "transmission_scan_lens", "Scan lens"),
                                 ("tube_lens_ca_mm", "transmission_tube_lens", "Tube lens")):
            t = ctx.result["details"].get(key)
            out.append(Hypothesis("aperture_undersized", f"{label} aperture is too small", (name,), ctx.bigger(name),
                                  1.5 + (0.4 * (1 - t) if t is not None else 0.0), "ordered by the power this lens blocks"
                                  + (f" ({100 * (1 - t):.2f} %)" if t is not None else "")))
    if "relay_length_mm" in bad:
        def shorter(x, r):
            limit, m0 = ctx.req["relay_length_mm"]["max"], x["tube_lens_f_mm"] / x["scan_lens_f_mm"]
            pairs = [(a, b) for a in ctx.catalogue("scan_lens_f_mm") or () for b in ctx.catalogue("tube_lens_f_mm") or ()
                     if abs(b / a / m0 - 1) < 0.05 and 2 * (a + b) <= limit]
            pairs.sort(key=lambda p: -(p[0] + p[1]))
            return [{"scan_lens_f_mm": a, "tube_lens_f_mm": b, "galvo_to_scan_lens_mm": a, "relay_spacing_mm": a + b,
                     "tube_to_objective_mm": b} for a, b in pairs[:3]]
        out.append(Hypothesis("focal_lengths_too_long", "Focal lengths make the relay too long",
                              ("scan_lens_f_mm", "tube_lens_f_mm"), shorter, 1.0,
                              "a shorter pair with the same magnification is sufficient"))
    return out


def _focus(ctx) -> list[Hypothesis]:
    d, bad, out = ctx.design, ctx.failed, []

    def waist_at(x):
        return ctx.evaluate(x)["details"]["lens_to_waist_mm"]
    gap = d["lens_to_target_mm"] - waist_at(d)
    if abs(gap) > 1e-9:
        out.append(Hypothesis("focus_position_error", "Target is not at the beam waist", ("lens_to_target_mm",),
                              lambda x, r: [{"lens_to_target_mm": waist_at(x)}], 3.0,
                              "the smallest spot lies at the waist behind the lens",
                              {"quantity": "lens_to_target_mm - lens to waist", "value": gap, "expected": 0.0, "unit": "mm"}))
    if "spot_diameter_um" in bad:
        def lens(x, r):
            k = ctx.target("spot_diameter_um") / ctx.evaluate(x)["details"]["waist_diameter_um"]
            q = ctx.req["spot_diameter_um"]
            values = [v for v in ctx.catalogue("f_mm") or () if v != x["f_mm"] and v > 0]
            values = sorted(values, key=lambda v: abs(math.log(v / (x["f_mm"] * k))))[:2] or [x["f_mm"] * k]
            return [{"f_mm": v, "lens_to_target_mm": x["lens_to_target_mm"] + v - x["f_mm"]} for v in values if q]
        out.append(Hypothesis("wrong_focal_length", "Focal length gives the wrong spot size", ("f_mm",), lens, 1.5,
                              "the waist diameter is proportional to the focal length"))
        out.append(Hypothesis("beam_diameter_error", "Input beam has the wrong diameter", ("input_diameter_mm",),
                              lambda x, r: [{"input_diameter_mm": x["input_diameter_mm"] * r["metrics"]["spot_diameter_um"]
                                             / ctx.target("spot_diameter_um")}], 1.5,
                              "the waist diameter is inversely proportional to the input diameter"))
    if "clip_loss_max" in bad:
        out.append(Hypothesis("aperture_undersized", "Lens aperture is too small for the beam", ("ca_mm",),
                              ctx.bigger("ca_mm"), 1.5, "the lens blocks the edge of the beam"))
        if "spot_diameter_um" not in bad:
            out.append(Hypothesis("beam_diameter_error", "Input beam has the wrong diameter", ("input_diameter_mm",),
                                  ctx.smaller("input_diameter_mm"), 1.0, "a smaller beam is sufficient, but nothing singles it out"))
    return out


def hypotheses(ctx: Context) -> list[Hypothesis]:
    """Mechanisms worth testing for the failed requirements, strongest evidence first."""
    found = _scan(ctx) if ctx.kind == "scan" else _focus(ctx) if ctx.kind == "beam_focus" else _expander(ctx)
    return sorted(found, key=lambda h: -h.evidence)
