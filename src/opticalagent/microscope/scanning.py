"""Generic laser-scanning microscope: scan relay, pupil fill, field of view, pupil walk and Gaussian transmission.

First-order model (thin lenses, geometric beam positions, collimated Gaussian beams):

* objective focal length f_obj = f_tube_reference / magnification; back-aperture diameter D_ba = 2 NA f_obj
  (Abbe sine condition);
* scan relay (scan lens f_s, tube lens f_t) images the galvo pivot onto the back aperture with magnification
  M = f_t / f_s; pupil fill = (1/e^2 beam diameter at the galvo * M) / D_ba;
* optical scan half-angle theta at the galvo -> theta' with tan(theta') = tan(theta) / M at the back aperture;
  full field of view FOV = 2 f_obj tan(theta');
* two-mirror scanner: the relay images the midpoint between the mirrors; a mirror at distance delta from that plane
  displaces the beam at the back aperture by M * delta * tan(theta) (pupil walk, reported as % of D_ba);
* transmission: product of the power fractions of an offset Gaussian beam inside each circular clear aperture (scan
  lens, tube lens, back aperture), evaluated at the worst scan corner.  The product treats apertures as independent,
  an approximation that ignores correlated clipping between apertures and diffraction.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace

import numpy as np


# Demonstration limits of the examples and default inputs.  They follow from this model, not from an instrument
# (derivation in docs/VALIDITY.md, checked in tests/test_optics.py):
#   transmission: a centred Gaussian beam with 1/e^2 diameter F times the aperture diameter passes 1 - exp(-2 / F^2);
#     at the largest demonstrated fill, F = 1.2, that is 75.1 %, so 75 % leaves almost nothing for other losses there;
#   pupil walk: a beam that fills the aperture (F = 1) and is displaced by 10 % of its diameter loses 2.5 % of its power.
DEMO_MIN_TRANSMISSION = 0.75
DEMO_MAX_WALK_PCT = 10.0


@dataclass(frozen=True)
class ScanMicroscope:
    wavelength_nm: float = 1300.0
    objective_NA: float = 0.95
    objective_magnification: float = 25.0
    tube_reference_mm: float = 210.0       # synthetic design value
    n_medium: float = 1.333
    beam_diameter_galvo_mm: float = 5.0        # 1/e^2 at the scanner
    scan_lens_f_mm: float = 75.0
    tube_lens_f_mm: float = 225.0
    scan_lens_ca_mm: float = 22.0              # clear aperture DIAMETER
    tube_lens_ca_mm: float = 45.0              # clear aperture DIAMETER
    scan_half_angle_deg: float = 2.5           # optical, per axis
    galvo_separation_mm: float = 8.0

    def validate(self) -> list[str]:
        errs = []
        for k, v in asdict(self).items():
            if not (math.isfinite(v) and v > 0):
                errs.append(f"{k} must be positive")
        if self.objective_NA >= self.n_medium:
            errs.append("objective NA must be below the immersion index")
        return errs


_GAUSS: dict = {}


def gaussian_in_disc(beam_radius: float, offset: float, aperture_radius: float, nodes: int = 96) -> float:
    """Power fraction of a Gaussian (1/e^2 radius w, centre offset h) inside a centred circular aperture of radius a.

    Circles around the beam centre lie completely inside the aperture up to r = a - h and with the angle fraction
    arccos((r^2 + h^2 - a^2) / (2 r h)) / pi up to r = a + h.  The remaining integral over r is one-dimensional and covers only
    the part where the beam has power, so its accuracy does not depend on the size of the beam relative to the aperture."""
    a, w, h = aperture_radius, beam_radius, abs(offset)
    if a <= 0:
        return 0.0
    whole = -math.expm1(-2 * ((a - h) / w) ** 2) if a > h else 0.0
    low = abs(a - h)
    high = min(a + h, math.sqrt(low * low + 20 * w * w))         # beyond it less than 1e-17 of the power is left
    if high <= low:
        return whole
    if nodes not in _GAUSS:                                      # the nodes only depend on their number
        _GAUSS[nodes] = np.polynomial.legendre.leggauss(nodes)
    x, wgt = _GAUSS[nodes]
    phi = 0.5 * math.pi * (x + 1)                                # r = low ... high, dense at both ends
    r = low + 0.5 * (high - low) * (1 - np.cos(phi))
    dr = 0.5 * (high - low) * np.sin(phi) * 0.5 * math.pi * wgt
    inside = np.arccos(np.clip((r * r + h * h - a * a) / (2 * r * h), -1.0, 1.0)) / math.pi
    return float(min(1.0, whole + np.sum(4 * r / w ** 2 * np.exp(-2 * (r / w) ** 2) * inside * dr)))


def analyse(m: ScanMicroscope) -> dict:
    errs = m.validate()
    if errs:
        raise ValueError("; ".join(errs))
    f_obj = m.tube_reference_mm / m.objective_magnification
    D_ba = 2 * m.objective_NA * f_obj
    M = m.tube_lens_f_mm / m.scan_lens_f_mm
    beam_pupil = m.beam_diameter_galvo_mm * M
    fill = beam_pupil / D_ba
    th = math.radians(m.scan_half_angle_deg)
    th_p = math.atan(math.tan(th) / M)
    fov_um = 2 * f_obj * math.tan(th_p) * 1e3
    delta = m.galvo_separation_mm / 2
    walk_1axis = M * delta * math.tan(th)
    walk_vec = math.hypot(walk_1axis, walk_1axis)                # worst corner: both mirrors at full angle
    walk_pct = 100 * walk_vec / D_ba
    w_g = m.beam_diameter_galvo_mm / 2
    h_corner = m.scan_lens_f_mm * math.tan(th) * math.sqrt(2)    # chief-ray height at scan and tube lens
    t_scan = gaussian_in_disc(w_g, h_corner, m.scan_lens_ca_mm / 2)
    t_tube = gaussian_in_disc(w_g * M, h_corner, m.tube_lens_ca_mm / 2)
    t_pupil_centre = gaussian_in_disc(beam_pupil / 2, 0.0, D_ba / 2)
    t_pupil = gaussian_in_disc(beam_pupil / 2, walk_vec, D_ba / 2)
    T = t_scan * t_tube * t_pupil
    return {
        "objective_focal_length_mm": f_obj, "back_aperture_diameter_mm": D_ba, "relay_magnification": M,
        "beam_diameter_pupil_mm": beam_pupil, "pupil_fill": fill, "fov_full_um": fov_um,
        "scan_half_angle_pupil_deg": math.degrees(th_p), "pupil_walk_mm": walk_vec, "pupil_walk_pct": walk_pct,
        "chief_ray_height_corner_mm": h_corner,
        "transmission": {"scan_lens": t_scan, "tube_lens": t_tube, "pupil_centred": t_pupil_centre,
                         "pupil_worst_corner": t_pupil, "total_worst_corner": T},
        "lens_margin_mm": {"scan_lens": m.scan_lens_ca_mm / 2 - (h_corner + w_g),
                           "tube_lens": m.tube_lens_ca_mm / 2 - (h_corner + w_g * M)},
        "model": "first-order thin-lens scan relay, independent-aperture Gaussian transmission",
    }


def check(m: ScanMicroscope, min_transmission: float | None = None, max_walk_pct: float | None = None,
          min_fov_um: float | None = None, fill_range: tuple[float, float] | None = None) -> dict:
    a = analyse(m)
    checks = []
    if min_transmission is not None:
        v = a["transmission"]["total_worst_corner"]
        checks.append({"name": "transmission", "value": v, "limit": f">= {min_transmission}",
                       "pass": v >= min_transmission})
    if max_walk_pct is not None:
        checks.append({"name": "pupil_walk_pct", "value": a["pupil_walk_pct"], "limit": f"<= {max_walk_pct}",
                       "pass": a["pupil_walk_pct"] <= max_walk_pct})
    if min_fov_um is not None:
        checks.append({"name": "fov_full_um", "value": a["fov_full_um"], "limit": f">= {min_fov_um}",
                       "pass": a["fov_full_um"] >= min_fov_um})
    if fill_range is not None:
        lo, hi = fill_range
        checks.append({"name": "pupil_fill", "value": a["pupil_fill"], "limit": f"[{lo}, {hi}]",
                       "pass": lo <= a["pupil_fill"] <= hi})
    a["checks"] = checks
    a["pass"] = all(c["pass"] for c in checks)
    return a


SYNTHETIC_RELAY_LENSES = (40.0, 50.0, 60.0, 75.0, 100.0, 125.0, 150.0, 200.0, 225.0, 250.0, 300.0)


def search_relay(base: ScanMicroscope, min_transmission: float, max_walk_pct: float, min_fov_um: float | None = None,
                 fill_range: tuple[float, float] | None = None, focals=SYNTHETIC_RELAY_LENSES,
                 ca_for_f=lambda f: 22.0 if f < 150 else 45.0) -> dict:
    """Enumerate scan/tube pairs from a synthetic lens list; return all candidates, feasible set and Pareto front."""
    rows = []
    for fs in focals:
        for ft in focals:
            if ft <= fs:
                continue
            m = replace(base, scan_lens_f_mm=fs, tube_lens_f_mm=ft, scan_lens_ca_mm=ca_for_f(fs),
                        tube_lens_ca_mm=ca_for_f(ft))
            r = check(m, min_transmission, max_walk_pct, min_fov_um, fill_range)
            rows.append({"scan_lens_f_mm": fs, "tube_lens_f_mm": ft, "transmission": r["transmission"]["total_worst_corner"],
                         "pupil_walk_pct": r["pupil_walk_pct"], "fov_full_um": r["fov_full_um"],
                         "pupil_fill": r["pupil_fill"], "pass": r["pass"],
                         "failed": [c["name"] for c in r["checks"] if not c["pass"]]})
    feas = [r for r in rows if r["pass"]]
    pareto = [r for r in feas if not any(o["transmission"] >= r["transmission"] and o["fov_full_um"] >= r["fov_full_um"]
                                         and (o["transmission"], o["fov_full_um"]) != (r["transmission"], r["fov_full_um"])
                                         for o in feas)]
    pareto.sort(key=lambda r: -r["transmission"])
    return {"evaluated": len(rows), "feasible": len(feas), "status": "feasible" if feas else "infeasible",
            "pareto": pareto, "candidates": rows}
