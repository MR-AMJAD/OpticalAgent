"""Alignment study ``opticalagent.alignment_study/1``: a design of a robust study, invented adjustment hardware, and a procedure.

Catalogue hardware and invented hardware never mix.  The hardware block states its ``class``; only ``invented_demonstration`` can be simulated here,
because the mounts and lenses of the studies are invented too.  A block that calls itself anything else is refused, not converted."""
from __future__ import annotations

import json
from pathlib import Path

from ..coupled.schema import _copy, _num
from ..optimize.problem import _keys, _text
from ..robust import studies as robust_studies

SCHEMA = "opticalagent.alignment_study/1"
DATA = Path(__file__).resolve().parent / "data"
ADJUSTER = ("resolution_mm", "backlash_mm", "repeatability_mm", "lock_shift_mm")
COUPLING = ("axial_to_lateral", "lateral_to_axial", "lateral_cross")
OBSERVATION = ("readings_averaged", "pointing_noise_mrad", "pointing_reference_mrad", "pointing_scale", "curvature_noise_per_m", "curvature_bias_per_m", "curvature_scale")
MEANING = {
    "resolution_mm": "smallest step of the setting; the steps lie at random relative to the wanted place",
    "backlash_mm": "full play between dial and part when the direction changes",
    "repeatability_mm": "standard deviation of the error of every single movement",
    "lock_shift_mm": "standard deviation of the shift when the adjuster is locked, per axis",
    "coupling": "standard deviation of the movement of another axis for a movement of 1; fixed for one assembly",
    "readings_averaged": "readings in one observation", "pointing_noise_mrad": "standard deviation of one reading, per axis",
    "pointing_reference_mrad": "standard deviation of the direction error of the reference axis, per axis; constant for one assembly and never visible",
    "pointing_scale": "standard deviation of the relative scale error", "curvature_noise_per_m": "standard deviation of one reading",
    "curvature_bias_per_m": "standard deviation of the constant error of the wavefront sensor", "curvature_scale": "standard deviation of the relative scale error"}
BUDGET = {"seed": 20261224, "sweep_samples": 2000, "verify_samples": 10000, "selection_samples": 240}


class AlignmentError(ValueError):
    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def studies() -> list[str]:
    return sorted(p.stem for p in DATA.glob("*.json"))


def study(name: str) -> dict:
    if name not in studies():
        raise KeyError(f"no alignment study {name!r}; available: {', '.join(studies())}")
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def check_hardware(h) -> list[str]:
    errs: list[str] = []
    if not _keys(errs, "hardware", h, {"class", "basis", "axial", "lateral", "coupling", "observation"}, ("class", "basis", "axial", "lateral", "coupling", "observation")):
        return errs
    if h["class"] != "invented_demonstration" or h["basis"] != "assumed_demonstration":
        errs.append("hardware: only class invented_demonstration with basis assumed_demonstration can be combined with the invented mounts of a study; catalogue hardware is refused")
    for name, keys in (("axial", ADJUSTER), ("lateral", ADJUSTER), ("coupling", COUPLING), ("observation", OBSERVATION)):
        if _keys(errs, f"hardware/{name}", h[name], set(keys), keys):
            errs += [f"hardware/{name}/{k}: must be a number of 0 or more" for k in keys if not _num(h[name][k]) or h[name][k] < 0]
    if not errs and (h["observation"]["readings_averaged"] < 1 or h["observation"]["readings_averaged"] % 1):
        errs.append("hardware/observation/readings_averaged: must be a whole number of at least 1")
    return errs


def validate(s) -> list[str]:
    errs: list[str] = []
    need = ("schema", "name", "study", "design", "hardware", "procedure")
    if not _keys(errs, "alignment study", s, {*need, "description", "reference", "budget"}, need):
        return errs
    if s["schema"] != SCHEMA:
        errs.append(f"schema: must be {SCHEMA}")
    if not _text(s["name"]) or not isinstance(s.get("description", ""), str):
        errs.append("name, description: must be texts")
    if not isinstance(s["study"], str) or s["study"] not in robust_studies():
        errs.append(f"study: must be one of {', '.join(robust_studies())}")
    for k in ("design", "reference"):
        if k in s and _keys(errs, k, s[k], {"architecture", "options", "values"}, ("architecture", "options")) and not isinstance(s[k]["options"], dict):
            errs.append(f"{k}/options: must name the chosen option of every choice")
    errs += check_hardware(s["hardware"])
    p, whole = s["procedure"], lambda x, a: isinstance(x, int) and not isinstance(x, bool) and x >= a
    if _keys(errs, "procedure", p, {"cycles", "one_sided", "rework"}, ("cycles", "one_sided", "rework")):
        if not whole(p["cycles"], 1) or not whole(p["rework"], 0) or not isinstance(p["one_sided"], bool):
            errs.append("procedure: cycles from 1, rework from 0, one_sided true or false")
    if _keys(errs, "budget", s.get("budget", {}), BUDGET):
        errs += [f"budget/{k}: must be a positive whole number" for k, v in s.get("budget", {}).items() if not whole(v, 1)]
    return errs


def prepare(s: dict) -> dict:
    errs = validate(s)
    if errs:
        raise AlignmentError(errs)
    out = _copy(s)
    out["budget"] = BUDGET | out.get("budget", {})
    return out
