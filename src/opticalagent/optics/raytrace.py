"""Sequential real-ray tracing through spherical surfaces (geometrical optics).

Surfaces are listed in order: radius of curvature (mm, inf = plane, + = centre to the right), the refractive index after
the surface, the axial distance to the next surface, and a semi-aperture.  Rays are (point, unit direction) in 3-D with
the optical axis along +z.  Refraction uses the vector form of Snell's law; total internal reflection and aperture
vignetting mark the ray as lost.
Reference: W. J. Smith, Modern Optical Engineering, ch. 10; G. H. Spencer and M. V. R. K. Murty, JOSA 52, 672 (1962).
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Surface:
    radius_mm: float
    n_after: float
    thickness_mm: float
    semi_aperture_mm: float = math.inf


def _norm(v):
    s = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    return (v[0] / s, v[1] / s, v[2] / s)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _intersect(p, d, z0, R):
    if math.isinf(R):
        if d[2] == 0:
            return None
        t = (z0 - p[2]) / d[2]
        return (p[0] + t * d[0], p[1] + t * d[1], z0), (0.0, 0.0, -1.0)
    c = (0.0, 0.0, z0 + R)
    oc = (p[0] - c[0], p[1] - c[1], p[2] - c[2])
    b = _dot(oc, d)
    cc = _dot(oc, oc) - R * R
    disc = b * b - cc
    if disc < 0:
        return None
    sq = math.sqrt(disc)
    ts = sorted([-b - sq, -b + sq])
    # choose the intersection on the vertex-side hemisphere (closest to the vertex plane)
    t = min(ts, key=lambda t: abs(p[2] + t * d[2] - z0))
    q = (p[0] + t * d[0], p[1] + t * d[1], p[2] + t * d[2])
    nrm = _norm((q[0] - c[0], q[1] - c[1], q[2] - c[2]))
    if nrm[2] > 0:
        nrm = (-nrm[0], -nrm[1], -nrm[2])
    return q, nrm


def _refract(d, nrm, n1, n2):
    cos_i = -_dot(nrm, d)
    eta = n1 / n2
    k = 1 - eta * eta * (1 - cos_i * cos_i)
    if k < 0:
        return None
    return _norm(tuple(eta * d[i] + (eta * cos_i - math.sqrt(k)) * nrm[i] for i in range(3)))


def trace_ray(surfaces: list[Surface], p0, d0, n0: float = 1.0, z_start: float = 0.0):
    """Trace one ray; returns list of intercept points (last = image plane) or None if lost."""
    p, d, n, z = p0, _norm(d0), n0, z_start
    pts = [p]
    for s in surfaces:
        hit = _intersect(p, d, z, s.radius_mm)
        if hit is None:
            return None
        q, nrm = hit
        if math.hypot(q[0], q[1]) > s.semi_aperture_mm:
            return None
        d = _refract(d, nrm, n, s.n_after)
        if d is None:
            return None
        p, n, z = q, s.n_after, z + s.thickness_mm
        pts.append(p)
    # image plane at z (after the last thickness)
    t = (z - p[2]) / d[2]
    pts.append((p[0] + t * d[0], p[1] + t * d[1], z))
    return pts


def paraxial_efl(surfaces: list[Surface], n0: float = 1.0) -> float:
    """Effective focal length from a paraxial y-nu trace of a ray parallel to the axis."""
    y, nu, n = 1.0, 0.0, n0
    for i, s in enumerate(surfaces):
        phi = 0.0 if math.isinf(s.radius_mm) else (s.n_after - n) / s.radius_mm
        nu = nu - y * phi
        n = s.n_after
        if i < len(surfaces) - 1:
            y = y + s.thickness_mm * nu / n
    return -1.0 / nu if nu != 0 else math.inf


def spot(surfaces: list[Surface], pupil_radius_mm: float, field_angle_rad: float = 0.0, rings: int = 6,
         arms: int = 12, z_start: float = -10.0) -> dict:
    """Polar ray fan through the entrance plane at z=0; RMS spot radius about the centroid on the image plane."""
    pts = []
    lost = 0
    d = (0.0, math.sin(field_angle_rad), math.cos(field_angle_rad))
    for i in range(rings + 1):
        r = pupil_radius_mm * i / rings
        for k in range(1 if i == 0 else arms):
            a = 2 * math.pi * k / arms
            y0, x0 = r * math.sin(a), r * math.cos(a)
            p0 = (x0, y0 + z_start * math.tan(field_angle_rad), z_start)   # crosses z = 0 at (x0, y0)
            res = trace_ray(surfaces, p0, d, z_start=0.0)
            if res is None:
                lost += 1
                continue
            pts.append(res[-1][:2])
    if not pts:
        return {"rays": 0, "lost": lost, "rms_radius_mm": math.nan}
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    rms = math.sqrt(sum((p[0] - cx) ** 2 + (p[1] - cy) ** 2 for p in pts) / len(pts))
    return {"rays": len(pts), "lost": lost, "rms_radius_mm": rms, "centroid_mm": (cx, cy)}
