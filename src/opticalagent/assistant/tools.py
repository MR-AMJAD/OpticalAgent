"""Validated typed design tools: engine selection, budgeted optimisation, independent verification, constraint checks.

Each tool takes the confirmed specification values (canonical units) and an evaluation budget, and returns a plain
dictionary.  Tools only call functions of this package; nothing is executed from text.  Every tool returns:

  engine, method, origin, evaluations, budget, exhaustive, status, reasons, candidates (ranked, top rows),
  selected (or None), checks (one per requirement or acceptance limit), verification ({checks, pass}),
  calculated (name -> [value, unit]), validity, references

``status`` is one of: feasible, infeasible, requirements_not_met, no_feasible_within_budget, verification_failed.
"""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from ..app.registry import Registry, default_registry
from opticalagent_core.runs import execute
from opticalagent_core import paraxial as px
from ..optics.expander import SYNTHETIC_LIBRARY, ExpanderSpec, evaluate_pair
from .spec import DENSITY, IMMERSION_N

TOP = 5


class BudgetError(ValueError):
    """The confirmed request needs more evaluations than the budget allows; nothing is silently reduced."""


def _check(name: str, value, op: str, limit, unit: str = "", origin: str = "requirement") -> dict:
    ok = (limit[0] <= value <= limit[1]) if op == "in" else (value >= limit if op == ">=" else value <= limit)
    lim = f"[{limit[0]:g}, {limit[1]:g}]" if op == "in" else f"{op} {limit:g}"
    return {"name": name, "value": value, "unit": unit, "limit": lim, "pass": bool(ok), "limit_origin": origin}


def _rel(a: float, b: float) -> float:
    return abs(a - b) / max(abs(b), 1e-300)


def _finish(res: dict) -> dict:
    ver_ok = all(c["pass"] for c in res["verification"]["checks"]) if res["verification"]["checks"] else True
    res["verification"]["pass"] = ver_ok
    if res["status"] == "feasible" and not ver_ok:
        res["status"] = "verification_failed"
    return res


