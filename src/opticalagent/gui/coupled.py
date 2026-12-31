"""Coupled design and optimization for the application: request, candidates, robustness, chosen design and report.

The calculations are those of ``opticalagent.optimize``, ``opticalagent.robust`` and ``opticalagent.coupled``.  This module turns the request into
their input, keeps finished results, and prepares them for the page and the report.  Every drawing is made from the evaluated configuration:
part profiles, calculated beam radii and exactly traced rays.  Mounts and lenses are invented demonstration parts.
"""
from __future__ import annotations

import json
import math
import platform
import re
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from opticalagent_core.digest import digest, pretty_json
from opticalagent_core.figure import INK, MUTED, SERIES, Figure
from optomechanicaldesigner.lenscell import CadUnavailable

from .. import __version__
from ..components import CLASSES, Catalog
from ..components.schema import LENSES
from ..coupled import cad, evaluate, resolve
from ..coupled import optics as op
from ..coupled.diagram import svg
from ..optics.raytrace import Surface, trace_ray
from ..optimize import METRICS, ProblemError, optimize, pareto
from ..optimize.metrics import cost_of
from ..robust import StudyError, run_study, study as packaged_study, verify_design
from ..robust import statistics as st
from ..selection import RequestError, make_request, read_request, select
from ..selection.request import REQUIRED as REQUEST_QUESTIONS
from . import reporting
from .modules import Cancelled, ViewError

DEMONSTRATION = ("Design a 4x beam expander for a 1064 nm Gaussian beam with a 2 mm input diameter, maximum mechanical length of 200 mm, "
                 "and a predicted assembly yield target of 95%.")
EXAMPLES = (("4x expander, 200 mm, 95 % yield", DEMONSTRATION),
            ("Longer, both layouts possible", "Design a 4x beam expander at 1064 nm for a 2 mm input beam, maximum mechanical length 300 mm, assembly yield at least 90%."),
            ("Too short to be possible", "Design a 4x beam expander at 1064 nm for a 2 mm input beam, maximum mechanical length 90 mm, yield 95%."))
# name: (title, unit, group, default, lowest, highest, factor for the display).  No default: the request has to state the value.
FIELDS = {
    "wavelength_nm": ("Wavelength", "nm", "optical", None, 350.0, 2300.0, 1),
    "input_diameter_mm": ("Input beam, 1/e2 diameter", "mm", "optical", None, 0.2, 10.0, 1),
    "magnification": ("Magnification", "x", "optical", None, 1.05, 20.0, 1),
    "magnification_tolerance": ("Magnification tolerance", "%", "optical", 0.015, 0.0005, 0.2, 100),
    "m2": ("Beam quality M2", "", "optical", 1.0, 1.0, 10.0, 1),
    "max_divergence_ratio": ("Divergence, times the smallest", "", "optical", 1.02, 1.0001, 3.0, 1),
    "max_aberration_waves": ("Spherical aberration, RMS", "waves", "optical", 0.07, 0.0001, 1.0, 1),
    "max_clipping": ("Clipping loss", "%", "optical", 1e-4, 1e-9, 0.1, 100),
    "min_transmission": ("Transmission, at least", "%", "optical", 0.97, 0.5, 0.9999, 100),
    "max_pointing_mrad": ("Output direction error", "mrad", "optical", 0.5, 0.001, 20.0, 1),
    "max_length_mm": ("Mechanical length", "mm", "mechanical", 400.0, 20.0, 400.0, 1),
    "max_diameter_mm": ("Outer diameter", "mm", "mechanical", 45.0, 20.0, 100.0, 1),
    "min_radial_clearance_mm": ("Radial clearance, at least", "mm", "mechanical", 0.02, 0.0, 1.0, 1),
    "min_axial_clearance_mm": ("Axial clearance, at least", "mm", "mechanical", 0.2, 0.0, 10.0, 1),
    "min_seat_overlap_mm": ("Lens seat width, at least", "mm", "mechanical", 0.5, 0.0, 5.0, 1),
    "min_guide_length_mm": ("Lens edge guided by the bore", "mm", "mechanical", 1.0, 0.0, 10.0, 1),
    "min_thread_engagement_mm": ("Thread engagement, at least", "mm", "mechanical", 2.0, 0.0, 10.0, 1),
    "min_edge_thickness_mm": ("Lens edge thickness, at least", "mm", "mechanical", 1.5, 0.0, 10.0, 1),
    "min_aperture_ratio": ("Aperture to beam diameter, at least", "", "mechanical", 1.5, 1.0, 10.0, 1),
    "min_yield": ("Predicted yield, at least", "%", "manufacturing", 0.95, 0.5, 0.999, 100),
    "confidence": ("Confidence of the statement", "%", "manufacturing", 0.95, 0.5, 0.999, 100),
    "max_optical_loss": ("Optical figure given up for yield", "%", "manufacturing", 0.1, 0.0, 1.0, 100)}
REQUIRED = tuple(k for k, f in FIELDS.items() if f[3] is None)
CONSTRAINTS = tuple(k for k, f in FIELDS.items() if f[2] == "mechanical" and k.startswith("min_"))
LAYOUTS = {"galilean": "Galilean: diverging and converging lens", "keplerian": "Keplerian: two converging lenses, real focus between them"}
MOUNTS = {"one_barrel": "Both lenses in one barrel", "fixed_cells": "Two cells, fixed", "adjustable_cell": "Two cells, second one adjustable sideways"}
YIELD = "predicted_yield"
OBJECTIVES = ("envelope_length_mm", "envelope_diameter_mm", "aberration_rms_waves", "pointing_sensitivity_mrad_per_mm", "made_to_measure_parts")
WEIGHTS = {"envelope_length_mm": 2.0, "envelope_diameter_mm": 1.0, "aberration_rms_waves": 1.0, "pointing_sensitivity_mrad_per_mm": 1.0, "made_to_measure_parts": 1.0, YIELD: 3.0}
EFFORT = {"quick": {"rate": 240, "title": "Quick: 2 000", "budget": {"stages": [60, 240], "refine_samples": 120, "verify_samples": 2000, "sensitivity_samples": 500}},
          "full": {"rate": 480, "title": "Full: 10 000", "budget": {}}}
TITLES = {"envelope_length_mm": "mechanical length", "envelope_diameter_mm": "outer diameter", "aberration_rms_waves": "spherical aberration", "pointing_sensitivity_mrad_per_mm": "pointing sensitivity",
          "made_to_measure_parts": "parts made to measure", "magnification": "magnification", "divergence_ratio": "divergence ratio", "clipping": "clipping loss", "transmission": "transmission",
          "output_pointing_mrad": "output direction", "output_diameter_mm": "output beam diameter", "smallest_clearance_mm": "smallest clearance", "part_count": "parts"}
WEIGHT_TITLES = {k: TITLES.get(k, "estimated yield") for k in WEIGHTS}
CONDITIONS = {"as_assembled": "not adjusted", "axial": "focus adjusted", "adjusted": "all adjustments"}
SHOWN = tuple(TITLES)
HISTOGRAMS = ("magnification", "output_pointing_mrad", "divergence_ratio", "aberration_rms_waves")
TWICE = {"envelope_length assembly", "envelope_diameter assembly", "clipping assembly"}         # the same limits are also requirements
ALSO_OPTICAL = {"aperture_ratio", "clipping", "adjuster_setting", "target_reachable"}
MAX_TEXT = 2000
NOTHING_REAL = "The mounts and lenses of this page are invented demonstration parts. Nothing listed here can be bought."


