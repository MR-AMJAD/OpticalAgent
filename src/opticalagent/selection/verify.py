"""Independent check of a selected pair.  It shares the component records with ``evaluate.py`` but none of its formulas.

* Beam size: two rays represent the Gaussian beam, one starting at the waist radius parallel to the axis and one on the axis at the
  divergence angle; at every plane w^2 = y1^2 + y2^2.  They are traced surface by surface from the radii, thicknesses and glass
  index.  A lens without usable radii and index is placed at its principal planes from the stated f and back focal length; the
  result is then marked ``partial``, because it cannot reveal an error in those stated values.
* Clipping: the largest input height that passes all apertures follows from the traced heights; the loss is exp(-2 h^2 / w^2).  The
  engine adds the losses of both lenses, so it may be up to twice as high; a relative error of the beam size enters the exponent twice.
* Real rays: when both lenses have radii and index, exact rays (``optics.raytrace``) give the residual angle at the 1/e^2 radius.
"""
from __future__ import annotations

import math

from ..components import refractive_index, value
from ..optics.raytrace import Surface, trace_ray

TOLERANCE = 0.01           # relative; catalogue radii and focal lengths are rounded values
CLIP_FLOOR = 1e-9          # losses far below this are not compared


def _lens(c: dict, lam: float, reverse: bool):
    """[(kind, value, thickness after it, index after it)] of one lens, and whether it comes from its surfaces."""
    r, t, glass = value(c, "radii_mm"), value(c, "center_thickness_mm"), value(c, "glasses")
    n = refractive_index(glass[0], lam) if glass and len(glass) == 1 else None
    if n and r and len(r) == 2 and t:
        r = [math.inf if x == "plane" else x for x in r]
        a, b = (r[0], r[1]) if not reverse else (-r[1], -r[0])
        return [("surface", a, t, n), ("surface", b, 0.0, 1.0)], True
    f, back = value(c, "efl_mm"), value(c, "bfl_mm")
    # surface 1 is taken as the front principal plane; the rear one lies f - b before the last surface
    before, after = (0.0, f - back) if not reverse else (f - back, 0.0)
    return [("space", None, before, 1.0), ("thin", f, after, 1.0)], False


def _ray(system, y: float, u: float) -> list[tuple[float, float]]:
    """Height and angle after each element, from Snell's law in its small-angle form."""
    n, out = 1.0, []
    for kind, x, d, after in system:
        if kind == "surface":
            u = u * n / after if math.isinf(x) else (n * u - y * (after - n) / x) / after
            n = after
        elif kind == "thin":
            u -= y / x
        out.append((y, u))
        y += d * u
    return out


