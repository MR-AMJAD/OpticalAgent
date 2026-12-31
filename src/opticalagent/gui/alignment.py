"""Practical alignment for the application: one simulated assembly step by step, and small yield runs with other hardware.

The calculations are those of ``opticalagent.alignment``.  The large stored run behind the charts is the file
``static/alignment_example.json``; everything about a single assembly is calculated when it is asked for.  Hidden errors are shown for
display only: the procedure receives readings, never these numbers.  All hardware is invented.
"""
from __future__ import annotations

import base64
import math
import threading

import numpy as np

from ..alignment import AlignmentError, study
from ..alignment.decision import decide
from ..alignment.engine import _locate, trace
from ..alignment.simulate import USE, Line
from ..alignment.study import prepare
from ..coupled import evaluate
from ..coupled.diagram import svg
from ..coupled.schema import _copy
from ..robust import statistics as st
from ..robust import study as robust_study
from ..robust.engine import _Study
from .modules import Cancelled, ViewError

NAME = "galilean_4x_156"
ASSEMBLIES = 10000                                     # assemblies of the stored run; the same numbers give the same assemblies here
SAMPLES = (250, 500, 1000, 2000)
CASES = {"none": ("nothing adjusted", {"condition": "none"}), "axial": ("practical, axial adjuster only", {"condition": "practical", "lateral": False}),
         "practical": ("practical alignment", {"condition": "practical"}), "ideal": ("ideal compensation, upper bound", {"condition": "ideal"})}
# key: (title, unit, factor from the study to the page, largest value on the page)
HARDWARE = {"lateral/resolution_mm": ("lateral resolution", "um", 1000, 1000), "lateral/backlash_mm": ("lateral backlash", "um", 1000, 2000),
            "lateral/repeatability_mm": ("lateral repeatability, 1 sigma", "um", 1000, 500), "lateral/lock_shift_mm": ("lateral shift when locked, 1 sigma", "um", 1000, 500),
            "axial/resolution_mm": ("axial resolution", "um", 1000, 2000), "axial/backlash_mm": ("axial backlash", "um", 1000, 5000),
            "observation/pointing_noise_mrad": ("direction noise of a reading, 1 sigma", "mrad", 1, 5), "observation/pointing_reference_mrad": ("error of the reference axis, 1 sigma", "mrad", 1, 5),
            "observation/curvature_noise_per_m": ("curvature noise of a reading, 1 sigma", "1/m", 1, 0.1), "observation/curvature_bias_per_m": ("constant error of the wavefront sensor, 1 sigma", "1/m", 1, 0.1)}
ERRORS = {"lens_focal_length": ("focal length", "%", 100), "lens_centration": ("centration of the lens", "arcmin", 1), "lens_in_bore": ("lens in its bore, part of the play", "%", 100),
          "cell_runout": ("runout of the cell", "um", 1000), "cell_in_housing": ("cell in the housing, part of the play", "%", 100), "lens_tilt": ("tilt of the lens", "mrad", 1),
          "stack/S1/length_mm": ("spacer length", "um", 1000), "beam_angle": ("direction of the input beam", "mrad", 1), "beam_offset": ("position of the input beam", "um", 1000)}