# ------------------------------------------------------------------ request
def _demonstration() -> tuple[dict, dict]:
    return packaged_study("galilean_4x"), packaged_study("keplerian_8mm")


def tolerance_fields() -> list[dict]:
    """The assumed tolerances that the user may change; those of the lenses come from the component records."""
    out = []
    for v in _demonstration()[0]["variation"]:
        if "tolerance" in v and v["distribution"] != "disc":
            unit = {"lens_tilt": "mrad", "beam_angle": "mrad"}.get(v["parameter"], "mm")
            out.append({"id": v["id"], "unit": unit, "default": v["tolerance"], "highest": 20 * v["tolerance"]})
    return out


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def check_values(values) -> dict:
    """Known entries with the right type and size; numbers as float, so 1064 and 1064.0 are the same request."""
    if not isinstance(values, dict):
        raise ViewError("the request values must be an object")
    out, bad = {}, {}
    for k, v in values.items():
        if v is None:
            continue
        if k in FIELDS:
            _, unit, _, _, lo, hi, scale = FIELDS[k]
            if not _number(v) or not lo <= v <= hi:
                bad[k] = f"allowed: {lo * scale:g} to {hi * scale:g} {unit}".strip()
            else:
                out[k] = float(v)
        elif k in ("layouts", "mounts"):
            names = LAYOUTS if k == "layouts" else MOUNTS
            if not isinstance(v, list) or not v or any(not isinstance(x, str) or x not in names for x in v):
                bad[k] = "choose at least one"
            else:
                out[k] = [n for n in names if n in v]
        elif k == "weights":
            if not isinstance(v, dict) or set(v) - set(WEIGHTS) or not all(_number(x) and 0 <= x <= 100 for x in v.values()) or not any((WEIGHTS | v).values()):
                bad[k] = "weights are numbers from 0 to 100, and one must be above 0"
            else:
                out[k] = {n: float(v[n]) for n in WEIGHTS if n in v}
        elif k == "tolerances":
            known = {t["id"]: t for t in tolerance_fields()}
            if not isinstance(v, dict) or set(v) - set(known) or not all(_number(x) and 0 < x <= known[n]["highest"] for n, x in v.items()):
                bad[k] = "a tolerance must be above 0 and at most 20 times its first value"
            else:
                out[k] = {n: float(v[n]) for n in known if n in v}
        elif k == "effort":
            if v not in list(EFFORT):
                bad[k] = "unknown sample size"
            else:
                out[k] = v
        else:
            raise ViewError(f"unknown request entry {str(k)[:60]!r}")
    if bad:
        raise ViewError("; ".join(f"{FIELDS[k][0] if k in FIELDS else k}: {m}" for k, m in bad.items()), bad)
    return out


def check_block(b) -> dict | None:
    """What a project stores: the sentence, the values, and the chosen design with the reason.  Results are not part of it."""
    if b is None:
        return None
    if not isinstance(b, dict) or set(b) - {"text", "values", "selected"} or not isinstance(b.get("text", ""), str):
        raise ViewError("the coupled design of this project is not readable")
    s = b.get("selected")
    if s is not None:
        if not isinstance(s, dict) or set(s) - {"design", "note"} or not re.fullmatch(r"[0-9a-f]{12}", str(s.get("design"))) or not isinstance(s.get("note", ""), str):
            raise ViewError("the chosen design of this project is not readable")
        s = {"design": s["design"], "note": s.get("note", "")[:1000]}
    return {"text": b.get("text", "")[:MAX_TEXT], "values": check_values(b.get("values", {})), "selected": s}


_YIELD = (re.compile(r"yield[^.;,%\d]{0,40}(\d+(?:\.\d+)?)\s*(?:%|percent\b)", re.I), re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent\b)[^.;,%\d]{0,30}yield", re.I))
_NOT_USED = {"pulse_duration_fs": "pulse duration", "pulse_energy_uj": "pulse energy"}


def read(text) -> dict:
    """{'values', 'questions', 'notes', 'assumptions'} of a sentence.  The words for the yield are read here, the rest by the reader of the component selection."""
    if not isinstance(text, str) or not text.strip():
        raise ViewError("enter a request first")
    t, values, notes, ask = text[:MAX_TEXT], {}, [], []
    found = next((m for m in (p.search(t) for p in _YIELD) if m), None)
    if found:
        y = float(found[1]) / 100
        t = t[:found.start(1)] + t[found.end():] if found.re is _YIELD[0] else t[:found.start()] + t[found.end(1) + 1:]
        if FIELDS["min_yield"][4] <= y <= FIELDS["min_yield"][5]:
            values["min_yield"] = y
        else:
            ask.append(f"a yield of {100 * y:g} % cannot be shown by simulated samples; which value from 50 to 99.9 % applies?")
    r = read_request(t)
    for k, v in r["values"].items():
        if k == "configuration":
            if v in LAYOUTS:
                values["layouts"] = [v]
        elif k == "objective":
            if v == "length":
                values["weights"] = {"envelope_length_mm": 5.0}
        elif k in _NOT_USED:
            notes.append(f"the {_NOT_USED[k]} is not used on this page")
        elif k in FIELDS:
            values[k] = float(v)
        else:
            notes.append(f"{k.replace('_', ' ')} is not used on this page")
    for k in [k for k in values if k in FIELDS]:
        lo, hi, scale, unit = FIELDS[k][4], FIELDS[k][5], FIELDS[k][6], FIELDS[k][1]
        if not lo <= values[k] <= hi:
            ask.append(f"{FIELDS[k][0]}: {values.pop(k) * scale:g} {unit} is outside the range of the demonstration parts, {lo * scale:g} to {hi * scale:g} {unit}")
    assume = [a for a in r["assumptions"] if "outer lens surfaces" not in a and "orders the results" not in a and "balanced ranking" not in a]
    if "max_length_mm" in values:
        assume.append("the length limit applies to the complete assembly, from the foremost to the rearmost point of any part")
    skip = {q for k, q in REQUEST_QUESTIONS.items() if k not in REQUIRED or k in values}
    return {"values": values, "questions": ask + [q for q in r["questions"] if q not in skip], "notes": notes + r["notes"], "assumptions": assume}


def complete(values: dict) -> dict:
    """The values with every default filled in; raises ViewError while a required value is missing."""
    v = check_values(values)
    gone = [k for k in REQUIRED if k not in v]
    if gone:
        raise ViewError("missing: " + ", ".join(FIELDS[k][0].lower() for k in gone), {k: "required" for k in gone})
    full = {k: v.get(k, f[3]) for k, f in FIELDS.items()}
    return full | {"layouts": v.get("layouts", list(LAYOUTS)), "mounts": v.get("mounts", list(MOUNTS)), "weights": WEIGHTS | v.get("weights", {}), "tolerances": v.get("tolerances", {}), "effort": v.get("effort", "quick")}