# ------------------------------------------------------------------ beam expander
def beam_expander(v: dict, budget: int, reg: Registry) -> dict:
    spec = ExpanderSpec(wavelength_nm=v["wavelength_nm"], input_diameter_mm=v["input_diameter_mm"],
                        output_diameter_mm=v["output_diameter_mm"], tolerance_rel=v["tolerance_rel"],
                        max_length_mm=v.get("max_length_mm"), kinds=tuple(v["kinds"]))
    errs = spec.validate()
    if errs:
        raise ValueError("; ".join(errs))
    target = spec.output_diameter_mm / spec.input_diameter_mm
    pairs = []
    for l1 in SYNTHETIC_LIBRARY:          # same screening rule as the engine, enumerated here to apply the budget
        for l2 in SYNTHETIC_LIBRARY:
            f1, f2 = l1["f_mm"], l2["f_mm"]
            kind = "keplerian" if f1 > 0 else "galilean"
            if f2 <= 0 or kind not in spec.kinds or f1 + f2 <= 0:
                continue
            if abs(abs(f2 / f1) / target - 1.0) > 3 * spec.tolerance_rel + 0.05:
                continue
            pairs.append((l1, l2))
    exhaustive = len(pairs) <= budget
    cands = [evaluate_pair(spec, a, b).as_dict() for a, b in pairs[:budget]]
    cands.sort(key=lambda c: (not c["feasible"], abs(c["diameter_error_rel"]), c["length_mm"]))
    feas = [c for c in cands if c["feasible"]]
    sel = feas[0] if feas else None
    res = {"engine": "beam_expander", "origin": reg.get("beam_expander").origin,
           "method": "screen library pairs by afocal magnification, evaluate each by q-parameter propagation",
           "evaluations": len(cands), "budget": budget, "exhaustive": exhaustive,
           "status": "feasible" if feas else ("infeasible" if exhaustive else "no_feasible_within_budget"),
           "reasons": [], "selected": sel, "checks": [], "verification": {"checks": []}, "calculated": {},
           "validity": ["TEM00 Gaussian beam (M2 = 1)", "thin lenses, paraxial propagation",
                        "lens focal lengths and apertures from a synthetic reference library, not a vendor catalogue"],
           "references": ["Kogelnik and Li, Appl. Opt. 5, 1550 (1966)"]}
    res["candidates"] = [{"rank": i + 1, "kind": c["kind"], "f1_mm": c["f1_mm"], "f2_mm": c["f2_mm"],
                          "spacing_mm": c["spacing_mm"], "output_diameter_mm": c["output_diameter_mm"],
                          "diameter_error_pct": 100 * c["diameter_error_rel"], "length_mm": c["length_mm"],
                          "max_clip_loss": max(c["clip_loss_L1"], c["clip_loss_L2"]), "feasible": c["feasible"],
                          "reasons": c["reasons"]} for i, c in enumerate(cands[:TOP])]
    if not cands:
        res["reasons"].append(f"no pair of the synthetic library gives a magnification near {target:.4g}x "
                              f"(library focal lengths {min(l['f_mm'] for l in SYNTHETIC_LIBRARY):g} to "
                              f"{max(l['f_mm'] for l in SYNTHETIC_LIBRARY):g} mm)")
    elif not feas:
        res["reasons"].append("closest candidates fail: " + "; ".join(sorted({r for c in cands[:TOP]
                                                                              for r in c["reasons"]})))
    best = sel or (cands[0] if cands else None)
    if best is not None:
        res["checks"].append(_check("output_diameter_error_pct", 100 * abs(best["diameter_error_rel"]), "<=",
                                    100 * spec.tolerance_rel, "%", "assumption (tolerance)"))
        if spec.max_length_mm is not None:
            res["checks"].append(_check("length_mm", best["length_mm"], "<=", spec.max_length_mm, "mm"))
        res["checks"].append(_check("max_clip_loss", max(best["clip_loss_L1"], best["clip_loss_L2"]), "<=",
                                    spec.max_clip_loss, "", "engine default"))
    if sel is not None:
        f1, f2, d = sel["f1_mm"], sel["f2_mm"], sel["spacing_mm"]
        lam = spec.wavelength_nm * 1e-6
        w0 = spec.input_diameter_mm / 2
        # independent: complex q through the composed ABCD matrix (paraxial module), not the gaussian module
        q0 = complex(0.0, math.pi * w0 ** 2 / lam)
        m = px.compose(px.thin_lens(f1), px.space(d), px.thin_lens(f2))
        (A, B), (C, D) = m
        q = (A * q0 + B) / (C * q0 + D)
        w_out = math.sqrt(-lam / (math.pi * (1 / q).imag))
        ver = res["verification"]["checks"]
        ver.append({"name": "output diameter: engine vs ABCD-matrix q transform", "engine": sel["output_diameter_mm"],
                    "independent": 2 * w_out, "rel_diff": _rel(sel["output_diameter_mm"], 2 * w_out),
                    "pass": _rel(sel["output_diameter_mm"], 2 * w_out) < 1e-9})
        ver.append({"name": "afocal condition |C| of the two-lens matrix", "value": abs(C), "pass": abs(C) < 1e-12})
        ver.append({"name": "geometric magnification |f2/f1| vs diameter ratio", "geometric": abs(f2 / f1),
                    "gaussian": 2 * w_out / spec.input_diameter_mm,
                    "rel_diff": _rel(2 * w_out / spec.input_diameter_mm, abs(f2 / f1)),
                    "pass": _rel(2 * w_out / spec.input_diameter_mm, abs(f2 / f1)) < 0.01})
        if exhaustive:
            eng = execute(reg, "beam_expander", {"wavelength_nm": spec.wavelength_nm,
                                                 "input_diameter_mm": spec.input_diameter_mm,
                                                 "output_diameter_mm": spec.output_diameter_mm,
                                                 "tolerance_rel": spec.tolerance_rel,
                                                 "max_length_mm": spec.max_length_mm, "kinds": list(spec.kinds),
                                                 "max_candidates": 1})["outputs"]
            top = eng["candidates"][0] if eng["candidates"] else {}
            same = (top.get("f1_mm"), top.get("f2_mm")) == (f1, f2)
            ver.append({"name": "registered beam_expander engine selects the same pair", "engine_pair":
                        [top.get("f1_mm"), top.get("f2_mm")], "pass": same})
        rayleigh = math.pi * w0 ** 2 / lam
        res["calculated"] = {"f1_mm": [f1, "mm"], "f2_mm": [f2, "mm"], "lens_spacing_mm": [d, "mm"],
                             "magnification": [abs(f2 / f1), ""], "output_diameter_mm": [sel["output_diameter_mm"],
                                                                                          "mm"],
                             "beam_diameter_at_L2_mm": [sel["beam_diameter_at_L2_mm"], "mm"],
                             "output_waist_mm": [sel["verification"]["output_waist_mm"], "mm"],
                             "input_rayleigh_range_mm": [rayleigh, "mm"]}
    return _finish(res)


