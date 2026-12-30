"""Places every part along the axis from the mechanical contacts, and names every reference plane.

The mechanics decide where the optics are.  The stack starts at the seat in the housing; each part is moved along +z until it touches
the part before it.  A flat annular face touches a spherical lens surface on a circle, not at the vertex, so the vertex position
follows from the sag at that circle.  The axial distance between two faces changes monotonically with the height r when each is flat or
spherical, so first contact is always at the inner or the outer end of the common annulus.

Nothing is assumed about missing sizes: ``place`` needs every size that ``schema.missing`` marks with ``stops_layout``.
"""
from __future__ import annotations

import math

from optomechanicaldesigner.lenscell import pappus_volume

from .lens import sag, shape

SEGMENTS = 48             # chords per lens face in the profile used for clearances
SAME = 1e-9               # mm; two faces closer than this along the whole annulus touch along the whole annulus


class LayoutError(ValueError):
    """The parts cannot be stacked as described."""


def _flat(z: float, inner: float, outer: float) -> dict:
    return {"z": z, "radius": math.inf, "inner": inner, "outer": outer}


def _at(face: dict, r: float) -> float:
    return face["z"] + sag(face["radius"], r)


def _touch(before: dict, after: dict, what: str) -> tuple[float, dict]:
    """Shift along z that brings the face ``after`` into contact with the face ``before`` of the part in front of it."""
    lo, hi = max(before["inner"], after["inner"]), min(before["outer"], after["outer"])
    if hi - lo < SAME:
        raise LayoutError(f"{what}: the faces have no common annulus, so the parts cannot rest on each other")
    need = [(_at(before, r) - _at(after, r), r) for r in (lo, hi)]
    shift, r = max(need)
    full = abs(need[0][0] - need[1][0]) < SAME
    return shift, {"radius_mm": None if full else r, "inner_radius_mm": lo, "outer_radius_mm": hi, "kind": "annulus" if full else "circle",
                   "z_mm": _at(before, r)}


def _rect(z0, z1, ri, ro):
    return [(ri, z0), (ro, z0), (ro, z1), (ri, z1)]


def _face_points(radius: float, z: float, semi: float, extra, chords: int) -> list[tuple[float, float]]:
    """Points of a lens face from the axis to the edge; the contact heights are exact points of the profile."""
    hs = {semi * i / chords for i in range(chords + 1)} if not math.isinf(radius) else {0.0, semi}
    return [(h, z + sag(radius, h)) for h in sorted(hs | {x for x in extra if 0 < x < semi})]