def assumptions(block: dict) -> list[str]:
    """What was not stated by the user, in words."""
    v = block["values"]
    out = []
    if block["text"].strip():
        r = read(block["text"])
        own = {k: x for k, x in v.items() if k in FIELDS}
        out += r["assumptions"] + r["notes"] + [f"open question, not applied: {q}" for q in r["questions"]]
        if any(own.get(k) != x for k, x in r["values"].items() if k in FIELDS):
            out.append("values were changed after the sentence was read; the values apply")
    left = [f"{FIELDS[k][0].lower()} {FIELDS[k][3] * FIELDS[k][6]:g} {FIELDS[k][1]}".strip() for k in FIELDS if k not in REQUIRED and k not in v]
    if left:
        out.append("not stated, so the first value of the page applies: " + ", ".join(left))
    changed = v.get("tolerances", {})
    out.append("the tolerances of mounts, beam and adjustment are assumed for a demonstration" + (f"; {len(changed)} of them were changed by the user" if changed else "")
               + "; those of the lenses come from the synthetic component records")
    return out


# ------------------------------------------------------------------ problem and study
def _architectures(v: dict) -> list[dict]:
    """Every wanted layout in every wanted mount, from the demonstration parts of the package."""
    g, k = (s["problem"]["architectures"] for s in _demonstration())
    first = json.loads(json.dumps(g[0]))                              # one barrel with a converging first lens
    first["config"]["lenses"][0]["component"] = k[0]["config"]["lenses"][0]["component"]
    first["variables"][0]["query"]["kinds"] = ["plano_convex"]
    first["config"]["name"] = "Keplerian expander in one barrel"
    two = json.loads(json.dumps(k[0]))
    two["variables"] = [x for x in two["variables"] if x["kind"] != "range"]        # the input beam is given by the request
    next(x for x in two["variables"] if x["name"] == "lens L2")["query"] = {"kinds": ["plano_convex"], "classes": ["synthetic"]}
    out = []
    for layout, barrel, cells in (("galilean", *g), ("keplerian", first, two)):
        if layout not in v["layouts"]:
            continue
        if "one_barrel" in v["mounts"]:
            out.append(barrel | {"name": f"{layout.capitalize()}, one barrel"})
        held = [m for m in v["mounts"] if m != "one_barrel"]
        if held:
            for x in cells["variables"]:
                if x["name"] == "holder of 2":
                    x["options"] = [o for o in x["options"] if ("adjustable_cell" if o["set"]["stack/C2/lateral_travel_mm"] else "fixed_cells") in held]
            out.append(cells | {"name": f"{layout.capitalize()}, two cells"})
    for a in out:
        c = a["config"]
        c["source"] |= {"wavelength_nm": v["wavelength_nm"], "input_diameter_mm": v["input_diameter_mm"], "m2": v["m2"]}
        c["constraints"] |= {q: v[q] for q in CONSTRAINTS} | {"max_envelope_length_mm": v["max_length_mm"], "max_envelope_diameter_mm": v["max_diameter_mm"], "max_clipping": v["max_clipping"]}
        for x in a["variables"]:
            if "coated_for_nm" in x.get("query", {}):
                x["query"]["coated_for_nm"] = v["wavelength_nm"]
    return out


def build(values: dict) -> tuple[dict, dict]:
    """(optimization problem, robust study) of a request.  Both hold the same problem, so their designs are the same."""
    v = complete(values)
    s = _demonstration()[0]
    name = f"{v['magnification']:g}x beam expander, {v['wavelength_nm']:g} nm, {v['input_diameter_mm']:g} mm input beam"
    text = "Request of the application page. Invented demonstration lenses and mounts."
    problem = {"schema": s["problem"]["schema"], "name": name, "description": text, "architectures": _architectures(v), "requirements": [
        {"metric": "magnification", "target": v["magnification"], "tolerance": round(v["magnification"] * v["magnification_tolerance"], 12)}, {"metric": "divergence_ratio", "max": v["max_divergence_ratio"]},
        {"metric": "aberration_rms_waves", "max": v["max_aberration_waves"]}, {"metric": "clipping", "max": v["max_clipping"]}, {"metric": "transmission", "min": v["min_transmission"]},
        {"metric": "output_pointing_mrad", "min": -v["max_pointing_mrad"], "max": v["max_pointing_mrad"]}, {"metric": "envelope_length_mm", "max": v["max_length_mm"]},
        {"metric": "envelope_diameter_mm", "max": v["max_diameter_mm"]}], "objectives": list(OBJECTIVES), "tolerances": []}
    variation = [x | ({"tolerance": v["tolerances"][x["id"]], "basis": "user_entered"} if x["id"] in v["tolerances"] else {}) for x in s["variation"]]
    study = {"schema": s["schema"], "name": name, "description": text, "problem": problem, "variation": variation, "acceptance": {"min_yield": v["min_yield"], "confidence": v["confidence"]},
             "max_optical_loss": v["max_optical_loss"], "scenarios": s["scenarios"], "budget": EFFORT[v["effort"]]["budget"]}
    weights = [{"metric": k, "weight": w} for k, w in v["weights"].items() if w > 0 and k != YIELD]
    return problem | {"preferences": weights}, study


# ------------------------------------------------------------------ finished results
class Store:
    """Finished results by the digest of their complete input.  A file that was changed, or belongs to another version, is not used."""

    def __init__(self, folder: Path):
        self.folder, self.lock = Path(folder), threading.Lock()       # Windows cannot replace a file that is being read

    def _file(self, kind: str, key: str) -> Path:
        return self.folder / f"{kind}_{key[:32]}.json"

    def load(self, kind: str, key: str) -> dict | None:
        f = self._file(kind, key)
        try:
            with self.lock:
                text = f.read_text(encoding="utf-8")
            x = json.loads(text)
            ok = x["input"] == key and x["package_version"] == __version__ and x["sha256"] == digest(x["content"])
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return x["content"] if ok else None

    def save(self, kind: str, key: str, content: dict) -> dict:
        content = json.loads(json.dumps(content, allow_nan=False))             # the same numbers as after opening the file again
        self.folder.mkdir(parents=True, exist_ok=True)
        f = self._file(kind, key)
        tmp = f.with_suffix(".tmp")
        text = pretty_json({"input": key, "package_version": __version__, "sha256": digest(content), "content": content})
        with self.lock:
            tmp.write_text(text, encoding="utf-8", newline="\n")
            tmp.replace(f)
        return content


def key_of(d: dict) -> str:
    """Short name of a design, the same in every result.  The options belong to it: a spacer from stock and one cut to the same length differ."""
    return digest([d["config"], d["options"]])[:12]


def _kind(d: dict) -> tuple[str, str]:
    layout = "galilean" if d["architecture"].startswith("Galilean") else "keplerian"
    side = d["options"].get("holder of 2")
    return layout, "one_barrel" if side is None else "fixed_cells" if side == "fixed cell" else "adjustable_cell"


