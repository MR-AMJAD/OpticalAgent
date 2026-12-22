"""Layout and image-quality analysis of a sequential lens system (real rays, paraxial data and Gaussian envelope).

Built on ``raytrace`` (exact refraction at spherical surfaces) and ``gaussian`` (q-parameter).  Coordinates: z along
the axis with the first surface vertex at z = 0, y in the meridional plane, lengths in mm.  Rays of a field are aimed
at the aperture stop: the stop height of the on-axis marginal ray defines the stop radius, and every pupil coordinate
is found by a Newton search on the ray position in the plane z = 0.  Rays blocked by an aperture are kept up to the
surface that stops them, so vignetting is visible and is counted, never hidden.
"""
from __future__ import annotations

import math
from dataclasses import replace

from opticalagent_core import gaussian as g
from .raytrace import Surface, paraxial_efl, trace_ray



def vertices(surfaces: list[Surface]) -> list[float]:
    z, out = 0.0, []
    for s in surfaces:
        out.append(z)
        z += s.thickness_mm
    return out + [z]                       # last entry = image plane


def sag(radius_mm: float, h: float) -> float:
    """Sag of a sphere at height h (nan beyond the sphere)."""
    if math.isinf(radius_mm):
        return 0.0
    if abs(h) > abs(radius_mm):
        return math.nan
    return radius_mm - math.copysign(math.sqrt(radius_mm ** 2 - h * h), radius_mm)


def paraxial_bfl(surfaces: list[Surface], n0: float = 1.0) -> float:
    """Distance from the last vertex to the paraxial focus of a collimated on-axis beam."""
    y, nu, n = 1.0, 0.0, n0
    for i, s in enumerate(surfaces):
        phi = 0.0 if math.isinf(s.radius_mm) else (s.n_after - n) / s.radius_mm
        nu -= y * phi
        n = s.n_after
        if i < len(surfaces) - 1:
            y += s.thickness_mm * nu / n
    return -y * n / nu if nu != 0 else math.inf


def _open(surfaces):
    return [replace(s, semi_aperture_mm=math.inf) for s in surfaces]


def _launch(x0: float, y0: float, field_rad: float, z_start: float):
    d = (0.0, math.sin(field_rad), math.cos(field_rad))
    return (x0, y0 + z_start * math.tan(field_rad), z_start), d


def _at_stop(opened, stop: int, x0, y0, field_rad):
    p, d = _launch(x0, y0, field_rad, -10.0)
    pts = trace_ray(opened[: stop + 1], p, d)
    return None if pts is None else pts[stop + 1][:2]


def aim(surfaces: list[Surface], stop: int, field_rad: float, target, guess=(0.0, 0.0), tol: float = 1e-9):
    """Position in the plane z = 0 of the ray of this field that crosses the stop surface at ``target``."""
    op = _open(surfaces)
    x, y = guess
    h = 1e-4
    for _ in range(25):
        q = _at_stop(op, stop, x, y, field_rad)
        if q is None:
            return None
        ex, ey = q[0] - target[0], q[1] - target[1]
        if abs(ex) < tol and abs(ey) < tol:
            return x, y
        qx, qy = _at_stop(op, stop, x + h, y, field_rad), _at_stop(op, stop, x, y + h, field_rad)
        if qx is None or qy is None:
            return None
        a, b = (qx[0] - q[0]) / h, (qy[0] - q[0]) / h
        c, d = (qx[1] - q[1]) / h, (qy[1] - q[1]) / h
        det = a * d - b * c
        if det == 0:
            return None
        x -= (d * ex - b * ey) / det
        y -= (a * ey - c * ex) / det
    return None


def full_trace(surfaces: list[Surface], x0: float, y0: float, field_rad: float, z_start: float) -> dict:
    """Trace one ray; a lost ray keeps its points up to the last surface it passed and names the blocking surface."""
    p, d = _launch(x0, y0, field_rad, z_start)
    pts = trace_ray(surfaces, p, d)
    if pts is not None:
        return {"points": pts, "lost_at": None}
    for k in range(len(surfaces) - 1, -1, -1):
        part = trace_ray(surfaces[:k], p, d) if k else [p, p]
        if part is not None:
            body = part[:-1]
            hit = trace_ray(_open(surfaces[: k + 1]), p, d)
            if hit is not None:
                body = hit[: k + 2]         # include the point on the blocking surface
            return {"points": body, "lost_at": k + 1}
    return {"points": [p], "lost_at": 1}


