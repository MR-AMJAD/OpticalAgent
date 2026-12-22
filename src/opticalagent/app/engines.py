"""Public engines: those of this package plus the engines published by the three libraries."""
from __future__ import annotations

from dataclasses import fields, replace

from opticalagent_core.registry import EngineSpec, Registry, optional, required
from optomechanicaldesigner.engines import LENS_CELL
from threephotonsim.engines import VECTOR_FOCUS
from wavefrontlab.engines import ADAPTIVE_OPTICS, SLM_CALIBRATION

from ..microscope.scanning import DEMO_MAX_WALK_PCT, DEMO_MIN_TRANSMISSION


def run_expander(x: dict) -> dict:
    from ..optics.expander import ExpanderSpec, design
    spec = ExpanderSpec(wavelength_nm=x["wavelength_nm"], input_diameter_mm=x["input_diameter_mm"],
                        output_diameter_mm=x["output_diameter_mm"], tolerance_rel=x["tolerance_rel"],
                        max_length_mm=x.get("max_length_mm"), kinds=tuple(x["kinds"]))
    r = design(spec)
    r["candidates"] = r["candidates"][: x["max_candidates"]]
    return r


def run_scan(x: dict) -> dict:
    from ..microscope.scanning import ScanMicroscope, check
    names = {f.name for f in fields(ScanMicroscope)}
    m = ScanMicroscope(**{k: v for k, v in x.items() if k in names})
    return check(m, x.get("min_transmission"), x.get("max_walk_pct"), x.get("min_fov_um"))


def run_relay_search(x: dict) -> dict:
    from ..microscope.scanning import ScanMicroscope, search_relay
    names = {f.name for f in fields(ScanMicroscope)}
    m = ScanMicroscope(**{k: v for k, v in x.items() if k in names})
    r = search_relay(m, x["min_transmission"], x["max_walk_pct"], x.get("min_fov_um"))
    r.pop("candidates")
    return r


def run_scan_tolerance(x: dict) -> dict:
    from ..microscope.scanning import ScanMicroscope, analyse
    from optomechanicaldesigner.montecarlo import Toleranced, run, recompute_yield, sensitivities
    base = ScanMicroscope()

    def model(p):
        m = ScanMicroscope(**{**base.__dict__, **p})
        a = analyse(m)
        return {"transmission": a["transmission"]["total_worst_corner"], "pupil_walk_pct": a["pupil_walk_pct"],
                "fov_full_um": a["fov_full_um"], "pupil_fill": a["pupil_fill"]}
    rel = x["focal_tolerance_rel"]
    params = [Toleranced("scan_lens_f_mm", base.scan_lens_f_mm, base.scan_lens_f_mm * rel, unit="mm"),
              Toleranced("tube_lens_f_mm", base.tube_lens_f_mm, base.tube_lens_f_mm * rel, unit="mm"),
              Toleranced("beam_diameter_galvo_mm", base.beam_diameter_galvo_mm, x["beam_tolerance_mm"], unit="mm"),
              Toleranced("galvo_separation_mm", base.galvo_separation_mm, x["separation_tolerance_mm"], unit="mm")]
    limits = {"transmission": (x["min_transmission"], None), "pupil_walk_pct": (None, x["max_walk_pct"]),
              "fov_full_um": (x["min_fov_um"], None)}
    r = run(model, params, limits, x["samples"], x["seed"])
    r["recomputed"] = recompute_yield(r)
    r["sensitivity_top"] = sensitivities(model, params, limits=limits)[:6]
    if not x.get("keep_samples"):
        for k in ("sample_values", "sample_metrics", "sample_pass"):
            r.pop(k)
    return r


def register_public(reg: Registry) -> None:
    for spec in (VECTOR_FOCUS, ADAPTIVE_OPTICS, SLM_CALIBRATION, LENS_CELL):
        reg.register(replace(spec))      # a copy: a registry may relabel the origin
    E = EngineSpec
    reg.register(E("beam_expander", "Two-lens Gaussian beam expander", run_expander,
                   {"wavelength_nm": required("nm"), "input_diameter_mm": required("mm"), "output_diameter_mm": required("mm"),
                    "tolerance_rel": optional("", 0.02), "max_length_mm": optional("mm", None),
                    "kinds": optional("", ["keplerian", "galilean"]), "max_candidates": optional("", 10)},
                   ("candidates", "status", "reasons"), ("TEM00", "thin lenses", "synthetic lens library"),
                   references=("Kogelnik and Li, Appl. Opt. 5, 1550 (1966)",)))
    reg.register(E("scan_microscope", "Laser-scanning microscope: fill, FOV, pupil walk, transmission", run_scan,
                   {"wavelength_nm": optional("nm", 1300.0), "objective_NA": optional("", 0.95),
                    "objective_magnification": optional("", 25.0), "tube_reference_mm": optional("mm", 210.0),
                    "n_medium": optional("", 1.333), "beam_diameter_galvo_mm": optional("mm", 5.0),
                    "scan_lens_f_mm": optional("mm", 75.0), "tube_lens_f_mm": optional("mm", 225.0),
                    "scan_lens_ca_mm": optional("mm", 22.0), "tube_lens_ca_mm": optional("mm", 45.0),
                    "scan_half_angle_deg": optional("deg", 2.5), "galvo_separation_mm": optional("mm", 8.0),
                    "min_transmission": optional("", None), "max_walk_pct": optional("%", None), "min_fov_um": optional("um", None)},
                   ("fill", "FOV", "walk", "transmission", "checks"), ("first-order thin-lens relay",), ("numpy",)))
    reg.register(E("relay_search", "Scan/tube relay search with constraints and Pareto front", run_relay_search,
                   {"min_transmission": required(""), "max_walk_pct": required("%"), "min_fov_um": optional("um", None),
                    "beam_diameter_galvo_mm": optional("mm", 5.0), "scan_half_angle_deg": optional("deg", 2.5),
                    "galvo_separation_mm": optional("mm", 8.0)},
                   ("pareto", "feasible"), ("synthetic lens list",), ("numpy",)))
    reg.register(E("scan_tolerance", "Monte Carlo yield of the scan microscope", run_scan_tolerance,
                   {"samples": optional("", 2000), "seed": optional("", 7), "focal_tolerance_rel": optional("", 0.01),
                    "beam_tolerance_mm": optional("mm", 0.2), "separation_tolerance_mm": optional("mm", 0.5),
                    "min_transmission": optional("", DEMO_MIN_TRANSMISSION), "max_walk_pct": optional("%", DEMO_MAX_WALK_PCT),
                    "min_fov_um": optional("um", 200.0), "keep_samples": optional("", False)},
                   ("yield", "wilson95", "failure counts", "sensitivities"), ("tolerances are assumptions",),
                   ("numpy",), "s"))