# ------------------------------------------------------------------ drawings of one design
def drawings(config: dict) -> dict:
    """Section, beam and rays of a configuration, all from its evaluation."""
    r = evaluate(config)
    if r["layout"] is None or r["optics"] is None:
        raise ViewError("this design cannot be drawn: " + r["checks"][0]["text"])
    lay, o, c = r["layout"], r["optics"], resolve(config)
    surf = op.surfaces(c, lay)
    for s in surf:
        s["radius"] = math.inf if s["radius"] == "plane" else s["radius"]
    prof = o["beam"]["profile"]
    a, b = prof[0]["z_mm"], prof[-1]["z_mm"]
    seq = [Surface(s["radius"], s["n2"], t["z"] - s["z"]) for s, t in zip(surf, surf[1:])] + [Surface(surf[-1]["radius"], surf[-1]["n2"], b - surf[-1]["z"])]

    def ray(h):
        p = trace_ray(seq, (h, 0.0, a), (0.0, 0.0, 1.0), z_start=surf[0]["z"])
        return p and {"height_mm": h, "z": [q[2] for q in p], "r": [q[0] for q in p]}
    w = o["beam"]["input_diameter_at_first_vertex_mm"] / 2
    small = ray(0.01 * w)
    ratio = small and abs(small["r"][-2] / small["r"][0])                      # height on the last surface over the input height
    matrix = abs(o["system"]["beam_size_ratio"])
    # the engine also names the waist of the input beam a real focus; only a beam that is clearly smaller than the input is a warning
    tight = [x for x in o["beam"]["waists"] if x["real"] and x["diameter_mm"] < 0.5 * c["source"]["input_diameter_mm"]]
    warnings = [t for t in r["warnings"] if not t.startswith("real focus") or tight]
    beam = [[p["radius_mm"], p["z_mm"]] for p in prof if lay["envelope"]["z_min_mm"] - 25 <= p["z_mm"] <= lay["envelope"]["z_max_mm"] + 25]
    return {"config_sha256": r["config_sha256"], "status": r["status"], "warnings": warnings, "parts": [{k: p[k] for k in ("id", "kind", "label", "profile", "mass_g", "volume_mm3")} for p in lay["parts"]],
            "beam_solid": {"profile": [[0.0, beam[0][1]], *beam, [0.0, beam[-1][1]]]},
            "beam": {"z": [p["z_mm"] for p in prof], "radius": [p["radius_mm"] for p in prof], "output_diameter_mm": o["beam"]["output_diameter_mm"], "output_half_divergence_mrad": o["beam"]["output_half_divergence_mrad"],
                     "waists": [x for x in o["beam"]["waists"] if x["real"]]},
            "apertures": [{k: x[k] for k in ("part", "aperture", "diameter_mm", "z_mm", "beam_diameter_mm", "loss")} for x in o["clipping"]["apertures"]],
            "rays": [q for q in (ray(f * w) for f in (-1, -0.5, 0, 0.5, 1)) if q], "vertices": {x["id"]: x["vertices_z_mm"] for x in lay["lenses"]}, "envelope": lay["envelope"], "mass_g": r["mass_g"],
            "separations": [{k: s[k] for k in ("name", "distance_mm", "points", "state")} for s in r["separations"]], "adjustment": r["adjustment"],
            "quantities": {k: q for k, q in r["quantities"].items() if q["value"] is not None},
            "check": {"name": "beam ratio: ray matrix against an exactly traced ray close to the axis", "engine": matrix, "independent": ratio, "pass": bool(ratio) and abs(ratio / matrix - 1) < 1e-4}}


def margin_rows(d: dict, verified: dict | None = None) -> list[dict]:
    """Every limit of a design with the nominal value and the share of simulated assemblies that miss it."""
    seen = verified["conditions"]["adjusted"] if verified else None
    out = []
    for m in d["margins"]:
        if m["name"] in TWICE:
            continue
        check, _, part = m["name"].partition(" ")
        optical = check in ALSO_OPTICAL or (check in METRICS and METRICS[check][2])
        side = {"min": "lower limit", "max": "upper limit"}.get(part, part)
        q = seen and (seen["margins"].get(m["name"]) or seen["margins"].get(check))              # the direction is simulated as one value for both sides
        out.append({**m, "kind": "optical" if optical else "mechanical", "title": TITLES.get(check, check.replace("_mm", "").replace("_", " ")) + (f", {side}" if side else ""),
                    "missed": q["violated"] if q and "violated" in q else None, "samples": seen["samples"] if seen else None})
    return out


# ------------------------------------------------------------------ commercial parts
def commercial(cat: Catalog, values: dict) -> dict:
    """Whether loaded real components can satisfy the request.  Lens pairs are searched by the component selection; mounting parts are only looked up."""
    v = complete(values)
    real = sorted({f["record_class"] for f in cat.files if f["ids"]} - {"synthetic"})
    if not real:
        return {"state": "not_loaded", "text": "No catalogue with real components is loaded, so it was not checked whether the request can be met with parts that can be bought.", "pairs": [], "lacking": []}
    ids = [i for f in cat.files if f["record_class"] != "synthetic" for i in f["ids"]]
    kinds = [cat.get(i)["kind"] for i in ids]
    try:
        r = select(cat, make_request(wavelength_nm=v["wavelength_nm"], magnification=v["magnification"], input_diameter_mm=v["input_diameter_mm"], max_length_mm=v["max_length_mm"],
                                     magnification_tolerance=v["magnification_tolerance"], max_clipping=v["max_clipping"], m2=v["m2"], classes=real))
    except RequestError as e:
        return {"state": "not_checked", "text": "The component selection cannot use this request: " + "; ".join(e.problems), "pairs": [], "lacking": []}
    pairs = [{"id": e["id"], "magnification": e["magnification"], "length_mm": e["length_mm"], "tubes_that_fit": [t["id"] for t in (e["mounting"] or {}).get("compatible", [])]} for e in r["accepted"]]
    lacking = ["a catalogue entry for lens cells, spacers, retaining rings and an axial adjuster", "any mount with a sideways adjustment", "tolerances of the mounting parts, without which no assembly yield can be predicted"]
    if not any(p["tubes_that_fit"] for p in pairs):
        lacking.insert(0, "a mounting tube that is shown to hold both lenses at the needed distance")
    n = sum(k in LENSES for k in kinds)
    text = (f"The loaded real components do not satisfy the complete request. {len(pairs)} of the pairs of {n} listed lenses meet the optical limits and the length between the lens surfaces, "
            f"but the catalogue lacks: {'; '.join(lacking)}.") if pairs else (f"The loaded real components do not satisfy the request: no pair of the {n} listed lenses meets the optical limits within the length. "
                                                                           f"The catalogue also lacks: {'; '.join(lacking)}.")
    return {"state": "not_satisfied", "text": text, "pairs": pairs[:5], "lacking": lacking, "local_only": r["contains_local_only_data"], "classes": [CLASSES[c] for c in real]}


