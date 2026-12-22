"""Analytic limits: requirements that no design can meet inside the stated bounds, with the law that proves it.

Every limit is a bound of the first-order model itself, so a reported conflict holds for every design inside the
bounds.  The absence of a reported limit proves nothing: only the laws below are tested.
"""
from __future__ import annotations

import math

from opticalagent_core import gaussian as g

from .screening import screen
from .systems import BEAM_FACTOR, METRICS, SEAT_LIP_MM

RING_REACH_MM = 20.0     # generous distance from the middle of a lens to its retaining ring
LEAD_MM = 40.0           # generous distance from the start of its beam envelope to lens 1
GAPS_MM = 0.2            # its two radial clearances of 0.05 mm, on both sides


def _above(value, limit) -> bool:
    """Above the limit by more than rounding: a design exactly on a limit is allowed."""
    return value > limit + 1e-9 * abs(limit) + 1e-15


def _choices(case, name):
    """Allowed values of a parameter: a list for a catalogue or a fixed value, else (min, max)."""
    a = case.get("adjustable", {}).get(name)
    if a is None:
        return [case["design"][name]]
    return list(a["values"]) if "values" in a else (a["min"], a["max"])


def _low(case, name):
    return min(_choices(case, name))


def _high(case, name):
    return max(_choices(case, name))


def _finding(law, ids, quantity, reachable, required, unit, text):
    return {"law": law, "requirements": ids, "quantity": quantity, "best_reachable": reachable, "required": required,
            "unit": unit, "explanation": text}


def _defocus_room(case, req, lam, f1, f2):
    """(shorter, longer): how far the spacing may be from f1 + f2 within the defocus limit; None without a bound.

    The exit curvature is at most K, so the intermediate focus lies between f2 / (1 + K f2) and f2 / (1 - K f2) before
    lens 2; the extra term bounds the diffraction shift of the waist."""
    dfc, out = req.get("defocus_waves", {}).get("max"), req.get("output_diameter_mm", {}).get("min")
    if dfc is None or not out or out <= 0 or f2 <= 0:
        return None
    hi = req.get("magnification", {}).get("max") or math.inf
    zr = g.rayleigh_range(max(_low(case, "input_diameter_mm"), 0.5 * out / hi) / 2, lam)
    k = 8 * lam * dfc / out ** 2 * f2
    shift = 2 * (abs(f1) ** 3 + f1 ** 4 / f2) / zr ** 2
    return k * f2 + shift, (k * f2 / (1 - k) if k < 1 else math.inf) + shift


def _shortest_afocal(case, req, lam):
    """Smallest spacing of any allowed focal pair in the magnification range, less the room the defocus limit gives.

    Returns None without a bound."""
    f1s, f2s = _choices(case, "f1_mm"), _choices(case, "f2_mm")
    if "magnification" not in req or isinstance(f1s, tuple) or isinstance(f2s, tuple):
        return None
    lo, hi = req["magnification"].get("min") or 0.0, req["magnification"].get("max") or math.inf
    tol, best = case["kind"] == "expander_tol", None
    for f1 in f1s:
        for f2 in f2s:
            if not lo <= abs(f2 / f1) <= hi:
                continue
            room = (0.0, 0.0) if tol else _defocus_room(case, req, lam, f1, f2)
            if room is None:
                return None
            if f1 + f2 + room[1] <= 0:                     # no positive spacing is afocal enough
                continue
            low = max(0.0, f1 + f2 - room[0])
            if best is None or low < best:
                best = low
    return best


def _expander_limits(case, req):
    out, lam = [], g.nm_to_mm(_low(case, "wavelength_nm"))
    d_out = req.get("output_diameter_mm", {})
    div = req.get("divergence_mrad", {})
    if d_out.get("max") and div.get("max") is not None:
        best = 2e3 * lam / (math.pi * d_out["max"])
        if _above(best, div["max"]):
            out.append(_finding("far-field half angle >= lambda / (pi w)", [d_out["id"], div["id"]], "divergence_mrad",
                                best, div["max"], "mrad", "Diffraction: a Gaussian beam no wider than the largest allowed "
                                "output diameter spreads at least by this angle, whatever the lenses are."))
    name = "tube_length_mm" if case["kind"] == "expander_tube" else "length_mm"
    if req.get(name, {}).get("max") is not None:
        best = _shortest_afocal(case, req, lam)
        if best is not None and _above(best, req[name]["max"]):
            out.append(_finding("spacing of an afocal pair = f1 + f2", [req["magnification"]["id"], req[name]["id"]], name,
                                best, req[name]["max"], "mm", "Every allowed lens pair with the required magnification "
                                "needs a longer spacing, even with the full defocus allowance."))
    od, gap = req.get("tube_outer_diameter_mm", {}), req.get("min_beam_clearance_mm", {})
    if case["kind"] == "expander_tube" and od.get("max") is not None and d_out.get("min") is not None:
        w, need, ids = d_out["min"] / 2, 0.0, [d_out["id"], od["id"]]
        dfc = req.get("defocus_waves", {}).get("max")
        if (gap.get("min") or 0) > 0 and dfc is not None and d_out.get("max") and req.get("magnification", {}).get("max"):
            # The beam at the retaining ring behind lens 2 can be smaller than at lens 2 for two reasons: the residual
            # curvature (bounded by the defocus limit), and the mechanical engine starts the beam LEAD_MM before lens 1.
            w0 = max(_low(case, "input_diameter_mm"), 0.5 * d_out["min"] / req["magnification"]["max"]) / 2
            longest = min(_high(case, "spacing_mm"), req.get("tube_length_mm", {}).get("max") or math.inf)
            lead = (_high(case, "wavelength_nm") * 1e-6 / math.pi) ** 2 * d_out["max"] / w0 ** 3 * longest * LEAD_MM
            behind = math.sqrt(max(0.0, w * w - lead)) * (1 - RING_REACH_MM * 8 * lam * dfc / d_out["min"] ** 2)
            need, ids = 2 * (BEAM_FACTOR * behind + gap["min"] + SEAT_LIP_MM), ids + [gap["id"], req["defocus_waves"]["id"]]
        clip = req.get("clip_loss_max", {})
        if (clip.get("max") or 0) > 1e-12:                 # smaller losses are below any numerical meaning
            need, ids = max(need, 2 * (w * math.sqrt(math.log(1 / clip["max"]) / 2) + SEAT_LIP_MM)), ids + [clip["id"]]
        need *= 1 - 1e-6                                   # a lens exactly on the limit is allowed
        c = _choices(case, "lens2_diameter_mm")
        lens = max(need, c[0]) if isinstance(c, tuple) else min((v for v in c if v >= need), default=math.inf)
        best = lens + 2 * (_low(case, "wall_mm") + _low(case, "tube_wall_mm")) + GAPS_MM
        if _above(best, od["max"]):
            out.append(_finding("outer diameter >= lens diameter + walls", ids, "tube_outer_diameter_mm",
                                best if math.isfinite(best) else None, od["max"], "mm", "The smallest allowed lens that "
                                "passes the output beam, plus the thinnest allowed walls, is already wider."))
    return out


