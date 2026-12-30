"""Robust study ``opticalagent.robust_study/1``: an optimization problem, the manufacturing variations, and what has to be shown.

A variation names one quantity, its distribution and the origin of its tolerance.  ``parameter`` is a path of the configuration, where
``lenses/*``, ``cells/*`` and ``spacers/*`` stand for every such part, or one of the ``SPECIAL`` quantities.

The tolerance is given as a number, or as ``record_field``: then every lens uses the value of its own catalogue record, and the origin is that of the
record.  A record without this value makes the design unusable for the study; no default is put in its place.  Records state limits, never a
distribution, so the distribution is always an assumption.

``common`` describes a shared cause.  Its members have normal scores z = a c + sqrt(1 - a^2) e with the same c, so two members with the loadings
a and b have the correlation a b.  The distribution of every single quantity does not change.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..coupled.schema import TOLERANCE_BASES, _copy, _num
from ..optimize import problem as named_problem, problems as named_problems, validate as validate_problem
from ..optimize.problem import _keys, _text

SCHEMA = "opticalagent.robust_study/1"
DATA = Path(__file__).resolve().parent / "data"
# name: (applies to, vector?, unit, meaning)
SPECIAL = {
    "lens_focal_length": ("lens", False, "relative", "all radii of a lens scaled by one factor, which scales the focal length of a thin lens by the same factor"),
    "lens_centration": ("lens", True, "arcmin", "deviation of a ray through the middle of the lens edge; the optical axis is displaced by focal length times this angle"),
    "lens_tilt": ("lens", True, "mrad", "seat not square to the axis: rotation of the lens about its front vertex"),
    "lens_in_bore": ("lens", True, "of the clearance", "position of the lens inside its bore as a fraction of the actual radial clearance"),
    "cell_in_housing": ("cell", True, "of the clearance", "position of a cell inside the housing as a fraction of the actual radial clearance"),
    "cell_runout": ("cell", True, "mm", "distance between the axis of the lens bore and the axis of the outer diameter of a cell"),
    "beam_offset": ("beam", True, "mm", "position of the input beam at the first vertex"),
    "beam_angle": ("beam", True, "mrad", "direction of the input beam"),
    "axial_setting": ("adjuster", False, "mm", "error left after the axial adjustment, or of the preset length without it"),
    "lateral_setting": ("adjuster", True, "mm", "error left after the lateral adjustment")}
RECORD = {"lens_focal_length": ("efl_tolerance_rel",), "lens_centration": ("centration_arcmin",), "lenses/*/diameter_mm": ("diameter_tolerance_mm",),
          "lenses/*/thicknesses_mm/0": ("center_thickness_tolerance_mm",)}
DISTRIBUTIONS = {"normal": "tolerance = sigma_k standard deviations; for a vector each of its two components", "uniform": "between the two limits",
                 "disc": "vectors only: every point of a circle with this radius is equally likely", "fixed": "no variation"}
GROUPS = ("lenses/", "cells/", "spacers/")
BUDGET = {"stages": [60, 240, 960], "keep": 0.25, "refine_samples": 480, "assemblies": 120000, "verify_samples": 10000, "sensitivity_samples": 2000, "seed": 20261223}
TOP = {"schema", "name", "description", "problem", "variation", "acceptance", "max_optical_loss", "scenarios", "budget"}


class StudyError(ValueError):
    """The study cannot be used; ``errors`` lists every reason."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def studies() -> list[str]:
    return sorted(p.stem for p in DATA.glob("*.json"))


def study(name: str) -> dict:
    """A synthetic study that is part of the package."""
    if name not in studies():
        raise KeyError(f"no study {name!r}; available: {', '.join(studies())}")
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def is_vector(v: dict) -> bool:
    return v["parameter"] in SPECIAL and SPECIAL[v["parameter"]][1]


def _common(errs, where, c) -> None:
    if c is not None and _keys(errs, where, c, {"cause", "loading"}, ("cause", "loading")):
        if not _text(c["cause"]) or not _num(c["loading"]) or not -1 <= c["loading"] <= 1:
            errs.append(f"{where}: needs the name of a cause and a loading between -1 and 1")