class _Builder:
    def __init__(self, config: dict, chords: int):
        self.chords, self.config, self.parts, self.contacts, self.lenses, self.planes = chords, config, [], [], [], []

    def part(self, pid, kind, label, profile, density, front, back, volume=None, basis=None):
        v = pappus_volume(profile) if volume is None else volume
        self.parts.append({"id": pid, "kind": kind, "label": label, "group": 0, "profile": [list(q) for q in profile], "volume_mm3": v,
                           "mass_g": None if density is None else v * 1e-3 * density, "z_front_mm": front, "z_rear_mm": back, "basis": basis})

    def plane(self, name, kind, z, meaning):
        self.planes.append({"name": name, "kind": kind, "z_mm": z, "meaning": meaning})

    def contact(self, a, b, c, kind):
        self.contacts.append({"between": [a, b], "type": kind, **c})

    def lens_faces(self, e):
        s = shape(e["prescription"], e["reversed"])
        if s["edge_thickness_mm"] <= 0:
            raise LayoutError(f"{e['id']}: the surfaces cross inside the diameter (edge thickness {s['edge_thickness_mm']:.3f} mm)")
        return s, {"z": 0.0, "radius": s["radii"][0], "inner": 0.0, "outer": s["semi"]}, \
            {"z": s["center_thickness_mm"], "radius": s["radii"][-1], "inner": 0.0, "outer": s["semi"]}

    def add_lens(self, e, s, z, bore, holder, heights):
        """``z``: front vertex.  ``heights``: contact heights on the front and on the rear surface."""
        zs = [z]
        for t in s["thicknesses"]:
            zs.append(zs[-1] + t)
        front, back = _face_points(s["radii"][0], z, s["semi"], heights[0], self.chords), _face_points(s["radii"][-1], zs[-1], s["semi"], heights[1], self.chords)
        self.part(e["id"], "lens", e["id"], front + back[::-1], e["prescription"].get("density_g_cm3"),
                  min(q[1] for q in front), max(q[1] for q in back), s["volume_mm3"], e["prescription"]["basis"])
        self.lenses.append({"id": e["id"], "shape": s, "vertices_z_mm": zs, "bore_diameter_mm": bore, "holder": holder,
                            "edge_front_z_mm": z + sag(s["radii"][0], s["semi"]), "edge_rear_z_mm": zs[-1] + sag(s["radii"][-1], s["semi"])})

    def cell(self, p, before, before_id):
        ra, rb, rt, ro = (p[k] / 2 for k in ("opening_diameter_mm", "bore_diameter_mm", "thread_diameter_mm", "outer_diameter_mm"))
        length, front_seat = p["length_mm"], p["seat_side"] == "front"
        front, rear = _flat(0.0, ra if front_seat else rt, ro), _flat(length, rt if front_seat else ra, ro)
        z0, c = _touch(before, front, f"{before_id} and {p['id']}")
        self.contact(before_id, p["id"], c, "stack")
        e = next(x for x in self.config["lenses"] if x["id"] == p["lens"])
        s, lf, lr = self.lens_faces(e)
        lf, lr = {**lf, "outer": min(lf["outer"], rb)}, {**lr, "outer": min(lr["outer"], rb)}
        ring, sign = p["ring"], 1 if front_seat else -1
        shoulder = _flat(z0 + p["seat_thickness_mm"] if front_seat else z0 + length - p["seat_thickness_mm"], ra, rb)
        rf = _flat(0.0, ring["inner_diameter_mm"] / 2, ring["outer_diameter_mm"] / 2)
        what = (f"shoulder of {p['id']} and {e['id']}", f"{e['id']} and ring of {p['id']}")
        if front_seat:
            z, seat = _touch(shoulder, lf, what[0])
            r0, hold = _touch({**lr, "z": z + lr["z"]}, rf, what[1])
            r1 = r0 + ring["length_mm"]
        else:                                             # the lens is pushed towards +z against the shoulder, the ring follows
            z, seat = _touch(lr, shoulder, what[0])
            z = -z
            seat["z_mm"] += z
            back, hold = _touch(rf, {**lf, "z": z}, what[1])
            r1 = -back
            hold["z_mm"] = r1
            r0 = r1 - ring["length_mm"]
        end = z0 if front_seat else z0 + length
        zt = end + sign * p["thread_start_mm"]
        prof = [(ra, end), (ro, end), (ro, end + sign * length), (rt, end + sign * length), (rt, zt), (rb, zt), (rb, shoulder["z"]), (ra, shoulder["z"])]
        self.part(p["id"], "cell", p["id"], prof, p.get("density_g_cm3"), z0, z0 + length, basis=p["basis"])
        heights = [[c["radius_mm"] or c["inner_radius_mm"]] for c in ((seat, hold) if front_seat else (hold, seat))]
        self.add_lens(e, s, z, p["bore_diameter_mm"], p["id"], heights)
        self.part(f"{p['id']}.ring", "ring", f"{p['id']} ring", _rect(r0, r1, ring["inner_diameter_mm"] / 2, ring["outer_diameter_mm"] / 2),
                  p.get("density_g_cm3"), r0, r1, basis=p["basis"])
        self.lenses[-1]["guide_length_mm"] = _overlap(self.lenses[-1], *sorted((shoulder["z"], zt)))
        self.contact(p["id"], e["id"], seat, "seat")
        self.contact(e["id"], f"{p['id']}.ring", hold, "ring")
        # distance the ring can still move towards the lens, and thread length in use
        self.lenses[-1].update(seat=seat, ring=hold, seat_side=p["seat_side"],
                               ring_to_thread_start_mm=(r0 - zt) if front_seat else (zt - r1),
                               thread_engagement_mm=min(ring["length_mm"], (z0 + length - r0) if front_seat else (r1 - z0)))
        self.plane(f"{p['id']} front face", "mechanical", z0, "front face of the cell")
        self.plane(f"{p['id']} shoulder", "mechanical", shoulder["z"], "face of the shoulder that carries the lens")
        self.plane(f"{p['id']} rear face", "mechanical", z0 + length, "rear face of the cell")
        return {**rear, "z": z0 + length}, p["id"]

    def simple(self, p, before, before_id, housing):
        ri = (p["aperture_diameter_mm"] if p["type"] == "stop" else p["inner_diameter_mm"]) / 2
        ro, length = p["outer_diameter_mm"] / 2, p["length_mm"]
        z0, c = _touch(before, _flat(0.0, ri, ro), f"{before_id} and {p['id']}")
        self.contact(before_id, p["id"], c, "stack")
        self.part(p["id"], p["type"], p["id"], _rect(z0, z0 + length, ri, ro), p.get("density_g_cm3"), z0, z0 + length, basis=p["basis"])
        if p["type"] == "stop":
            self.plane("aperture stop", "stop", z0 + length / 2, "middle of the stop plate")
        if p["type"] == "ring":
            self.closing = {"id": p["id"], "ring_to_thread_start_mm": z0 - housing["thread_start_mm"],
                            "thread_engagement_mm": min(length, housing["length_mm"] - z0)}
        return _flat(z0 + length, ri, ro), p["id"], c