# ------------------------------------------------------------------ scanning microscope helpers
RELAY_FOCALS = (40.0, 50.0, 60.0, 75.0, 100.0, 125.0, 150.0, 200.0, 250.0, 300.0)


def _ca(f: float) -> float:
    return 22.0 if f < 150 else 45.0


def _independent_relay(m, sel: dict) -> list[dict]:
    """Closed-form first-order quantities and a paraxial chief-ray trace, written independently of analyse()."""
    f_obj = m.tube_reference_mm / m.objective_magnification
    dba = 2 * m.objective_NA * f_obj
    M = m.tube_lens_f_mm / m.scan_lens_f_mm
    th = math.radians(m.scan_half_angle_deg)
    fill = m.beam_diameter_galvo_mm * M / dba
    # paraxial chief ray from the scanner pivot: f_s, lens f_s, f_s + f_t, lens f_t, f_t -> pupil
    sys_ = px.compose(px.space(m.scan_lens_f_mm), px.thin_lens(m.scan_lens_f_mm),
                      px.space(m.scan_lens_f_mm + m.tube_lens_f_mm), px.thin_lens(m.tube_lens_f_mm),
                      px.space(m.tube_lens_f_mm))
    y, u = px.apply(sys_, (0.0, th))
    fov_parax_um = 2 * f_obj * abs(u) * 1e3
    fov_tan_um = 2 * f_obj * math.tan(math.atan(math.tan(th) / M)) * 1e3
    walk = M * (m.galvo_separation_mm / 2) * math.tan(th) * math.sqrt(2) / dba * 100
    return [
        {"name": "pupil fill: closed form vs engine", "independent": fill, "engine": sel["pupil_fill"],
         "rel_diff": _rel(sel["pupil_fill"], fill), "pass": _rel(sel["pupil_fill"], fill) < 1e-9},
        {"name": "pupil walk %: closed form vs engine", "independent": walk, "engine": sel["pupil_walk_pct"],
         "rel_diff": _rel(sel["pupil_walk_pct"], walk) if walk else 0.0,
         "pass": (_rel(sel["pupil_walk_pct"], walk) < 1e-9) if walk else sel["pupil_walk_pct"] == 0},
        {"name": "scan field: paraxial chief-ray trace vs engine (tangent model)", "independent": fov_parax_um,
         "engine": sel["fov_full_um"], "rel_diff": _rel(sel["fov_full_um"], fov_parax_um),
         "pass": _rel(sel["fov_full_um"], fov_parax_um) < 0.01 and _rel(sel["fov_full_um"], fov_tan_um) < 1e-9},
        {"name": "chief ray crosses the axis at the pupil (telecentric relay)", "height_mm": y,
         "pass": abs(y) < 1e-9},
    ]


