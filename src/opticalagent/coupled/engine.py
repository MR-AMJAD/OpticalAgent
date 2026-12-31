"""Evaluation of one coupled configuration: contacts -> positions -> optics -> checks -> named quantities."""
from __future__ import annotations

import math

from opticalagent_core.digest import digest
from optomechanicaldesigner.montecarlo import Toleranced

from ..components import Catalog
from . import checks as ck
from . import optics as op
from .layout import LayoutError, lens_gap, place
from .schema import get_value, is_missing, missing, resolve, with_values

RESULT = "opticalagent.coupled_result/1"
LIMITS_OF_MODEL = (
    "first-order optics and Gaussian beams; no aberrations and no diffraction at the apertures",
    "coaxial rigid parts with sharp corners and flat, square faces; no preload, stress, friction or temperature",
    "threads are plain cylinders; strength and thread standards are not checked",
    "lenses have no chamfers and their spherical surfaces reach the full diameter",
    "simulation only; nothing here was measured")


def _q(value, unit, start, end, meaning) -> dict:
    return {"value": value, "unit": unit, "from": start, "to": end, "definition": meaning}


def quantities(layout: dict, optics: dict | None) -> dict:
    """Lengths that are easily confused, each with the two planes it is measured between."""
    first, last = layout["lenses"][0], layout["lenses"][-1]
    v1, vn = first["vertices_z_mm"][0], last["vertices_z_mm"][-1]
    a, b, env = f"{first['id']} vertex 1", f"{last['id']} vertex {len(last['vertices_z_mm'])}", layout["envelope"]
    out = {"vertex_length_mm": _q(vn - v1, "mm", a, b, "first to last optical surface on the axis"),
           "mechanical_envelope_length_mm": _q(env["length_mm"], "mm", "foremost point", "rearmost point", "extent of all parts, lenses included"),
           "mechanical_envelope_diameter_mm": _q(env["diameter_mm"], "mm", "axis", "largest radius", "twice the largest radius of any part")}
    for p, q in zip(layout["lenses"], layout["lenses"][1:]):
        out[f"air_gap_{p['id']}_{q['id']}_mm"] = _q(lens_gap(p, q)["air_gap_mm"], "mm", f"{p['id']} vertex {len(p['vertices_z_mm'])}", f"{q['id']} vertex 1",
                                                   "distance of neighbouring vertices on the axis; not the length of the spacer")
    for x in layout["lenses"]:
        out[f"center_thickness_{x['id']}_mm"] = _q(x["shape"]["center_thickness_mm"], "mm", f"{x['id']} vertex 1", f"{x['id']} vertex {len(x['vertices_z_mm'])}", "glass on the axis")
        out[f"seat_{x['id']}_mm"] = _q(x["vertices_z_mm"][0] - x["seat"]["z_mm"] if x["seat_side"] == "front" else x["seat"]["z_mm"] - x["vertices_z_mm"][-1], "mm",
                                       "contact with the shoulder", "vertex on the shoulder side", "height of the vertex over the contact circle: + away from the shoulder, - into its opening")
    if optics is None:
        return out
    s = optics["system"]
    c = s["cardinal"]
    out["optical_path_mm"] = _q(optics["optical_path_mm"], "mm", a, b, "sum of index times distance on the axis")
    no = "not given: the system is afocal for this beam"
    out["effective_focal_length_mm"] = _q(c and c["efl_mm"], "mm", "rear principal plane", "rear focal point", "-1/C of the ray matrix" if c else no)
    out["back_focal_length_mm"] = _q(c and c["bfl_mm"], "mm", b, "rear focal point", "-A/C of the ray matrix" if c else no)
    out["front_focal_length_mm"] = _q(c and c["ffl_mm"], "mm", a, "front focal point", "D/C of the ray matrix" if c else no)
    out["optical_track_length_mm"] = _q(c and c["rear_focus_z_mm"] - v1, "mm", a, "rear focal point", "first surface to the paraxial focus" if c else no)
    return out


def _requirement(config: dict, setting: float):
    """Value that vanishes when the target is met, for one setting of the adjuster."""
    t = config["target"]
    c = with_values(config, {f"stack/{t['adjuster']}/length_mm": setting})
    surf = op.surfaces(c, place(c, 1))
    if t["kind"] == "collimated_output":
        return op.transfer(surf)[1][0]
    return op.ray_after(surf, t["z_mm"])[0]


