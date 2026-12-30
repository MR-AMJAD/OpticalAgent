"""Reasons that rule out a problem or a combination for every continuous value.  They are proofs inside the stated model, not search results."""
from __future__ import annotations

import math

from ..components import value
from opticalagent_core.paraxial import compose, space

from ..coupled.lens import cardinal, matrix, ordered, radii

# checks that depend on diameters and lens shapes only
FIXED = {"edge_thickness", "center_thickness", "radial_clearance", "radial_clearance_largest_lens", "seat_overlap", "ring_overlap", "seat_outside_clear_aperture",
         "ring_outside_clear_aperture", "ring_wider_than_bore", "thread_match", "mount_compatibility", "housing_clearance", "envelope_diameter",
         "envelope_diameter_mm", "lens_count", "part_count"}
MOVES = ("planes/", "stack/", "source/waist_from_first_vertex_mm", "source/input_diameter_mm", "source/offset_mm", "source/angle_mrad")


def only_moves(arch) -> bool:
    """The continuous variables shift parts or change the beam, but no lens and no diameter."""
    return all(v["path"].startswith(MOVES) and "diameter" not in v["path"].removeprefix("source/input_diameter_mm") for v in arch.ranges)


GEOMETRY = FIXED | {"smallest_clearance_mm", "guided_by_bore", "seat_contact", "ring_contact", "ring_reaches_lens", "ring_reaches_stack", "thread_engagement", "stack_closed", "lens_to_lens_gap",
                    "envelope_length", "envelope_length_mm", "bore_length_ratio", "made_to_measure_parts", "adjuster_setting", "target_reachable"}


def fixed_checks(arch) -> set:
    """Checks whose result is the same for all continuous values of this architecture."""
    if all(v["path"].startswith(("source/input_diameter_mm", "source/waist_from", "source/offset", "source/angle", "planes/")) for v in arch.ranges):
        return GEOMETRY                                   # only the beam or the planes outside change, the assembly itself does not
    return FIXED if only_moves(arch) else set()


def _limit(arch, metric, side):
    return [q[side] for q in arch.limits if q["metric"] == metric and q[side] is not None]


def pair(config: dict) -> dict | None:
    """Two lenses set for parallel light: magnification, air gap and vertex length follow from the lenses alone.

    C = 0 requires that the inner focal points coincide.  Then |A| = |f2 / f1| for any thick lenses."""
    t = config.get("target")
    if len(config["lenses"]) != 2 or not t or t["kind"] != "collimated_output":
        return None
    data = []
    for e in config["lenses"]:
        p = e["prescription"]
        th = ordered(p["thicknesses_mm"], e["reversed"])
        m = matrix(radii(p, e["reversed"]), th, ordered(p["indices"], e["reversed"]))
        c = cardinal(m)
        if c is None:
            return None
        data.append((c, sum(th), m))
    (a, ta, ma), (b, tb, mb) = data
    gap = a["bfl_mm"] - b["ffl_mm"]                     # rear focus of lens 1 on the front focus of lens 2; ffl is measured from its first vertex
    return {"magnification": abs(b["efl_mm"] / a["efl_mm"]), "air_gap_mm": gap, "vertex_length_mm": ta + gap + tb, "matrix": compose(ma, space(gap), mb)}


def output_range(arch, config: dict, p: dict) -> tuple[float, float] | None:
    """Smallest and largest output diameter over the allowed input diameters, for an input waist fixed on the first vertex.

    With C = 0 the squared diameter is (A D)^2 + (4 B lambda M^2 / (pi D))^2, which is convex in D^2: its largest value lies at an end of the range,
    its smallest at D^2 = |4 B lambda M^2 / (pi A)| or at an end."""
    s = config["source"]
    free = [v for v in arch.ranges if v["path"].startswith("source/")]
    if s["waist_from_first_vertex_mm"] != 0 or any(v["path"] not in ("source/input_diameter_mm", "source/offset_mm", "source/angle_mrad") for v in free):
        return None
    lo, hi = next(((v["min"], v["max"]) for v in free if v["path"] == "source/input_diameter_mm"), (s["input_diameter_mm"],) * 2)
    (a, b), _ = p["matrix"]
    k = 4 * b * s["wavelength_nm"] * 1e-6 * s["m2"] / math.pi
    ends = [math.hypot(a * d, k / d) for d in (lo, hi, min(max(math.sqrt(abs(k / a)), lo), hi))]
    return min(ends), max(ends)


