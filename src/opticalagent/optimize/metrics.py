"""Numbers by which designs are compared.  Each one comes from the result of ``opticalagent.coupled``, from first-order matrices between two
planes, or from exact rays on the axis.  A number that cannot be calculated is ``None`` with a reason; it is never estimated."""
from __future__ import annotations

import math

import numpy as np
from opticalagent_core.paraxial import apply, compose, space

from ..components import coating_at, value
from ..coupled import optics as op
from ..optics.raytrace import Surface, trace_ray

# name: (unit, direction, optical figure?, meaning).  direction: low, high or zero (signed value, best at 0)
METRICS = {
    "magnification": ("", None, True, "size of the beam ratio of an afocal system, |A| of the ray matrix"),
    "magnification_error_pct": ("%", "low", True, "distance of the magnification from the target of its requirement"),
    "output_diameter_mm": ("mm", None, True, "1/e^2 beam diameter at the last surface"),
    "output_half_divergence_mrad": ("mrad", "low", True, "half angle of the far field, 1/e^2"),
    "divergence_ratio": ("", "low", True, "far-field angle divided by that of a waist with the output beam diameter; 1 is best"),
    "output_pointing_mrad": ("mrad", "zero", True, "direction of the beam centre behind the last surface"),
    "focus_diameter_um": ("um", "low", True, "1/e^2 diameter of the waist behind the last surface, Gaussian beam without aberrations"),
    "aberration_rms_waves": ("waves", "low", True, "spherical aberration on the axis from exact rays, RMS weighted with the beam, focus removed"),
    "clipping": ("power fraction", "low", True, "sum of the losses at all apertures, an upper limit"),
    "transmission": ("power fraction", "high", True, "lower limit: stated largest reflectance at every surface times the part that is not clipped; absorption not included"),
    "working_distance_mm": ("mm", "high", False, "from the rearmost part to the waist behind the last surface"),
    "image_magnification": ("", None, True, "size of the lateral magnification between object plane and image plane"),
    "image_magnification_error_pct": ("%", "low", True, "distance of the image magnification from the target of its requirement"),
    "image_defocus_mm": ("mm", "zero", True, "image plane minus position of the paraxial image of the object plane"),
    "pupil_walk_mm": ("mm", "zero", True, "movement of the beam on the image plane at the largest scan angle, B of the ray matrix times the angle"),
    "output_scan_angle_mrad": ("mrad", None, True, "beam angle behind the last surface at the largest scan angle"),
    "telecentricity_mrad": ("mrad", "zero", True, "angle of the chief ray in object space at the edge of the field; 0 is telecentric"),
    "object_na": ("", "high", True, "half angle of the axial cone that passes the stop, first order"),
    "conjugate_length_mm": ("mm", "low", False, "object plane to image plane"),
    "envelope_length_mm": ("mm", "low", False, "foremost to rearmost point of any part"),
    "envelope_diameter_mm": ("mm", "low", False, "largest outer diameter"),
    "smallest_clearance_mm": ("mm", "high", False, "smallest nominal clearance: lens in bore, part in housing, lens to lens, lens to part"),
    "lens_count": ("", "low", False, "number of lenses"),
    "part_count": ("", "low", False, "number of parts including lenses and retaining rings"),
    "made_to_measure_parts": ("", "low", False, "parts with a length that is not on the stated stock list"),
    "bore_length_ratio": ("", "low", False, "length of the housing divided by its bore; long narrow bores are harder to machine"),
    "pointing_sensitivity_mrad_per_mm": ("mrad/mm", "low", False, "change of the output direction for 1 mm lateral displacement of each lens, root sum of squares"),
    "spacing_sensitivity_mrad_per_mm": ("mrad/mm", "low", False, "change of the slope of the ray at the 1/e^2 radius for 1 mm of the adjuster"),
    "robustness_sigma": ("", "high", False, "smallest margin of any limit divided by its first-order standard deviation, at most 10"),
    "predicted_yield": ("", "high", False, "passing fraction of simulated assemblies with the stated tolerances after axial adjustment"),
    "cost": ("", "low", False, "sum of the prices entered with source and date; not known when one is missing"),
}
LATE = {"robustness_sigma", "predicted_yield"}         # calculated for selected feasible designs only
CLEARANCES = ("radial_clearance", "radial_clearance_largest_lens", "housing_clearance", "lens_to_lens_gap", "axial_clearance")
RAYS = 10                                             # Gauss-Legendre nodes over the beam area
NODES = np.polynomial.legendre.leggauss(RAYS)
RIM = 1.5                                             # rays reach 1.5 times the 1/e^2 radius, which holds 98.9 % of the power


