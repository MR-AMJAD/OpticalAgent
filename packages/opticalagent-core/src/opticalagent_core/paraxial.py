"""Paraxial (first-order) optics with 2x2 ABCD ray-transfer matrices.

Ray vector (y, u): height in mm and slope in rad.  Elements are listed in the order light meets them; ``compose``
returns M = M_n ... M_2 M_1.  Thin lenses and free space in a homogeneous medium of index 1 (reduced angles otherwise).
"""
from __future__ import annotations

import math

Matrix = tuple[tuple[float, float], tuple[float, float]]

IDENTITY: Matrix = ((1.0, 0.0), (0.0, 1.0))


def _finite(x: float, name: str) -> float:
    x = float(x)
    if not math.isfinite(x):
        raise ValueError(f"{name} must be finite")
    return x


def space(d_mm: float) -> Matrix:
    return ((1.0, _finite(d_mm, "distance")), (0.0, 1.0))


def thin_lens(f_mm: float) -> Matrix:
    f = _finite(f_mm, "focal length")
    if f == 0.0:
        raise ValueError("focal length must be non-zero")
    return ((1.0, 0.0), (-1.0 / f, 1.0))


def matmul(a: Matrix, b: Matrix) -> Matrix:
    return ((a[0][0] * b[0][0] + a[0][1] * b[1][0], a[0][0] * b[0][1] + a[0][1] * b[1][1]),
            (a[1][0] * b[0][0] + a[1][1] * b[1][0], a[1][0] * b[0][1] + a[1][1] * b[1][1]))


def compose(*elements: Matrix) -> Matrix:
    m = IDENTITY
    for e in elements:
        m = matmul(e, m)
    return m


def det(m: Matrix) -> float:
    return m[0][0] * m[1][1] - m[0][1] * m[1][0]


def apply(m: Matrix, ray: tuple[float, float]) -> tuple[float, float]:
    y, u = ray
    return (m[0][0] * y + m[0][1] * u, m[1][0] * y + m[1][1] * u)


def effective_focal_length(m: Matrix) -> float:
    c = m[1][0]
    return math.inf if c == 0 else -1.0 / c


def two_lens(f1_mm: float, spacing_mm: float, f2_mm: float) -> Matrix:
    return compose(thin_lens(f1_mm), space(spacing_mm), thin_lens(f2_mm))


def two_lens_closed_form(f1: float, d: float, f2: float) -> Matrix:
    """Independent closed form of ``two_lens`` (used for verification)."""
    return ((1.0 - d / f1, d), (-(1.0 / f1 + 1.0 / f2 - d / (f1 * f2)), 1.0 - d / f2))


def trace(elements: list[tuple[str, Matrix]], ray: tuple[float, float]) -> list[dict]:
    """Ray heights/slopes after each named element."""
    out = [{"element": "input", "y_mm": ray[0], "u_rad": ray[1]}]
    for name, m in elements:
        ray = apply(m, ray)
        out.append({"element": name, "y_mm": ray[0], "u_rad": ray[1]})
    return out
