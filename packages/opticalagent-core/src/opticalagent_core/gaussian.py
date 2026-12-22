"""Gaussian (TEM00) beam propagation with the complex beam parameter q.

Conventions: 1/q = 1/R - i lambda / (pi w^2 M^2) with w the 1/e^2 intensity radius; lengths in mm, wavelength in mm
inside this module (use ``nm_to_mm``).  Propagation through any ABCD matrix: q' = (A q + B) / (C q + D).
Reference: H. Kogelnik and T. Li, "Laser beams and resonators", Appl. Opt. 5, 1550 (1966).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .paraxial import Matrix, space, thin_lens


def nm_to_mm(wavelength_nm: float) -> float:
    if not wavelength_nm > 0:
        raise ValueError("wavelength must be positive")
    return wavelength_nm * 1e-6


def rayleigh_range(w0_mm: float, wavelength_mm: float, m2: float = 1.0) -> float:
    return math.pi * w0_mm ** 2 / (wavelength_mm * m2)


def q_at_waist(w0_mm: float, wavelength_mm: float, m2: float = 1.0) -> complex:
    if not w0_mm > 0:
        raise ValueError("waist radius must be positive")
    return 1j * rayleigh_range(w0_mm, wavelength_mm, m2)


def abcd(q: complex, m: Matrix) -> complex:
    (a, b), (c, d) = m
    den = c * q + d
    if den == 0:
        raise ZeroDivisionError("beam focused to a point by the ABCD system")
    return (a * q + b) / den


def propagate(q: complex, d_mm: float) -> complex:
    return abcd(q, space(d_mm))


def lens(q: complex, f_mm: float) -> complex:
    return abcd(q, thin_lens(f_mm))


def radius(q: complex, wavelength_mm: float, m2: float = 1.0) -> float:
    """1/e^2 intensity radius (mm)."""
    inv = 1.0 / q
    im = -inv.imag
    if im <= 0:
        raise ValueError("non-physical q (imaginary part of 1/q must be negative)")
    return math.sqrt(wavelength_mm * m2 / (math.pi * im))


def curvature(q: complex) -> float:
    """Wavefront curvature 1/R in 1/mm (0 = flat)."""
    return (1.0 / q).real


@dataclass(frozen=True)
class Waist:
    w0_mm: float
    distance_mm: float     # waist position relative to the current plane (+ = downstream)
    zr_mm: float


def waist(q: complex, wavelength_mm: float, m2: float = 1.0) -> Waist:
    z = -q.real
    zr = q.imag
    w0 = math.sqrt(zr * wavelength_mm * m2 / math.pi)
    return Waist(w0, z, zr)


def radius_free_space(w0_mm: float, z_mm: float, wavelength_mm: float, m2: float = 1.0) -> float:
    """Closed form w(z) = w0 sqrt(1 + (z/zR)^2) (independent check of the q route)."""
    zr = rayleigh_range(w0_mm, wavelength_mm, m2)
    return w0_mm * math.sqrt(1.0 + (z_mm / zr) ** 2)


def envelope(q0: complex, elements: list[tuple[str, float]], wavelength_mm: float, step_mm: float = 1.0,
             m2: float = 1.0) -> list[tuple[float, float]]:
    """Beam radius along z for a list of ('space', d) and ('lens', f) elements; returns [(z, w)]."""
    z, q = 0.0, q0
    pts = [(z, radius(q, wavelength_mm, m2))]
    for kind, val in elements:
        if kind == "lens":
            q = lens(q, val)
            continue
        if kind != "space":
            raise ValueError(f"unknown element {kind!r}")
        n = max(1, int(math.ceil(abs(val) / step_mm)))
        for _ in range(n):
            q = propagate(q, val / n)
            z += val / n
            pts.append((z, radius(q, wavelength_mm, m2)))
    return pts


def clipping_loss(beam_radius_mm: float, aperture_radius_mm: float) -> float:
    """Fraction of a centred Gaussian beam's power blocked by a circular aperture: exp(-2 a^2 / w^2)."""
    if aperture_radius_mm <= 0:
        return 1.0
    return math.exp(-2.0 * (aperture_radius_mm / beam_radius_mm) ** 2)