def _relay_search(base, v: dict, budget: int, fill_range=None):
    from ..microscope.scanning import check
    rows, n = [], 0
    pairs = [(fs, ft) for fs in RELAY_FOCALS for ft in RELAY_FOCALS if ft > fs]
    for fs, ft in pairs[:budget]:
        m = replace(base, scan_lens_f_mm=fs, tube_lens_f_mm=ft, scan_lens_ca_mm=_ca(fs), tube_lens_ca_mm=_ca(ft))
        r = check(m, v.get("min_transmission"), v.get("max_walk_pct"), v.get("min_fov_um"), fill_range)
        n += 1
        rows.append({"scan_lens_f_mm": fs, "tube_lens_f_mm": ft, "relay_magnification": ft / fs,
                     "transmission": r["transmission"]["total_worst_corner"], "pupil_walk_pct": r["pupil_walk_pct"],
                     "fov_full_um": r["fov_full_um"], "pupil_fill": r["pupil_fill"], "pass": r["pass"],
                     "failed": [c["name"] for c in r["checks"] if not c["pass"]], "_checks": r["checks"]})
    return rows, n, len(pairs) <= budget


def _relay_result(base, v: dict, budget: int, fill_range, engine_name: str, rank_note: str) -> dict:
    rows, n, exhaustive = _relay_search(base, v, budget, fill_range)
    feas = [r for r in rows if r["pass"]]
    # ranking: feasible first; then transmission (desc), then pupil walk (asc), then field (desc)
    rows.sort(key=lambda r: (not r["pass"], -round(r["transmission"], 12), r["pupil_walk_pct"], -r["fov_full_um"]))
    pareto = [r for r in feas if not any(o["transmission"] >= r["transmission"] and o["fov_full_um"] >= r["fov_full_um"]
                                         and (o["transmission"], o["fov_full_um"]) != (r["transmission"],
                                                                                       r["fov_full_um"])
                                         for o in feas)]
    sel = rows[0] if rows and rows[0]["pass"] else None
    res = {"engine": engine_name, "origin": "public-core", "method": "enumerate scan/tube pairs of the synthetic "
           "relay lens list, first-order relay model with Gaussian aperture transmission; " + rank_note,
           "evaluations": n, "budget": budget, "exhaustive": exhaustive,
           "status": "feasible" if feas else ("infeasible" if exhaustive else "no_feasible_within_budget"),
           "reasons": [], "selected": None, "checks": [], "verification": {"checks": []}, "calculated": {},
           "pareto_count": len(pareto),
           "validity": ["first-order thin-lens 4f scan relay", "independent-aperture Gaussian transmission estimate",
                        "relay lenses from a synthetic reference list (22 mm or 45 mm clear-aperture diameter)",
                        "no aberrations or coating losses"],
           "references": ["Negrean and Mansvelder, Biomed. Opt. Express 5, 1588 (2014)"]}
    res["candidates"] = [{"rank": i + 1, **{k: r[k] for k in r if k != "_checks"}} for i, r in enumerate(rows[:TOP])]
    best = rows[0] if rows else None
    if best is not None:
        lim_origin = {"min_transmission": "requirement", "max_walk_pct": "requirement", "min_fov_um": "requirement"}
        for c in best["_checks"]:
            origin = "assumption" if c["name"] == "pupil_fill" else lim_origin.get(c["name"], "requirement")
            res["checks"].append({"name": c["name"], "value": c["value"], "limit": c["limit"], "pass": c["pass"],
                                  "limit_origin": origin, "unit": {"pupil_walk_pct": "%", "fov_full_um": "um"}
                                  .get(c["name"], "")})
    if not feas and rows:
        fails = {}
        for r in rows:
            for f in r["failed"]:
                fails[f] = fails.get(f, 0) + 1
        res["reasons"].append(f"none of the {n} evaluated relay pairs meets every constraint; failures per "
                              f"constraint: {fails}")
        for name in ("transmission", "pupil_walk_pct", "fov_full_um", "pupil_fill"):
            vals = [r[name] for r in rows]
            res["reasons"].append(f"achievable {name} range over the search: {min(vals):.4g} to {max(vals):.4g}")
    if sel is not None:
        m = replace(base, scan_lens_f_mm=sel["scan_lens_f_mm"], tube_lens_f_mm=sel["tube_lens_f_mm"],
                    scan_lens_ca_mm=_ca(sel["scan_lens_f_mm"]), tube_lens_ca_mm=_ca(sel["tube_lens_f_mm"]))
        res["verification"]["checks"] += _independent_relay(m, sel)
        res["selected"] = {k: sel[k] for k in sel if k != "_checks"}
        res["calculated"] = {"scan_lens_f_mm": [sel["scan_lens_f_mm"], "mm"],
                             "tube_lens_f_mm": [sel["tube_lens_f_mm"], "mm"],
                             "relay_magnification": [sel["relay_magnification"], ""],
                             "pupil_fill": [sel["pupil_fill"], ""], "fov_full_um": [sel["fov_full_um"], "um"],
                             "pupil_walk_pct": [sel["pupil_walk_pct"], "%"],
                             "transmission_worst_corner": [sel["transmission"], ""]}
    return res