# ------------------------------------------------------------------ the page
class Desk:
    """Everything the page asks for.  ``workers`` above 1 spreads the simulated assemblies over processes; the numbers do not depend on it."""

    def __init__(self, folder: Path, loaded: Catalog, workers: int = 1):
        self.store, self.loaded, self.workers = Store(folder), loaded, workers
        self.parts = Catalog.load()                                             # only the synthetic parts of the package take part

    def description(self) -> dict:
        return {"fields": [{"name": k, "title": t, "unit": u, "group": g, "default": d, "lowest": lo, "highest": hi, "scale": s} for k, (t, u, g, d, lo, hi, s) in FIELDS.items()],
                "layouts": LAYOUTS, "mounts": MOUNTS, "weights": WEIGHTS, "weight_titles": WEIGHT_TITLES, "tolerances": tolerance_fields(), "effort": {k: e["title"] for k, e in EFFORT.items()}, "titles": TITLES,
                "units": {k: METRICS[k][0] for k in SHOWN}, "objectives": list(OBJECTIVES), "histograms": list(HISTOGRAMS), "conditions": CONDITIONS, "examples": [{"title": t, "text": x} for t, x in EXAMPLES], "notice": NOTHING_REAL}

    # results -------------------------------------------------------------------------------------------------------------------------------
    def inputs(self, block) -> tuple[dict, dict, dict]:
        b = check_block(block)
        if b is None:
            raise ViewError("no request")
        try:
            return b, *build(b["values"])
        except (ProblemError, StudyError) as e:
            raise ViewError("; ".join(e.errors)) from e

    def _run(self, work, progress, cancelled):
        """Runs ``work(log, mapper)`` with progress, cancellation and, if wanted, several processes."""
        now, pool = {"text": ""}, ProcessPoolExecutor(self.workers) if self.workers > 1 else None

        def log(text):
            if cancelled():
                raise Cancelled
            now["text"] = text
            progress(0, 0, text)

        def mapper(f, jobs):
            for i, r in enumerate(pool.map(f, jobs) if pool else map(f, jobs), 1):
                if cancelled():
                    raise Cancelled
                progress(i, len(jobs), now["text"])
                yield r
        try:
            return work(log, mapper)
        except (ProblemError, StudyError) as e:
            raise ViewError("; ".join(e.errors)) from e
        finally:
            if pool:
                pool.shutdown(wait=True, cancel_futures=True)

    def candidates(self, block, progress=lambda *a: None, cancelled=lambda: False) -> dict:
        _, problem, _ = self.inputs(block)
        detail: dict = {}
        r = self._run(lambda log, mapper: optimize(problem, self.parts, log, detail), progress, cancelled)
        self.store.save("candidates", digest(problem), {"result": r, "designs": detail["designs"]})
        return self.state(block)

    def robustness(self, block, progress=lambda *a: None, cancelled=lambda: False) -> dict:
        b, _, study = self.inputs(block)
        detail: dict = {"rate": EFFORT[complete(b["values"])["effort"]]["rate"]}
        r, samples = self._run(lambda log, mapper: run_study(study, self.parts, log, mapper, detail), progress, cancelled)
        seen = [{"key": key_of(d), "estimate": d["estimate"]} for d in detail["designs"]]
        self.store.save("robustness", digest(study), {"result": r, "seen": seen, "distributions": {n: _distributions(samples, n, r["requirements"]) for n in r["verified"]}})
        return self.state(block)

    def verify(self, block, key, progress=lambda *a: None, cancelled=lambda: False) -> dict:
        """New samples for one design that the study did not verify."""
        _, problem, study = self.inputs(block)
        d = self._design(problem, key)
        try:
            r, samples = self._run(lambda log, mapper: verify_design(study, d["architecture"], d["pick"], d["point"], self.parts, log, mapper), progress, cancelled)
        except ValueError as e:
            raise ViewError(str(e)) from e
        self.store.save("verified", digest([digest(study), key]), {"result": r, "distributions": _distributions(samples, r["design"]["number"], problem["requirements"])})
        return self.state(block)

    def _stored(self, problem: dict) -> dict:
        c = self.store.load("candidates", digest(problem))
        if c is None:
            raise ViewError("generate the candidates of this request first")
        return c

    def _design(self, problem: dict, key) -> dict:
        d = next((d for d in self._stored(problem)["designs"] if key_of(d) == key), None)
        if d is None:
            raise ViewError("this design is not a candidate of the present request")
        return d

    def _tested(self, problem: dict, study: dict, keys=()) -> dict:
        """Verified yields by design: from the study, and from the single verifications of the given designs."""
        out, x = {}, self.store.load("robustness", digest(study))
        if x:
            for n, v in x["result"]["verified"].items():
                out[key_of(x["result"]["designs"][n])] = {"verified": v, "sensitivity": x["result"]["sensitivity"][n], "distributions": x["distributions"][n], "alone": False}
        for k in keys:
            if k not in out and (y := self.store.load("verified", digest([digest(study), k]))):
                out[k] = {"verified": y["result"]["verified"], "sensitivity": y["result"]["sensitivity"], "distributions": y["distributions"], "alone": True}
        return out

    def state(self, block) -> dict:
        """What is known for the present request.  Finished results are found again by the digest of their input."""
        b, problem, study = self.inputs(block)
        c, x = self.store.load("candidates", digest(problem)), self.store.load("robustness", digest(study))
        out = {"problem_sha256": digest(problem), "study_sha256": digest(study), "assumptions": assumptions(b), "commercial": commercial(self.loaded, b["values"]), "candidates": None, "robustness": None, "tested": {}}
        if c is None:
            return out
        r, seen = c["result"], {s["key"]: s["estimate"] for s in (x or {}).get("seen", [])}
        name = {d["number"]: key_of(d) for d in c["designs"]}
        rows = []
        for d in c["designs"]:
            layout, mount = _kind(d)
            k = name[d["number"]]
            rows.append({"key": k, "number": d["number"], "layout": layout, "mount": mount, "options": d["options"], "on_front": d["on_front"], "metrics": {m: d["metrics"][m] for m in SHOWN},
                         "smallest_margin": {q: d["margins"][0][q] for q in ("name", "relative")}, "estimate": seen.get(k)})
        out["with_yield"] = _with_yield(rows, complete(b["values"])["weights"]) if seen else None
        ruled = {}
        for q in r["combinations"]["rows"]:
            e = ruled.setdefault(q["architecture"], {"architecture": q["architecture"], "total": 0, "feasible": 0, "ruled_out": 0, "undetermined": 0, "why": {}})
            e["total"] += q["count"]
            e["feasible"] += q["count"] * (q["outcome"] == "feasible")
            e["ruled_out"] += q["count"] * (q["outcome"] == "impossible")
            e["undetermined"] += q["count"] * (q["outcome"] == "undetermined")
            if q["outcome"] == "impossible":                                  # one example for every kind of reason, the one closest to its limit
                g = e["why"].setdefault(re.sub(r"[-\d.]*\d", "#", q["reason"]), {"count": 0, "example": _reason(q["reason"]), "excess": math.inf})
                g["count"] += q["count"]
                if q.get("excess", math.inf) < g["excess"]:
                    g.update(example=_reason(q["reason"]), excess=q["excess"])
        out["candidates"] = {"status": r["status"], "summary": r["summary"], "designs": rows, "calculations": r["calculations"], "combinations": r["combinations"]["total"], "outcomes": r["combinations"]["outcomes"],
                             "architectures": [e | {"why": [{"count": g["count"], "example": g["example"]} for g in sorted(e["why"].values(), key=lambda g: -g["count"])]} for e in ruled.values()], "ruled_out_because": r["combinations"]["ruled_out_because"], "notes": r["notes"],
                             "recommendations": [{**{k: q[k] for k in ("category", "title", "rule", "reasons")}, "key": name.get(q["design"])} for q in r["recommendations"] if q["category"] != "robust"],
                             "closest": [{"architecture": d["architecture"], "options": d["options"], "failed": d["failed"][:4]} for d in r["closest"]], "limits_of_model": r["limits_of_model"]}
        out["tested"] = self._tested(problem, study, [*name.values()])
        if x:
            q = x["result"]
            at = {n: key_of(d) for n, d in q["designs"].items()}
            out["robustness"] = {**{k: q[k] for k in ("status", "summary", "acceptance", "simultaneous_confidence", "variation", "seed", "effort", "limits_of_model") if k in q},
                                 "methods": {k: {"title": m["title"], "key": at.get(str(m["design"])), "reason": m.get("reason")} for k, m in q["methods"].items()},
                                 "comparison": q["comparison"], "scenarios": [s | {"key": at[str(s["design"])]} for s in q["scenarios"]]}
        return out

    def design(self, block, key) -> dict:
        _, problem, study = self.inputs(block)
        d = self._design(problem, key)
        layout, mount = _kind(d)
        t = self._tested(problem, study, [key]).get(key)
        return {"key": key, "number": d["number"], "layout": layout, "mount": mount, "options": d["options"], "metrics": {m: d["metrics"][m] for m in SHOWN}, "margins": margin_rows(d, t and t["verified"]), "drawings": drawings(d["config"])}

    def cad_check(self, block, key) -> dict:
        _, problem, _ = self.inputs(block)
        r = cad.check(evaluate(self._design(problem, key)["config"]))
        return {k: r[k] for k in ("largest_volume_difference", "largest_distance_difference_mm", "envelope_length_cad_mm", "envelope_length_mm", "pass")} | {"volumes": len(r["volumes"]), "distances": len(r["distances"])}

    def step(self, block, key, path: Path) -> bytes:
        _, problem, _ = self.inputs(block)
        cad.export_step(evaluate(self._design(problem, key)["config"]), path)
        data = path.read_bytes()
        path.unlink()
        return data

    def svg(self, block, key) -> bytes:
        _, problem, _ = self.inputs(block)
        return svg(evaluate(self._design(problem, key)["config"])).encode()

    # report --------------------------------------------------------------------------------------------------------------------------------
    def report(self, folder: Path, title: str, block, progress=lambda *a: None) -> dict:
        """Writes the report, its data and the files of the chosen design into a new folder."""
        b, problem, study = self.inputs(block)
        s, stored = self.state(block), self._stored(problem)
        sel = b["selected"]
        if sel is None and s["candidates"]["designs"]:
            raise ViewError("choose the final design before the report is written")
        chosen = self._design(problem, sel["design"]) if sel else None
        progress(1, 3, "report")
        files = {"request.json": {"text": b["text"], "stated": b["values"], "complete": complete(b["values"]), "assumptions": s["assumptions"]}, "optimization_problem.json": problem, "robust_study.json": study,
                 "candidates.json": stored["result"]}
        x = self.store.load("robustness", digest(study))
        if x:
            files["robustness.json"] = x["result"]
        cad_result = None
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        name = f"{stamp}_{digest([s['study_sha256'], sel])[:8]}"
        out, k = folder / name, 1
        while out.exists():
            k += 1
            out = folder / f"{name}_{k}"
        out.mkdir(parents=True)
        if chosen:
            files["chosen_design.json"] = {"design": sel["design"], "reason": sel["note"], "options": chosen["options"], "metrics": chosen["metrics"], "margins": chosen["margins"], "config": chosen["config"]}
            y = s["tested"].get(sel["design"])
            if y and y["alone"]:
                files["chosen_design_yield.json"] = y
            progress(2, 3, "drawing and CAD files")
            r = evaluate(chosen["config"])
            (out / "chosen_design.svg").write_text(svg(r), encoding="utf-8", newline="\n")
            try:
                cad_result = cad.check(r)
                cad.export_step(r, out / "chosen_design.step")
                files["cad_check.json"] = cad_result
            except CadUnavailable:
                pass
        c = content(title, b, s, chosen, chosen and drawings(chosen["config"]), cad_result, self)
        (out / "report.html").write_text(reporting.to_html(c), encoding="utf-8", newline="\n")
        (out / "report.pdf").write_bytes(reporting.to_pdf(c))
        for n, data in files.items():
            (out / n).write_text(pretty_json(data), encoding="utf-8", newline="\n")
        return {"folder": out.name, "files": sorted(f.name for f in out.iterdir()), "digest": c["digest"]}