def required_setting(config: dict) -> dict:
    """Setting of the adjuster that meets the target in first order.

    The adjuster changes one distance.  The slope of the outgoing ray is linear in it, and the height of the ray in a fixed plane is at most
    quadratic (one factor from the distance, one from the shift of the parts behind it), so three evaluations give the exact polynomial."""
    t = config["target"]
    p = next(x for x in config["stack"] if x.get("id") == t["adjuster"])
    s0, out = p["length_mm"], {"adjuster": t["adjuster"], "kind": t["kind"], "present_setting_mm": p["length_mm"], "travel_mm": p["travel_mm"],
                              "required_setting_mm": None, "setting_error_mm": None, "travel_left_mm": None, "proven": False, "reason": "", "criterion":
                              "parallel rays leave parallel" if t["kind"] == "collimated_output" else "parallel rays cross the axis in the target plane"}
    h = max(1.0, 0.1 * s0)
    y0, y1, y2 = (_requirement(config, s0 + k * h) for k in (0, 1, 2))
    a, scale = (y2 - 2 * y1 + y0) / (2 * h * h), max(abs(y0), abs(y1), abs(y2))
    b = (y1 - y0) / h - a * h
    if abs(a) * h * h <= 1e-9 * scale:
        a = 0.0
        b = (y2 - y0) / (2 * h)
    if a == 0.0:
        roots = [] if abs(b) * h <= 1e-12 * scale else [-y0 / b]
    else:
        d = b * b - 4 * a * y0
        k = -0.5 * (b + math.copysign(math.sqrt(d), b)) if d >= 0 else None
        roots = [] if k is None else [k / a] + ([y0 / k] if k else [])
    roots = [s0 + r for r in roots if s0 + r > 0]
    if not roots:
        return {**out, "proven": True, "reason": "no positive setting of this adjuster meets the target in first order"}
    trav = p["travel_mm"]
    s = min(roots, key=lambda r: (0 if trav and trav[0] <= r <= trav[1] else 1, abs(r - s0)))
    return {**out, "required_setting_mm": s, "setting_error_mm": s0 - s, "travel_left_mm": min(s - trav[0], trav[1] - s) if trav else None,
            "residual": _requirement(config, s)}


def required_lateral(config: dict) -> dict | None:
    """Displacement of the lens in the laterally adjustable cell that makes the beam leave parallel to the axis, or None without such a cell.

    The direction of the beam centre is linear in the displacement and the same factor holds in both transverse planes, so two calculations
    give the exact first-order solution.  ``present`` and ``required`` are positions of the lens relative to the housing axis."""
    cell = next((p for p in config["stack"] if p.get("lateral_travel_mm")), None)
    if cell is None:
        return None
    e = next(x for x in config["lenses"] if x["id"] == cell["lens"])
    at = e["decenter_mm"], e.get("decenter_y_mm", 0.0)
    out = {"cell": cell["id"], "lens": e["id"], "travel_mm": cell["lateral_travel_mm"], "present_mm": at, "required_mm": None, "factor_mrad_per_mm": None}

    surf = op.surfaces(config, place(config, 1))
    end = op.Beam(config["source"], surf).segments[-1]
    moved = [{**s, "offset": s["offset"] + 1.0} if s["lens"] == e["id"] else s for s in surf]
    k = op.Beam(config["source"], moved).segments[-1][4] - end[4]
    if abs(k) < 1e-12:
        return out                                        # this lens does not turn the beam
    return {**out, "required_mm": (at[0] - end[4] / k, at[1] - end[6] / k), "factor_mrad_per_mm": 1e3 * k}


def _stated(config: dict, optics: dict | None, layout: dict) -> list[str]:
    """Stated catalogue values that do not agree with the surface data."""
    out = []
    for i, (e, x) in enumerate(zip(config["lenses"], layout["lenses"])):
        p, c = e["prescription"], optics and optics["lenses"][i]["cardinal"]
        rows = [("edge_thickness_mm", x["shape"]["edge_thickness_mm"], 0.35)]
        if c:
            back = -c["ffl_mm"] if e["reversed"] else c["bfl_mm"]                 # the record describes the lens as listed
            rows += [("efl_mm", c["efl_mm"], 0.01 * abs(c["efl_mm"])), ("bfl_mm", back, max(0.3, 0.01 * abs(c["efl_mm"])))]
        for k, calc, tol in rows:
            if p.get(k) is not None and abs(p[k] - calc) > tol:
                out.append(f"{e['id']}: stated {k} {p[k]:g}, the surface data give {calc:.4g}")
    return out