def hardware(changes) -> dict:
    """The stated hardware with the values of the page.  ``changes``: {key of HARDWARE: value in the unit of the page}."""
    h = _copy(study(NAME)["hardware"])
    if changes is None:
        return h
    if not isinstance(changes, dict) or set(changes) - set(HARDWARE):
        raise ViewError("unknown hardware property")
    bad = {}
    for k, v in changes.items():
        title, unit, factor, top = HARDWARE[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= top:
            bad[k] = f"allowed: 0 to {top:g} {unit}"
            continue
        part, key = k.split("/")
        h[part][key] = v / factor
    if bad:
        raise ViewError("; ".join(f"{HARDWARE[k][0]}: {m}" for k, m in bad.items()), bad)
    return h


def budget(h: dict, per_mm: float) -> list[dict]:
    """Contributions to the remaining direction error of one axis, estimated by hand from the hardware: each source alone, no procedure."""
    s, o, k = h["lateral"], h["observation"], abs(per_mm)
    rows = [("error of the reference axis", o["pointing_reference_mrad"], "never visible"), ("shift when locked", k * s["lock_shift_mm"], "after the last correction"),
            ("last movement, repeatability", k * s["repeatability_mm"], "random"), ("step of the setting", k * s["resolution_mm"] / math.sqrt(12), "uniform within one step"),
            ("noise of the averaged reading", o["pointing_noise_mrad"] / math.sqrt(o["readings_averaged"]), "random")]
    return [{"source": a, "sigma_mrad": b, "kind": c} for a, b, c in rows] + [{"source": "all together", "sigma_mrad": math.sqrt(math.fsum(b * b for _, b, _ in rows)), "kind": "root of the sum of squares"}]


class Bench:
    """The stated study, prepared once and used by all requests."""

    def __init__(self):
        self.lock, self.ready = threading.Lock(), None

    def _start(self) -> dict:
        if self.ready is None:
            s = prepare(study(NAME))
            q = _Study(robust_study(s["study"]), None, lambda text: None, map)
            d = _locate(q, s["design"])
            self.ready = {"study": s, "arch": q.run.archs[d["arch"]], "design": d, "variation": q.s["variation"], "target": q.s["acceptance"]["min_yield"], "confidence": q.s["acceptance"]["confidence"]}
        return self.ready

    def _line(self, case: str, h: dict, purpose: str, n: int) -> Line:
        r = self._start()
        return Line(r["arch"], r["design"], r["variation"], {"hardware": h, "procedure": r["study"]["procedure"], **CASES[case][1]}, r["study"]["budget"]["seed"], purpose, n)

    def overview(self) -> dict:
        with self.lock:
            r = self._start()
            d, m = r["design"], r["design"]["metrics"]
            limits = {q["metric"]: {k: q[k] for k in ("min", "max")} for q in r["arch"].limits}
            stated = study(NAME)["hardware"]
            value = lambda k: stated[k.split("/")[0]][k.split("/")[1]] * HARDWARE[k][2]                                    # noqa: E731
            return {"metrics": {k: m[k] for k in ("magnification", "output_diameter_mm", "divergence_ratio", "output_pointing_mrad", "aberration_rms_waves", "transmission", "envelope_length_mm", "envelope_diameter_mm")},
                    "limits": limits, "drawing": "data:image/svg+xml;base64," + base64.b64encode(svg(evaluate({**d["config"], "name": "Galilean 4x expander, second cell adjustable"})).encode()).decode(),
                    "hardware": [{"key": k, "title": t, "unit": u, "value": float(f"{value(k):.10g}"), "max": top} for k, (t, u, _, top) in HARDWARE.items()],
                    "procedure": r["study"]["procedure"], "assemblies": ASSEMBLIES, "samples": SAMPLES, "target": r["target"], "confidence": r["confidence"], "cases": {k: v[0] for k, v in CASES.items()}}

    def assembly(self, number, changes=None) -> dict:
        """One assembly: its hidden errors, the alignment step by step, and its state after each kind of adjustment."""
        if isinstance(number, bool) or not isinstance(number, int) or not 0 <= number < ASSEMBLIES:
            raise ViewError(f"the assembly number must be a whole number from 0 to {ASSEMBLIES - 1}")
        h = hardware(changes)
        with self.lock:
            lines = {k: self._line(k, h, "alignment_verification", ASSEMBLIES) for k in CASES}
            out = {}
            for k, line in lines.items():
                j = line.one(number)
                u = dict(zip(USE, j["use"]))
                out[k] = {"title": CASES[k][0], "passes": bool(j["ok"]), "failed": j["failed"], "pointing_mrad": [u["pointing_x_mrad"], u["pointing_y_mrad"]], "curvature_per_m": u["curvature_per_m"],
                          "magnification": j["magnification"], "divergence_ratio": j["divergence_ratio"], "lateral_error_mm": u["lateral_error_mm"], "moves": u["moves"] if math.isfinite(u["moves"]) else None}
            full, side = trace(lines["practical"], number), lines["practical"].x
            rows = []
            for r in lines["practical"].a.rows:
                key = next((k for k in ERRORS if r["name"] == k or r["name"].startswith(k + "/")), None)
                if key is None:
                    continue
                title, unit, f = ERRORS[key]
                v = np.atleast_1d(side[r["name"]][number]) - (r["nominal"] or 0.0)
                size = float(np.hypot(*v)) if v.size == 2 else float(v[0])
                rows.append({"title": title, "part": r["part"], "unit": unit, "value": f * size, "components": [f * float(q) for q in v] if v.size == 2 else None, "limit": f * r["half"]})
        steps = [{"call": s["call"], "seen": s["seen_by_the_procedure"], "true_pointing_mrad": s["hidden_truth"]["pointing_mrad"], "true_curvature_per_m": s["hidden_truth"]["curvature_per_m"]} for s in full["steps"]]
        known = full["known_to_the_procedure"]
        return {"assembly": number, "errors": rows, "states": out, "start": {"pointing_mrad": full["before"]["pointing_mrad"], "curvature_per_m": full["before"]["curvature_per_m"]}, "steps": steps, "accepted": full["procedure_result"]["accepted"],
                "known": {"curvature_limit_per_m": known["curvature_limit_per_m"], "pointing_limit_mrad": known["pointing_limit_mrad"], "per_mm": known["axes"]["x"]["per_mm"]}, "budget": budget(h, known["axes"]["x"]["per_mm"])}

    def yields(self, changes, samples, progress=lambda d, t, note="": None, cancelled=lambda: False) -> dict:
        """Yield of a small run with other random numbers than the stored verification."""
        if isinstance(samples, bool) or samples not in SAMPLES:
            raise ViewError("samples: must be one of " + ", ".join(map(str, SAMPLES)))
        h, done, out = hardware(changes), 0, {}
        for k in ("none", "axial", "practical", "ideal"):
            with self.lock:
                r, line = self._start(), self._line(k, h, "alignment_sweep", samples)
            ok, size = [], []
            for i in range(samples):
                if cancelled():
                    raise Cancelled
                j = line.one(i)
                u = dict(zip(USE, j["use"]))
                ok.append(j["ok"])
                size.append(math.hypot(u["pointing_x_mrad"], u["pointing_y_mrad"]))
                done += 1
                if done % 10 == 0:
                    progress(done, 4 * samples, CASES[k][0])
            n, c = int(sum(ok)), r["confidence"]
            out[k] = {"title": CASES[k][0], "passed": n, "samples": samples, "yield": n / samples, "lower_bound": st.lower_bound(n, samples, c), "upper_bound": st.upper_bound(n, samples, c), "pointing_mrad": size}
        return {"cases": out, "target": r["target"], "confidence": r["confidence"], "decision": decide(out["practical"]["passed"], samples, r["target"], r["confidence"])["state"]}


__all__ = ["CASES", "HARDWARE", "NAME", "SAMPLES", "AlignmentError", "Bench", "budget", "hardware"]