def _scope(v: dict, wavelength_nm: float = 1300.0, n: float = 1.333):
    from ..microscope.scanning import ScanMicroscope
    return ScanMicroscope(wavelength_nm=wavelength_nm, objective_NA=v["objective_NA"],
                          objective_magnification=v["objective_magnification"],
                          tube_reference_mm=v["tube_reference_mm"], n_medium=n,
                          beam_diameter_galvo_mm=v["beam_diameter_galvo_mm"],
                          scan_half_angle_deg=v["scan_half_angle_deg"], galvo_separation_mm=v["galvo_separation_mm"])


def relay_optimization(v: dict, budget: int, reg: Registry) -> dict:
    res = _relay_result(_scope(v), v, budget, (v["fill_min"], v["fill_max"]), "relay_search",
                        "ranked by transmission, then pupil walk, then field")
    return _finish(res)


def three_photon_microscope(v: dict, budget: int, reg: Registry) -> dict:
    n = IMMERSION_N[v["immersion"]]
    fill_range = (v["fill_min"], v["fill_max"])
    res = _relay_result(_scope(v, v["wavelength_nm"], n), v, max(budget - 2, 1), fill_range, "relay_search",
                        "ranked by transmission, then pupil walk, then field")
    res["engine"] = "vector_focus + relay_search"
    res["method"] = ("vectorial Richards-Wolf focus of the selected pupil fill (1P/2P/3P widths) and " + res["method"])
    res["validity"] += ["ideal aplanatic objective, homogeneous immersion medium",
                        f"immersion index {n:g} (literature value; dispersion at {v['wavelength_nm']:g} nm not "
                        "modelled)"]
    res["references"] += ["Richards and Wolf, Proc. R. Soc. A 253, 358 (1959)",
                          "Horton et al., Nat. Photonics 7, 205 (2013)"]
    sel = res["selected"]
    fill = sel["pupil_fill"] if sel else 1.0
    quad = 48
    focus = execute(reg, "vector_focus", {"wavelength_nm": v["wavelength_nm"], "NA": v["objective_NA"],
                                          "n_medium": n, "pupil_fill": fill, "polarization": v["polarization"],
                                          "orders": [1, 2, 3], "quadrature": quad})["outputs"]
    res["evaluations"] += 1
    res["focus"] = focus
    p3, p1 = focus["3P"], focus["1P"]
    widths = {"psf_3P_fwhm_lateral_um": p3["fwhm_x_um"], "psf_3P_fwhm_axial_um": p3["fwhm_z_um"],
              "psf_1P_fwhm_lateral_um": p1["fwhm_x_um"]}
    central = None not in (*widths.values(), p1["fwhm_z_um"])
    res["calculated"].update({**{k: [w, "um"] for k, w in widths.items() if w is not None},
                              "immersion_index": [n, ""],
                              "pupil_fill_used_for_psf": [fill, ""]})
    if not central:
        res["reasons"].append("the focus has no central maximum for this polarization and aperture, so its widths are "
                              "not defined")
        res["verification"]["checks"].append({"name": "focus has a central maximum", "pass": False})
    elif sel is not None:
        chk = execute(reg, "vector_focus", {"wavelength_nm": v["wavelength_nm"], "NA": v["objective_NA"],
                                            "n_medium": n, "pupil_fill": fill, "polarization": v["polarization"],
                                            "orders": [3], "quadrature": 32})["outputs"]
        res["evaluations"] += 1
        ref = focus["uniform_scalar_reference"]
        ver = res["verification"]["checks"]
        ver.append({"name": "3P lateral FWHM converged (quadrature 48 vs 32)", "q48": p3["fwhm_x_um"],
                    "q32": chk["3P"]["fwhm_x_um"], "rel_diff": _rel(p3["fwhm_x_um"], chk["3P"]["fwhm_x_um"]),
                    "pass": _rel(p3["fwhm_x_um"], chk["3P"]["fwhm_x_um"]) < 0.02})
        ver.append({"name": "3P PSF narrower than 1P PSF (lateral and axial)", "pass":
                    p3["fwhm_x_um"] < p1["fwhm_x_um"] and p3["fwhm_z_um"] < p1["fwhm_z_um"]})
        ratio = p1["fwhm_x_um"] / ref["fwhm_lateral_um"]
        ver.append({"name": "1P lateral FWHM within 0.8-1.6 x scalar uniform-pupil reference 0.514 lambda/NA",
                    "ratio": ratio, "pass": 0.8 < ratio < 1.6})
    return _finish(res)


