"""One thick lens: surfaces as mounted, sag, edge thickness, exact volume, and the first-order (cardinal) data in air.

Ray vector (y, u) with the real slope u, not the reduced angle.  Refraction at a surface of radius R from index n1 to n2:
[[1, 0], [-(n2 - n1) / (R n2), n1 / n2]].  With M = [[A, B], [C, D]] from the front vertex V to the rear vertex V' in air:

    effective focal length      f   = -1 / C          measured from the principal planes
    back focal length           BFL = -A / C          from V' to the rear focal point
    front focal length          FFL =  D / C          from V to the front focal point (negative for a converging lens)
    front principal plane       H   = (D - 1) / C     from V
    rear principal plane        H'  = (1 - A) / C     from V'
"""
from __future__ import annotations

import math

from opticalagent_core.paraxial import compose, space


def radii(p: dict, reverse: bool) -> list[float] | None:
    """Signed radii in the order in which light meets them; inf for a flat surface."""
    r = p["radii_mm"]
    if r is None:
        return None
    r = [math.inf if x == "plane" else float(x) for x in r]
    return [x if math.isinf(x) else -x for x in reversed(r)] if reverse else r


def ordered(values, reverse: bool):
    return None if values is None else list(reversed(values)) if reverse else list(values)


def sag(radius: float, r: float) -> float:
    """z of a spherical surface at height r relative to its vertex."""
    return 0.0 if math.isinf(radius) else math.copysign(r * r / (abs(radius) + math.sqrt(radius * radius - r * r)), radius)


def refraction(radius: float, n1: float, n2: float):
    return ((1.0, 0.0), (0.0 if math.isinf(radius) else -(n2 - n1) / (radius * n2), n1 / n2))


def matrix(r: list[float], t: list[float], n: list[float]):
    """Front vertex to rear vertex, air outside."""
    index, m = [1.0, *n, 1.0], []
    for i, radius in enumerate(r):
        m.append(refraction(radius, index[i], index[i + 1]))
        if i < len(t):
            m.append(space(t[i]))
    return compose(*m)


def cardinal(m) -> dict | None:
    """Cardinal data of a system in air, or None without focusing power."""
    (a, _), (c, d) = m
    if c == 0:
        return None
    return {"efl_mm": -1 / c, "bfl_mm": -a / c, "ffl_mm": d / c, "front_principal_from_first_vertex_mm": (d - 1) / c + 0.0,
            "rear_principal_from_last_vertex_mm": (1 - a) / c + 0.0}


def _cap(radius: float, h: float) -> float:
    """Volume of the spherical cap of half-width h, with the sign of the radius."""
    s = abs(sag(radius, h))
    return math.copysign(math.pi * s * (3 * h * h + s * s) / 6, radius) if s else 0.0


def shape(p: dict, reverse: bool) -> dict:
    """Mounted geometry of a lens whose radii, thicknesses and diameter are known."""
    r, t, h = radii(p, reverse), ordered(p["thicknesses_mm"], reverse), p["diameter_mm"] / 2
    centre = math.fsum(t)
    front, back = sag(r[0], h), sag(r[-1], h)
    edge = centre - front + back
    volume = math.pi * h * h * edge + _cap(r[0], h) - _cap(r[-1], h)          # cylinder between the edges plus the two caps
    return {"radii": r, "thicknesses": t, "semi": h, "center_thickness_mm": centre, "edge_thickness_mm": edge, "volume_mm3": volume}
