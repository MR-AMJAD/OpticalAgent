"""Calculation modules behind the application pages.

Each module declares its input fields once (unit, default, range, title).  The browser builds its forms from the same
declaration, and the server validates every request against it, so an input can never reach an engine unchecked.
``compute(module, inputs)`` returns the numbers shown on the page together with an input digest and a result digest.
"""
from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass, replace

import numpy as np

from optomechanicaldesigner import assembly as asm
from opticalagent_core.digest import digest
from threephotonsim import vectorial as vf
from ..microscope import scanning as sc
from opticalagent_core import gaussian as g
from opticalagent_core import paraxial as px
from ..optics import system as sy
from ..optics.raytrace import Surface
from wavefrontlab import slm
from optomechanicaldesigner import montecarlo as mc
from wavefrontlab import aberrations as ab
from wavefrontlab import ao
from opticalagent_core.zernike import NAMES, phase_map, rms, unit_disk_grid


class ViewError(ValueError):
    """Invalid or impossible input; ``fields`` maps field names to messages."""

    def __init__(self, message: str, fields: dict | None = None):
        super().__init__(message)
        self.fields = fields or {}


@dataclass(frozen=True)
class Field:
    name: str
    title: str
    unit: str
    default: object
    lo: float | None = None
    hi: float | None = None
    kind: str = "number"            # number | integer | choice | text
    choices: tuple = ()
    group: str = "Inputs"
    note: str = ""


@dataclass(frozen=True)
class Table:
    name: str
    title: str
    columns: tuple
    default: tuple
    min_rows: int = 1
    max_rows: int = 16


@dataclass(frozen=True)
class Module:
    name: str
    title: str
    fields: tuple
    run: object
    tables: tuple = ()
    engine: str = ""
    validity: tuple = ()
    references: tuple = ()


F = Field


def _check(f: Field, v, where: str = ""):
    label = f"{where}{f.title}"
    if f.kind == "choice":
        if v not in f.choices:
            raise ValueError(f"{label} must be one of {', '.join(map(str, f.choices))}")
        return v
    if f.kind == "text":
        return str(v)[:60]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{label} must be a number")
    if f.kind == "integer":
        if int(v) != v:
            raise ValueError(f"{label} must be a whole number")
        v = int(v)
    if (f.lo is not None and v < f.lo) or (f.hi is not None and v > f.hi):
        raise ValueError(f"{label} must be between {f.lo:g} and {f.hi:g} {f.unit}".rstrip())
    return v


def resolve(mod: Module, raw: dict) -> dict:
    """Defaults filled in, every value checked.  Unknown names are refused."""
    known = {f.name for f in mod.fields} | {t.name for t in mod.tables}
    errs = {k: "unknown input" for k in raw if k not in known}
    out = {}
    for f in mod.fields:
        try:
            out[f.name] = _check(f, raw.get(f.name, f.default))
        except ValueError as e:
            errs[f.name] = str(e)
    for t in mod.tables:
        rows = raw.get(t.name, [dict(r) for r in t.default])
        if not isinstance(rows, (list, tuple)) or not t.min_rows <= len(rows) <= t.max_rows:
            errs[t.name] = f"{t.title} needs {t.min_rows} to {t.max_rows} rows"
            continue
        clean = []
        for i, r in enumerate(rows):
            row = {}
            for f in t.columns:
                try:
                    row[f.name] = _check(f, r.get(f.name, f.default) if isinstance(r, dict) else None, f"row {i + 1}: ")
                except ValueError as e:
                    errs[f"{t.name}.{i}.{f.name}"] = str(e)
            clean.append(row)
        out[t.name] = clean
    if errs:
        raise ViewError("; ".join(errs.values()), errs)
    return out


def finite(obj):
    """JSON-safe copy: numpy to lists, non-finite numbers to None."""
    if isinstance(obj, np.ndarray):
        return finite(obj.tolist())
    if isinstance(obj, (np.floating, np.integer, np.bool_)):
        return finite(obj.item())
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): finite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [finite(v) for v in obj]
    return obj


def _sig(a, digits: int = 5):
    """Round an array to a number of significant digits (display data only; metrics keep full precision)."""
    a = np.asarray(a, float)
    with np.errstate(divide="ignore", invalid="ignore"):
        e = np.where(a == 0, 0, np.floor(np.log10(np.abs(np.where(a == 0, 1, a)))))
    p = 10.0 ** (digits - 1 - e)
    return np.round(a * p) / p


# ================================================================= lens system
def surfaces_of(x: dict) -> list:
    return [Surface(math.inf if r["radius_mm"] == 0 else r["radius_mm"], r["n_after"], r["thickness_mm"],
                    r["semi_aperture_mm"]) for r in x["surfaces"]]


def run_system(x: dict) -> dict:
    s = surfaces_of(x)
    stop = x["stop_surface"] - 1
    if stop >= len(s):
        raise ViewError("the stop surface number is larger than the number of surfaces", {"stop_surface": "too large"})
    if x["focus_mode"] != "as entered":
        if x["focus_mode"] == "paraxial focus":
            d = sy.paraxial_bfl(s)
        else:
            sr = sy.stop_radius_for(s, stop, x["epd_mm"])
            d = sy.best_focus(s, stop, sr, [math.radians(v * x["field_deg"]) for v in ((0, 0.7, 1) if x["field_deg"]
                                                                                       else (0,))])
        if not (math.isfinite(d) and d > 0):
            raise ViewError("this system has no real focus behind the last surface; use 'as entered'",
                            {"focus_mode": "no real focus"})
        s = sy.with_image_distance(s, d)
    return sy.analyse(s, stop, x["wavelength_nm"], x["epd_mm"], x["field_deg"], x["beam_diameter_mm"], x["rays"])


