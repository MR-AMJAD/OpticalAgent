"""System models of the diagnosis: each kind turns a flat design into metrics with the engines of these packages.

Nothing is approximated here beyond the engines themselves.  Kinds:

  beam_focus     Gaussian beam, one thin lens, target plane                    opticalagent_core.gaussian
  expander       two thin lenses, input waist at lens 1                        optomechanicaldesigner.relay, core.gaussian
  expander_tube  the same optics held in a lens tube                           + optomechanicaldesigner.assembly
  expander_tol   Monte Carlo yield of the relay (2000 samples, seed 7)         optomechanicaldesigner.engines
  scan           scanning microscope with explicit scanner, scan lens, tube    core.paraxial, microscope.scanning
                 lens and objective distances; with the ideal distances it equals ``microscope.scanning.analyse``

Lengths in mm, wavelength in nm, angles in degrees unless a name says otherwise.
"""
from __future__ import annotations

import math

from opticalagent_core import gaussian as g
from opticalagent_core.paraxial import compose, space, thin_lens
from optomechanicaldesigner import relay
from optomechanicaldesigner.assembly import Element, build
from optomechanicaldesigner.engines import run_relay_tolerance

from ..microscope.scanning import ScanMicroscope, gaussian_in_disc

SEAT_LIP_MM = 1.0                 # clear radius of a mounted lens = lens radius - seat lip
BEAM_FACTOR = 1.5                 # beam envelope of optomechanicaldesigner.assembly.build, in 1/e2 radii
YIELD_SAMPLES, YIELD_SEED = 2000, 7

PARAMETERS = {
    "beam_focus": ("wavelength_nm", "input_diameter_mm", "waist_to_lens_mm", "f_mm", "lens_to_target_mm", "ca_mm"),
    "expander": ("wavelength_nm", "input_diameter_mm", "f1_mm", "f2_mm", "spacing_mm", "ca1_mm", "ca2_mm"),
    "expander_tube": ("wavelength_nm", "input_diameter_mm", "f1_mm", "f2_mm", "spacing_mm", "lens1_diameter_mm",
                      "lens2_diameter_mm", "edge1_mm", "edge2_mm", "wall_mm", "tube_wall_mm"),
    "expander_tol": ("wavelength_nm", "input_diameter_mm", "f1_mm", "f2_mm", "focal_tolerance_rel",
                     "spacing_tolerance_mm", "decentre_tolerance_mm", "focus_adjusted", "max_defocus_waves",
                     "max_pointing_mrad"),
    "scan": ("wavelength_nm", "objective_NA", "objective_magnification", "tube_reference_mm", "n_medium",
             "beam_diameter_galvo_mm", "scan_lens_f_mm", "tube_lens_f_mm", "scan_lens_ca_mm", "tube_lens_ca_mm",
             "scan_half_angle_deg", "galvo_separation_mm", "galvo_to_scan_lens_mm", "relay_spacing_mm",
             "tube_to_objective_mm"),
}
# metric -> (unit, what it means)
METRICS = {
    "beam_focus": {
        "spot_diameter_um": ("um", "1/e2 beam diameter in the target plane"),
        "waist_offset_mm": ("mm", "distance between the target plane and the beam waist"),
        "clip_loss_max": ("", "power fraction blocked by the lens aperture")},
    "expander": {
        "magnification": ("", "afocal magnification |f2 / f1|"),
        "output_diameter_mm": ("mm", "1/e2 beam diameter at lens 2"),
        "defocus_waves": ("waves", "wavefront sag of the output beam at its 1/e2 radius (afocality)"),
        "divergence_mrad": ("mrad", "far-field half angle of the output beam"),
        "clip_loss_max": ("", "largest power fraction blocked by one lens aperture"),
        "length_mm": ("mm", "lens spacing")},
    "expander_tube": {
        "magnification": ("", "afocal magnification |f2 / f1|"),
        "output_diameter_mm": ("mm", "1/e2 beam diameter at lens 2"),
        "defocus_waves": ("waves", "wavefront sag of the output beam at its 1/e2 radius (afocality)"),
        "divergence_mrad": ("mrad", "far-field half angle of the output beam"),
        "clip_loss_max": ("", "largest power fraction blocked by one mounted lens"),
        "buildable": ("", "1 when every cell, ring and spacer exists without interference"),
        "tube_length_mm": ("mm", "length of the lens tube"),
        "tube_outer_diameter_mm": ("mm", "outer diameter of the lens tube"),
        "min_beam_clearance_mm": ("mm", "smallest gap between a part and 1.5 times the 1/e2 beam radius")},
    "expander_tol": {
        "magnification": ("", "afocal magnification |f2 / f1|"),
        "length_mm": ("mm", "nominal lens spacing"),
        "yield": ("", "fraction of toleranced assemblies inside the defocus and pointing limits")},
    "scan": {
        "na_margin": ("", "immersion index minus numerical aperture"),
        "pupil_fill": ("", "1/e2 beam diameter over back-aperture diameter"),
        "fov_full_um": ("um", "full field of view along one axis"),
        "pupil_walk_pct": ("%", "beam displacement at the back aperture in the scan corner, over its diameter"),
        "transmission": ("", "power fraction through scan lens, tube lens and back aperture in the scan corner"),
        "exit_defocus_waves": ("waves", "wavefront sag of the beam at the back aperture (afocality)"),
        "pupil_conjugate_shift_mm": ("mm", "distance between the scanner image and the back aperture"),
        "telecentricity_mrad": ("mrad", "chief-ray angle behind the scan lens at full scan"),
        "relay_length_mm": ("mm", "scanner to back aperture")},
}
KINDS = tuple(PARAMETERS)