def _variation(errs, where, v) -> None:
    if not _keys(errs, where, v, {"id", "parameter", "distribution", "tolerance", "record_field", "offset", "relative", "sigma_k", "basis", "source", "common"}, ("id", "parameter", "distribution")):
        return
    p = v["parameter"]
    if not _text(v["id"]) or not _text(p):
        errs.append(f"{where}: id and parameter must be texts")
        return
    if p not in SPECIAL and "/" not in p:
        errs.append(f"{where}/parameter: must be a path or one of {', '.join(SPECIAL)}")
        return
    vector = is_vector(v)
    if not isinstance(v["distribution"], str) or v["distribution"] not in DISTRIBUTIONS or v["distribution"] == ("uniform" if vector else "disc"):
        errs.append(f"{where}/distribution: must be one of " + ", ".join(d for d in DISTRIBUTIONS if d != ("uniform" if vector else "disc")))
    elif v["distribution"] == "normal" and not (_num(v.get("sigma_k")) and v["sigma_k"] > 0):
        errs.append(f"{where}/sigma_k: needed for a normal distribution")
    if ("tolerance" in v) == ("record_field" in v):
        errs.append(f"{where}: needs either tolerance or record_field")
    elif "tolerance" in v:
        if not _num(v["tolerance"]) or v["tolerance"] <= 0:
            errs.append(f"{where}/tolerance: must be positive")
        elif p in ("lens_in_bore", "cell_in_housing") and (v["tolerance"] > 1 or v["distribution"] != "disc"):
            errs.append(f"{where}: a position inside a clearance needs a disc with a radius of at most 1")
        if not isinstance(v.get("basis"), str) or v["basis"] not in TOLERANCE_BASES:
            errs.append(f"{where}/basis: must be one of {', '.join(TOLERANCE_BASES)}")
        elif v["basis"] == "manufacturer_specification" and not _text(v.get("source")):
            errs.append(f"{where}/source: a manufacturer specification must name its document")
    else:
        if v["record_field"] not in RECORD.get(p, ()):
            errs.append(f"{where}/record_field: no such tolerance in the lens records for {p}")
        if "basis" in v:
            errs.append(f"{where}/basis: follows from the record and is not stated")
    if not _num(v.get("offset", 0.0)) or not isinstance(v.get("relative", False), bool):
        errs.append(f"{where}: offset must be a number, relative true or false")
    if p in SPECIAL and (v.get("offset") or "relative" in v):
        errs.append(f"{where}: offset and relative are only for values of the configuration")
    if "common" in v:
        _common(errs, f"{where}/common", v["common"])
        if v["distribution"] == "disc":
            errs.append(f"{where}/common: not supported for a disc")


def validate(s: dict) -> list[str]:
    """Every reason why the study cannot be used."""
    errs: list[str] = []
    if not _keys(errs, "study", s, TOP, ("schema", "name", "problem", "variation", "acceptance", "max_optical_loss")):
        return errs
    if s["schema"] != SCHEMA:
        errs.append(f"schema: must be {SCHEMA}")
    if not _text(s["name"]) or not isinstance(s.get("description", ""), str):
        errs.append("name, description: must be texts")
    if isinstance(s["problem"], str):
        if s["problem"] not in named_problems():
            errs.append(f"problem: no problem {s['problem']!r}")
    elif not isinstance(s["problem"], dict):
        errs.append("problem: must be a name or an optimization problem")
    else:
        errs += [f"problem: {e}" for e in validate_problem(s["problem"])]
    if not isinstance(s["variation"], list) or not s["variation"]:
        return [*errs, "variation: must be a list with at least one entry"]
    for i, v in enumerate(s["variation"], 1):
        _variation(errs, f"variation/{v.get('id', i) if isinstance(v, dict) else i}", v)
    ids = [v.get("id") for v in s["variation"] if isinstance(v, dict)]
    if len({str(i) for i in ids}) != len(ids):
        errs.append("variation: an id is used more than once")
    names = [v.get("parameter") for v in s["variation"] if isinstance(v, dict)]
    if len({str(i) for i in names}) != len(names):
        errs.append("variation: a parameter is listed more than once")
    if _keys(errs, "acceptance", s["acceptance"], {"min_yield", "confidence"}, ("min_yield", "confidence")):
        if any(not _num(x) or not 0 < x < 1 for x in s["acceptance"].values()):
            errs.append("acceptance: values must lie between 0 and 1")
    if not _num(s["max_optical_loss"]) or s["max_optical_loss"] < 0:
        errs.append("max_optical_loss: must be a number of 0 or more")
    if not isinstance(s.get("scenarios", []), list):
        errs.append("scenarios: must be a list")
    else:
        for i, c in enumerate(s.get("scenarios", []), 1):
            w = f"scenarios/{i}"
            if _keys(errs, w, c, {"name", "common"}, ("name", "common")):
                if not _text(c["name"]) or not isinstance(c["common"], dict):
                    errs.append(f"{w}: needs a name and the changed shared causes")
                    continue
                for k, x in c["common"].items():
                    if k not in ids:
                        errs.append(f"{w}/common/{k}: no such variation")
                    elif next(v for v in s["variation"] if isinstance(v, dict) and v.get("id") == k).get("distribution") == "disc" and x is not None:
                        errs.append(f"{w}/common/{k}: not supported for a disc")
                    _common(errs, f"{w}/common/{k}", x)
    b = s.get("budget", {})
    if _keys(errs, "budget", b, BUDGET):
        whole = lambda x: isinstance(x, int) and not isinstance(x, bool) and x > 0                    # noqa: E731
        for k, x in b.items():
            if k == "stages":
                ok = isinstance(x, list) and x and all(map(whole, x)) and all(p < q for p, q in zip(x, x[1:]))
            else:
                ok = (_num(x) and 0 < x < 1) if k == "keep" else whole(x)
            if not ok:
                errs.append(f"budget/{k}: " + ("must be rising whole numbers" if k == "stages" else "must lie between 0 and 1" if k == "keep" else "must be a positive whole number"))
    return errs


def prepare(s: dict) -> dict:
    """Validated copy with the complete problem.  The variations replace the tolerances of the problem."""
    errs = validate(s)
    if errs:
        raise StudyError(errs)
    out = _copy(s)
    if isinstance(out["problem"], str):
        out["problem"] = named_problem(out["problem"])
    out["problem"]["tolerances"] = []
    out["budget"] = BUDGET | out.get("budget", {})
    return out
