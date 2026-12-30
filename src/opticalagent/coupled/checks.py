"""Mechanical and optical checks.  Every check is ``pass``, ``fail``, ``unknown`` (data missing) or ``not_requested`` (no limit given).

``margin`` is the distance to the limit in the unit of the value, positive on the good side.  Unknown never counts as a pass.
"""
from __future__ import annotations

import math

from optomechanicaldesigner.assembly import polygon_distance

from ..components import check_lens
from .layout import lens_gap

TOUCH = 1e-3              # mm; parts of the model that are meant to touch are closer than this
SLACK = 1e-9              # mm; rounding of sums of decimal inputs


def row(name, part, value, limit, unit, text, upper=False, strict=False) -> dict:
    """Compares ``value`` with a lower limit, or with an upper one."""
    if value is None:
        state, margin = "unknown", None
    elif limit is None:
        state, margin = "not_requested", None
    else:
        margin = (limit - value) if upper else (value - limit)
        state = "pass" if (margin > 0 if strict else margin >= -SLACK * (max(1.0, abs(limit)) if unit == "mm" else abs(limit))) else "fail"
    return {"check": name, "part": part, "state": state, "value": value, "limit": limit, "margin": margin, "unit": unit, "text": text}


def state(name, part, state_, text) -> dict:
    return {"check": name, "part": part, "state": state_, "value": None, "limit": None, "margin": None, "unit": "", "text": text}


def _lens_checks(e: dict, x: dict, cell: dict | None, lim: dict) -> list[dict]:
    p, s, out, i = e["prescription"], x["shape"], [], e["id"]
    out.append(row("edge_thickness", i, s["edge_thickness_mm"], lim.get("min_edge_thickness_mm"), "mm", "edge thickness from radii, centre thickness and diameter"))
    out.append(row("center_thickness", i, s["center_thickness_mm"], lim.get("min_center_thickness_mm"), "mm", "thickness on the axis"))
    bore = x["bore_diameter_mm"]
    if bore is None:
        out.append(state("radial_clearance", i, "unknown", "no bore: the assembly has no housing"))
        return out
    play = (bore - p["diameter_mm"]) / 2
    need = lim.get("min_radial_clearance_mm") or 0.0
    out.append(row("radial_clearance", i, play, need, "mm", f"{p['diameter_mm']:g} mm lens in a {bore:g} mm bore, nominal sizes"))
    tol = p["diameter_tolerance_mm"]
    out.append(row("radial_clearance_largest_lens", i, None if tol is None else play - tol[1] / 2, need, "mm",
                   "diameter tolerance of the lens is not known" if tol is None else "lens at its largest diameter; tolerance of the bore not included"))
    out.append(row("guided_by_bore", i, x["guide_length_mm"], lim.get("min_guide_length_mm") or 0.0, "mm",
                   "axial length of the lens edge in the plain bore", strict=not lim.get("min_guide_length_mm")))
    ca = p["clear_aperture_mm"]
    for key, what in (("seat", "shoulder"), ("ring", "retaining ring or next part")):
        c = x[key]
        if c is None:
            out.append(state(f"{key}_contact", i, "fail", f"nothing holds the lens on the side of the {what}"))
            continue
        width = c["outer_radius_mm"] - c["inner_radius_mm"] - max(play, 0.0)     # the lens can move sideways by the play
        out.append(row(f"{key}_overlap", i, width, lim.get("min_seat_overlap_mm") or 0.0, "mm",
                       f"radial width of the contact annulus on the {what} with the lens pushed to one side", strict=not lim.get("min_seat_overlap_mm")))
        out.append(row(f"{key}_outside_clear_aperture", i, None if ca is None else c["inner_radius_mm"] - ca / 2, 0.0, "mm",
                       "clear aperture not known" if ca is None else f"distance of the {what} from the clear aperture"))
    if cell:
        out.append(row("ring_reaches_lens", i, x["ring_to_thread_start_mm"], 0.0, "mm", "travel left before the retaining ring runs out of thread"))
        out.append(row("thread_engagement", i, x["thread_engagement_mm"], lim.get("min_thread_engagement_mm") or 0.0, "mm",
                       "length of the retaining ring inside the cell", strict=not lim.get("min_thread_engagement_mm")))
        out += _thread(cell["id"], cell["ring"], cell)
    return out


def _thread(part, ring, holder) -> list[dict]:
    bite = (ring["outer_diameter_mm"] - holder["bore_diameter_mm"]) / 2
    a, b = ring.get("thread"), holder.get("thread")
    known = bool(a and b)
    return [row("ring_wider_than_bore", part, bite, 0.0, "mm", "radial overlap that lets the retaining ring engage a thread", strict=True),
            state("thread_match", part, "unknown" if not known else "pass" if a == b else "fail",
                  f"ring {a or 'not known'}, holder {b or 'not known'}")]