def evaluate(config: dict, catalog: Catalog | None = None, interference: bool = True, profile: bool = True, resolved: bool = False) -> dict:
    """Complete result of one configuration.  Raises ``ConfigError`` when the configuration does not follow the schema.

    status: ``feasible`` (every requested check passes), ``infeasible`` (one fails) or ``undetermined`` (nothing fails, data are missing).
    ``interference=False`` skips the comparison of all part pairs; the result then is never ``feasible``.
    ``profile=False`` leaves out the beam outline, which only the drawing needs, and the hash of the configuration.
    ``resolved=True`` states that the configuration comes from ``resolve`` and is not validated again."""
    if any(p.get("mount_component") for p in config.get("stack") or [] if isinstance(p, dict)):
        catalog = catalog or Catalog.load()
    c = config if resolved else resolve(config, catalog)
    gaps = missing(c)
    out = {"schema": RESULT, "name": c["name"], "config_sha256": digest(c) if profile else None, "status": "undetermined", "missing": gaps, "layout": None, "optics": None,
           "quantities": {}, "adjustment": None, "separations": None, "checks": [], "warnings": [], "bases": _bases(c), "limits_of_model": list(LIMITS_OF_MODEL),
           "conventions": "mm, nm, mrad; light along +z; z = 0 at datum A; radius positive with its centre to the right; losses as power fractions"}
    stops = [g["path"] for g in gaps if g["stops_layout"]]
    if stops:
        out["checks"] = [ck.state("layout", "assembly", "unknown", "cannot be placed without " + ", ".join(stops))]
        return out
    try:
        lay = place(c) if interference or profile else place(c, 1)
    except LayoutError as exc:
        out.update(status="infeasible", checks=[ck.state("layout", "assembly", "fail", str(exc))])
        return out
    out["layout"], rows = lay, [ck.state("layout", "assembly", "pass", "every part rests on the one before it")]
    pairs = out["separations"] = ck.separations(lay) if interference else None
    rows += ck.mechanical(c, lay, catalog, pairs)
    if pairs is None:
        rows.append(ck.state("interference", "assembly", "unknown", "skipped on request"))
    no_optics = [g["path"] for g in gaps if g["path"].startswith("source/") or g["path"].endswith("/indices")]
    if no_optics:
        rows.append(ck.state("optics", "assembly", "unknown", "not calculated without " + ", ".join(no_optics)))
    else:
        out["optics"] = op.analyse(c, lay, profile)
        rows += ck.optical(c, out["optics"])
        if c.get("target"):
            out["adjustment"] = required_setting(c)
        b = out["optics"]["beam"]
        for w in b["waists"][1:-1]:
            if w["real"]:
                out["warnings"].append(f"real focus of {1e3 * w['diameter_mm']:.0f} um diameter at z = {w['z_mm']:.1f} mm inside the assembly; ionisation and damage are not assessed")
    rows += ck.adjustment(c, out["adjustment"])
    masses = [p["mass_g"] for p in lay["parts"]]
    out["mass_g"] = math.fsum(masses) if None not in masses else None
    out["mass_of_known_parts_g"] = math.fsum(m for m in masses if m is not None)
    out["quantities"] = quantities(lay, out["optics"])
    out["warnings"] += _stated(c, out["optics"], lay)
    out["checks"], out["status"] = rows, ck.overall(rows)
    for x in lay["lenses"]:                               # the result is plain JSON, which has no infinity
        x["shape"]["radii"] = ["plane" if math.isinf(r) else r for r in x["shape"]["radii"]]
    return out


def _bases(c: dict) -> dict:
    out = {e["id"]: e["prescription"]["basis"] for e in c["lenses"]}
    out |= {p["id"]: p["basis"] for p in c["stack"] if p["type"] != "lens"}
    return out | ({c["housing"]["id"]: c["housing"]["basis"]} if c.get("housing") else {})


def adjusted(config: dict, catalog: Catalog | None = None) -> dict:
    """The resolved configuration with the adjuster at the setting that meets the target.  Never done by ``evaluate`` itself.

    Raises ValueError when there is no target, no such setting, or the setting lies outside the travel."""
    c = resolve(config, catalog)
    if not c.get("target"):
        raise ValueError("the configuration has no target")
    if any(g["stops_layout"] or g["path"].endswith("/indices") for g in missing(c)):
        raise ValueError("data are missing, so the setting cannot be calculated")
    r = required_setting(c)
    if r["required_setting_mm"] is None:
        raise ValueError(r["reason"])
    if r["travel_left_mm"] is None or r["travel_left_mm"] < 0:
        raise ValueError(f"the required setting {r['required_setting_mm']:.4f} mm is outside the travel, or the travel is not known")
    return with_values(c, {f"stack/{r['adjuster']}/length_mm": r["required_setting_mm"]})


def toleranced(config: dict, catalog: Catalog | None = None) -> list[Toleranced]:
    """The tolerances of the configuration as parameters of the Monte Carlo functions in OptoMechanicalDesigner."""
    c = resolve(config, catalog)
    unknown = [t["parameter"] for t in c.get("tolerances", []) if is_missing(c, t["parameter"])]
    if unknown:
        raise ValueError("no nominal value is known for " + ", ".join(unknown))
    return [Toleranced(t["parameter"], float(get_value(c, t["parameter"])), t["tolerance"], t["distribution"], t.get("sigma_k") or 3.0)
            for t in c.get("tolerances", [])]
