"""What a component record supports at a wavelength: focal length, coating, clear aperture, missing data.

Only the dispersion of two glasses with published dispersion formulas is built in.  For every other glass, and for doublets,
the focal length is returned as stated in the record together with the reason why it was not recalculated.
"""
from __future__ import annotations

import math

from .schema import LENSES, value

# n^2 = 1 + sum(B L^2 / (L^2 - C)), L in micrometres: (B, C, valid range in nm)
SELLMEIER = {
    "N-BK7": ((1.03961212, 0.231792344, 1.01046945), (0.00600069867, 0.0200179144, 103.560653), (310.0, 2500.0)),
    "FUSED SILICA": ((0.6961663, 0.4079426, 0.8974794), (0.0684043 ** 2, 0.1162414 ** 2, 9.896161 ** 2), (210.0, 3710.0)),
}


def refractive_index(glass: str, wavelength_nm: float) -> float | None:
    """Index in air of a glass with a built-in formula inside its valid range, else None."""
    m = SELLMEIER.get(str(glass).upper())
    if m is None or not m[2][0] <= wavelength_nm <= m[2][1]:
        return None
    s = (wavelength_nm / 1000.0) ** 2
    return math.sqrt(1 + sum(b * s / (s - c) for b, c in zip(m[0], m[1])))


def focal_length_at(c: dict, wavelength_nm: float) -> dict:
    """{'efl_mm', 'bfl_mm', 'index', 'basis', 'note'}.  basis: calculated, as_stated or unknown.

    The stated focal length of a plano lens is scaled with (n_design - 1) / (n - 1), so its rounding stays that of the source."""
    f, bfl, design, glass, tc = (value(c, n) for n in ("efl_mm", "bfl_mm", "design_wavelengths_nm", "glasses", "center_thickness_mm"))
    out = {"efl_mm": f, "bfl_mm": bfl, "index": None, "basis": "as_stated" if f else "unknown", "note": ""}
    if not f:
        out["note"] = "focal length not known"
        return out
    if c["kind"] == "achromatic_doublet":
        span = design and min(design) <= wavelength_nm <= max(design)
        out["note"] = ("inside the span of the design wavelengths; the remaining focal shift is not calculated" if span else
                       "outside the design wavelengths, or these are not known; the focal shift is not calculated")
        return out
    if not design or len(design) != 1:
        out["note"] = "one design wavelength is needed to recalculate the focal length"
        return out
    n0, n = (refractive_index(glass[0], x) if glass else None for x in (design[0], wavelength_nm))
    if n0 is None or n is None:
        out["note"] = "dispersion of the glass is not built in, or the wavelength is outside its valid range"
        return out
    out.update(efl_mm=f * (n0 - 1) / (n - 1), index=n, basis="calculated", note=f"stated at {design[0]:g} nm, scaled with the index of {glass[0]}")
    out["bfl_mm"] = out["efl_mm"] - tc / n if tc else None
    return out


def coating_at(c: dict, wavelength_nm: float) -> dict:
    """{'state', 'reason'} with state in_range, at_line, out_of_range, uncoated or unknown.

    It says nothing about damage, dispersion or short pulses."""
    kind, rng, line = (value(c, n) for n in ("coating_type", "coating_range_nm", "coating_line_nm"))
    if kind == "uncoated":
        return {"state": "uncoated", "reason": "no antireflection coating"}
    if rng:
        inside = rng[0] <= wavelength_nm <= rng[1]
        return {"state": "in_range" if inside else "out_of_range", "reason": f"stated coating range {rng[0]:g} to {rng[1]:g} nm"}
    if line:
        if abs(wavelength_nm - line) <= 1.0:
            return {"state": "at_line", "reason": f"laser-line coating for {line:g} nm; its width is not stated"}
        return {"state": "unknown", "reason": f"laser-line coating for {line:g} nm; no range is stated"}
    return {"state": "unknown", "reason": "coating not known"}


def clear_aperture(c: dict) -> dict:
    """{'diameter_mm', 'basis'}: the stated clear aperture, or None.  The full diameter is never used in its place."""
    f = c["fields"].get("clear_aperture_mm") or {}
    if f.get("value") is None:
        return {"diameter_mm": None, "basis": "unknown"}
    return {"diameter_mm": f["value"], "basis": "lower limit" if f.get("bound") == "at_least" else "stated"}


NEEDS = {"beam_expander": ("efl_mm", "clear_aperture_mm", "coating_type"),
         "spacing": ("bfl_mm", "center_thickness_mm"),
         "wavelength_shift": ("glasses", "design_wavelengths_nm"),
         "mounting": ("diameter_mm", "edge_thickness_mm"),
         "high_power": ("damage_threshold",),
         "short_pulses": ("damage_threshold", "gdd_fs2", "glasses")}


def missing_for(c: dict, purpose: str) -> list[dict]:
    """Fields needed for a purpose of ``NEEDS`` that the record does not hold, each with its status."""
    if c["kind"] not in LENSES:
        raise ValueError("only lenses have these fields")
    return [{"field": n, "status": c["fields"][n]["status"]} for n in NEEDS[purpose] if value(c, n) is None]