def unit_of(parameter: str) -> str:
    return next((u for s, u in (("_mm", "mm"), ("_nm", "nm"), ("_deg", "deg"), ("_mrad", "mrad"), ("_waves", "waves"))
                 if parameter.endswith(s)), "")


def _two_lens(d: dict, ca1: float, ca2: float) -> tuple[dict, dict]:
    lam = g.nm_to_mm(d["wavelength_nm"])
    if not d["spacing_mm"] > 0:
        raise ValueError("lens spacing must be positive")
    r = relay.evaluate({k: d[k] for k in ("f1_mm", "f2_mm", "spacing_mm", "wavelength_nm", "input_diameter_mm")}
                       | {"decentre_1_mm": 0.0, "decentre_2_mm": 0.0})
    q = g.q_at_waist(d["input_diameter_mm"] / 2, lam)
    q = g.lens(g.propagate(g.lens(q, d["f1_mm"]), d["spacing_mm"]), d["f2_mm"])
    loss = [g.clipping_loss(d["input_diameter_mm"] / 2, ca1 / 2), g.clipping_loss(r["output_diameter_mm"] / 2, ca2 / 2)]
    return ({"magnification": abs(d["f2_mm"] / d["f1_mm"]), "output_diameter_mm": r["output_diameter_mm"],
             "defocus_waves": r["defocus_waves"],
             "divergence_mrad": 1e3 * lam / (math.pi * g.waist(q, lam).w0_mm), "clip_loss_max": max(loss)},
            {"clip_loss_lens1": loss[0], "clip_loss_lens2": loss[1],
             "afocal_spacing_mm": d["f1_mm"] + d["f2_mm"]})


def _expander(d):
    m, x = _two_lens(d, d["ca1_mm"], d["ca2_mm"])
    return m | {"length_mm": d["spacing_mm"]}, x, []


def _tube(d):
    m, x = _two_lens(d, d["lens1_diameter_mm"] - 2 * SEAT_LIP_MM, d["lens2_diameter_mm"] - 2 * SEAT_LIP_MM)
    try:
        a = build([Element("L1", d["f1_mm"], d["lens1_diameter_mm"], d["edge1_mm"], d["spacing_mm"]),
                   Element("L2", d["f2_mm"], d["lens2_diameter_mm"], d["edge2_mm"], 0.0)],
                  d["wavelength_nm"], d["input_diameter_mm"], wall_mm=d["wall_mm"], tube_wall_mm=d["tube_wall_mm"],
                  seat_lip_mm=SEAT_LIP_MM)
    except ValueError as exc:
        return m | {"buildable": 0, "tube_length_mm": None, "tube_outer_diameter_mm": None,
                    "min_beam_clearance_mm": None}, x, [str(exc)]
    k, bad = a["metrics"], [c["name"] for c in a["clearances"] if c["state"] == "interference"]
    x |= {"closest_part_to_beam": a["clearances"][0]["name"], "interfering_parts": bad}
    return m | {"buildable": int(not bad), "tube_length_mm": k["length_mm"],
                "tube_outer_diameter_mm": k["outer_diameter_mm"],
                "min_beam_clearance_mm": k["min_beam_clearance_mm"]}, x, ["parts interfere"] if bad else []


def _tolerance(d):
    if d["f1_mm"] + d["f2_mm"] <= 0:
        raise ValueError("lens spacing must be positive")
    r = run_relay_tolerance({k: d[k] for k in PARAMETERS["expander_tol"]}
                            | {"focus_adjusted": bool(d["focus_adjusted"]), "samples": YIELD_SAMPLES, "seed": YIELD_SEED})
    return ({"magnification": abs(d["f2_mm"] / d["f1_mm"]), "length_mm": d["f1_mm"] + d["f2_mm"], "yield": r["yield"]},
            {"yield_wilson95": list(r["wilson95"]), "failure_counts": r["failure_counts"], "samples": r["samples"]}, [])