def _overlap(x: dict, a: float, b: float) -> float:
    """Axial length of a lens edge inside the plain bore between a and b."""
    return max(0.0, min(x["edge_rear_z_mm"], b) - max(x["edge_front_z_mm"], a))


def place(config: dict, chords: int = SEGMENTS) -> dict:
    """Parts with (r, z) profiles, contacts, lens positions and named planes.  Raises ``LayoutError`` with the reason.

    ``chords`` per lens face only shape the profiles for clearances and drawings; every position is exact for any number."""
    b, h = _Builder(config, chords), config.get("housing")
    b.closing = None
    b.plane("datum A", "mechanical", 0.0, "front face of the housing" if h else "front face of the first part")
    if h:
        ra, rb, rt, ro, w = (h["opening_diameter_mm"] / 2, h["bore_diameter_mm"] / 2, h["thread_diameter_mm"] / 2, h["outer_diameter_mm"] / 2,
                             h["front_wall_mm"])
        b.part(h["id"], "tube", h["id"], [(ra, 0.0), (ro, 0.0), (ro, h["length_mm"]), (rt, h["length_mm"]), (rt, h["thread_start_mm"]),
                                         (rb, h["thread_start_mm"]), (rb, w), (ra, w)], h.get("density_g_cm3"), 0.0, h["length_mm"], basis=h["basis"])
        b.plane("housing seat", "mechanical", w, "inner face of the front wall, seat of the stack")
        b.plane("housing rear face", "mechanical", h["length_mm"], "rear face of the housing")
        before, name = _flat(w, ra, rb), h["id"]
    else:
        before, name = _flat(0.0, 0.0, math.inf), "datum A"
    items = config["stack"]
    waiting = None                                        # a lens directly in the bore, waiting for the contact on its rear surface
    for p in items:
        if p["type"] == "lens":
            e = next(x for x in config["lenses"] if x["id"] == p["lens"])
            s, lf, lr = b.lens_faces(e)
            z, c = _touch(before, lf, f"{name} and {e['id']}")
            b.contact(name, e["id"], c, "seat")
            if waiting:
                _finish(b, waiting, c)
            waiting = {"e": e, "s": s, "z": z, "seat": c, "seat_part": name}
            before, name = {**lr, "z": z + lr["z"]}, e["id"]
            continue
        if p["type"] == "cell":
            n = len(b.contacts)
            before, name = b.cell(p, before, name)
            c = b.contacts[n]
        else:
            before, name, c = b.simple(p, before, name, h)
        if waiting:
            _finish(b, waiting, c)
            waiting = None
    if waiting:
        _finish(b, waiting, None)
    b.lenses.sort(key=lambda x: x["vertices_z_mm"][0])
    for x in b.lenses:
        for j, z in enumerate(x["vertices_z_mm"], 1):
            b.plane(f"{x['id']} vertex {j}", "optical", z, f"vertex of surface {j} of lens {x['id']} as mounted")
    zs = [q["z_front_mm"] for q in b.parts] + [q["z_rear_mm"] for q in b.parts]
    return {"parts": b.parts, "contacts": b.contacts, "lenses": b.lenses, "planes": sorted(b.planes, key=lambda q: q["z_mm"]), "closing_ring": b.closing,
            "envelope": {"z_min_mm": min(zs), "z_max_mm": max(zs), "length_mm": max(zs) - min(zs),
                         "diameter_mm": 2 * max(q[0] for x in b.parts for q in x["profile"])}}


def _finish(b: _Builder, w: dict, rear: dict | None) -> None:
    """Adds a lens that lies directly in the housing bore, once the contact behind it is known."""
    h = b.config.get("housing")
    heights = [[c["radius_mm"] or c["inner_radius_mm"]] if c else [] for c in (w["seat"], rear)]
    b.add_lens(w["e"], w["s"], w["z"], h["bore_diameter_mm"] if h else None, h["id"] if h else None, heights)
    b.lenses[-1].update(seat=w["seat"], ring=rear, seat_side="front", ring_to_thread_start_mm=None, thread_engagement_mm=None,
                        guide_length_mm=_overlap(b.lenses[-1], h["front_wall_mm"], h["thread_start_mm"]) if h else None)


def lens_gap(a: dict, b: dict) -> dict:
    """Axial distance between two neighbouring lenses at the axis and at the edge of the smaller one."""
    r = min(a["shape"]["semi"], b["shape"]["semi"])
    vertex = b["vertices_z_mm"][0] - a["vertices_z_mm"][-1]
    edge = vertex + sag(b["shape"]["radii"][0], r) - sag(a["shape"]["radii"][-1], r)
    return {"between": [a["id"], b["id"]], "air_gap_mm": vertex, "gap_at_edge_mm": edge, "smallest_mm": min(vertex, edge)}