def cost_of(name: str, v: float) -> float:
    """Value turned into a number to be minimised."""
    d = METRICS[name][1]
    return -v if d == "high" else abs(v) if d == "zero" else v


def optical_figure(values: dict, limits: list[dict]) -> tuple[float, list[dict]]:
    """Mean share of the allowed optical error that a design uses.  Only optical metrics with a limit count."""
    rows = []
    for q in limits:
        name, v = q["metric"], values[q["metric"]]
        if not METRICS[name][2] or v is None:
            continue
        if q["min"] is not None and q["max"] is not None:
            use = abs(v - (q["min"] + q["max"]) / 2) / max((q["max"] - q["min"]) / 2, 1e-12)
        elif q["max"] is not None:
            base = 1.0 if name == "divergence_ratio" else 0.0
            use = (v - base) / max(q["max"] - base, 1e-12)
        elif name == "transmission":
            use = (1 - v) / max(1 - q["min"], 1e-12)
        else:
            use = q["min"] / max(v, 1e-12)
        rows.append({"metric": name, "share_of_limit": use})
    return (math.fsum(r["share_of_limit"] for r in rows) / len(rows) if rows else math.inf), rows


def surface_transmission(config: dict, catalog) -> tuple[float | None, str]:
    """Product of (1 - reflectance) over all surfaces; independent of positions."""
    t, wl = 1.0, config["source"]["wavelength_nm"]
    for e in config["lenses"]:
        ref = e.get("from_component")
        if not ref:
            return None, f"{e['id']}: no coating is stated for a lens given by its surfaces"
        c = catalog.get(ref)
        state = coating_at(c, wl)
        n = e["prescription"]["indices"]
        if state["state"] == "uncoated":
            if n is None:
                return None, f"{e['id']}: index not known"
            glass = [1.0, *n, 1.0]
            rs = [((a - b) / (a + b)) ** 2 for a, b in zip(glass, glass[1:])]
        elif state["state"] in ("in_range", "at_line") and value(c, "coating_reflectance_max") is not None:
            rs = [value(c, "coating_reflectance_max")] * 2                      # cemented surfaces are neglected
        else:
            return None, f"{e['id']}: {state['reason']}" + ("" if state["state"] == "out_of_range" else "; reflectance not known")
        for r in rs:
            t *= 1 - r
    return t, ""


def spherical(surf: list[dict], beam: op.Beam) -> float | None:
    """RMS wavefront error in waves on the axis.  The eikonal on a plane behind the last surface is the optical path of the ray that arrives
    there; the sphere around the paraxial focus and the best focus term are taken out."""
    first, last = surf[0]["z"], surf[-1]["z"]
    w = beam.at(first)["radius_mm"]
    seq = [Surface(s["radius"], s["n2"], t["z"] - s["z"]) for s, t in zip(surf, surf[1:])] + [Surface(surf[-1]["radius"], surf[-1]["n2"], 1.0)]
    ns = [1.0, *(s["n2"] for s in surf)]
    x, g = NODES
    area = 0.5 * (x + 1)                                  # (h / rim)^2
    weight = 0.5 * g * np.exp(-2 * RIM ** 2 * area)
    (_, _), (c, _) = m = op.transfer(surf, None, last + 1.0)
    path, r = [], []
    for a in [0.0, *area]:
        h = RIM * w * math.sqrt(a)
        pts = trace_ray(seq, (h, 0.0, -10.0), (0.0, 0.0, 1.0))
        if pts is None:
            return None
        path.append(math.fsum(n * math.dist(p, q) for n, p, q in zip(ns, pts, pts[1:])))
        r.append(pts[-1][0])
    path, r2 = np.array(path[1:]) - path[0], np.array(r[1:]) ** 2
    if c != 0.0:
        dist = -m[0][0] / c                               # plane to paraxial focus, + = converging
        path = path + math.copysign(1.0, dist) * r2 / (np.sqrt(r2 + dist * dist) + abs(dist))
    basis = np.stack([np.ones_like(r2), r2 / r2.max()], 1)
    root = np.sqrt(weight)
    fit, *_ = np.linalg.lstsq(basis * root[:, None], path * root, rcond=None)
    rest = path - basis @ fit
    return float(math.sqrt((weight * rest ** 2).sum() / weight.sum()) / beam.lam)