_SURF = (F("radius_mm", "radius", "mm", 0.0, -1e5, 1e5, note="0 = plane"),
         F("thickness_mm", "thickness", "mm", 5.0, 0.0, 5000), F("n_after", "index after", "", 1.0, 1.0, 4.0),
         F("semi_aperture_mm", "semi-aperture", "mm", 12.0, 0.1, 500))


def _s(*rows):
    return tuple(dict(zip(("radius_mm", "thickness_mm", "n_after", "semi_aperture_mm"), r)) for r in rows)


TRIPLET = _s((20.76, 3.2, 1.69, 9.8), (254.93, 7.95, 1.0, 9.4), (-28.82, 1.2, 1.65, 5.0), (18.04, 6.14, 1.0, 4.6),
             (60.71, 3.0, 1.69, 8.0), (-24.35, 37.1, 1.0, 8.2))
SYSTEM_PRESETS = {
    "Synthetic camera triplet, 50 mm f/5": {"wavelength_nm": 587.6, "epd_mm": 10.0, "field_deg": 16.0, "stop_surface": 4,
                                            "beam_diameter_mm": 8.0, "surfaces": TRIPLET},
    "Biconvex singlet, 100 mm": {"wavelength_nm": 587.6, "epd_mm": 12.0, "field_deg": 3.0, "stop_surface": 1,
                                 "beam_diameter_mm": 8.0,
                                 "surfaces": _s((103.3, 4.0, 1.52, 12.7), (-103.3, 98.0, 1.0, 12.7))},
    "Two plano-convex lenses, 50 mm": {"wavelength_nm": 1030.0, "epd_mm": 10.0, "field_deg": 2.0, "stop_surface": 1,
                                       "beam_diameter_mm": 6.0,
                                       "surfaces": _s((51.0, 4.0, 1.51, 12.7), (0.0, 2.0, 1.0, 12.7),
                                                      (51.0, 4.0, 1.51, 12.7), (0.0, 46.0, 1.0, 12.7))},
}


# ================================================================= beam propagation
def run_beam(x: dict) -> dict:
    lam, m2 = g.nm_to_mm(x["wavelength_nm"]), x["m2"]
    w_in = x["input_diameter_mm"] / 2
    q0 = g.propagate(g.q_at_waist(w_in, lam, m2), x["waist_offset_mm"] - x["lead_mm"])
    lenses = x["lenses"]

    def chain(gaps):
        """q after the last lens and its list of (z, w) samples."""
        q, z, env, at = q0, -x["lead_mm"], [], []

        def free(d, n=60):
            nonlocal q, z
            env.extend([z + d * i / n, g.radius(g.propagate(q, d * i / n), lam, m2)] for i in range(n + 1))
            q, z = g.propagate(q, d), z + d
        free(x["lead_mm"])
        for i, r in enumerate(lenses):
            w = g.radius(q, lam, m2)
            at.append({"z": z, "w": w})
            q = g.lens(q, r["f_mm"])
            free(gaps[i] if i < len(lenses) - 1 else x["tail_mm"])
        return env, at, q
    gaps = [r["gap_after_mm"] for r in lenses]
    env, at, q_end = chain(gaps)
    q_last = g.propagate(q_end, -x["tail_mm"])
    out_d = 2 * g.radius(q_last, lam, m2)
    wst = g.waist(q_last, lam, m2)
    rows = []
    for r, a in zip(lenses, at):
        rows.append({"z_mm": a["z"], "f_mm": r["f_mm"], "clear_aperture_mm": r["clear_aperture_mm"],
                     "beam_diameter_mm": 2 * a["w"], "aperture_ratio": r["clear_aperture_mm"] / (2 * a["w"]),
                     "clip_loss": g.clipping_loss(a["w"], r["clear_aperture_mm"] / 2)})
    # independent route: one composed ABCD matrix applied to the input beam
    els = [px.space(x["lead_mm"])]
    for i, r in enumerate(lenses):
        els += [px.thin_lens(r["f_mm"]), px.space(gaps[i] if i < len(lenses) - 1 else x["tail_mm"])]
    (A, B), (C, D) = m = px.compose(*els)
    qi = (A * q0 + B) / (C * q0 + D)
    w_abcd = math.sqrt(-lam * m2 / (math.pi * (1 / qi).imag))
    w_end = env[-1][1]
    div = lam * m2 / (math.pi * wst.w0_mm)
    sweep = None
    if len(lenses) > 1:
        ds = [gaps[0] * f for f in np.linspace(-0.02, 0.02, 41)]
        dia, dv = [], []
        for d in ds:
            _, _, q = chain([gaps[0] + d] + gaps[1:])
            dia.append(2 * g.radius(q, lam, m2))
            dv.append(1e3 * lam * m2 / (math.pi * g.waist(q, lam, m2).w0_mm))
        sweep = {"offset_mm": ds, "end_diameter_mm": dia, "divergence_mrad": dv}
    return {"envelope": env, "lenses": rows, "sweep": sweep,
            "metrics": {"output_diameter_mm": out_d, "magnification": out_d / x["input_diameter_mm"],
                        "target_error_pct": 100 * (out_d / x["target_diameter_mm"] - 1),
                        "end_plane_diameter_mm": 2 * w_end, "output_waist_diameter_mm": 2 * wst.w0_mm,
                        "output_waist_position_mm": rows[-1]["z_mm"] + wst.distance_mm,
                        "output_rayleigh_range_mm": wst.zr_mm, "half_divergence_mrad": 1e3 * div,
                        "input_rayleigh_range_mm": g.rayleigh_range(w_in, lam, m2),
                        "largest_clip_loss": max(r["clip_loss"] for r in rows),
                        "afocal_C_per_mm": m[1][0]},
            "checks": [{"name": "output diameter within 2 % of the target", "value": out_d, "unit": "mm",
                        "limit": f"{x['target_diameter_mm']:g} mm +/- 2 %",
                        "pass": abs(out_d / x["target_diameter_mm"] - 1) <= 0.02},
                       {"name": "largest clipping loss", "value": max(r["clip_loss"] for r in rows), "unit": "",
                        "limit": "<= 1e-3", "pass": max(r["clip_loss"] for r in rows) <= 1e-3}],
            "verification": [{"name": "end-plane radius: step-by-step q vs composed ABCD matrix", "engine": w_end,
                              "independent": w_abcd, "pass": abs(w_end / w_abcd - 1) < 1e-9}]}


