"""Two catalogue lenses as an afocal beam expander: signed magnification, spacing and a check with thick-lens matrices.

Both flat (or flatter) sides face each other, so each lens has its surface 1 towards a collimated beam.  The air gap is then
the sum of the two back focal lengths.  First order only: no aberrations, no wavefront quality, no pulse effects.
"""
from __future__ import annotations

from .optics import clear_aperture, coating_at, focal_length_at
from .schema import LENSES, component_id, value


def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(2)) for j in range(2)] for i in range(2)]


def _lens_matrix(r1: float, t: float, n: float, reverse: bool):
    """Plano lens in air, curved side first; ``reverse`` turns it around, which flips the order and the sign of the radius."""
    curved = [[1, 0], [(1 - n) / (r1 * n), 1 / n]] if not reverse else [[1, 0], [(1 - n) / r1, n]]
    flat = [[1, 0], [0, n]] if not reverse else [[1, 0], [0, 1 / n]]
    glass = [[1, t], [0, 1]]
    return _mul(flat, _mul(glass, curved)) if not reverse else _mul(curved, _mul(glass, flat))


def lens_pair(c1: dict, c2: dict, wavelength_nm: float) -> dict:
    """First-order data of lens ``c1`` (input) and ``c2`` (output).  Unknown quantities are None and listed in ``missing``."""
    for c in (c1, c2):
        if c["kind"] not in LENSES:
            raise ValueError(f"{component_id(c)} is not a lens")
    a, b = focal_length_at(c1, wavelength_nm), focal_length_at(c2, wavelength_nm)
    f1, f2 = a["efl_mm"], b["efl_mm"]
    out = {"lens_1": component_id(c1), "lens_2": component_id(c2), "wavelength_nm": wavelength_nm, "configuration": None,
           "magnification": None, "focal_lengths": [a, b], "thin_lens_spacing_mm": None, "air_gap_mm": None, "vertex_length_mm": None,
           "coatings": [coating_at(c, wavelength_nm) for c in (c1, c2)], "clear_apertures": [clear_aperture(c) for c in (c1, c2)],
           "matrix_check": None, "problems": [], "missing": []}
    if not f1 or not f2:
        out["missing"].append("focal length")
        return out
    if f2 < 0:
        out["problems"].append("the output lens must be converging to collimate the expanded beam")
        return out
    out["configuration"] = "keplerian" if f1 > 0 else "galilean"
    out["magnification"] = -f2 / f1                      # negative: the beam is inverted (Keplerian)
    out["thin_lens_spacing_mm"] = f1 + f2
    if f1 + f2 <= 0:
        out["problems"].append("the focal lengths leave no positive spacing")
        return out
    if a["bfl_mm"] is None or b["bfl_mm"] is None:
        out["missing"].append("back focal length")
        return out
    gap = out["air_gap_mm"] = a["bfl_mm"] + b["bfl_mm"]
    if gap <= 0:
        out["problems"].append("the lenses would touch or overlap")
    t = [value(c, "center_thickness_mm") for c in (c1, c2)]
    if None in t:
        out["missing"].append("centre thickness")
        return out
    out["vertex_length_mm"] = t[0] + gap + t[1]
    r = [value(c, "radii_mm") for c in (c1, c2)]
    if a["index"] and b["index"] and all(r) and gap > 0:
        m = _mul(_lens_matrix(r[1][0], t[1], b["index"], True), _mul([[1, gap], [0, 1]], _lens_matrix(r[0][0], t[0], a["index"], False)))
        out["matrix_check"] = {"magnification": m[0][0], "relative_difference": m[0][0] / out["magnification"] - 1,
                               "residual_power_per_mm": m[1][0]}
    return out
