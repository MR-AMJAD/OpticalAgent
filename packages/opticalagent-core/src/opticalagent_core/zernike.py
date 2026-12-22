"""Zernike polynomials on the unit disk (Noll ordering and normalisation).

Z_j has unit RMS over the unit disk, so a coefficient c_j (radians) is directly its RMS wavefront contribution, and the
total RMS of a phase map is sqrt(sum c_j^2) excluding piston.
Reference: R. J. Noll, "Zernike polynomials and atmospheric turbulence", JOSA 66, 207 (1976).
"""
from __future__ import annotations

import math

import numpy as np

NAMES = {1: "piston", 2: "tilt x", 3: "tilt y", 4: "defocus", 5: "oblique astigmatism", 6: "vertical astigmatism",
         7: "vertical coma", 8: "horizontal coma", 9: "vertical trefoil", 10: "oblique trefoil",
         11: "primary spherical", 12: "vertical secondary astigmatism", 13: "oblique secondary astigmatism",
         14: "vertical quadrafoil", 15: "oblique quadrafoil"}


def noll_to_nm(j: int) -> tuple[int, int]:
    """Noll index j >= 1 -> (n, m) with signed m (m > 0 cosine, m < 0 sine)."""
    if j < 1:
        raise ValueError("Noll index starts at 1")
    n = 0
    while (n + 1) * (n + 2) // 2 < j:
        n += 1
    k = j - n * (n + 1) // 2 - 1          # 0-based position within radial order n
    ms = [m for m in range(-n, n + 1, 2)]
    abs_m = sorted({abs(m) for m in ms})
    order = []
    for a in abs_m:
        order += [a] if a == 0 else [a, a]
    a = order[k]
    if a == 0:
        return n, 0
    return n, (a if j % 2 == 0 else -a)


def radial(n: int, m: int, rho):
    m = abs(m)
    out = np.zeros_like(np.asarray(rho, float))
    for k in range((n - m) // 2 + 1):
        c = (-1) ** k * math.factorial(n - k) / (math.factorial(k) * math.factorial((n + m) // 2 - k)
                                                 * math.factorial((n - m) // 2 - k))
        out = out + c * np.asarray(rho, float) ** (n - 2 * k)
    return out


def zernike(j: int, rho, theta):
    n, m = noll_to_nm(j)
    R = radial(n, m, rho)
    if m == 0:
        return math.sqrt(n + 1) * R
    norm = math.sqrt(2 * (n + 1))
    return norm * R * (np.cos(m * theta) if m > 0 else np.sin(-m * theta))


def phase_map(coeffs: dict, rho, theta):
    out = np.zeros(np.broadcast(np.asarray(rho), np.asarray(theta)).shape)
    for j, c in coeffs.items():
        if c:
            out = out + float(c) * zernike(int(j), rho, theta)
    return out


def rms(coeffs: dict, exclude=(1,)) -> float:
    return math.sqrt(sum(float(c) ** 2 for j, c in coeffs.items() if int(j) not in exclude))


def unit_disk_grid(n: int = 128):
    x = (np.arange(n) - (n - 1) / 2) / ((n - 1) / 2)
    X, Y = np.meshgrid(x, x)
    rho = np.hypot(X, Y)
    theta = np.arctan2(Y, X)
    return rho, theta, rho <= 1.0


def fit(phase, rho, theta, mask, jmax: int) -> dict:
    """Least-squares Zernike coefficients 1..jmax of a sampled phase map inside ``mask``."""
    basis = np.stack([zernike(j, rho[mask], theta[mask]) for j in range(1, jmax + 1)], axis=1)
    c, *_ = np.linalg.lstsq(basis, phase[mask], rcond=None)
    return {j + 1: float(v) for j, v in enumerate(c)}