def pupil_rays(surfaces, stop, field_rad, stop_radius, coords):
    """Aimed launch positions for normalised pupil coordinates (px, py); None where no ray exists."""
    c = aim(surfaces, stop, field_rad, (0.0, 0.0))
    if c is None:
        return None, [None] * len(coords)
    out, scale = [], None
    e = aim(surfaces, stop, field_rad, (0.0, 0.5 * stop_radius), (c[0], c[1] + 0.5 * stop_radius))
    scale = (e[1] - c[1]) / (0.5 * stop_radius) if e and stop_radius else 1.0
    for px, py in coords:
        out.append(aim(surfaces, stop, field_rad, (px * stop_radius, py * stop_radius),
                       (c[0] + scale * px * stop_radius, c[1] + scale * py * stop_radius)))
    return c, out


def stop_radius_for(surfaces, stop: int, epd_mm: float) -> float:
    q = _at_stop(_open(surfaces), stop, 0.0, epd_mm / 2, 0.0)
    if q is None:
        raise ValueError("the on-axis marginal ray cannot be traced to the stop: reduce the entrance pupil diameter "
                         "or the surface curvatures")
    return abs(q[1])


def spot_points(surfaces, stop, field_rad, stop_radius, rings: int = 6, arms: int = 12) -> dict:
    coords = [(0.0, 0.0)] + [(i / rings * math.cos(2 * math.pi * (k + 0.5 * (i % 2)) / arms),
                              i / rings * math.sin(2 * math.pi * (k + 0.5 * (i % 2)) / arms))
                             for i in range(1, rings + 1) for k in range(arms)]
    _, starts = pupil_rays(surfaces, stop, field_rad, stop_radius, coords)
    pts, lost = [], 0
    for s in starts:
        r = None if s is None else full_trace(surfaces, s[0], s[1], field_rad, -10.0)
        if r is None or r["lost_at"]:
            lost += 1
        else:
            pts.append(r["points"][-1][:2])
    if not pts:
        return {"points_mm": [], "lost": lost, "rms_um": math.nan, "centroid_mm": [math.nan, math.nan]}
    cx, cy = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    rms = math.sqrt(sum((p[0] - cx) ** 2 + (p[1] - cy) ** 2 for p in pts) / len(pts))
    return {"points_mm": [[p[0] - cx, p[1] - cy] for p in pts], "lost": lost, "rms_um": 1e3 * rms,
            "centroid_mm": [cx, cy], "traced": len(coords)}


def ray_fan(surfaces, stop, field_rad, stop_radius, n: int = 21) -> dict:
    """Transverse ray error (um) relative to the chief ray versus normalised pupil height (tangential fan)."""
    py = [-1 + 2 * i / (n - 1) for i in range(n)]
    c, starts = pupil_rays(surfaces, stop, field_rad, stop_radius, [(0.0, v) for v in py])
    if c is None:
        return {"pupil": [], "error_um": []}
    ch = full_trace(_open(surfaces), c[0], c[1], field_rad, -10.0)["points"][-1][1]
    xs, es = [], []
    for v, s in zip(py, starts):
        r = None if s is None else full_trace(surfaces, s[0], s[1], field_rad, -10.0)
        if r and not r["lost_at"]:
            xs.append(v)
            es.append(1e3 * (r["points"][-1][1] - ch))
    return {"pupil": xs, "error_um": es}


def gaussian_through(surfaces, beam_radius_mm: float, wavelength_nm: float, lead_mm: float, samples: int = 24) -> list:
    """1/e^2 radius along z for a collimated input beam with its waist at the start plane (reduced q parameter)."""
    lam = g.nm_to_mm(wavelength_nm)
    q = g.q_at_waist(beam_radius_mm, lam)
    out = []

    def go(z0, length, n):
        nonlocal q
        m = max(2, samples)
        for i in range(m + 1):
            out.append([z0 + length * i / m, g.radius(g.propagate(q, length * i / m / n), lam)])
        q = g.propagate(q, length / n)
    go(-lead_mm, lead_mm, 1.0)
    z, n = 0.0, 1.0
    for s in surfaces:
        phi = 0.0 if math.isinf(s.radius_mm) else (s.n_after - n) / s.radius_mm
        q = g.abcd(q, ((1.0, 0.0), (-phi, 1.0)))
        n = s.n_after
        go(z, s.thickness_mm, n)
        z += s.thickness_mm
    return out


def with_image_distance(surfaces, d: float) -> list[Surface]:
    return surfaces[:-1] + [replace(surfaces[-1], thickness_mm=d)]


def best_focus(surfaces, stop, stop_radius, fields_rad=(0.0,)) -> float:
    """Image distance with the smallest mean-square spot radius over the given fields.

    The spot variance is an exact quadratic function of the image distance (straight rays), so two traced planes give
    the minimum in closed form; no iteration or tolerance is involved.
    """
    t0 = surfaces[-1].thickness_mm
    h = 1.0
    num = den = 0.0
    for f in fields_rad:
        a = spot_points(with_image_distance(surfaces, t0), stop, f, stop_radius)["points_mm"]
        b = spot_points(with_image_distance(surfaces, t0 + h), stop, f, stop_radius)["points_mm"]
        if len(a) != len(b) or not a:
            continue
        for p, q in zip(a, b):
            ux, uy = (q[0] - p[0]) / h, (q[1] - p[1]) / h
            num += p[0] * ux + p[1] * uy
            den += ux * ux + uy * uy
    if den == 0:
        raise ValueError("no focus found: no ray reaches the image plane, or the output beam is collimated")
    return t0 - num / den