def _reason(text: str) -> str:
    """Names of failed mechanical checks as words; other reasons are sentences already."""
    return "limits not met: " + text.replace("_", " ") if re.fullmatch(r"[a-z]+_\w+ [^;]+(; [a-z_]+ [^;]+)*", text) else text


def _with_yield(rows: list, weights: dict) -> dict:
    """Front of all objectives together with the estimated yield, and the design with the smallest weighted loss.  Marks the rows."""
    rated = [r for r in rows if r["estimate"]]
    costs = [[cost_of(m, r["metrics"][m]) for m in OBJECTIVES] + [-r["estimate"]["passed"] / r["estimate"]["samples"]] for r in rated]
    on = {rated[i]["key"] for i in pareto.front(costs)}
    low, high = ([f(c[i] for c in costs) for i in range(len(OBJECTIVES) + 1)] for f in (min, max))
    share = [weights[k] / sum(weights.values()) for k in (*OBJECTIVES, YIELD)]
    for r in rows:
        r["on_yield_front"] = r["key"] in on
    for r, c in zip(rated, costs):
        r["loss"] = sum(w * (x - a) / ((b - a) or 1.0) for w, x, a, b in zip(share, c, low, high))
    best = min((r for r in rated if r["on_yield_front"]), key=lambda r: (r["loss"], r["number"]))
    return {"front": len(on), "rated": len(rated), "samples": rated[0]["estimate"]["samples"], "preferred": best["key"], "loss": best["loss"]}


def _distributions(samples: dict, n, requirements: list) -> dict:
    """Histograms of the required quantities of one verified design, before and after the adjustments."""
    names, out = [str(x) for x in samples["metric_names"]], {}
    for q in requirements:
        m = q["metric"]
        if m not in HISTOGRAMS or m not in names:
            continue
        lo, hi = (q["target"] - q["tolerance"], q["target"] + q["tolerance"]) if "target" in q else (q.get("min"), q.get("max"))
        both = {c: st.histogram(samples[f"design_{n}_{c}_metrics"][:, names.index(m)].astype(float)) for c in ("as_assembled", "adjusted")}
        out[m] = {"min": lo, "max": hi, **both}
    return out


# ------------------------------------------------------------------ report
PART_COLOR = {"tube": MUTED, "cell": SERIES[0], "ring": SERIES[3], "spacer": SERIES[6], "adjuster": SERIES[2], "stop": INK, "lens": INK}


def _closed(p: dict, sign: int) -> tuple[list, list]:
    q = [*p["profile"], p["profile"][0]]
    return [v[1] for v in q], [sign * v[0] for v in q]


def fig_layout(d: dict, title: str, w=460.0, h=210.0) -> Figure:
    s = [{"name": "", "x": x, "y": y, "color": INK, "width": 1.2} for p in d["parts"] if p["kind"] == "lens" for x, y in (_closed(p, 1), _closed(p, -1))]
    s += [{"name": "", "x": d["beam"]["z"], "y": [k * r for r in d["beam"]["radius"]], "color": SERIES[7], "width": 1.4} for k in (1, -1)]
    s += [{"name": "", "x": q["z"], "y": q["r"], "color": SERIES[0], "width": 0.7} for q in d["rays"]]
    return Figure(title, "z (mm)", "height (mm)", s, caption="Red: calculated 1/e2 radius. Blue: exactly traced rays that enter parallel to the axis. Black: lens surfaces. Heights are enlarged.", width=w, height=h)