# ================================================================= focal field
ZERNIKE = tuple(F(f"z{j}", f"Z{j} {NAMES[j]}", "rad RMS", 0.0, -6.0, 6.0, group="Aberrations (Noll, radians RMS)")
                for j in range(4, 12))


def _coeffs(x: dict) -> dict:
    return {j: x[f"z{j}"] for j in range(4, 12) if x[f"z{j}"]}


def _pupil(x: dict, nq: int, aberrated: bool = True) -> vf.Pupil:
    if x["NA"] >= x["n_medium"]:
        raise ViewError(f"NA {x['NA']:g} must be below the medium index {x['n_medium']:g}",
                        {"NA": "must be below the medium index"})
    c = _coeffs(x) if aberrated else {}
    return vf.Pupil(x["NA"], x["n_medium"], x["wavelength_nm"], fill=x["fill"] if x["illumination"] == "gaussian" else 0,
                    polarization=x["polarization"], phase=(lambda r, p: phase_map(c, r, p)) if c else None,
                    nr=nq, nphi=nq)


def _sampling(p, lateral: float, axial: float) -> dict | None:
    """Node counts and numerical error of the map corners, as estimated by ThreePhotonSim 0.9.1 or later; None for 0.9.0, which has no estimate."""
    if not hasattr(vf, "sampling_for"):
        return None
    r = vf.sampling_for(p, [lateral * math.sqrt(2), lateral], 0.0, [0.0, axial]).as_dict()
    return finite(r)


def run_psf(x: dict) -> dict:
    c = _coeffs(x)
    nq = 40 if rms(c) < 2 else 56
    p = _pupil(x, nq)
    lam = x["wavelength_nm"] * 1e-3
    lat = x["lateral_half_um"] or 1.6 * lam / x["NA"]
    ax = x["axial_half_um"] or min(4.2 * x["n_medium"] * lam / x["NA"] ** 2, 400.0)
    n = x["grid"]
    planes, peak = {}, 0.0
    comps = None
    for pl in ("xy", "xz", "yz"):
        a, b, I, cc = vf.psf_plane(p, pl, lat, n, 0.0, ax)
        planes[pl] = (a, b, I)
        peak = max(peak, float(I.max()))
        if pl == "xy":
            tot = float(I.sum())
            comps = {k: float(v.sum()) / tot for k, v in cc.items()}
    m = 161
    s, z = np.linspace(-lat, lat, m), np.linspace(-ax, ax, m)
    prof = {"x": (s, vf.intensity(vf.field(p, s, 0, 0))), "y": (s, vf.intensity(vf.field(p, 0, s, 0))),
            "z": (z, vf.intensity(vf.field(p, 0, 0, z)))}
    widths = {}
    for o in (1, 2, 3):
        widths[f"{o}P"] = {f"fwhm_{k}_um": vf.central_width(co, v, o, peak) for k, (co, v) in prof.items()}
    centre = float(vf.intensity(vf.field(p, 0.0, 0.0, 0.0))[0])
    ideal = _pupil(x, nq, False)
    hollow = x["polarization"] == "azimuthal"
    if hollow:                 # zero on axis: compare the brightest points of the focal plane
        ref = float(vf.psf_plane(ideal, "xy", lat, n)[2].max())
        strehl = float(planes["xy"][2].max()) / ref
    else:
        strehl = centre / float(vf.intensity(vf.field(ideal, 0.0, 0.0, 0.0))[0])
    accuracy = _sampling(p, lat, ax)
    fine = _pupil(x, 2 * nq)
    chk = vf.intensity(vf.field(fine, s[::16], 0, 0)), vf.intensity(vf.field(fine, 0, 0, z[::16]))
    conv = max(float(np.max(np.abs(chk[0] - prof["x"][1][::16]))), float(np.max(np.abs(chk[1] - prof["z"][1][::16])))) / peak
    rho, th, mask = unit_disk_grid(65)
    amp = np.where(mask, vf._amplitude(p, rho) ** 2, np.nan)
    ph = np.where(mask, phase_map(c, rho, th), np.nan)
    ref = vf.paraxial_reference(x["NA"], x["wavelength_nm"], x["n_medium"])
    return {"planes": {k: {"a": _sig(a), "b": _sig(b), "I": _sig(I / peak, 4)} for k, (a, b, I) in planes.items()},
            "profiles": {k: {"c": _sig(co), "I": _sig(v / peak, 6)} for k, (co, v) in prof.items()},
            "widths": widths, "pupil_intensity": _sig(amp / np.nanmax(amp), 4), "wavefront_rad": _sig(ph, 4),
            "components": comps, "coefficients": c,
            "metrics": {"peak_intensity": peak, "strehl_1P": strehl, "signal_ratio_2P": strehl ** 2,
                        "signal_ratio_3P": strehl ** 3, "wavefront_rms_rad": rms(c), "marechal_strehl": ab.marechal_strehl(c),
                        "wavefront_rms_waves": rms(c) / (2 * math.pi),
                        "uniform_scalar_fwhm_lateral_um": ref["fwhm_lateral_um"],
                        "uniform_scalar_fwhm_axial_um": ref["fwhm_axial_um"], "quadrature_change": conv,
                        "axial_component_fraction": comps["z"]},
            "verification": [{"name": "field quadrature: largest change with doubled node counts, relative to the peak",
                              "engine": conv, "independent": 0.0, "pass": conv < 1e-3}], "sampling": accuracy}