def _mount(cell: dict, e: dict, catalog) -> dict:
    cid = cell.get("mount_component")
    if not cid:
        return state("mount_compatibility", cell["id"], "not_requested", "the cell is described by its own dimensions, not by a catalogue mount")
    ref = e.get("from_component")
    try:
        tube, lens = catalog.get(cid), catalog.get(ref) if ref else None
    except KeyError as exc:
        return state("mount_compatibility", cell["id"], "unknown", str(exc.args[0]))
    if tube["kind"] != "mounting_tube":
        return state("mount_compatibility", cell["id"], "fail", f"{cid} is not a mount")
    if lens is None:
        return state("mount_compatibility", cell["id"], "unknown", "the lens has no catalogue record that could be compared with the mount")
    r = check_lens(lens, tube)
    return state("mount_compatibility", cell["id"], {"compatible": "pass", "incompatible": "fail"}.get(r["verdict"], "unknown"),
                 "; ".join(k["reason"] for k in r["checks"] if k["state"] != "pass") or f"fits {cid}")


def separations(layout: dict) -> list[dict]:
    """Smallest distance of every pair of parts from their (r, z) profiles; negative when they overlap."""
    touching = {frozenset(c["between"]) for c in layout["contacts"]}
    parts, out = layout["parts"], []
    for i, a in enumerate(parts):
        for b in parts[i + 1:]:
            if a["kind"] != "tube" and b["kind"] != "tube" and min(a["z_rear_mm"], b["z_rear_mm"]) < max(a["z_front_mm"], b["z_front_mm"]) - 5:
                continue                                  # more than 5 mm apart along the axis
            r = polygon_distance(a["profile"], b["profile"])
            d, meant = r["distance_mm"], frozenset((a["id"], b["id"])) in touching
            out.append({"a": a["id"], "b": b["id"], "name": f"{a['label']} / {b['label']}", "distance_mm": d, "points": r["points"], "kind": "part",
                        "intended_contact": meant, "state": "interference" if d < -TOUCH else "contact" if d <= TOUCH else "clear"})
    return sorted(out, key=lambda r: r["distance_mm"])


def mechanical(config: dict, layout: dict, catalog, pairs: list[dict] | None) -> list[dict]:
    lim, out = config.get("constraints") or {}, []
    cells = {p["lens"]: p for p in config["stack"] if p["type"] == "cell"}
    for e, x in zip(config["lenses"], layout["lenses"]):
        out += _lens_checks(e, x, cells.get(e["id"]), lim)
        if e["id"] in cells:
            out.append(_mount(cells[e["id"]], e, catalog))
    h, need = config.get("housing"), lim.get("min_radial_clearance_mm") or 0.0
    play = {}
    if h:
        for p in config["stack"]:
            if p["type"] not in ("lens", "ring"):
                play[p["id"]] = (h["bore_diameter_mm"] - p["outer_diameter_mm"]) / 2
                out.append(row("housing_clearance", p["id"], play[p["id"]], need, "mm", f"{p['outer_diameter_mm']:g} mm part in a {h['bore_diameter_mm']:g} mm bore"))
            if p.get("lateral_travel_mm", 0.0) != 0.0:
                t = p["lateral_travel_mm"]
                out.append(row("lateral_travel_room", p["id"], None if t is None else play[p["id"]] - t, need, "mm",
                               "lateral travel not known" if t is None else f"clearance left with the cell {t:g} mm off the axis"))
        c = layout["closing_ring"]
        if c:
            ring = config["stack"][-1]
            out.append(row("ring_reaches_stack", c["id"], c["ring_to_thread_start_mm"], 0.0, "mm", "travel left before the closing ring runs out of thread"))
            out.append(row("thread_engagement", c["id"], c["thread_engagement_mm"], lim.get("min_thread_engagement_mm") or 0.0, "mm",
                           "length of the closing ring inside the housing", strict=not lim.get("min_thread_engagement_mm")))
            out += _thread(c["id"], ring, h)
        else:
            out.append(state("stack_closed", h["id"], "fail", "no retaining ring closes the stack, so nothing holds the parts axially"))
    for e, x in zip(config["lenses"], layout["lenses"]):
        if x["bore_diameter_mm"] is not None:
            free = max(0.0, (x["bore_diameter_mm"] - e["prescription"]["diameter_mm"]) / 2) + max(0.0, play.get(x["holder"], 0.0))
            out.append(row("decenter_possible", e["id"], math.hypot(e["decenter_mm"], e.get("decenter_y_mm", 0.0)), free, "mm", "stated decentre and the play of lens and cell", upper=True))
    for a, b in zip(layout["lenses"], layout["lenses"][1:]):
        d = lens_gap(a, b)
        out.append(row("lens_to_lens_gap", " / ".join(d["between"]), d["smallest_mm"], lim.get("min_axial_clearance_mm") or 0.0, "mm",
                       f"smaller of {d['air_gap_mm']:.3f} mm on the axis and {d['gap_at_edge_mm']:.3f} mm at the edge"))
    if pairs is not None:
        bad = [r for r in pairs if r["state"] == "interference"]
        worst = f"{bad[0]['name']} overlap by {-bad[0]['distance_mm']:.3f} mm" if bad else "no two parts overlap"
        out.append({**state("interference", "assembly", "fail" if bad else "pass", worst), "value": float(len(bad)), "limit": 0.0, "unit": "pairs"})
        ids = {e["id"] for e in config["lenses"]}
        # axial play only: the radial play of lens and bore is checked above
        near = [r for r in pairs if (r["a"] in ids) != (r["b"] in ids) and not r["intended_contact"] and r["state"] != "interference"
                and next((x["holder"] for x in layout["lenses"] if x["id"] in (r["a"], r["b"])), None) not in (r["a"], r["b"])]
        if near:
            out.append(row("axial_clearance", near[0]["name"], near[0]["distance_mm"], lim.get("min_axial_clearance_mm"), "mm",
                           "smallest distance between a lens and a part that must not touch it"))
    env = layout["envelope"]
    out.append(row("envelope_length", "assembly", env["length_mm"], lim.get("max_envelope_length_mm"), "mm", "from the foremost to the rearmost point of any part", upper=True))
    out.append(row("envelope_diameter", "assembly", env["diameter_mm"], lim.get("max_envelope_diameter_mm"), "mm", "largest outer diameter", upper=True))
    return out