def fig_envelope(d: dict, title: str, w=460.0, h=190.0) -> Figure:
    return Figure(title, "z (mm)", "1/e2 beam diameter (mm)", [{"name": "", "x": d["beam"]["z"], "y": [2 * r for r in d["beam"]["radius"]], "color": SERIES[7]}],
                  vlines=[(v[0], k) for k, v in d["vertices"].items()], ylim=(0, 1.15 * 2 * max(d["beam"]["radius"])), caption="Gaussian beam through all surfaces; the lines mark the first vertex of each lens.", width=w, height=h)


def fig_section(d: dict, title: str, w=460.0, h=190.0) -> Figure:
    s = [{"name": "", "x": x, "y": y, "color": PART_COLOR[p["kind"]], "width": 1.0} for p in d["parts"] for x, y in (_closed(p, 1), _closed(p, -1))]
    s += [{"name": "", "x": d["beam"]["z"], "y": [k * r for r in d["beam"]["radius"]], "color": SERIES[7], "width": 0.8} for k in (1, -1)]
    return Figure(title, "z (mm)", "r (mm)", s, equal=True, caption="Section through the calculated part profiles, both axes to the same scale. The same profiles make the CAD solids.", width=w, height=h)


def fig_pareto(rows: list, x: str, y: str, chosen: str | None, w=460.0, h=250.0) -> Figure:
    pts = [(r["metrics"][x], r["metrics"][y], r["on_front"], r["key"]) for r in rows if None not in (r["metrics"][x], r["metrics"][y])]
    s = [{"name": n, "x": [p[0] for p in q], "y": [p[1] for p in q], "color": c, "points": True} for n, q, c in (
        ("feasible", [p for p in pts if not p[2]], "#a9b6c0"), ("on the front", [p for p in pts if p[2]], SERIES[0]), ("chosen", [p for p in pts if p[3] == chosen], SERIES[7])) if q]
    axis = lambda m: f"{TITLES[m]} ({METRICS[m][0]})" if METRICS[m][0] else TITLES[m]                                       # noqa: E731
    xs = [p[0] for p in pts]
    pad = 0.05 * ((max(xs) - min(xs)) or 1)
    return Figure(f"{TITLES[x].capitalize()} and {TITLES[y]}", axis(x), axis(y), s, xlim=(min(xs) - pad, max(xs) + pad), caption=f"{len(pts)} feasible designs; every point is a calculated configuration.", width=w, height=h)


def fig_histogram(q: dict, title: str, xlabel: str, limits=(), w=300.0, h=190.0, color=SERIES[0]) -> Figure:
    return Figure(title, xlabel, "assemblies", bars=[{"x0": a, "x1": b, "y": n, "color": color} for a, b, n in zip(q["edges"], q["edges"][1:], q["counts"])], vlines=list(limits), width=w, height=h)


def fig_sensitivity(s: dict, title: str, w=460.0) -> Figure | None:
    rows = [r for r in s["without_one_variation"] if round(100 * r["difference"], 1)][:8]
    if not rows:
        return None
    return Figure(title, "percentage points of yield gained when this variation is removed", hbars=[{"label": r["variation"], "value": max(0.0, 100 * r["difference"]), "text": f"{100 * r['difference']:+.1f}", "color": SERIES[6]} for r in rows],
                  width=w, height=62 + 17 * len(rows))


def fig_shares(s: dict, metric: str) -> list:
    q = s["variance_shares"].get(metric)
    if not q or not q["shares"]:
        return []
    rows = q["shares"][:8]
    return [Figure(f"What varies the {TITLES[metric]}", "share of the variance after adjustment", hbars=[{"label": r["variation"], "value": 100 * r["share"], "text": f"{100 * r['share']:.0f} %", "color": SERIES[0]} for r in rows],
                   width=460.0, height=62 + 17 * len(rows))]


def _text(m: str, v) -> str:
    u = METRICS[m][0]
    return "not known" if v is None else f"{100 * v:.4g} %" if u == "power fraction" else f"{v:.4g} {u}".strip()


def yield_text(v: dict | None, c: str = "adjusted") -> str:
    if v is None:
        return "not calculated"
    q = v["conditions"][c]
    return f"{100 * q['yield']:.2f} % ({q['passed']} of {q['samples']}, 95 % interval {100 * q['wilson95'][0]:.2f} to {100 * q['wilson95'][1]:.2f} %)"


def statement(t: dict | None, target: float) -> str:
    """The only sentence about reaching the yield; it follows the confidence bound."""
    if t is None:
        return f"The yield of the chosen design was not verified, so nothing is stated about the required {100 * target:g} %."
    d = t["verified"]["decision"]
    head = {"shown": "The required yield is shown in simulation", "not reached": "The required yield is not reached in simulation", "open": "The simulation does not decide whether the required yield is reached"}[d["state"]]
    return f"{head}: {d['text']} (one-sided confidence {100 * d['confidence_each']:.4g} %)."


def content(title: str, b: dict, s: dict, chosen: dict | None, pic: dict | None, cad_result: dict | None, desk: Desk) -> dict:
    """Report blocks in the format of ``reporting.to_html`` and ``to_pdf``."""
    v, c, x = complete(b["values"]), s["candidates"], s["robustness"]
    key = b["selected"]["design"] if chosen else None
    t = s["tested"].get(key)
    row = next((r for r in c["designs"] if r["key"] == key), None)
    out = [("h1", title), ("p", "Coupled design and optimization report. All values are SIMULATIONS calculated by OpticalAgent from the inputs listed below. Nothing was measured and no commercial software was used. " + NOTHING_REAL),
           ("h2", "Summary")]
    summary = [["request", b["text"] or "values entered on the page"], ["candidates", c["summary"]]]
    if chosen:
        summary += [["chosen design", f"{LAYOUTS[row['layout']].split(':')[0]}, {MOUNTS[row['mount']].lower()}, number {row['number']}"], ["reason given by the user", b["selected"]["note"] or "none"],
                    ["mechanical length", _text("envelope_length_mm", row["metrics"]["envelope_length_mm"])], ["magnification", _text("magnification", row["metrics"]["magnification"])], ["predicted yield", yield_text(t and t["verified"])]]
        out.append(("p", statement(t, v["min_yield"])))
    out += [("table", (["item", "value"], summary)), ("h2", "1. Requirements and constraints"), ("table", (["quantity", "limit", "origin"], [
        [FIELDS[k][0], f"{v[k] * FIELDS[k][6]:g} {FIELDS[k][1]}".strip(), "stated" if k in b["values"] else "first value of the page"] for k in FIELDS])),
        ("p", "Layouts: " + "; ".join(LAYOUTS[k] for k in v["layouts"]) + ". Mounting: " + "; ".join(MOUNTS[k] for k in v["mounts"]) + "."), ("h3", "Assumptions"), ("list", s["assumptions"]),
        ("h2", "2. Commercial components"), ("p", s["commercial"]["text"])]
    if s["commercial"].get("local_only"):
        out.append(("p", "This statement was made with manufacturer or user data for local use only. Do not pass it on."))
    out += [("h2", "3. Candidates"), ("p", f"{c['combinations']} combinations of lenses, orientations and mounts. {c['summary'].capitalize()}. The search is deterministic."), ("table", (["layout and mount", "combinations", "feasible", "ruled out", "data missing"], [
        [a["architecture"], str(a["total"]), str(a["feasible"]), str(a["ruled_out"]), str(a["undetermined"])] for a in c["architectures"]])),
        ("p", "Why combinations are ruled out, with the closest example of each kind:"), ("list", [f"{a['architecture']}, {g['count']} combinations: {g['example']}" for a in c["architectures"] for g in a["why"][:3]])]
    if not chosen:
        out += [("p", "No candidate meets the requirements, so no design was chosen. Nothing was relaxed."), ("list", [f"{q['count']} combinations: {q['example']}" for q in c["ruled_out_because"]])]
    else:
        out += _chosen(row, pic, t, key, c, x, cad_result, chosen, desk, s, v)
    out += [("h2", "Limits of the model"), ("list", list(dict.fromkeys([*c["limits_of_model"], *(x["limits_of_model"] if x else [])]))), ("h2", "Reproducibility"),
            ("table", (["item", "value"], [["package", f"opticalagent {__version__}"], ["Python / platform", f"{sys.version.split()[0]} / {platform.system()}"], ["optimization problem SHA-256", s["problem_sha256"]],
                                           ["robust study SHA-256", s["study_sha256"]], ["random seed", str(x["seed"]) if x else "no random numbers were used"]])),
            ("p", "The files beside this report hold every input and result. Repeat the simulation with: python -m opticalagent.robust run robust_study.json")]
    return {"title": title, "blocks": out, "digest": digest([s["problem_sha256"], s["study_sha256"], key, t and t["verified"]["pass_sha256"]])}