# ------------------------------------------------------------------ lens cell
def _raster_volume(profile: list, n: int = 600) -> float:
    """Volume of revolution of a closed (r, z) polygon by midpoint rasterisation (even-odd rule)."""
    P = np.asarray(profile, float)
    r0, r1, z0, z1 = P[:, 0].min(), P[:, 0].max(), P[:, 1].min(), P[:, 1].max()
    dr, dz = (r1 - r0) / n, (z1 - z0) / n
    R, Z = np.meshgrid(r0 + (np.arange(n) + 0.5) * dr, z0 + (np.arange(n) + 0.5) * dz)
    inside = np.zeros_like(R, bool)
    for (ra, za), (rb, zb) in zip(P, np.roll(P, -1, axis=0)):
        cross = (za > Z) != (zb > Z)
        with np.errstate(divide="ignore", invalid="ignore"):
            rx = ra + (Z - za) * (rb - ra) / (zb - za)
        inside ^= cross & (R < rx)
    return float(np.sum(2 * math.pi * R[inside]) * dr * dz)


def lens_cell(v: dict, budget: int, reg: Registry) -> dict:
    from optomechanicaldesigner.lenscell import LensCell, cadquery_available
    inp = {"lens_diameter_mm": v["lens_diameter_mm"], "lens_edge_thickness_mm": v["lens_edge_thickness_mm"],
           "wall_mm": v["wall_mm"], "seat_lip_mm": v["seat_lip_mm"]}
    out = execute(reg, "lens_cell", inp)["outputs"]
    cell = LensCell(lens_diameter_mm=v["lens_diameter_mm"], lens_edge_thickness_mm=v["lens_edge_thickness_mm"],
                    wall_mm=v["wall_mm"], seat_lip_mm=v["seat_lip_mm"], radial_clearance_mm=v["radial_clearance_mm"],
                    density_g_cm3=DENSITY[v["material"]])
    from optomechanicaldesigner.lenscell import summary
    s = summary(cell)          # with clearance and material (engine wrapper exposes a subset of parameters)
    res = {"engine": "lens_cell", "origin": reg.get("lens_cell").origin,
           "method": "parametric solid of revolution (Pappus volume), single candidate", "evaluations": 1,
           "budget": budget, "exhaustive": True, "status": "feasible" if s["valid"] else "infeasible",
           "reasons": list(s["errors"]), "checks": [], "verification": {"checks": []},
           "validity": ["solid of revolution; retaining-ring thread modelled as a plain counterbore",
                        "no stress, thermal or deformation analysis"],
           "references": ["Yoder, Opto-Mechanical Systems Design, 4th ed., CRC Press (2015)"],
           "cad_export": "STEP export available through opticalagent.cad.lenscell.export_step" if cadquery_available()
           else "STEP export not run: CadQuery is not installed (optional dependency)"}
    res["candidates"] = [{"rank": 1, "bore_diameter_mm": s["bore_diameter_mm"],
                          "clear_aperture_diameter_mm": s["clear_aperture_diameter_mm"],
                          "outer_diameter_mm": s["outer_diameter_mm"], "length_mm": s["length_mm"],
                          "mass_g": s["mass_g"], "valid": s["valid"]}]
    res["selected"] = res["candidates"][0] if s["valid"] else None
    wall_eff = cell.wall_mm - cell.ring_thread_depth_mm
    res["checks"].append(_check("wall_under_thread_mm", wall_eff, ">=", cell.min_wall_mm, "mm", "engine default"))
    if v.get("min_clear_aperture_mm") is not None:
        res["checks"].append(_check("clear_aperture_diameter_mm", s["clear_aperture_diameter_mm"], ">=",
                                    v["min_clear_aperture_mm"], "mm"))
    if v.get("max_outer_diameter_mm") is not None:
        res["checks"].append(_check("outer_diameter_mm", s["outer_diameter_mm"], "<=", v["max_outer_diameter_mm"],
                                    "mm"))
    if not all(c["pass"] for c in res["checks"]):
        res["status"] = "infeasible"
        res["reasons"] += [f"{c['name']} = {c['value']:.4g} {c['unit']} fails {c['limit']}" for c in res["checks"]
                           if not c["pass"]]
    vr = _raster_volume(s["profile_rz_mm"])
    od = v["lens_diameter_mm"] + 2 * (v["radial_clearance_mm"] + v["wall_mm"])
    ver = res["verification"]["checks"]
    ver.append({"name": "volume: Pappus (analytic) vs raster integration", "analytic_mm3": s["volume_mm3"],
                "raster_mm3": vr, "rel_diff": _rel(vr, s["volume_mm3"]), "pass": _rel(vr, s["volume_mm3"]) < 0.01})
    ver.append({"name": "outer diameter = lens + 2 (clearance + wall)", "independent": od,
                "engine": s["outer_diameter_mm"], "pass": _rel(s["outer_diameter_mm"], od) < 1e-12})
    ver.append({"name": "engine wrapper and direct model agree (default clearance, aluminium)",
                "pass": (v["radial_clearance_mm"] != 0.05 or v["material"] != "aluminium")
                or _rel(out["volume_mm3"], s["volume_mm3"]) < 1e-12})
    res["calculated"] = {"bore_diameter_mm": [s["bore_diameter_mm"], "mm"],
                         "clear_aperture_diameter_mm": [s["clear_aperture_diameter_mm"], "mm"],
                         "outer_diameter_mm": [s["outer_diameter_mm"], "mm"], "length_mm": [s["length_mm"], "mm"],
                         "volume_mm3": [s["volume_mm3"], "mm3"], "mass_g": [s["mass_g"], "g"]}
    res["profile_rz_mm"] = s["profile_rz_mm"]
    return _finish(res)