def _focus(d):
    lam = g.nm_to_mm(d["wavelength_nm"])
    if not d["lens_to_target_mm"] > 0:
        raise ValueError("the target must be behind the lens")
    q0 = g.propagate(g.q_at_waist(d["input_diameter_mm"] / 2, lam), d["waist_to_lens_mm"])
    q1 = g.lens(q0, d["f_mm"])
    w = g.waist(q1, lam)
    return ({"spot_diameter_um": 2e3 * g.radius(g.propagate(q1, d["lens_to_target_mm"]), lam),
             "waist_offset_mm": abs(d["lens_to_target_mm"] - w.distance_mm),
             "clip_loss_max": g.clipping_loss(g.radius(q0, lam), d["ca_mm"] / 2)},
            {"lens_to_waist_mm": w.distance_mm, "waist_diameter_um": 2e3 * w.w0_mm, "rayleigh_range_mm": w.zr_mm}, [])


def _scan(d):
    names = ScanMicroscope.__dataclass_fields__
    errors = ScanMicroscope(**{k: d[k] for k in names}).validate()
    na_margin = d["n_medium"] - d["objective_NA"]
    if errors:
        return {k: None for k in METRICS["scan"]} | {"na_margin": na_margin}, {}, errors
    fs, ft = d["scan_lens_f_mm"], d["tube_lens_f_mm"]
    a, s, b = d["galvo_to_scan_lens_mm"], d["relay_spacing_mm"], d["tube_to_objective_mm"]
    f_obj = d["tube_reference_mm"] / d["objective_magnification"]
    pupil = 2 * d["objective_NA"] * f_obj
    t, half = math.tan(math.radians(d["scan_half_angle_deg"])), d["galvo_separation_mm"] / 2
    w = d["beam_diameter_galvo_mm"] / 2

    def to_pupil(distance):
        return compose(space(distance), thin_lens(fs), space(s), thin_lens(ft), space(b))
    (A, B), (C, D) = to_pupil(a)
    if A == 0 or D == 0:
        raise ValueError("the relay does not transfer the beam to the back aperture")
    walk = math.hypot(to_pupil(a + half)[0][1] * t, to_pupil(a - half)[0][1] * t)
    h_scan = a * t * math.sqrt(2)
    h_tube = abs(compose(space(a), thin_lens(fs), space(s))[0][1]) * t * math.sqrt(2)
    w_tube, w_pupil = w * abs(compose(thin_lens(fs), space(s))[0][0]), w * abs(A)
    parts = {"transmission_scan_lens": gaussian_in_disc(w, h_scan, d["scan_lens_ca_mm"] / 2),
             "transmission_tube_lens": gaussian_in_disc(max(w_tube, 1e-6), h_tube, d["tube_lens_ca_mm"] / 2),
             "transmission_pupil": gaussian_in_disc(w_pupil, walk, pupil / 2)}
    return ({"na_margin": na_margin, "pupil_fill": 2 * w_pupil / pupil, "fov_full_um": 2e3 * f_obj * abs(D) * t,
             "pupil_walk_pct": 100 * walk / pupil, "transmission": math.prod(parts.values()),
             "exit_defocus_waves": abs(w_pupil ** 2 * (C / A) / (2 * g.nm_to_mm(d["wavelength_nm"]))),
             "pupil_conjugate_shift_mm": abs(B / D), "telecentricity_mrad": 1e3 * abs(1 - a / fs) * t,
             "relay_length_mm": a + s + b},
            parts | {"back_aperture_diameter_mm": pupil, "relay_magnification": ft / fs,
                     "chief_ray_height_scan_lens_mm": h_scan, "chief_ray_height_tube_lens_mm": h_tube,
                     "beam_diameter_tube_lens_mm": 2 * w_tube}, [])


_MODELS = {"beam_focus": _focus, "expander": _expander, "expander_tube": _tube, "expander_tol": _tolerance,
           "scan": _scan}


def evaluate(kind: str, design: dict) -> dict:
    """``{"valid", "errors", "metrics", "details"}``.  A design the engines reject has valid = False and the reason;
    metrics that do not exist for it are None."""
    if kind not in _MODELS:
        raise ValueError(f"unknown system kind {kind!r}; supported: {', '.join(KINDS)}")
    try:
        metrics, details, errors = _MODELS[kind](design)
    except (ValueError, ZeroDivisionError) as exc:
        metrics, details, errors = {k: None for k in METRICS[kind]}, {}, [str(exc)]
    return {"valid": not errors, "errors": errors, "metrics": metrics, "details": details}