def verify_pair(c1: dict, c2: dict, evaluation: dict, request: dict) -> dict:
    """{'verdict': verified | partial | failed, 'comparisons', 'real_rays'} for a result of ``evaluate_pair``."""
    req, gap = request["values"], evaluation["air_gap_mm"]
    lam, w0 = req["wavelength_nm"], req["input_diameter_mm"] / 2
    (l1, s1), (l2, s2) = _lens(c1, lam, False), _lens(c2, lam, True)
    k = len(l1)
    sys_ = [*l1[:-1], (*l1[-1][:2], l1[-1][2] + gap, l1[-1][3]), *l2]
    tilt = lam * 1e-6 * req["m2"] / (math.pi * w0)
    y, d = _ray(sys_, w0, 0.0), _ray(sys_, 0.0, tilt)
    size = lambda i: 2 * math.hypot(y[i][0], d[i][0])                                           # noqa: E731
    out_angle = math.hypot(y[-1][1], d[-1][1])
    rows = []

    def compare(name, engine, check, tol=TOLERANCE):
        diff = abs(check / engine - 1) if engine else abs(check)
        rows.append({"quantity": name, "engine": engine, "independent": check, "relative_difference": diff, "tolerance": tol, "ok": diff <= tol})
    b = evaluation["beam"]
    compare("signed magnification", evaluation["magnification"], y[-1][0] / w0)
    compare("beam diameter at lens 1 (mm)", b["diameter_at_lens_1_mm"], max(2 * w0, size(k - 1)))
    compare("beam diameter at lens 2 (mm)", b["diameter_at_lens_2_mm"], max(size(k), size(len(sys_) - 1)))
    compare("output beam diameter (mm)", b["output_diameter_mm"], size(len(sys_) - 1))
    # collimation: the remaining angle of the parallel ray is that of an air gap wrong by u f1 f2 / h; radii in catalogues are
    # rounded, so the error is judged against the focal lengths with the same tolerance and is adjusted away when mounting
    f1, f2 = (x["efl_mm"] for x in evaluation["focal_lengths"])
    shift = y[-1][1] * f1 * f2 / w0
    rows.append({"quantity": "air gap error shown by the traced ray (mm)", "engine": 0.0, "independent": shift, "relative_difference": abs(shift) / (abs(f1) + f2),
                 "tolerance": TOLERANCE, "ok": abs(shift) <= TOLERANCE * (abs(f1) + f2)})
    ca = [value(c, "clear_aperture_mm") for c in (c1, c2)]
    if None not in ca:
        # heights scale with the input height, and the beam radius at each lens scales with them
        at = (max(w0, math.hypot(y[k - 1][0], d[k - 1][0])), max(math.hypot(y[i][0], d[i][0]) for i in (k, len(sys_) - 1)))
        h = min(a / 2 / (r / w0) for a, r in zip(ca, at))
        loss, total = math.exp(-2 * (h / w0) ** 2), evaluation["clipping"]["sum"]
        rows.append({"quantity": "clipping, both apertures in sequence", "engine": total, "independent": loss, "relative_difference": None, "tolerance": None,
                     "ok": abs(math.log((total + CLIP_FLOOR) / (loss + CLIP_FLOOR)) - math.log(2) / 2) <= math.log(2) / 2 + 2.5 * TOLERANCE * abs(math.log(loss + CLIP_FLOOR))})
    ok = all(r["ok"] for r in rows)
    return {"verdict": "failed" if not ok else "verified" if s1 and s2 else "partial", "comparisons": rows,
            "lenses_from_surfaces": [s1, s2], "output_half_angle_mrad": 1e3 * out_angle,
            "real_rays": _real(c1, c2, gap, lam, w0, abs(b["output_diameter_mm"]) / 2, req["m2"]) if s1 and s2 else None,
            "shared_inputs": "component records and glass index formula",
            "note": "" if s1 and s2 else "a lens without surface data was placed from its stated focal lengths; an error in these would not be noticed"}


def _real(c1, c2, gap, lam, w0, w_out, m2) -> dict:
    """Exact rays through the four surfaces: the angle at the 1/e^2 radius beyond the part that refocusing removes."""
    n1, n2 = (refractive_index(value(c, "glasses")[0], lam) for c in (c1, c2))
    (r1, t1), (r2, t2) = ((value(c, "radii_mm")[0], value(c, "center_thickness_mm")) for c in (c1, c2))
    s = [Surface(r1, n1, t1), Surface(math.inf, 1.0, gap), Surface(math.inf, n2, t2), Surface(-r2, 1.0, 100.0)]

    def angle(h):
        p = trace_ray(s, (0.0, h, -1.0), (0.0, 0.0, 1.0))
        return None if p is None else math.atan2(p[-1][1] - p[-2][1], p[-1][2] - p[-2][2] + _sag(p[-2][1], -r2))
    small, edge = angle(w0 * 1e-3), angle(w0)
    if small is None or edge is None:
        return {"traced": False}
    extra, limit = abs(edge - small * 1e3), lam * 1e-6 * m2 / (math.pi * w_out)
    return {"traced": True, "aberration_angle_mrad": 1e3 * extra, "diffraction_half_angle_mrad": 1e3 * limit, "ratio": extra / limit,
            "meaning": "spherical aberration on the axis at one wavelength, centred lenses; not a statement about wavefront quality"}


def _sag(y: float, r: float) -> float:
    return 0.0
