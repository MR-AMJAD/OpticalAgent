"""One pair of lenses against one request: first-order layout, Gaussian beam, clipping, coating, tolerances, tubes, pulse data.

Conventions.  Light travels to the right; z = 0 is the first surface of lens 1.  Beam sizes are 1/e^2 intensity diameters and the
input beam has its waist at z = 0.  Magnification M = -f2/f1 carries a sign: negative means an inverted beam (Keplerian, f1 > 0,
real focus between the lenses), positive an upright one (Galilean, f1 < 0, no real focus).

Every lens is described by its focal length f and back focal length b with the front principal plane at surface 1:
[[b/f, f - b], [-1/f, 1]].  That is exact for a plano lens with the curved side first.  For a doublet the front principal plane is
not in the record; the assumption shifts the input plane by a few mm, which matters only when the Rayleigh range is that short.
"""
from __future__ import annotations

import math

from opticalagent_core import gaussian as g

from ..components import check_pair, component_id, lens_pair, missing_for, value

SAME_LINE = 0.01          # relative wavelength difference up to which a damage test counts as the same wavelength
NEGLIGIBLE = 1e-6         # losses below this count as equal in the ranking (one part per million)


def _check(name: str, state: str, text: str, excess: float | None = None) -> dict:
    """``excess``: by how much a failed limit is missed, as a fraction of the limit."""
    return {"check": name, "state": state, "text": text, "excess": excess}


def _matrix(f: float, b: float, reverse: bool):
    a, d = (b / f, 1.0) if not reverse else (1.0, b / f)
    return ((a, f - b), (-1.0 / f, d))


def _focal_basis(c: dict, f: dict, lam: float) -> tuple[str, str]:
    """Is the focal length known at this wavelength?"""
    if f["basis"] == "calculated":
        return "pass", f["note"]
    design = value(c, "design_wavelengths_nm")
    if design and min(design) * (1 - SAME_LINE) <= lam <= max(design) * (1 + SAME_LINE):
        return "pass", f"as stated for {', '.join(f'{x:g}' for x in design)} nm; the remaining focal shift is not calculated"
    return "unknown", f["note"]


def _damage(c: dict, w_mm: float, req: dict) -> dict:
    """Peak fluence of the pulse on a lens and whether the stated damage test can be compared with it."""
    d, out = value(c, "damage_threshold"), {"stated": value(c, "damage_threshold"), "peak_fluence_j_cm2": None, "comparable": False, "ratio": None}
    if req["pulse_energy_uj"]:
        out["peak_fluence_j_cm2"] = 2 * req["pulse_energy_uj"] * 1e-6 / (math.pi * (w_mm / 10) ** 2)
    if not d:
        out["note"] = "no damage threshold in the record"
        return out
    differ = [t for t, bad in (
        ("wavelength", not d.get("wavelength_nm") or abs(d["wavelength_nm"] / req["wavelength_nm"] - 1) > SAME_LINE),
        ("pulse duration", not d.get("pulse_ns") or not req["pulse_duration_fs"] or not 0.5 <= d["pulse_ns"] * 1e6 / req["pulse_duration_fs"] <= 2)) if bad]
    if differ:
        out["note"] = f"the stated test differs in {' and '.join(differ)}, or that is not known: not comparable"
    elif out["peak_fluence_j_cm2"] is None:
        out["note"] = "no pulse energy in the request"
    else:
        out.update(comparable=True, ratio=out["peak_fluence_j_cm2"] / d["fluence_j_cm2"], note="test conditions are similar; repetition rate not compared")
    return out


def _pulse(c1: dict, c2: dict, req: dict) -> dict:
    gdd = [value(c, "gdd_fs2") for c in (c1, c2)]
    out = {"assessed": False, "statement": "Suitability for short pulses is not assessed. A coating range alone does not show it.",
           "gdd_fs2": gdd, "gdd_total_fs2": sum(gdd) if None not in gdd else None, "stretched_duration_fs": None}
    t = req["pulse_duration_fs"]
    if t and out["gdd_total_fs2"] is not None:
        out["stretched_duration_fs"] = t * math.sqrt(1 + (4 * math.log(2) * out["gdd_total_fs2"] / t ** 2) ** 2)
        out["note"] = "transform-limited Gaussian pulse, second-order dispersion of the two lenses only"
    elif None in gdd:
        out["note"] = "group delay dispersion is missing for " + " and ".join(component_id(c) for c, x in zip((c1, c2), gdd) if x is None)
    return out