# ================================================================= microscope
OBJECTIVES = {
    "Synthetic 25x / 0.95 water": (0.95, 25.0, 210.0, 1.333), "Synthetic 15x / 0.70 water": (0.70, 15.0, 210.0, 1.333),
    "Synthetic 40x / 0.90 water": (0.90, 40.0, 210.0, 1.333), "Synthetic 10x / 0.35 air": (0.35, 10.0, 210.0, 1.0),
    "Synthetic 60x / 1.35 oil": (1.35, 60.0, 210.0, 1.518)}      # NA, magnification, design tube lens (mm), index
SCOPE_KEYS = tuple(sc.ScanMicroscope().__dict__)
_REF = sc.ScanMicroscope()


def _scope(x: dict) -> sc.ScanMicroscope:
    m = sc.ScanMicroscope(**{k: float(x[k]) for k in SCOPE_KEYS})
    if m.objective_NA >= m.n_medium:
        raise ViewError(f"objective NA {m.objective_NA:g} must be below the immersion index {m.n_medium:g}",
                        {"objective_NA": "must be below the immersion index"})
    return m


def run_microscope(x: dict) -> dict:
    m = _scope(x)
    a = sc.check(m, x["min_transmission_pct"] / 100, x["max_walk_pct"], x["min_fov_um"], (x["fill_min"], x["fill_max"]))
    th = math.radians(m.scan_half_angle_deg)
    fs, ft, M = m.scan_lens_f_mm, m.tube_lens_f_mm, a["relay_magnification"]
    # calculated first-order layout: galvo midpoint at z = 0, pupil at 2 (fs + ft)
    zs, zt, zp = fs, 2 * fs + ft, 2 * fs + 2 * ft
    w = m.beam_diameter_galvo_mm / 2
    beams = []
    for frac in (-1, 0, 1):
        u = math.tan(th) * frac
        for off, kind in ((-w, "edge"), (0, "chief"), (w, "edge")):
            y1, y2 = off + fs * u, off + fs * u + (fs + ft) * (u - (off + fs * u) / fs)
            u3 = (u - (off + fs * u) / fs) - y2 / ft
            beams.append({"angle": frac, "kind": kind, "points": [[0, off], [zs, y1], [zt, y2], [zp, y2 + ft * u3]]})
    lam = g.nm_to_mm(m.wavelength_nm)
    env = g.envelope(g.q_at_waist(w, lam), [("space", fs), ("lens", fs), ("space", fs + ft), ("lens", ft), ("space", ft)],
                     lam, step_mm=max(1.0, zp / 200))
    # independent check of the pupil walk with ABCD matrices: a mirror displaced by half the separation
    relay = px.compose(px.space(fs), px.thin_lens(fs), px.space(fs + ft), px.thin_lens(ft), px.space(ft))
    delta = m.galvo_separation_mm / 2
    y_off = px.apply(px.compose(px.space(-delta), relay), (0.0, math.tan(th)))[0]
    walk_abcd = math.hypot(y_off, y_off)
    t_fine = sc.gaussian_in_disc(w, a["chief_ray_height_corner_mm"], m.scan_lens_ca_mm / 2, 160) \
        * sc.gaussian_in_disc(w * M, a["chief_ray_height_corner_mm"], m.tube_lens_ca_mm / 2, 160) \
        * sc.gaussian_in_disc(w * M, a["pupil_walk_mm"], a["back_aperture_diameter_mm"] / 2, 160)
    T = a["transmission"]["total_worst_corner"]

    def sweep(name, values):
        r = [sc.analyse(replace(m, **{name: float(v)})) for v in values]
        return {"x": [float(v) for v in values], "transmission_pct": [100 * q["transmission"]["total_worst_corner"] for q in r],
                "walk_pct": [q["pupil_walk_pct"] for q in r], "fov_um": [q["fov_full_um"] for q in r],
                "fill": [q["pupil_fill"] for q in r]}
    sweeps = {"scan_half_angle_deg": sweep("scan_half_angle_deg", np.linspace(0.25, 2, 15) * m.scan_half_angle_deg),
              "beam_diameter_galvo_mm": sweep("beam_diameter_galvo_mm", np.linspace(0.4, 1.8, 15) * m.beam_diameter_galvo_mm)}
    return {"analysis": a, "layout": {"beams": beams, "envelope": env, "z": {"scan_lens": zs, "tube_lens": zt, "pupil": zp,
                                                                          "intermediate": 2 * fs},
                                      "semi": {"scan_lens": m.scan_lens_ca_mm / 2, "tube_lens": m.tube_lens_ca_mm / 2,
                                               "pupil": a["back_aperture_diameter_mm"] / 2}},
            "sweeps": sweeps, "checks": a["checks"], "pass": a["pass"],
            "metrics": {"fov_full_um": a["fov_full_um"], "pupil_fill": a["pupil_fill"], "pupil_walk_pct": a["pupil_walk_pct"],
                        "transmission_pct": 100 * T, "relay_magnification": M,
                        "back_aperture_diameter_mm": a["back_aperture_diameter_mm"],
                        "beam_diameter_pupil_mm": a["beam_diameter_pupil_mm"],
                        "scan_lens_margin_mm": a["lens_margin_mm"]["scan_lens"],
                        "tube_lens_margin_mm": a["lens_margin_mm"]["tube_lens"],
                        "objective_focal_length_mm": a["objective_focal_length_mm"]},
            "verification": [{"name": "pupil walk: closed form vs ABCD ray through the relay", "engine": a["pupil_walk_mm"],
                              "independent": walk_abcd, "pass": abs(walk_abcd - a["pupil_walk_mm"]) < 1e-9},
                             {"name": "transmission: 96-node vs 160-node quadrature", "engine": T, "independent": t_fine,
                              "pass": abs(T - t_fine) < 1e-6}]}