# ------------------------------------------------------------------ assembly yield
def evaluations_needed(task: str, v: dict) -> int | None:
    if task == "assembly_yield":
        return 2 * int(v["samples"]) + 9
    return None


def assembly_yield(v: dict, budget: int, reg: Registry) -> dict:
    need = evaluations_needed("assembly_yield", v)
    if need > budget:
        raise BudgetError(f"{int(v['samples'])} samples plus an independent second-seed run and sensitivities need "
                          f"{need} model evaluations; the budget is {budget}. Raise the budget or reduce the sample "
                          "count explicitly; the requested sample count is not reduced automatically.")
    base_in = {"samples": int(v["samples"]), "focal_tolerance_rel": v["focal_tolerance_rel"],
               "beam_tolerance_mm": v["beam_tolerance_mm"], "separation_tolerance_mm": v["separation_tolerance_mm"],
               "min_transmission": v["min_transmission"], "max_walk_pct": v["max_walk_pct"],
               "min_fov_um": v["min_fov_um"]}
    r = execute(reg, "scan_tolerance", {**base_in, "seed": int(v["seed"]), "keep_samples": True})["outputs"]
    r2 = execute(reg, "scan_tolerance", {**base_in, "seed": int(v["seed"]) + 1000003})["outputs"]
    lims = r["limits"]
    # independent pass/fail recomputation from the stored per-sample metrics
    ok = np.ones(r["samples"], bool)
    for k, (lo, hi) in lims.items():
        x = np.asarray(r["sample_metrics"][k])
        if lo is not None:
            ok &= x >= lo
        if hi is not None:
            ok &= x <= hi
    y1, y2, n = r["yield"], r2["yield"], r["samples"]
    se = math.sqrt(max(y1 * (1 - y1), 1e-12) / n + max(y2 * (1 - y2), 1e-12) / n)
    res = {"engine": "scan_tolerance", "origin": reg.get("scan_tolerance").origin,
           "method": "Monte Carlo over normally distributed tolerances (tolerance = 3 sigma) of the reference scan "
                     "microscope, yield with Wilson 95 % interval",
           "evaluations": need, "budget": budget, "exhaustive": True, "status": "feasible", "reasons": [],
           "checks": [], "verification": {"checks": []},
           "validity": ["first-order reference scan microscope (synthetic reference parameters)",
                        "tolerances are user inputs or editable assumptions, independent and normally distributed",
                        "no compensators"],
           "references": ["Wilson, J. Am. Stat. Assoc. 22, 209 (1927)"]}
    res["candidates"] = [{"rank": 1, "seed": r["seed"], "samples": n, "passed": r["passed"], "yield": y1,
                          "wilson95_low": r["wilson95"][0], "wilson95_high": r["wilson95"][1]},
                         {"rank": 2, "seed": r2["seed"], "samples": n, "passed": r2["passed"], "yield": y2,
                          "wilson95_low": r2["wilson95"][0], "wilson95_high": r2["wilson95"][1]}]
    res["selected"] = res["candidates"][0]
    res["failure_counts"] = r["failure_counts"]
    res["sensitivity_top"] = r["sensitivity_top"]
    res["limits"] = lims
    if v.get("min_yield") is not None:
        c = _check("yield", y1, ">=", v["min_yield"])
        c["wilson95"] = r["wilson95"]
        res["checks"].append(c)
        if not c["pass"]:
            res["status"] = "requirements_not_met"
            res["reasons"].append(f"estimated yield {100 * y1:.2f} % (Wilson 95 % {100 * r['wilson95'][0]:.2f} to "
                                  f"{100 * r['wilson95'][1]:.2f} %) is below the required {100 * v['min_yield']:.1f} %;"
                                  f" dominant failures: {r['failure_counts']}")
    ver = res["verification"]["checks"]
    ver.append({"name": "yield recomputed from stored per-sample metrics and limits", "recomputed_passed":
                int(ok.sum()), "engine_passed": r["passed"], "pass": int(ok.sum()) == r["passed"]})
    ver.append({"name": "engine recompute_yield consistent", "pass": bool(r["recomputed"]["matches_stored"])})
    ver.append({"name": "independent second seed agrees within 4.5 standard errors", "yield_seed_a": y1,
                "yield_seed_b": y2, "z": abs(y1 - y2) / se, "pass": abs(y1 - y2) / se < 4.5})
    res["calculated"] = {"yield": [y1, ""], "yield_wilson95_low": [r["wilson95"][0], ""],
                         "yield_wilson95_high": [r["wilson95"][1], ""], "passed": [r["passed"], ""],
                         "samples": [n, ""]}
    return _finish(res)


TOOLS = {"beam_expander": beam_expander, "three_photon_microscope": three_photon_microscope,
         "relay_optimization": relay_optimization, "lens_cell": lens_cell, "assembly_yield": assembly_yield}


def run_tool(task: str, values: dict, budget: int, reg: Registry | None = None) -> dict:
    reg = reg or default_registry(load_extensions=False)
    return TOOLS[task](values, budget, reg)