def _tolerances(c1: dict, c2: dict, f1: float, f2: float) -> dict:
    """Worst case from the stated focal length tolerances only; nothing is assumed when they are missing."""
    t1, t2 = (value(c, "efl_tolerance_rel") for c in (c1, c2))
    if t1 is None or t2 is None or t1 >= 1:
        return {"known": False, "magnification_range": None, "spacing_adjustment_mm": None}
    m = abs(f2 / f1)
    return {"known": True, "magnification_range": [m * (1 - t2) / (1 + t1), m * (1 + t2) / (1 - t1)],
            "spacing_adjustment_mm": abs(f1) * t1 + f2 * t2}


def _tubes(c1: dict, c2: dict, p: dict, tubes, w: list[float], limit: float) -> dict:
    out = {"compatible": [], "unknown": [], "incompatible": []}
    for t in tubes:
        r = check_pair(c1, c2, p, t)
        verdict, why = r["verdict"], [k["text"] if "text" in k else k["reason"] for k in r["checks"] if k["state"] != "pass"]
        if verdict == "compatible":
            loss = sum(g.clipping_loss(x, r["limiting_aperture_mm"] / 2) for x in w) if r["limiting_aperture_mm"] else None
            if loss is None or loss > limit:
                verdict, why = ("unknown", ["free aperture not known"]) if loss is None else ("incompatible", [f"the free aperture of the tube would clip {loss:.2e}"])
        out[verdict].append({"id": component_id(t), "reasons": why, "limiting_aperture_mm": r["limiting_aperture_mm"]})
    return out


def evaluate_pair(c1: dict, c2: dict, request: dict, tubes=()) -> dict:
    """All calculated values and checks of lens ``c1`` (input) and ``c2`` (output).  ``request`` comes from ``make_request``.

    status: ``accepted`` (every check passes), ``conditional`` (nothing fails, something is unknown) or ``rejected``."""
    req, lam = request["values"], request["values"]["wavelength_nm"]
    p = lens_pair(c1, c2, lam)
    m = p["magnification"]
    out = {"id": f"{p['lens_1']} + {p['lens_2']}", "lens_1": p["lens_1"], "lens_2": p["lens_2"], "classes": [c1["record_class"], c2["record_class"]],
           "configuration": p["configuration"], "magnification": m, "magnification_error": abs(m) / req["magnification"] - 1 if m else None,
           "focal_lengths": p["focal_lengths"], "thin_lens_spacing_mm": p["thin_lens_spacing_mm"], "air_gap_mm": p["air_gap_mm"],
           "length_mm": p["vertex_length_mm"], "optical_path_mm": None, "beam": None, "clipping": None, "tolerances": None, "mounting": None,
           "damage": None, "pulse": _pulse(c1, c2, req), "missing": [], "checks": [], "cautions": []}
    ck = out["checks"]
    for i, (c, s) in enumerate(zip((c1, c2), p["coatings"]), 1):
        state = {"in_range": "pass", "at_line": "pass", "unknown": "unknown", "out_of_range": "fail"}.get(s["state"], "pass" if req["allow_uncoated"] else "fail")
        ck.append(_check(f"coating_lens_{i}", state, s["reason"]))
        ck.append(_check(f"focal_length_lens_{i}", *_focal_basis(c, p["focal_lengths"][i - 1], lam)))
    if p["problems"]:
        ck.append(_check("geometry", "fail", "; ".join(p["problems"])))
    elif p["missing"]:
        ck.append(_check("geometry", "unknown", "not known: " + ", ".join(p["missing"])))
    if m:
        if req["configuration"] != "any":
            same = p["configuration"] == req["configuration"]
            ck.append(_check("configuration", "pass" if same else "fail", f"{p['configuration']}, requested {req['configuration']}"))
        err, tol = out["magnification_error"], req["magnification_tolerance"]
        ck.append(_check("magnification", "pass" if abs(err) <= tol + 1e-12 else "fail",
                         f"{abs(m):.3f}x for {req['magnification']:g}x ({100 * err:+.1f} %, allowed {100 * tol:g} %)", max(0.0, abs(err) / tol - 1)))
        out["tolerances"] = _tolerances(c1, c2, p["focal_lengths"][0]["efl_mm"], p["focal_lengths"][1]["efl_mm"])
    if out["length_mm"] is not None and not p["problems"]:
        _layout(out, c1, c2, p, req, tubes)
    for i, c in enumerate((c1, c2), 1):
        for purpose in ("beam_expander", "spacing", "wavelength_shift", "mounting", "high_power", "short_pulses"):
            for x in missing_for(c, purpose):
                row = {"lens": i, "id": component_id(c), "field": x["field"], "status": x["status"]}
                old = next((k for k in out["missing"] if k["lens"] == i and k["field"] == x["field"]), None)
                if old:
                    old["needed_for"].append(purpose)
                else:
                    out["missing"].append({**row, "needed_for": [purpose]})
    states = {k["state"] for k in ck}
    out["status"] = "rejected" if "fail" in states else "conditional" if "unknown" in states else "accepted"
    return out