def analyse(surfaces: list[Surface], stop: int, wavelength_nm: float, epd_mm: float, field_deg: float,
            beam_diameter_mm: float, rays: int = 7, lead_mm: float | None = None) -> dict:
    """Everything the layout view shows.  ``stop`` is the 0-based index of the stop surface."""
    zs = vertices(surfaces)
    total = zs[-1]
    lead = lead_mm if lead_mm is not None else max(8.0, 0.12 * total)
    sr = stop_radius_for(surfaces, stop, epd_mm)
    f = math.radians(field_deg)
    out_rays = []
    for name, ang in (("axis", 0.0),) + ((("field", f),) if field_deg else ()):
        coords = [(0.0, -1 + 2 * i / (rays - 1)) for i in range(rays)]
        _, starts = pupil_rays(surfaces, stop, ang, sr, coords)
        for (_, py), s in zip(coords, starts):
            if s is None:
                continue
            r = full_trace(surfaces, s[0], s[1], ang, -lead)
            kind = "marginal" if abs(abs(py) - 1) < 1e-9 else ("chief" if abs(py) < 1e-9 else "fan")
            out_rays.append({"field": name, "kind": kind, "pupil": py, "lost_at": r["lost_at"],
                             "points": [[p[2], p[1]] for p in r["points"]]})
    efl, bfl = paraxial_efl(surfaces), paraxial_bfl(surfaces)
    fields = [0.0] if not field_deg else [0.0, 0.7 * field_deg, field_deg]
    spots, fans = [], []
    for fd in fields:
        sp = spot_points(surfaces, stop, math.radians(fd), sr)
        sp["field_deg"] = fd
        spots.append(sp)
        fn = ray_fan(surfaces, stop, math.radians(fd), sr)
        fn["field_deg"] = fd
        fans.append(fn)
    env = gaussian_through(surfaces, beam_diameter_mm / 2, wavelength_nm, lead)
    # independent check of the paraxial data: a real ray very close to the axis
    h = 1e-3
    t = trace_ray(_open(surfaces), (0.0, h, -10.0), (0.0, 0.0, 1.0))
    (y1, z1), (y2, z2) = (t[-2][1], t[-2][2]), (t[-1][1], t[-1][2])
    slope = (y2 - y1) / (z2 - z1) if z2 != z1 else 0.0
    n_img = surfaces[-1].n_after
    efl_real = -h / (slope * n_img) if slope else math.inf
    surf = []
    for z, s in zip(zs, surfaces):
        ap = s.semi_aperture_mm
        if not math.isinf(s.radius_mm):
            ap = min(ap, 0.999 * abs(s.radius_mm))
        pts = []
        for i in range(33):
            y = -ap + 2 * ap * i / 32
            pts.append([z + sag(s.radius_mm, y), y])
        surf.append({"z": z, "semi": ap, "radius": None if math.isinf(s.radius_mm) else s.radius_mm,
                     "n_after": s.n_after, "curve": pts})
    img_h = spots[-1]["centroid_mm"][1]
    ideal = efl * math.tan(f) if math.isfinite(efl) else math.nan
    return {"surfaces": surf, "image_z": total, "rays": out_rays, "envelope": env, "lead_mm": lead,
            "spots": spots, "fans": fans, "stop_radius_mm": sr,
            "metrics": {"efl_mm": efl, "bfl_mm": bfl, "f_number": abs(efl) / epd_mm, "stop_radius_mm": sr,
                        "image_distance_mm": surfaces[-1].thickness_mm,
                        "defocus_from_paraxial_mm": surfaces[-1].thickness_mm - bfl,
                        "track_length_mm": total, "rms_axis_um": spots[0]["rms_um"], "rms_field_um": spots[-1]["rms_um"],
                        "image_height_mm": img_h, "ideal_image_height_mm": ideal,
                        "distortion_pct": 100 * (img_h / ideal - 1) if field_deg and ideal else 0.0,
                        "airy_radius_um": 1.22 * wavelength_nm * 1e-3 * abs(efl) / epd_mm,
                        "beam_radius_at_image_um": 1e3 * env[-1][1],
                        "lost_rays": sum(s["lost"] for s in spots)},
            "verification": [{"name": "focal length: paraxial trace vs real ray at 1 um height",
                              "engine": efl, "independent": efl_real,
                              "pass": (math.isinf(efl) and math.isinf(efl_real)) or abs(efl_real / efl - 1) < 1e-5}]}