def optical(config: dict, optics: dict) -> list[dict]:
    lim, c, out = config.get("constraints") or {}, optics["clipping"], []
    rows = [r for r in c["apertures"] if r["ratio"] is not None]
    if rows:
        w = min(rows, key=lambda r: r["ratio"])
        r = row("aperture_ratio", f"{w['part']} {w['aperture']}", w["ratio"], lim.get("min_aperture_ratio"), "", "smallest free aperture radius divided by the 1/e^2 beam radius")
        if c["unknown"] and r["state"] == "pass":
            r.update(state="unknown", text="aperture not known: " + ", ".join(c["unknown"]))
        out.append(r)
    limit = lim.get("max_clipping")
    r = row("clipping", "assembly", c["sum_of_known"], limit, "power fraction", "sum over all apertures, an upper limit of the loss", upper=True)
    if limit is not None:
        if c["largest_single"] is not None and c["largest_single"] > limit:
            r.update(state="fail", text="one aperture alone removes more than allowed")
        elif c["unknown"]:
            r.update(state="unknown", text="aperture not known: " + ", ".join(c["unknown"]))
        elif c["sum"] > limit:
            r.update(state="unknown", text="no single aperture exceeds the limit but their sum does; the loss lies between the two")
    out.append(r)
    return out


def adjustment(config: dict, need: dict | None) -> list[dict]:
    """Settings of the adjusters: inside the travel, and can the target be reached?"""
    out = []
    for p in config["stack"]:
        if p["type"] == "adjuster":
            t = p["travel_mm"]
            out.append(row("adjuster_setting", p["id"], None if t is None else min(p["length_mm"] - t[0], t[1] - p["length_mm"]), 0.0, "mm",
                           "travel not known" if t is None else f"setting {p['length_mm']:g} mm, travel {t[0]:g} to {t[1]:g} mm"))
    t = config.get("target")
    if not t:
        return out
    if need is None or need["required_setting_mm"] is None:
        why = need["reason"] if need else "the optical data are incomplete"
        return [*out, state("target_reachable", t["adjuster"], "fail" if need and need["proven"] else "unknown", why)]
    s = need["required_setting_mm"]
    out.append(row("target_reachable", t["adjuster"], need["travel_left_mm"], 0.0, "mm",
                   "travel not known" if need["travel_left_mm"] is None else f"required setting {s:.4f} mm; distance to the nearer end of the travel"))
    out.append(row("target_setting", t["adjuster"], abs(need["setting_error_mm"]), t.get("max_setting_error_mm"), "mm",
                   f"present setting differs from the required one by {need['setting_error_mm']:+.4f} mm", upper=True))
    return out


def overall(rows: list[dict]) -> str:
    states = {r["state"] for r in rows}
    return "infeasible" if "fail" in states else "undetermined" if "unknown" in states else "feasible"