def _chosen(row, pic, t, key, c, x, cad_result, chosen, desk, s, v) -> list:
    rows, others = c["designs"], [m for m in OBJECTIVES[1:] if len({r["metrics"][m] for r in c["designs"]}) > 1]
    out = [("figs", [fig_pareto(rows, OBJECTIVES[0], m, key, 300, 220) for m in others[:2]])] if others else []
    out += [("h2", "4. Optical evaluation of the chosen design"), ("figs", [fig_layout(pic, "Optical layout with traced rays")]), ("figs", [fig_envelope(pic, "Gaussian beam envelope")]),
            ("table", (["quantity", "value"], [[TITLES[m], _text(m, row["metrics"][m])] for m in ("magnification", "output_diameter_mm", "divergence_ratio", "aberration_rms_waves", "clipping", "transmission")])),
            ("p", f"Independent check, {pic['check']['name']}: {pic['check']['engine']:.6g} and {pic['check']['independent']:.6g}, {'agree' if pic['check']['pass'] else 'DO NOT AGREE'}."),
            ("h2", "5. Mechanical evaluation of the chosen design"), ("figs", [fig_section(pic, "Mechanical cross-section")]),
            ("table", (["part", "type", "mass (g)"], [[p["label"], p["kind"], "not known" if p["mass_g"] is None else f"{p['mass_g']:.2f}"] for p in pic["parts"]]))]
    out.append(("p", "CAD solids were not made: CadQuery is not installed." if cad_result is None else
                f"CAD solids of {len(cad_result['volumes'])} parts: volumes and {len(cad_result['distances'])} distances {'agree' if cad_result['pass'] else 'DO NOT AGREE'} with the calculated profiles "
                f"(largest differences {cad_result['largest_volume_difference']:.1e} relative and {cad_result['largest_distance_difference_mm']:.1e} mm). The assembly is stored as chosen_design.step."))
    out += [("h3", "Margins to every limit"), ("table", (["limit", "value", "allowed", "margin", "assemblies that miss it"], [
        [m["title"], f"{m['value']:.4g}" if _number(m["value"]) else "", f"{m['limit']:.4g} {m['unit']}".strip() if _number(m["limit"]) else "", f"{m['margin']:.4g}", "not simulated" if m["missed"] is None else f"{m['missed']} of {m['samples']}"]
        for m in margin_rows(chosen, t and t["verified"])])), ("h2", "6. Robustness")]
    if t is None:
        return out + [("p", "The yield of this design was not verified." + ("" if x else " The robustness analysis was not run."))]
    f, q = t["verified"]["conditions"], t["verified"]["conditions"]["adjusted"]["smallest_relative_margin"]["histogram"]
    out += [("p", statement(t, v["min_yield"])), ("p", x["simultaneous_confidence"] + "." if x and not t["alone"] else "The bound holds for this design alone; it was verified on its own."),
            ("table", (["condition", "yield"], [[CONDITIONS[k], yield_text(t["verified"], k)] for k in CONDITIONS]))]
    d = t["distributions"].get("output_pointing_mrad")
    pics = [fig_histogram(q, "Smallest margin of every assembly", "margin divided by its limit", [(0.0, "limit")], color=SERIES[5])] if q else []
    if d and d["adjusted"]:
        pics.append(fig_histogram(d["adjusted"], "Output direction, all adjustments", "mrad", [(d["min"], "min"), (d["max"], "max")]))
    out += [("figs", pics), *([] if (costs := fig_sensitivity(t["sensitivity"], "What costs yield")) else [("p", "Removing any single variation changes the yield by less than 0.05 percentage points.")]),
            *([("figs", drivers)] if (drivers := [q for q in (costs, *fig_shares(t["sensitivity"], "magnification")) if q]) else [])]
    if f["adjusted"]["failure_modes"]:
        out.append(("list", [f"{m['limit'].replace('_', ' ')}: missed by {m['assemblies']} assemblies" for m in f["adjusted"]["failure_modes"][:5]]))
    if x:
        out += [("h3", "Variations"), ("table", (["variation", "distribution", "largest half width", "origin"], [[
            w["id"], w["distribution"], _width(w), "synthetic component record" if w["from_lens_record"] else ", ".join(n.replace("_", " ") for n in w["basis"])] for w in x["variation"]]))]
    before = x and x["methods"]["nominal"]["key"]
    if before and before != key:
        r, u = next(z for z in rows if z["key"] == before), s["tested"][before]
        other = desk.design({"text": "", "values": v, "selected": None}, before)["drawings"]
        out += [("h2", "7. Before and after"), ("p", "Before: best nominal optical performance, chosen without looking at tolerances. After: the chosen design. Both were simulated with the same random numbers."),
                ("figs", [fig_section(other, "Before", 300, 150), fig_section(pic, "After", 300, 150)]),
                ("table", (["quantity", "before", "after"], [["mounting", MOUNTS[r["mount"]], MOUNTS[row["mount"]]]] + [[TITLES[m], _text(m, r["metrics"][m]), _text(m, row["metrics"][m])] for m in SHOWN]
                           + [[f"yield, {CONDITIONS[k]}", yield_text(u["verified"], k), yield_text(t["verified"], k)] for k in CONDITIONS]))]
    elif before:
        out += [("h2", "7. Before and after"), ("p", "The chosen design is also the design with the best nominal optical performance, so there is nothing to compare.")]
    return out


def _width(w: dict) -> str:
    h = [abs(r["half"]) for q in w["in_designs"].values() for r in q]
    return f"{max(h):g} {w['unit'] if w['unit'] != 'unit of the value' else 'mm'}" if h else "not in these designs"


__all__ = ["DEMONSTRATION", "Desk", "FIELDS", "build", "check_block", "commercial", "complete", "drawings", "read"]
