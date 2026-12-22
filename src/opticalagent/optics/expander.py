"""Two-lens Gaussian beam expander design (Keplerian and Galilean).

Search: every ordered pair (f1, f2) from a lens library whose afocal magnification |f2/f1| brings the input 1/e^2
diameter to the target within a relative tolerance.  Each candidate is evaluated with q-parameter propagation
(input waist -> L1 -> spacing -> L2 -> output plane) and verified independently with the closed-form two-lens matrix
and the closed-form w(z) of the input beam.  Infeasible requests are reported with the reason, never silently relaxed.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from opticalagent_core import gaussian as g
from opticalagent_core.paraxial import two_lens, two_lens_closed_form

# Synthetic reference library: generic stock focal lengths (mm) and clear apertures (mm).  Not a vendor catalogue.
SYNTHETIC_LIBRARY = tuple(
    {"f_mm": f, "clear_aperture_mm": ca} for f, ca in [
        (-100.0, 22.9), (-75.0, 22.9), (-50.0, 22.9), (-30.0, 11.4), (-25.0, 11.4), (-20.0, 11.4),
        (20.0, 11.4), (25.0, 11.4), (30.0, 22.9), (40.0, 22.9), (50.0, 22.9), (60.0, 22.9), (75.0, 22.9),
        (80.0, 22.9), (100.0, 22.9), (120.0, 22.9), (125.0, 22.9), (150.0, 22.9), (200.0, 22.9), (250.0, 45.7),
        (300.0, 45.7), (400.0, 45.7), (500.0, 45.7),
    ])


@dataclass(frozen=True)
class ExpanderSpec:
    wavelength_nm: float
    input_diameter_mm: float          # 1/e^2
    output_diameter_mm: float         # 1/e^2 target
    tolerance_rel: float = 0.02
    kinds: tuple[str, ...] = ("keplerian", "galilean")
    max_length_mm: float | None = None
    max_clip_loss: float = 1e-3       # per lens, isolated Gaussian truncation estimate
    waist_offset_mm: float = 0.0      # input waist position before L1 (+ = upstream)
    m2: float = 1.0
    library: tuple[dict, ...] = SYNTHETIC_LIBRARY

    def validate(self) -> list[str]:
        errs = []
        for k in ("wavelength_nm", "input_diameter_mm", "output_diameter_mm", "tolerance_rel", "m2"):
            v = getattr(self, k)
            if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
                errs.append(f"{k} must be a positive finite number")
        bad = set(self.kinds) - {"keplerian", "galilean"}
        if bad:
            errs.append(f"unknown expander kinds {sorted(bad)}")
        if self.max_length_mm is not None and not self.max_length_mm > 0:
            errs.append("max_length_mm must be positive")
        return errs


@dataclass
class Candidate:
    kind: str
    f1_mm: float
    f2_mm: float
    spacing_mm: float
    magnification: float
    output_diameter_mm: float
    diameter_error_rel: float
    exit_curvature_per_mm: float
    beam_diameter_at_L2_mm: float
    clip_loss_L1: float
    clip_loss_L2: float
    length_mm: float
    feasible: bool
    reasons: list[str] = field(default_factory=list)
    verification: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


def evaluate_pair(spec: ExpanderSpec, l1: dict, l2: dict) -> Candidate:
    f1, f2 = l1["f_mm"], l2["f_mm"]
    lam = g.nm_to_mm(spec.wavelength_nm)
    w_in = spec.input_diameter_mm / 2.0
    d = f1 + f2
    kind = "keplerian" if f1 > 0 and f2 > 0 else "galilean"
    q0 = g.q_at_waist(w_in, lam, spec.m2)
    q1 = g.propagate(q0, spec.waist_offset_mm)
    w_l1 = g.radius(q1, lam, spec.m2)
    q2 = g.propagate(g.lens(q1, f1), d)
    w_l2 = g.radius(q2, lam, spec.m2)
    q3 = g.lens(q2, f2)
    wst = g.waist(q3, lam, spec.m2)
    out_d = 2.0 * g.radius(q3, lam, spec.m2)
    err = out_d / spec.output_diameter_mm - 1.0
    clip1 = g.clipping_loss(w_l1, l1["clear_aperture_mm"] / 2.0)
    clip2 = g.clipping_loss(w_l2, l2["clear_aperture_mm"] / 2.0)
    length = abs(d)
    reasons = []
    if abs(err) > spec.tolerance_rel:
        reasons.append(f"output diameter {out_d:.4g} mm differs from target by {100 * err:+.2f} %")
    if max(clip1, clip2) > spec.max_clip_loss:
        reasons.append(f"aperture clipping {max(clip1, clip2):.2e} exceeds {spec.max_clip_loss:.1e}")
    if spec.max_length_mm is not None and length > spec.max_length_mm:
        reasons.append(f"length {length:.1f} mm exceeds {spec.max_length_mm:.1f} mm")
    if d <= 0:
        reasons.append("non-physical spacing")
    # independent verification: closed-form matrix and closed-form w(z)
    m_a = two_lens(f1, d, f2)
    m_b = two_lens_closed_form(f1, d, f2)
    mat_err = max(abs(m_a[i][j] - m_b[i][j]) for i in range(2) for j in range(2))
    w_l1_cf = g.radius_free_space(w_in, spec.waist_offset_mm, lam, spec.m2)
    ver = {"matrix_max_abs_diff": mat_err, "w_L1_q_vs_closed_form_rel": abs(w_l1 / w_l1_cf - 1.0),
           "afocal_C_element": m_a[1][0], "output_waist_mm": wst.w0_mm, "output_waist_distance_mm": wst.distance_mm}
    return Candidate(kind, f1, f2, d, abs(f2 / f1), out_d, err, g.curvature(q3), 2 * w_l2, clip1, clip2, length,
                     not reasons, reasons, ver)


def design(spec: ExpanderSpec) -> dict:
    """Return {'status', 'candidates' (feasible first), 'rejected_count', 'reasons' if infeasible}."""
    errs = spec.validate()
    if errs:
        return {"status": "invalid", "errors": errs, "candidates": []}
    target_m = spec.output_diameter_mm / spec.input_diameter_mm
    cands = []
    for l1 in spec.library:
        for l2 in spec.library:
            f1, f2 = l1["f_mm"], l2["f_mm"]
            if f2 <= 0:
                continue
            kind = "keplerian" if f1 > 0 else "galilean"
            if kind not in spec.kinds or f1 + f2 <= 0:
                continue
            if abs(abs(f2 / f1) / target_m - 1.0) > 3 * spec.tolerance_rel + 0.05:
                continue
            cands.append(evaluate_pair(spec, l1, l2))
    cands.sort(key=lambda c: (not c.feasible, abs(c.diameter_error_rel), c.length_mm))
    feasible = [c for c in cands if c.feasible]
    out = {"status": "feasible" if feasible else "infeasible", "target_magnification": target_m,
           "candidates": [c.as_dict() for c in cands], "feasible_count": len(feasible),
           "evaluated_count": len(cands)}
    if not feasible:
        why = sorted({r.split(" ")[0] + " " + r.split(" ")[1] for c in cands for r in c.reasons})
        out["reasons"] = (["no library pair gives the requested magnification within tolerance"] if not cands
                          else [f"closest pairs fail: {', '.join(why)}"])
    return out