def _layout(out: dict, c1: dict, c2: dict, p: dict, req: dict, tubes) -> None:
    ck, lam, w0, m2 = out["checks"], g.nm_to_mm(req["wavelength_nm"]), req["input_diameter_mm"] / 2, req["m2"]
    (a, b), gap = p["focal_lengths"], p["air_gap_mm"]
    t1, t2 = (value(c, "center_thickness_mm") for c in (c1, c2))
    if req["max_length_mm"]:
        lim = req["max_length_mm"]
        ck.append(_check("length", "pass" if out["length_mm"] <= lim else "fail", f"{out['length_mm']:.1f} mm between the outer surfaces, at most {lim:g} mm",
                         max(0.0, out["length_mm"] / lim - 1)))
    if a["index"] and b["index"]:
        out["optical_path_mm"] = a["index"] * t1 + gap + b["index"] * t2
        if req["max_length_mm"] and out["length_mm"] <= req["max_length_mm"] < out["optical_path_mm"]:
            out["cautions"].append(f"the optical path (index times distance) is {out['optical_path_mm']:.1f} mm and exceeds the limit; the limit was applied to the distance")
    rad = lambda q: g.radius(q, lam, m2)                                                        # noqa: E731
    q0 = g.q_at_waist(w0, lam, m2)
    q1 = g.abcd(q0, _matrix(a["efl_mm"], a["bfl_mm"], False))
    q2 = g.propagate(q1, gap)
    q3 = g.abcd(q2, _matrix(b["efl_mm"], b["bfl_mm"], True))
    zr, z2 = g.rayleigh_range(w0, lam, m2), t1 + gap
    points = [(z, g.radius_free_space(w0, z, lam, m2)) for z in (-20.0, -10.0, 0.0)] + [(t1, rad(q1))]
    inner = {gap * i / 60 for i in range(1, 60)}
    focus = g.waist(q1, lam, m2)
    if a["efl_mm"] > 0:
        inner |= {focus.distance_mm + s * focus.zr_mm for s in (-4, -2, -1, 0, 1, 2, 4) if 0 < focus.distance_mm + s * focus.zr_mm < gap}
    points += [(t1 + z, rad(g.propagate(q1, z))) for z in sorted(inner)] + [(z2, rad(q2)), (z2 + t2, rad(q3))]
    points += [(z2 + t2 + z, rad(g.propagate(q3, z))) for z in (10.0, 20.0, 30.0, 40.0)]
    w1, w2 = max(w0, rad(q1)), max(rad(q2), rad(q3))
    far, back = lam * m2 / (math.pi * rad(q3)), g.waist(q3, lam, m2)
    out["beam"] = {"input_diameter_mm": 2 * w0, "diameter_at_lens_1_mm": 2 * w1, "diameter_at_lens_2_mm": 2 * w2, "output_diameter_mm": 2 * rad(q3),
                   "output_waist_diameter_mm": 2 * back.w0_mm, "output_waist_distance_mm": back.distance_mm, "output_rayleigh_range_mm": back.zr_mm,
                   "output_half_divergence_mrad": 1e3 * lam * m2 / (math.pi * back.w0_mm), "smallest_half_divergence_mrad": 1e3 * far,
                   "input_rayleigh_range_mm": zr, "internal_focus": None,
                   "profile": [{"z_mm": z, "diameter_mm": 2 * w} for z, w in points],
                   "surfaces_z_mm": [0.0, t1, z2, z2 + t2]}
    if a["efl_mm"] > 0:
        x = {"distance_from_lens_1_mm": focus.distance_mm, "z_mm": t1 + focus.distance_mm, "diameter_um": 2e3 * focus.w0_mm, "peak_fluence_j_cm2": None}
        if req["pulse_energy_uj"]:
            x["peak_fluence_j_cm2"] = 2 * req["pulse_energy_uj"] * 1e-6 / (math.pi * (focus.w0_mm / 10) ** 2)
        out["beam"]["internal_focus"] = x
        out["cautions"].append(f"real focus of {x['diameter_um']:.0f} um diameter between the lenses; ionisation of the air there is not assessed")
    if zr < 10 * out["length_mm"]:
        out["cautions"].append(f"the Rayleigh range of the input beam ({zr:.0f} mm) is not long compared with the expander, so the beam size ratio differs from the magnification")
    ratio = abs(rad(q3) / w0 / out["magnification"]) - 1
    if abs(ratio) > 0.01:
        out["cautions"].append(f"the beam grows {100 * ratio:+.1f} % differently from the geometrical magnification")
    ca, losses = p["clear_apertures"], []
    for i, (x, w) in enumerate(zip(ca, (w1, w2)), 1):
        d = x["diameter_mm"]
        losses.append({"lens": i, "beam_diameter_mm": 2 * w, "clear_aperture_mm": d, "basis": x["basis"],
                       "loss": None if d is None else g.clipping_loss(w, d / 2), "aperture_ratio": None if d is None else d / (2 * w)})
    known = [x["loss"] for x in losses if x["loss"] is not None]
    total = sum(known) if len(known) == 2 else None
    out["clipping"] = {"lenses": losses, "sum": total, "upper_limit": any(x["basis"] == "lower limit" for x in ca),
                       "assumption": "centred Gaussian beam; the sum of both losses is never smaller than the real loss of a centred beam"}
    lim = req["max_clipping"]
    if total is not None:
        ck.append(_check("clipping", "pass" if total <= lim else "fail", f"{'at most ' if out['clipping']['upper_limit'] else ''}{total:.1e} of the power, allowed {lim:.1e}",
                         max(0.0, total / lim - 1)))
    elif known and sum(known) > lim:
        ck.append(_check("clipping", "fail", f"one lens alone clips {sum(known):.1e}, allowed {lim:.1e}", sum(known) / lim - 1))
    else:
        ck.append(_check("clipping", "unknown", "clear aperture not known for lens " + " and ".join(str(x["lens"]) for x in losses if x["loss"] is None)))
    out["mounting"] = _tubes(c1, c2, p, tubes, [w1, w2], lim)
    if req["require_tube"]:
        n = out["mounting"]
        state = "pass" if n["compatible"] else "unknown" if n["unknown"] else "fail"
        ck.append(_check("mounting", state, {"pass": "fits " + ", ".join(x["id"] for x in n["compatible"]), "unknown": "no tube is confirmed; data are missing",
                                             "fail": "no single tube of the catalogue holds the pair; stacked tubes are not evaluated"}[state]))
    out["damage"] = [_damage(c, w, req) for c, w in ((c1, w1), (c2, w2))]
    for i, d in enumerate(out["damage"], 1):
        if d["comparable"] and d["ratio"] > 1:
            ck.append(_check("damage", "fail", f"peak fluence on lens {i} is {d['ratio']:.1f} times the stated damage threshold", d["ratio"] - 1))