def combination(arch, base: dict) -> tuple[str, float] | None:
    """Why no continuous value can make this combination acceptable, with the relative distance to the limit, or None."""
    if not only_moves(arch):
        return None
    t = base["surfaces"][0]
    for lo in _limit(arch, "transmission", "min"):
        if t is not None and t < lo:
            return f"the lens surfaces alone transmit at most {t:.4f}, required {lo:g}", lo - t
    p = pair(base["config"])
    if p is None:
        return None
    m = p["magnification"]
    # for parallel light the lateral magnification between any two planes is the same number
    lo = max(_limit(arch, "magnification", "min") + _limit(arch, "image_magnification", "min"), default=0.0)
    hi = min(_limit(arch, "magnification", "max") + _limit(arch, "image_magnification", "max"), default=math.inf)
    if not lo * (1 - 1e-9) <= m <= hi * (1 + 1e-9):
        return f"parallel output gives a magnification of {m:.4f} for every spacing, required {lo:g} to {hi:g}", max(lo - m, m - hi) / max(lo, 1e-9)
    d = output_range(arch, base["config"], p)
    for side, m in (("min", d and d[1]), ("max", d and d[0])):
        for x in _limit(arch, "output_diameter_mm", side) if d else ():
            if (m < x) if side == "min" else (m > x):
                return f"the output beam is {'at most' if side == 'min' else 'at least'} {m:.3f} mm wide for every allowed input beam, required {side} {x:g} mm", abs(m / x - 1)
    if p["air_gap_mm"] < 0:
        return f"parallel output would need an air gap of {p['air_gap_mm']:.2f} mm", -p["air_gap_mm"]
    longest = min(_limit(arch, "envelope_length_mm", "max") + [x for x in [(base["config"].get("constraints") or {}).get("max_envelope_length_mm")] if x], default=math.inf)
    if p["vertex_length_mm"] > longest:
        return f"the lenses alone are {p['vertex_length_mm']:.1f} mm long, allowed {longest:g} mm", p["vertex_length_mm"] / longest - 1
    return None


def _largest_beam(arch) -> float | None:
    """Largest 1/e^2 beam radius that any lens of this architecture may carry; None when it cannot be stated."""
    k = (arch.a["config"].get("constraints") or {}).get("min_aperture_ratio")
    if not k:
        return None
    best = 0.0
    varied = {p for v in arch.choices for o in v["options"] for p in o["set"]}
    if any(p.startswith("lenses/") and not p.endswith(("/component", "/reversed")) for p in varied) or any(v["path"].startswith("lenses/") for v in arch.ranges):
        return None
    for e in arch.a["config"]["lenses"]:                   # every lens is taken: the bound holds for the last one whatever it is
        parts = [o["set"][f"lenses/{e['id']}/component"] for v in arch.choices for o in v["options"] if f"lenses/{e['id']}/component" in o["set"]]
        if not parts and e.get("component"):
            parts = [e["component"]]
        sizes = [value(arch.catalog.get(i), "clear_aperture_mm") or value(arch.catalog.get(i), "diameter_mm") for i in parts] if parts else \
            [(e.get("prescription") or {}).get("clear_aperture_mm") or (e.get("prescription") or {}).get("diameter_mm")]
        if None in sizes:
            return None
        best = max(best, *sizes)
    return best / 2 / k


def whole_problem(arch) -> str | None:
    """Limits of diffraction and contradictions that hold for every design of an architecture, or None."""
    for q in arch.limits:
        lo = max(_limit(arch, q["metric"], "min"), default=-math.inf)
        hi = min(_limit(arch, q["metric"], "max"), default=math.inf)
        if lo > hi:
            return f"the requirements contradict each other: {q['metric']} at least {lo:g} and at most {hi:g}"
    s = arch.a["config"]["source"]
    a = _largest_beam(arch)
    if a is None or None in (s["wavelength_nm"], s["m2"]) or any(p in ("source/wavelength_nm", "source/m2") for v in arch.choices for o in v["options"] for p in o["set"]) \
            or any(v["path"] in ("source/wavelength_nm", "source/m2") for v in arch.ranges):
        return None
    spread = s["wavelength_nm"] * 1e-6 * s["m2"] / math.pi          # waist radius times divergence, mm rad
    for t in _limit(arch, "output_half_divergence_mrad", "max"):
        if spread / (t * 1e-3) > a:
            return f"a half divergence of {t:g} mrad needs a waist radius of {spread / (t * 1e-3):.3g} mm; the largest lens carries a beam radius of {a:.3g} mm"
    work = max(_limit(arch, "working_distance_mm", "min"), default=0.0)
    for d in _limit(arch, "focus_diameter_um", "max"):
        w = d * 5e-4                                               # radius in mm
        if work > 0 and w * w < work * spread:                     # below this waist the beam on the lens only grows when the waist shrinks
            need = math.hypot(w, work * spread / w)
            if need > a:
                return f"a waist of {d:g} um diameter {work:g} mm behind the assembly needs a beam radius of {need:.3g} mm on the last lens; the largest lens carries {a:.3g} mm"
    return None