def _scan_limits(case, req):
    out, na = [], req.get("na_margin", {})
    margin = _high(case, "n_medium") - _low(case, "objective_NA")
    if margin <= 0 or (na.get("min") is not None and _above(na["min"], margin)):
        return [_finding("NA = n sin(alpha) < n", [na["id"]] if na else [], "na_margin", margin, na.get("min", 0.0), "",
                         "A numerical aperture cannot exceed the refractive index of the immersion medium.")]
    fill, fov, walk, tr = (req.get(k, {}) for k in ("pupil_fill", "fov_full_um", "pupil_walk_pct", "transmission"))
    if fill.get("min") and tr.get("min") is not None:
        best = -math.expm1(-2 / fill["min"] ** 2)
        if _above(tr["min"], best):
            out.append(_finding("transmission <= 1 - exp(-2 / fill^2)", [fill["id"], tr["id"]], "transmission", best,
                                tr["min"], "", "The back aperture blocks the edge of a Gaussian beam: even a centred beam "
                                "with the smallest allowed pupil fill loses more than the transmission limit permits."))
    fixed = all(isinstance(_choices(case, k), list) and len(_choices(case, k)) == 1
                for k in ("objective_NA", "objective_magnification", "tube_reference_mm", "wavelength_nm"))
    dfc, shift = req.get("exit_defocus_waves", {}).get("max"), req.get("pupil_conjugate_shift_mm", {}).get("max")
    if fixed and fill.get("min") and fov.get("min") and dfc is not None and shift is not None:
        d = case["design"]
        f_obj = d["tube_reference_mm"] / d["objective_magnification"]
        pupil = 2 * d["objective_NA"] * f_obj
        e = shift * 8 * g.nm_to_mm(d["wavelength_nm"]) * dfc / (fill["min"] * pupil) ** 2      # |B C / (A D)|
        beam, tan = _high(case, "beam_diameter_galvo_mm"), math.tan(math.radians(_high(case, "scan_half_angle_deg")))
        if e < 1:
            best = 1e3 * beam * tan / (d["objective_NA"] * fill["min"] * (1 - e))
            if _above(fov["min"], best):
                out.append(_finding("fill x field <= beam diameter x tan(scan angle) / NA", [fill["id"], fov["id"]],
                                    "fov_full_um", best, fov["min"], "um", "The relay trades beam diameter against scan "
                                    "angle (optical invariant). The largest allowed beam and scan angle cannot give this "
                                    "field together with the required pupil fill."))
            if walk.get("max") is not None:
                m = fill["min"] * pupil / beam
                best = (100 * math.sqrt(2) * _low(case, "galvo_separation_mm") / 2 * m * m * (1 - e) * fov["min"]
                        / (2e3 * f_obj) / pupil)
                if _above(best, walk["max"]):
                    out.append(_finding("walk >= M^2 x mirror separation x field / (2 sqrt(2) f_obj D)",
                                        [fill["id"], fov["id"], walk["id"]], "pupil_walk_pct", best, walk["max"], "%",
                                        "Even the smallest relay magnification and mirror separation move the beam further "
                                        "across the back aperture than allowed."))
    return out


def analytic_limits(case: dict) -> list[dict]:
    """Proven conflicts of ``case`` (see the module text); an empty list means that none of the tested laws applies."""
    req, kind = {q["metric"]: q for q in case["requirements"]}, case["kind"]
    out = _expander_limits(case, req) if kind.startswith("expander") else _scan_limits(case, req) if kind == "scan" else []
    lam = g.nm_to_mm(_high(case, "wavelength_nm"))
    more = screen(case, req, _choices, lambda f1, f2: _defocus_room(case, req, lam, f1, f2), 2 * SEAT_LIP_MM)
    if more and not any(set(x["requirements"]) <= set(more["requirements"]) or x["quantity"] == "na_margin" for x in out):
        out.append(more | {"unit": METRICS[kind][more["quantity"]][0]})
    return out
