"""Optional CadQuery solids of the placed parts: STEP export and an independent check of volumes and distances.

Lens faces are true spheres here, not the chords of the profile, so both the exact volume formula and the chord error are tested."""
from __future__ import annotations

from optomechanicaldesigner.lenscell import CadUnavailable

from .lens import radii, sag


def solids(layout: dict) -> dict:
    try:
        import cadquery as cq
    except Exception as exc:  # optional dependency
        raise CadUnavailable("CadQuery is not installed; install the 'cad' extra") from exc
    lenses, out = {x["id"]: x for x in layout["lenses"]}, {}
    for p in layout["parts"]:
        w = cq.Workplane("XZ")
        if p["id"] in lenses:
            s, v = lenses[p["id"]]["shape"], lenses[p["id"]]["vertices_z_mm"]
            r = radii({"radii_mm": s["radii"]}, False)     # already in mounted order; "plane" becomes infinity
            h, r1, r2, a, b = s["semi"], r[0], r[-1], v[0], v[-1]
            w = w.moveTo(0, a).threePointArc((h / 2, a + sag(r1, h / 2)), (h, a + sag(r1, h))) if sag(r1, h) else w.moveTo(0, a).lineTo(h, a)
            w = w.lineTo(h, b + sag(r2, h))
            w = w.threePointArc((h / 2, b + sag(r2, h / 2)), (0, b)) if sag(r2, h) else w.lineTo(0, b)
        else:
            w = w.polyline([tuple(q) for q in p["profile"]])
        out[p["id"]] = w.close().revolve(360, (0, 0, 0), (0, 1, 0)).val()
    return out


def check(result: dict, volume_tolerance: float = 1e-6, distance_tolerance_mm: float = 2e-3) -> dict:
    """Compares every volume and every listed distance of a result with the solids."""
    s = solids(result["layout"])
    vol = [{"part": p["id"], "calculated_mm3": p["volume_mm3"], "cad_mm3": s[p["id"]].Volume()} for p in result["layout"]["parts"]]
    for v in vol:
        v["relative_difference"] = abs(v["cad_mm3"] / v["calculated_mm3"] - 1)
    dist = [{"pair": r["name"], "calculated_mm": r["distance_mm"], "cad_mm": s[r["a"]].distance(s[r["b"]])} for r in result["separations"]]
    for d in dist:
        d["difference_mm"] = abs(max(d["calculated_mm"], 0.0) - d["cad_mm"])
    boxes = [x.BoundingBox() for x in s.values()]
    length = max(b.zmax for b in boxes) - min(b.zmin for b in boxes)
    env = result["layout"]["envelope"]["length_mm"]
    worst = (max(v["relative_difference"] for v in vol), max((d["difference_mm"] for d in dist), default=0.0))
    return {"volumes": vol, "distances": dist, "largest_volume_difference": worst[0], "largest_distance_difference_mm": worst[1],
            "envelope_length_cad_mm": length, "envelope_length_mm": env,
            "pass": worst[0] <= volume_tolerance and worst[1] <= distance_tolerance_mm and abs(length - env) <= 1e-4}


def export_step(result: dict, path) -> None:
    s = solids(result["layout"])
    import cadquery as cq
    a = cq.Assembly(name="coupled_assembly")
    for k, v in s.items():
        a.add(v, name=k.replace(".", "_"))
    a.export(str(path), exportType="STEP")