# ================================================================= adaptive optics
def run_ao(x: dict) -> dict:
    coeffs = _coeffs(x) if x["source"] == "coefficients" else ab.random_aberration(x["rms_rad"], x["seed"])
    if not coeffs:
        raise ViewError("all aberration coefficients are zero: set at least one, or use a random aberration",
                        {"source": "nothing to correct"})
    r = ao.compare(coeffs, x["budget"], x["order"], x["photons"] or None, x["seed"])
    rho, th, mask = unit_disk_grid(65)

    def wave(c):
        return _sig(np.where(mask, phase_map(c, rho, th), np.nan), 4)
    res = {}
    for name, v in r["results"].items():
        left = {j: coeffs.get(j, 0.0) - v["correction"].get(j, 0.0) for j in set(coeffs) | set(v["correction"])}
        res[name] = {"final_metric": v["final_metric"], "residual_rms_rad": v["residual_rms_rad"],
                     "evaluations": v["evaluations"], "trace": [[0, r["initial_metric"]]] + [list(t) for t in v["trace"]],
                     "residual": wave(left), "residual_coefficients": left,
                     "strehl_estimate": ab.marechal_strehl(left)}
    floor = math.sqrt(sum(v * v for j, v in coeffs.items() if j > 11))
    dev = slm.SyntheticSLM(bits=x["slm_bits"], gamma=x["slm_gamma"])
    meas = slm.measure(dev, x["slm_noise"], x["seed"])
    cal = slm.calibrate(dev, x["slm_noise"], x["seed"])
    lut = np.asarray(cal["lut_gray"])
    target = np.linspace(0, 2 * math.pi, lut.size, endpoint=False)
    err = dev.response(lut) - dev.response(0) - target
    step = max(1, lut.size // 256)
    best = max(res, key=lambda k: res[k]["final_metric"])
    gap = res[best]["residual_rms_rad"]
    direct = rms(res[best]["residual_coefficients"])
    return {"aberration": coeffs, "wavefront": wave(coeffs), "results": res, "best": best,
            "slm": {"gray": meas["gray"][::step], "measured": _sig(meas["phase_measured"][::step]),
                    "true": _sig(meas["phase_true"][::step]), "target": _sig(target[::step]), "error": _sig(err[::step], 4),
                    "calibrated_rms_rad": cal["calibrated"]["rms_error_rad"],
                    "uncalibrated_rms_rad": cal["uncalibrated_linear"]["rms_error_rad"], "reachable_2pi": cal["reachable_2pi"]},
            "metrics": {"initial_metric": r["initial_metric"], "initial_rms_rad": rms(coeffs),
                        "uncorrectable_rms_rad": floor, "best_final_metric": res[best]["final_metric"],
                        "slm_calibrated_rms_rad": cal["calibrated"]["rms_error_rad"]},
            "verification": [{"name": "residual wavefront RMS: sampled pupil map vs Zernike coefficients", "engine": gap,
                              "independent": direct, "pass": abs(gap - direct) < 0.03 * max(rms(coeffs), direct)}]}


# ================================================================= mechanical CAD
def elements_of(x: dict) -> list:
    return [asm.Element(r["label"] or f"Lens {i + 1}", r["f_mm"], r["diameter_mm"], r["edge_mm"], r["gap_after_mm"])
            for i, r in enumerate(x["lenses"])]


def build_assembly(x: dict) -> dict:
    keys = ("index", "wall_mm", "seat_lip_mm", "radial_clearance_mm", "tube_clearance_mm", "tube_wall_mm", "beam_factor",
            "min_clearance_mm", "density_g_cm3")
    return asm.build(elements_of(x), x["wavelength_nm"], x["input_diameter_mm"], **{k: x[k] for k in keys})


def run_cad(x: dict) -> dict:
    r = build_assembly(x)
    r["checks"] = [{"name": "beam envelope to parts", "value": r["metrics"]["min_beam_clearance_mm"], "unit": "mm",
                    "limit": f">= {x['min_clearance_mm']:g} mm",
                    "pass": r["metrics"]["min_beam_clearance_mm"] >= x["min_clearance_mm"]},
                   {"name": "interfering part pairs", "value": r["metrics"]["interferences"], "unit": "", "limit": "0",
                    "pass": r["metrics"]["interferences"] == 0}]
    r["verification"] = []
    return r


# ================================================================= tolerance analysis (runs as a job)
COMPENSATORS = {
    "none": "no adjustment after assembly",                    # adjustments are ideal within the stated range
    "scan angle": "scan amplitude recalibrated so that the field returns to its nominal value",
    "beam size": "variable beam expander restores the nominal pupil fill",
    "scan angle + beam size": "both adjustments"}
METRIC_LABELS = {"transmission_pct": "Transmission (%)", "pupil_walk_pct": "Pupil walk (% of back aperture)",
                 "fov_full_um": "Field of view (um)", "pupil_fill": "Pupil fill"}


class Cancelled(RuntimeError):
    pass


def _compensator(kind: str, base: sc.ScanMicroscope, reach: float):
    if kind == "none":
        return None
    M0 = base.tube_lens_f_mm / base.scan_lens_f_mm

    def adjust(p):
        q = dict(p)
        M = p["tube_lens_f_mm"] / p["scan_lens_f_mm"]

        def limited(target, start):
            return min(max(target, start * (1 - reach)), start * (1 + reach))
        if "scan angle" in kind:           # tan(theta) / M fixes the field
            want = math.degrees(math.atan(math.tan(math.radians(base.scan_half_angle_deg)) * M / M0))
            q["scan_half_angle_deg"] = limited(want, p["scan_half_angle_deg"])
        if "beam size" in kind:            # beam diameter times M fixes the fill
            q["beam_diameter_galvo_mm"] = limited(base.beam_diameter_galvo_mm * M0 / M, p["beam_diameter_galvo_mm"])
        return q
    return adjust


def run_tolerance(x: dict, scope: dict | None = None, progress=None, cancelled=None) -> dict:
    """Monte Carlo yield of every tolerance class, without and with the chosen compensator (same random numbers)."""
    base = _scope(scope or resolve(MODULES["microscope"], {}))
    limits = {"transmission_pct": (x["min_transmission_pct"], None), "pupil_walk_pct": (None, x["max_walk_pct"]),
              "fov_full_um": (x["min_fov_um"], None), "pupil_fill": (x["fill_min"], x["fill_max"])}
    modes = ["none"] + ([x["compensator"]] if x["compensator"] != "none" else [])
    total, done = len(x["classes"]) * len(modes) * x["samples"], 0

    def model(p):
        a = sc.analyse(sc.ScanMicroscope(**{**base.__dict__, **p}))
        return {"transmission_pct": 100 * a["transmission"]["total_worst_corner"], "pupil_walk_pct": a["pupil_walk_pct"],
                "fov_full_um": a["fov_full_um"], "pupil_fill": a["pupil_fill"]}

    def counted(p):
        nonlocal done
        if cancelled and cancelled():
            raise Cancelled("cancelled by the user")
        done += 1
        if progress and (done % 10 == 0 or done == total):
            progress(done, total)
        return model(p)
    nominal = model({k: getattr(base, k) for k in ("scan_lens_f_mm",)})
    runs = []
    for c in x["classes"]:
        params = [mc.Toleranced("scan_lens_f_mm", base.scan_lens_f_mm, base.scan_lens_f_mm * c["focal_pct"] / 100, unit="mm"),
                  mc.Toleranced("tube_lens_f_mm", base.tube_lens_f_mm, base.tube_lens_f_mm * c["focal_pct"] / 100, unit="mm"),
                  mc.Toleranced("beam_diameter_galvo_mm", base.beam_diameter_galvo_mm, c["beam_mm"], unit="mm"),
                  mc.Toleranced("galvo_separation_mm", base.galvo_separation_mm, c["separation_mm"], unit="mm"),
                  mc.Toleranced("scan_half_angle_deg", base.scan_half_angle_deg,
                                base.scan_half_angle_deg * c["angle_pct"] / 100, unit="deg")]
        try:
            sens = mc.sensitivities(model, params, limits=limits)
        except ValueError as e:
            raise ViewError(f"class {c['label']}: {e}") from e
        for mode in modes:
            r = mc.run(counted, params, limits, x["samples"], x["seed"],
                       compensator=_compensator(mode, base, x["compensator_range_pct"] / 100))
            chk = mc.recompute_yield(r)
            hist = {}
            for k in limits:
                v = np.asarray(r["sample_metrics"][k])
                lo, hi = float(v.min()), float(v.max())
                if hi - lo < 1e-6 * max(abs(hi), 1e-9):      # fully compensated metric: one narrow bar
                    lo, hi = lo - 0.005 * abs(lo) - 1e-9, hi + 0.005 * abs(hi) + 1e-9
                n, e = np.histogram(v, bins=32, range=(lo, hi))
                hist[k] = {"counts": n, "edges": e, "mean": float(v.mean()), "sd": float(v.std(ddof=1)),
                           "p05": float(np.percentile(v, 5)), "p95": float(np.percentile(v, 95))}
            runs.append({"class": c["label"], "compensator": mode, "passed": r["passed"], "samples": r["samples"],
                         "yield_pct": 100 * r["yield"], "wilson95_pct": [100 * v for v in r["wilson95"]],
                         "failure_counts": r["failure_counts"], "histograms": hist, "recomputed": chk,
                         "samples_digest": digest(r["sample_metrics"]), "sensitivities": sens[:12]})
    return {"runs": runs, "nominal": nominal, "limits": {k: list(v) for k, v in limits.items()},
            "nominal_scope": asdict(base), "metric_labels": METRIC_LABELS,
            "metrics": {"best_yield_pct": max(r["yield_pct"] for r in runs), "evaluations": done},
            "verification": [{"name": "yields recomputed from the stored sample metrics", "engine": len(runs),
                              "independent": sum(r["recomputed"]["matches_stored"] for r in runs),
                              "pass": all(r["recomputed"]["matches_stored"] for r in runs)}]}


# ================================================================= declarations
_REQ = "Requirements"
_LIMITS = (F("min_transmission_pct", "minimum transmission", "%", 100 * sc.DEMO_MIN_TRANSMISSION, 0, 100, group=_REQ),
           F("max_walk_pct", "maximum pupil walk", "%", sc.DEMO_MAX_WALK_PCT, 0, 100, group=_REQ),
           F("min_fov_um", "minimum field of view", "um", 200.0, 0, 20000, group=_REQ),
           F("fill_min", "minimum pupil fill", "", 0.7, 0.05, 3, group=_REQ),
           F("fill_max", "maximum pupil fill", "", 1.2, 0.05, 3, group=_REQ))

MODULES = {m.name: m for m in (
    Module("system", "Optical system editor", (
        F("wavelength_nm", "wavelength", "nm", 587.6, 150, 20000), F("epd_mm", "entrance pupil diameter", "mm", 10.0, 0.01, 500),
        F("field_deg", "field half-angle", "deg", 16.0, 0, 60), F("stop_surface", "stop surface", "", 4, 1, 16, "integer"),
        F("beam_diameter_mm", "Gaussian beam 1/e2 diameter", "mm", 8.0, 0.01, 500),
        F("rays", "rays per field", "", 7, 3, 31, "integer", group="Display"),
        F("focus_mode", "image plane", "", "as entered", kind="choice",
          choices=("as entered", "paraxial focus", "smallest spot"))),
        run_system, (Table("surfaces", "Surfaces", _SURF, TRIPLET),), "optics.system",
        ("spherical surfaces, one wavelength, index as entered (no dispersion model)",
         "Gaussian envelope is paraxial and ignores aberrations and clipping",
         "spot radius is geometric; compare it with the Airy radius before drawing conclusions"),
        ("W. J. Smith, Modern Optical Engineering", "Kogelnik and Li, Appl. Opt. 5, 1550 (1966)")),
    Module("beam", "Beam propagation", (
        F("wavelength_nm", "wavelength", "nm", 1030.0, 150, 20000), F("m2", "beam quality M2", "", 1.0, 1, 100),
        F("input_diameter_mm", "input 1/e2 diameter", "mm", 3.0, 0.01, 500),
        F("target_diameter_mm", "target output diameter", "mm", 12.0, 0.01, 2000),
        F("waist_offset_mm", "input waist before lens 1", "mm", 0.0, -1e6, 1e6),
        F("lead_mm", "path before lens 1", "mm", 40.0, 0.1, 10000, group="Display"),
        F("tail_mm", "path after last lens", "mm", 150.0, 0.1, 100000, group="Display")),
        run_beam, (Table("lenses", "Thin lenses", (
            F("f_mm", "focal length", "mm", 50.0, -10000, 10000), F("clear_aperture_mm", "clear aperture", "mm", 22.9, 0.1, 1000),
            F("gap_after_mm", "distance to next", "mm", 50.0, 0.0, 100000)),
            ({"f_mm": -20.0, "clear_aperture_mm": 11.4, "gap_after_mm": 60.0},
             {"f_mm": 80.0, "clear_aperture_mm": 22.9, "gap_after_mm": 0.0}), 1, 8),), "optics.gaussian",
        ("TEM00-like beam with optional M2, thin ideal lenses in air",
         "clip losses are isolated estimates; diffraction after clipping is not modelled"),
        ("Kogelnik and Li, Appl. Opt. 5, 1550 (1966)",)),
    Module("psf", "Optical performance", (
        F("wavelength_nm", "wavelength", "nm", 1700.0, 150, 20000), F("NA", "numerical aperture", "", 0.95, 0.02, 1.7),
        F("n_medium", "medium index", "", 1.333, 1.0, 2.5),
        F("polarization", "polarization", "", "x", kind="choice", choices=vf.POLARIZATIONS),
        F("illumination", "pupil illumination", "", "gaussian", kind="choice", choices=("gaussian", "uniform")),
        F("fill", "pupil fill (beam / aperture)", "", 0.9, 0.1, 10),
        F("lateral_half_um", "lateral half-range (0 = auto)", "um", 0.0, 0, 200, group="Display"),
        F("axial_half_um", "axial half-range (0 = auto)", "um", 0.0, 0, 1000, group="Display"),
        F("grid", "samples per axis", "", 61, 21, 121, "integer", group="Display")) + ZERNIKE,
        run_psf, (), "focus.vectorial",
        ("ideal aplanatic objective, homogeneous medium, Debye approximation",
         "2P and 3P maps are I^2 and I^3 of the excitation field; pulse effects, saturation and scattering are not modelled"),
        ("Richards and Wolf, Proc. R. Soc. A 253, 358 (1959)", "Noll, JOSA 66, 207 (1976)")),
    Module("microscope", "Microscope designer", (
        F("wavelength_nm", "wavelength", "nm", 1300.0, 150, 20000), F("objective_NA", "objective NA", "", 0.95, 0.02, 1.7, group="Objective"),
        F("objective_magnification", "magnification", "", 25.0, 1, 200, group="Objective"),
        F("tube_reference_mm", "reference tube lens", "mm", 210.0, 50, 500, group="Objective"),
        F("n_medium", "immersion index", "", 1.333, 1.0, 2.5, group="Objective"),
        F("beam_diameter_galvo_mm", "1/e2 beam at scanner", "mm", 5.0, 0.1, 50, group="Scanner"),
        F("scan_half_angle_deg", "optical scan half-angle", "deg", 2.5, 0.05, 25, group="Scanner"),
        F("galvo_separation_mm", "mirror separation", "mm", 8.0, 0.01, 200, group="Scanner"),
        F("scan_lens_f_mm", "scan lens focal length", "mm", 75.0, 5, 1000, group="Relay"),
        F("tube_lens_f_mm", "tube lens focal length", "mm", 225.0, 5, 2000, group="Relay"),
        F("scan_lens_ca_mm", "scan lens clear aperture", "mm", 22.0, 1, 300, group="Relay"),
        F("tube_lens_ca_mm", "tube lens clear aperture", "mm", 45.0, 1, 300, group="Relay")) + _LIMITS,
        run_microscope, (), "microscope.scanning",
        ("first-order thin-lens relay, collimated Gaussian beam, worst scan corner",
         "apertures are treated as independent; aberrations of real lenses are not modelled"), ()),
    Module("ao", "Adaptive optics", (
        F("source", "aberration", "", "random", kind="choice", choices=("random", "coefficients")),
        F("rms_rad", "random RMS wavefront", "rad", 1.2, 0.05, 4), F("seed", "random seed", "", 3, 0, 1000000, "integer"),
        F("order", "signal order (n-photon)", "", 3, 1, 3, "integer"), F("budget", "measurement budget", "", 96, 12, 1200, "integer"),
        F("photons", "photons per measurement (0 = no noise)", "", 0.0, 0, 1e9),
        F("slm_bits", "SLM bit depth", "", 8, 6, 12, "integer", group="Phase modulator (synthetic)"),
        F("slm_gamma", "response exponent", "", 1.25, 0.5, 3, group="Phase modulator (synthetic)"),
        F("slm_noise", "interferometer noise", "", 0.01, 0, 0.2, group="Phase modulator (synthetic)")) + ZERNIKE,
        run_ao, (), "wavefront.ao",
        ("scalar pupil-to-focus model; corrector uses modes Z4 to Z11 of the same basis",
         "synthetic aberrations and a synthetic modulator; no device or sample data"),
        ("Booth et al., PNAS 99, 5788 (2002)", "Spall, IEEE TAC 37, 332 (1992)")),
    Module("cad", "Mechanical CAD", (
        F("wavelength_nm", "wavelength", "nm", 1030.0, 150, 20000), F("input_diameter_mm", "input 1/e2 diameter", "mm", 3.0, 0.01, 200),
        F("beam_factor", "envelope radius / 1/e2 radius", "", 1.5, 1, 3), F("index", "lens index", "", 1.5, 1.3, 4),
        F("wall_mm", "cell wall", "mm", 2.5, 1.6, 30, group="Mechanics"), F("seat_lip_mm", "seat width", "mm", 1.0, 0.2, 10, group="Mechanics"),
        F("radial_clearance_mm", "lens radial clearance", "mm", 0.05, 0.001, 1, group="Mechanics"),
        F("tube_clearance_mm", "cell-to-tube clearance", "mm", 0.05, 0.001, 2, group="Mechanics"),
        F("tube_wall_mm", "tube wall", "mm", 2.5, 0.5, 30, group="Mechanics"),
        F("min_clearance_mm", "required beam clearance", "mm", 0.5, 0, 20, group=_REQ),
        F("density_g_cm3", "metal density", "g/cm3", 2.70, 1, 20, group="Mechanics")),
        run_cad, (Table("lenses", "Lenses", (
            F("label", "name", "", "Lens", kind="text"), F("f_mm", "focal length", "mm", 50.0, -5000, 5000),
            F("diameter_mm", "diameter", "mm", 25.4, 3, 200), F("edge_mm", "edge thickness", "mm", 4.0, 0.5, 50),
            F("gap_after_mm", "distance to next", "mm", 60.0, 0, 2000)),
            ({"label": "L1", "f_mm": -20.0, "diameter_mm": 12.7, "edge_mm": 4.0, "gap_after_mm": 60.0},
             {"label": "L2", "f_mm": 80.0, "diameter_mm": 25.4, "edge_mm": 4.0, "gap_after_mm": 0.0}), 1, 6),), "cad.assembly",
        ("coaxial solids of revolution; threads are plain cylinders", "lens solids are equi-curved envelopes from f and index",
         "not a manufacturing drawing: no stress, thermal or assembly-process analysis"), ()),
    Module("tolerance", "Tolerance analysis", (
        F("samples", "samples per run", "", 400, 50, 20000, "integer"), F("seed", "random seed", "", 7, 0, 1000000, "integer"),
        F("compensator", "compensator", "", "scan angle + beam size", kind="choice", choices=tuple(COMPENSATORS)),
        F("compensator_range_pct", "adjustment range", "%", 10.0, 0, 100),
        F("min_transmission_pct", "minimum transmission", "%", 88.0, 0, 100, group=_REQ),
        F("max_walk_pct", "maximum pupil walk", "%", 5.1, 0, 100, group=_REQ),
        F("min_fov_um", "minimum field of view", "um", 238.0, 0, 20000, group=_REQ),
        F("fill_min", "minimum pupil fill", "", 0.85, 0.05, 3, group=_REQ),
        F("fill_max", "maximum pupil fill", "", 1.05, 0.05, 3, group=_REQ)),
        run_tolerance, (Table("classes", "Tolerance classes (3 sigma)", (
            F("label", "class", "", "Class", kind="text"), F("focal_pct", "focal length", "%", 1.0, 0, 20),
            F("beam_mm", "beam diameter", "mm", 0.2, 0, 10), F("separation_mm", "mirror separation", "mm", 0.5, 0, 50),
            F("angle_pct", "scan angle", "%", 1.0, 0, 50)),
            ({"label": "Coarse", "focal_pct": 3.0, "beam_mm": 0.6, "separation_mm": 1.0, "angle_pct": 3.0},
             {"label": "Standard", "focal_pct": 1.0, "beam_mm": 0.2, "separation_mm": 0.5, "angle_pct": 1.0},
             {"label": "Precision", "focal_pct": 0.5, "beam_mm": 0.1, "separation_mm": 0.2, "angle_pct": 0.5}), 1, 5),),
        "tolerance.montecarlo",
        ("independent normal errors, tolerance = 3 sigma; tolerance values are assumptions, not supplier data",
         "compensators adjust without measurement error, within the stated range",
         "nominal design from the Microscope designer page"), ("Wilson, J. Am. Stat. Assoc. 22, 209 (1927)",)),
)}


def schema() -> dict:
    out = {}
    for m in MODULES.values():
        out[m.name] = {"title": m.title, "engine": m.engine, "validity": m.validity, "references": m.references,
                       "fields": [asdict(f) for f in m.fields],
                       "tables": [{"name": t.name, "title": t.title, "min_rows": t.min_rows, "max_rows": t.max_rows,
                                   "columns": [asdict(c) for c in t.columns], "default": [dict(r) for r in t.default]}
                                  for t in m.tables]}
    return out


def compute(name: str, raw: dict, **kw) -> dict:
    """Validated run of one module; engine ValueErrors are reported as input problems."""
    if name not in MODULES:
        raise ViewError(f"unknown module {name!r}")
    mod = MODULES[name]
    x = resolve(mod, raw)
    t0 = time.perf_counter()
    try:
        out = finite(mod.run(x, **kw))
    except ViewError:
        raise
    except (ValueError, ZeroDivisionError, OverflowError) as e:
        raise ViewError(str(e)) from e
    if name == "tolerance":
        x = {**x, "scope": out["nominal_scope"]}
    return {"module": name, "engine": mod.engine, "inputs": x, "outputs": out, "input_digest": digest(x),
            "result_digest": digest(out), "elapsed_s": round(time.perf_counter() - t0, 3), "kind": "simulation"}