def _planes(out, planes: dict, surf, layout) -> None:
    """Imaging between an object plane in front of the first and an image plane behind the last surface."""
    d, e = planes["object_distance_mm"], planes["image_distance_mm"]
    first, last = surf[0]["z"], surf[-1]["z"]
    (a, b), (c, dd) = compose(space(d), op.transfer(surf))
    out["conjugate_length_mm"] = d + (last - first) + e
    out["image_magnification"] = abs(a + e * c)
    if abs(dd) > 1e-12:
        out["image_defocus_mm"] = e + b / dd
    angle = planes.get("half_angle_mrad")
    if angle is not None:
        out["pupil_walk_mm"], out["output_scan_angle_mrad"] = (b + e * dd) * angle * 1e-3, dd * angle
    stop = next((p["z_mm"] for p in layout["planes"] if p["kind"] == "stop"), None)
    before = [s for s in surf if stop is not None and s["z"] < stop]
    if before:
        (sa, sb), _ = compose(space(d), op.transfer(before, None, stop))
        if abs(sb) > 1e-12:
            out["object_na"] = planes["stop_radius_mm"] / abs(sb)
            if planes.get("field_radius_mm") is not None:
                out["telecentricity_mrad"] = -1e3 * sa * planes["field_radius_mm"] / sb


def _angle_after(surf, dec: dict) -> float:
    y, u, z = 0.0, 0.0, surf[0]["z"]
    for s in surf:
        y += (s["z"] - z) * u
        y, u = apply(op.refraction(s["radius"], s["n1"], s["n2"]), (y - dec.get(s["lens"], 0.0), u))
        y, z = y + dec.get(s["lens"], 0.0), s["z"]
    return u


def calculate(config: dict, result: dict, planes: dict | None, facts: dict) -> tuple[dict, dict]:
    """(values, reasons for the missing ones).  ``facts``: surface transmission, targets, made-to-measure count, cost."""
    lay, o, v = result["layout"], result["optics"], dict.fromkeys(METRICS)
    why = {}
    env = lay["envelope"]
    v.update(envelope_length_mm=env["length_mm"], envelope_diameter_mm=env["diameter_mm"], lens_count=len(config["lenses"]),
             part_count=len(lay["parts"]), made_to_measure_parts=facts["made_to_measure"], cost=facts["cost"][0])
    if facts["cost"][1]:
        why["cost"] = facts["cost"][1]
    gaps = [r["value"] for r in result["checks"] if r["check"] in CLEARANCES]
    v["smallest_clearance_mm"] = min(gaps) if gaps and None not in gaps else None
    if config.get("housing"):
        v["bore_length_ratio"] = config["housing"]["length_mm"] / config["housing"]["bore_diameter_mm"]
    if o is None:
        return v, why
    surf = op.surfaces(config, lay)
    for s in surf:
        s["radius"] = math.inf if s["radius"] == "plane" else s["radius"]      # the result writes flat surfaces as text
    beam, b, c = op.Beam(config["source"], surf), o["beam"], o["clipping"]
    v.update(magnification=abs(o["system"]["beam_size_ratio"]), output_diameter_mm=b["output_diameter_mm"], output_half_divergence_mrad=b["output_half_divergence_mrad"],
             divergence_ratio=b["output_diameter_mm"] / b["output_waist_diameter_mm"], output_pointing_mrad=b["output_pointing_mrad"], clipping=c["sum"])
    if not o["system"]["afocal"]:
        v["magnification"], why["magnification"] = None, "the system is not afocal for this beam"
    v["aberration_rms_waves"] = spherical(surf, beam)
    if b["output_waist_z_mm"] > surf[-1]["z"] and not o["system"]["afocal"]:
        v["focus_diameter_um"], v["working_distance_mm"] = 1e3 * b["output_waist_diameter_mm"], b["output_waist_z_mm"] - env["z_max_mm"]
    else:
        why["focus_diameter_um"] = why["working_distance_mm"] = "the output is not focused behind the last surface"
    t, reason = facts["surfaces"]
    v["transmission"] = None if t is None or c["sum"] is None else t * max(0.0, 1 - c["sum"])
    if v["transmission"] is None:
        why["transmission"] = reason or "clear aperture not known"
    v["pointing_sensitivity_mrad_per_mm"] = 1e3 * math.hypot(*(_angle_after(surf, {e["id"]: 1.0}) for e in config["lenses"]))
    if planes:
        _planes(v, planes, surf, lay)
    for name in ("magnification", "image_magnification"):
        if v[name] is not None and facts["targets"].get(name):
            v[name + "_error_pct"] = 100 * abs(v[name] / facts["targets"][name] - 1)
    return v, why
