"""Configuration ``opticalagent.coupled_assembly/1``: fields, units, validation, and the JSON Schema made from the same table.

Conventions.  Lengths in mm, wavelengths in nm, small angles in mrad.  Light travels along +z.  z = 0 is datum A, the front face of
the housing (without a housing: the front face of the first part of the stack).  A radius of curvature is positive when its centre
lies to the right of the surface; a flat surface is "plane".  The order of radii, thicknesses and glasses is the order in which light
meets them when the lens is not reversed.  All apertures and mechanical sizes are diameters.

``null`` means "not known".  It is always accepted in place of a number, is reported as missing, and is never replaced by a default.
"""
from __future__ import annotations

import math

from ..components import Catalog, refractive_index, value
from ..components.schema import LENSES

SCHEMA = "opticalagent.coupled_assembly/1"
BASES = {"synthetic_demonstration": "invented for a demonstration", "user_entered": "stated by the user, not checked",
         "manufacturer_specification": "taken from a manufacturer's document named in 'source'"}
TOLERANCE_BASES = {"assumed_demonstration": "assumed for a demonstration; not a specification", "user_entered": BASES["user_entered"],
                   "manufacturer_specification": BASES["manufacturer_specification"]}
DISTRIBUTIONS = ("normal", "uniform", "fixed")
TARGETS = ("collimated_output", "focus_at")
PARTS = ("lens", "cell", "spacer", "adjuster", "stop", "ring")

# name: (type, unit, required, meaning).  A required entry must be present; numbers may be null (= not known).
_PART = {"id": ("name", "", True, "name of the part, unique in the assembly"),
         "basis": ("basis", "", True, "origin of the dimensions"), "source": ("text", "", False, "document the dimensions come from"),
         "density_g_cm3": ("positive", "g/cm^3", False, "density; without it no mass is calculated"),
         "outer_diameter_mm": ("positive", "mm", True, "outer diameter"), "length_mm": ("positive", "mm", True, "axial length")}
_RING = {"inner_diameter_mm": ("positive", "mm", True, "inner diameter"), "thread": ("text", "", False, "thread designation")}
TABLES = {
    "source": {
        "wavelength_nm": ("positive", "nm", True, "vacuum wavelength"),
        "input_diameter_mm": ("positive", "mm", True, "1/e^2 intensity diameter of the input beam at its waist"),
        "m2": ("positive", "", True, "beam quality factor M^2, at least 1"),
        "waist_from_first_vertex_mm": ("number", "mm", True, "position of the input waist relative to the first optical vertex, + = downstream"),
        "offset_mm": ("number", "mm", True, "beam centre at the first vertex plane"),
        "angle_mrad": ("number", "mrad", True, "beam direction relative to the axis"),
        "offset_y_mm": ("number", "mm", False, "beam centre in the second transverse plane; 0 when absent"),
        "angle_y_mrad": ("number", "mrad", False, "beam direction in the second transverse plane; 0 when absent")},
    "lens": {
        "id": ("name", "", True, "name of the lens, unique in the assembly"),
        "component": ("text", "", False, "id of a catalogue component; excludes 'prescription'"),
        "prescription": ("prescription", "", False, "surface data; excludes 'component'"),
        "from_component": ("text", "", False, "catalogue id the prescription was taken from; written by the program"),
        "reversed": ("bool", "", True, "true: light enters the last surface of the prescription first"),
        "decenter_mm": ("number", "mm", True, "lateral displacement of the front vertex"),
        "tilt_mrad": ("number", "mrad", True, "rotation about the front vertex"),
        "decenter_y_mm": ("number", "mm", False, "displacement in the second transverse plane; 0 when absent"),
        "tilt_y_mrad": ("number", "mrad", False, "rotation in the second transverse plane; 0 when absent")},
    "prescription": {
        "radii_mm": ("radii", "mm", True, "radius of every surface"),
        "thicknesses_mm": ("numbers", "mm", True, "centre thickness of every element"),
        "indices": ("numbers", "", True, "refractive index of every element at the wavelength of the source"),
        "diameter_mm": ("positive", "mm", True, "outer diameter"),
        "diameter_tolerance_mm": ("offsets", "mm", True, "lower and upper deviation of the diameter"),
        "clear_aperture_mm": ("positive", "mm", True, "clear aperture diameter"),
        "edge_thickness_mm": ("positive", "mm", False, "stated edge thickness, compared with the calculated one"),
        "efl_mm": ("number", "mm", False, "stated effective focal length, compared with the calculated one"),
        "bfl_mm": ("number", "mm", False, "stated back focal length, compared with the calculated one"),
        "density_g_cm3": _PART["density_g_cm3"], "basis": _PART["basis"], "source": _PART["source"]},
    "housing": {**_PART,
        "front_wall_mm": ("positive", "mm", True, "axial thickness of the front wall; its inner face is the seat of the stack"),
        "opening_diameter_mm": ("positive", "mm", True, "opening in the front wall"),
        "bore_diameter_mm": ("positive", "mm", True, "bore that guides the parts"),
        "thread_diameter_mm": ("positive", "mm", True, "diameter of the thread for the retaining ring, modelled as a plain cylinder"),
        "thread_start_mm": ("positive", "mm", True, "distance from the front face to the start of the thread"),
        "thread": _RING["thread"]},
    "cell": {**_PART, "type": ("part", "", True, "cell"),
        "lens": ("name", "", True, "id of the lens in the cell"),
        "seat_side": ("side", "", True, "end of the cell that carries the lens shoulder"),
        "seat_thickness_mm": ("positive", "mm", True, "axial thickness of the shoulder"),
        "opening_diameter_mm": ("positive", "mm", True, "opening inside the shoulder"),
        "bore_diameter_mm": ("positive", "mm", True, "bore that guides the lens"),
        "thread_diameter_mm": ("positive", "mm", True, "diameter of the thread for the retaining ring, modelled as a plain cylinder"),
        "thread_start_mm": ("positive", "mm", True, "distance from the shoulder end of the cell to the start of the thread"),
        "thread": _RING["thread"], "ring": ("ring", "", True, "retaining ring"),
        "mount_component": ("text", "", False, "catalogue id of a commercial or synthetic mount this cell stands for"),
        "lateral_travel_mm": ("zero", "mm", False, "largest sideways displacement of the cell from the housing axis that can be set and locked; 0 or absent: not adjustable")},
    "cell_ring": {**_RING, "outer_diameter_mm": _PART["outer_diameter_mm"], "length_mm": _PART["length_mm"]},
    "lens_part": {"type": ("part", "", True, "lens"), "lens": ("name", "", True, "id of a lens that lies directly in the housing bore")},
    "spacer": {**_PART, "type": ("part", "", True, "spacer"), "inner_diameter_mm": _RING["inner_diameter_mm"]},
    "adjuster": {**_PART, "type": ("part", "", True, "adjuster"), "inner_diameter_mm": _RING["inner_diameter_mm"],
        "length_mm": ("positive", "mm", True, "present setting of the axial length"),
        "travel_mm": ("limits", "mm", True, "smallest and largest length that can be set")},
    "stop": {**_PART, "type": ("part", "", True, "stop"), "aperture_diameter_mm": ("positive", "mm", True, "opening of the aperture stop")},
    "ring": {**_PART, "type": ("part", "", True, "ring"), "inner_diameter_mm": _RING["inner_diameter_mm"], "thread": _RING["thread"]},
    "target": {"kind": ("target", "", True, "collimated_output or focus_at"), "adjuster": ("name", "", True, "adjuster that is set"),
        "z_mm": ("number", "mm", False, "focus_at: position of the paraxial focus from datum A"),
        "max_setting_error_mm": ("positive", "mm", False, "largest accepted distance between the present and the required setting")},
    "constraints": {
        "min_radial_clearance_mm": ("zero", "mm", False, "smallest radial clearance of a lens in its bore and of a part in the housing"),
        "min_axial_clearance_mm": ("zero", "mm", False, "smallest distance between a lens and any part it does not touch"),
        "min_seat_overlap_mm": ("zero", "mm", False, "smallest radial width of the ring of contact between lens and shoulder"),
        "min_guide_length_mm": ("zero", "mm", False, "smallest axial length of a lens edge that lies in the plain bore, not in the thread"),
        "min_thread_engagement_mm": ("zero", "mm", False, "smallest axial length of a retaining ring inside its thread"),
        "min_edge_thickness_mm": ("zero", "mm", False, "smallest edge thickness of a lens"),
        "min_center_thickness_mm": ("zero", "mm", False, "smallest centre thickness of a lens"),
        "max_envelope_length_mm": ("positive", "mm", False, "largest mechanical envelope length"),
        "max_envelope_diameter_mm": ("positive", "mm", False, "largest mechanical envelope diameter"),
        "min_aperture_ratio": ("positive", "", False, "smallest ratio of an aperture to the 1/e^2 beam diameter in it"),
        "max_clipping": ("positive", "", False, "largest power fraction lost at the apertures")},
    "tolerance": {
        "parameter": ("path", "", True, "path of a number in the resolved configuration, such as stack/S1/length_mm"),
        "tolerance": ("positive", "", True, "half width in the unit of the parameter"),
        "distribution": ("distribution", "", True, "normal, uniform or fixed"),
        "sigma_k": ("positive", "", False, "normal distribution: the tolerance is this many standard deviations"),
        "basis": ("tolerance_basis", "", True, "origin of the tolerance"), "source": _PART["source"]},
}
# not needed to place the parts; everything else that is null stops the layout
OPTIONAL_FOR_LAYOUT = {"density_g_cm3", "source", "thread", "edge_thickness_mm", "efl_mm", "bfl_mm", "indices", "clear_aperture_mm",
                       "diameter_tolerance_mm", "component", "mount_component", "travel_mm", "lateral_travel_mm"}
ENUMS = {"basis": tuple(BASES), "tolerance_basis": tuple(TOLERANCE_BASES), "side": ("front", "rear"), "target": TARGETS,
         "distribution": DISTRIBUTIONS, "part": PARTS}
_POS, _NUM = {"type": "number", "exclusiveMinimum": 0}, {"type": "number"}


class ConfigError(ValueError):
    """The configuration does not follow the schema; ``errors`` lists every problem."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def _copy(v):
    """Independent copy of plain JSON data."""
    return {k: _copy(x) for k, x in v.items()} if isinstance(v, dict) else [_copy(x) for x in v] if isinstance(v, list) else v


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _problem(kind: str, v) -> str | None:
    if kind in ENUMS:
        return None if isinstance(v, str) and v in ENUMS[kind] else "must be one of " + ", ".join(ENUMS[kind])
    if kind in ("name", "path", "text"):
        ok = isinstance(v, str) and v.strip() == v and v and (kind != "name" or "/" not in v)
        return None if ok or (kind == "text" and v is None) else "must be a text without outer spaces" + (" and without /" if kind == "name" else "")
    if kind == "bool":
        return None if isinstance(v, bool) else "must be true or false"
    if v is None:
        return None
    pairs = isinstance(v, list) and len(v) == 2 and all(map(_num, v))
    ok, want = {
        "positive": (_num(v) and v > 0, "a positive number"), "zero": (_num(v) and v >= 0, "a number, 0 or more"),
        "number": (_num(v), "a finite number"),
        "numbers": (isinstance(v, list) and bool(v) and all(_num(x) and x > 0 for x in v), "a list of positive numbers"),
        "radii": (isinstance(v, list) and len(v) > 1 and all(x == "plane" or (_num(x) and x != 0) for x in v), 'two or more radii or "plane"'),
        "offsets": (pairs and v[0] <= 0 <= v[1], "a lower deviation (0 or less) and an upper deviation (0 or more)"),
        "limits": (pairs and 0 < v[0] <= v[1], "two rising positive numbers")}[kind]
    return None if ok else f"must be {want} or null"


def _object(errs: list, where: str, obj, table: str) -> bool:
    if not isinstance(obj, dict):
        errs.append(f"{where}: must be an object")
        return False
    n0, t = len(errs), TABLES[table]
    errs += [f"{where}/{k}: unknown entry" for k in obj if k not in t]
    for k, (kind, _, required, _) in t.items():
        if k not in obj:
            if required:
                errs.append(f"{where}/{k}: missing; write null when the value is not known")
        elif kind == "ring":
            _object(errs, f"{where}/ring", obj[k], "cell_ring")
        elif kind == "prescription":
            if obj[k] is not None:
                _object(errs, f"{where}/prescription", obj[k], "prescription")
        else:
            bad = _problem(kind, obj[k])
            if bad:
                errs.append(f"{where}/{k}: {bad}")
    if obj.get("basis") == "manufacturer_specification" and not obj.get("source"):
        errs.append(f"{where}/source: a manufacturer specification must name its document")
    return len(errs) == n0


def _lens_errors(errs: list, where: str, e: dict) -> None:
    if (e.get("component") is None) == (e.get("prescription") is None):
        errs.append(f"{where}: needs either component or prescription")
    p = e.get("prescription")
    if p:
        n = len(p["radii_mm"]) - 1 if p["radii_mm"] else None
        for k in ("thicknesses_mm", "indices"):
            if n and p[k] and len(p[k]) != n:
                errs.append(f"{where}/prescription/{k}: {n + 1} surfaces need {n} value(s)")
        if p["indices"] and min(p["indices"]) < 1:
            errs.append(f"{where}/prescription/indices: must be 1 or more")
        if p["diameter_mm"] and p["clear_aperture_mm"] and p["clear_aperture_mm"] > p["diameter_mm"]:
            errs.append(f"{where}/prescription/clear_aperture_mm: larger than the diameter")
        for r in p["radii_mm"] or []:
            if r != "plane" and p["diameter_mm"] and abs(r) < p["diameter_mm"] / 2:
                errs.append(f"{where}/prescription/radii_mm: a radius of {r:g} mm cannot cover a {p['diameter_mm']:g} mm lens")


def _part_errors(errs: list, where: str, p: dict) -> None:
    """Dimensions of one part that contradict each other."""
    def rising(*names):
        v = [p.get(n) for n in names]
        for a, b, x, y in zip(names, names[1:], v, v[1:]):
            if x is not None and y is not None and x >= y:
                errs.append(f"{where}/{a}: must be smaller than {b}")
    if p.get("type") in ("spacer", "adjuster", "ring"):
        rising("inner_diameter_mm", "outer_diameter_mm")
    elif p.get("type") == "stop":
        rising("aperture_diameter_mm", "outer_diameter_mm")
    else:
        rising("opening_diameter_mm", "bore_diameter_mm", "thread_diameter_mm", "outer_diameter_mm")
        rising("seat_thickness_mm" if p.get("type") == "cell" else "front_wall_mm", "thread_start_mm", "length_mm")
        r = p.get("ring")
        if r and r["inner_diameter_mm"] and r["outer_diameter_mm"] and r["inner_diameter_mm"] >= r["outer_diameter_mm"]:
            errs.append(f"{where}/ring/inner_diameter_mm: must be smaller than outer_diameter_mm")


def validate(config: dict) -> list[str]:
    """Every violation of the schema.  Missing knowledge (null) is not a violation."""
    if not isinstance(config, dict):
        return ["the configuration must be an object"]
    errs = [f"{k}: unknown entry" for k in config if k not in
            ("schema", "name", "description", "source", "lenses", "housing", "stack", "target", "constraints", "tolerances")]
    if config.get("schema") != SCHEMA:
        errs.append(f"schema: must be {SCHEMA}")
    if _problem("name", config.get("name")):
        errs.append("name: must be a text without outer spaces and without /")
    if not isinstance(config.get("description", ""), str):
        errs.append("description: must be a text")
    if _object(errs, "source", config.get("source"), "source"):
        if config["source"]["m2"] is not None and config["source"]["m2"] < 1:
            errs.append("source/m2: must be 1 or more")
    lenses, stack = config.get("lenses"), config.get("stack")
    for name, v in (("lenses", lenses), ("stack", stack)):
        if not isinstance(v, list) or not v:
            errs.append(f"{name}: must be a list with at least one entry")
    if errs and not (isinstance(lenses, list) and isinstance(stack, list)):
        return errs
    ids, used = [], []
    for i, e in enumerate(lenses, 1):
        where = f"lenses/{e.get('id', i) if isinstance(e, dict) else i}"
        if _object(errs, where, e, "lens"):
            _lens_errors(errs, where, e)
            ids.append(e["id"])
    names = list(ids)
    if config.get("housing") is not None and _object(errs, "housing", config["housing"], "housing"):
        _part_errors(errs, "housing", config["housing"])
        names.append(config["housing"]["id"])
    for i, p in enumerate(stack, 1):
        t = p.get("type") if isinstance(p, dict) else None
        if not isinstance(t, str) or t not in PARTS:
            errs.append(f"stack/{i}: type must be one of {', '.join(PARTS)}")
            continue
        where = f"stack/{p.get('id', p.get('lens', i))}"
        if not _object(errs, where, p, "lens_part" if t == "lens" else t):
            continue
        if t in ("cell", "lens"):
            used.append(p["lens"])
        if t != "lens":
            names.append(p["id"])
            _part_errors(errs, where, p)
        if t == "ring" and (i != len(stack) or config.get("housing") is None):
            errs.append(f"{where}: a retaining ring closes the stack inside a housing and must be its last part")
    if sum(isinstance(p, dict) and p.get("type") == "stop" for p in stack) > 1:
        errs.append("stack: only one aperture stop is supported")
    if sum(isinstance(p, dict) and bool(p.get("lateral_travel_mm")) for p in stack) > 1:
        errs.append("stack: only one cell can have a lateral travel")
    errs += [f"{n}: the name is used more than once" for n in sorted({n for n in names if names.count(n) > 1})]
    if not errs and used != ids:
        errs.append("stack: must contain every lens exactly once and in the order of 'lenses'")
    if config.get("target") is not None and _object(errs, "target", config["target"], "target"):
        t = config["target"]
        if t["adjuster"] not in [p["id"] for p in stack if isinstance(p, dict) and p.get("type") == "adjuster"]:
            errs.append(f"target/adjuster: no adjuster {t['adjuster']!r} in the stack")
        if (t["kind"] == "focus_at") != (t.get("z_mm") is not None):
            errs.append("target/z_mm: needed for focus_at, and only for it")
    if config.get("constraints") is not None:
        _object(errs, "constraints", config["constraints"], "constraints")
    tol = config.get("tolerances", [])
    if not isinstance(tol, list):
        return [*errs, "tolerances: must be a list"]
    for i, t in enumerate(tol, 1):
        if _object(errs, f"tolerances/{i}", t, "tolerance"):
            if t["distribution"] == "normal" and not t.get("sigma_k"):
                errs.append(f"tolerances/{i}/sigma_k: needed for a normal distribution")
    paths = [t.get("parameter") for t in tol if isinstance(t, dict)]
    errs += [f"tolerances: {p} is listed more than once" for p in sorted({str(p) for p in paths if paths.count(p) > 1})]
    return errs


def from_component(c: dict, wavelength_nm: float | None) -> dict:
    """Prescription of a catalogue lens.  Values that the record does not hold stay null."""
    radii, glasses, t = value(c, "radii_mm"), value(c, "glasses"), value(c, "element_thicknesses_mm")
    if t is None and glasses and len(glasses) == 1 and value(c, "center_thickness_mm"):
        t = [value(c, "center_thickness_mm")]
    n = [refractive_index(g, wavelength_nm) for g in glasses] if glasses and wavelength_nm else [None]
    kinds = {"synthetic": "synthetic_demonstration", "manufacturer_verified": "manufacturer_specification", "user_entered": "user_entered"}
    out = {"radii_mm": radii, "thicknesses_mm": t, "indices": None if None in n else n,
           **{k: value(c, k) for k in ("diameter_mm", "diameter_tolerance_mm", "clear_aperture_mm", "edge_thickness_mm", "efl_mm", "bfl_mm")},
           "density_g_cm3": None, "basis": kinds[c["record_class"]]}
    if out["basis"] == "manufacturer_specification":
        out["source"] = "; ".join(sorted(s["url"] for s in c["provenance"]["sources"].values()))
    return out


def resolve(config: dict, catalog: Catalog | None = None) -> dict:
    """A validated copy in which every catalogue lens is replaced by its prescription.  Raises ``ConfigError``."""
    errs = validate(config)
    if errs:
        raise ConfigError(errs)
    out = _copy(config)
    for e in out["lenses"]:
        if e.get("component"):
            catalog = catalog or Catalog.load()
            try:
                c = catalog.get(e["component"])
            except KeyError:
                c = None
            if c is None or c["kind"] not in LENSES:
                raise ConfigError([f"lenses/{e['id']}/component: no lens {e['component']!r} in the catalogue"])
            e["from_component"] = e.pop("component")
            e["prescription"] = from_component(c, out["source"]["wavelength_nm"])
            _lens_errors(errs, f"lenses/{e['id']}", e)
    if errs:
        raise ConfigError(errs)
    for t in out.get("tolerances", []):
        if not is_missing(out, t["parameter"]) and not _num(get_value(out, t["parameter"])):
            raise ConfigError([f"tolerances: {t['parameter']} is not a number of the configuration"])
    return out


def _find(config: dict, path: str):
    """(container, key) of a path such as source/m2, lenses/L1/thicknesses_mm/0, housing/length_mm or stack/C1/ring/length_mm."""
    head, *rest = path.split("/")
    try:
        if head in ("source", "housing"):
            box = config[head]
        elif head == "lenses":
            box = next(e for e in config["lenses"] if e["id"] == rest[0])
            rest = rest[1:]
            if rest[0] not in box:
                box = box["prescription"]
        elif head == "stack":
            box = next(p for p in config["stack"] if p.get("id") == rest[0])
            rest = rest[1:]
        else:
            raise KeyError(head)
        for k in rest[:-1]:
            box = box[k]
        key = int(rest[-1]) if isinstance(box, list) else rest[-1]
        box[key]
    except (KeyError, IndexError, StopIteration, TypeError, ValueError):
        raise ConfigError([f"{path}: no such value in the configuration"]) from None
    return box, key


def get_value(config: dict, path: str):
    box, key = _find(config, path)
    return box[key]


def with_values(config: dict, changes: dict) -> dict:
    """A copy of a resolved configuration with some numbers replaced: {path: value}.  The result is not validated again."""
    out = _copy(config)
    for path, v in changes.items():
        box, key = _find(out, path)
        box[key] = v
    return out


def missing(config: dict) -> list[dict]:
    """Every value of a resolved configuration that is null, and whether the parts can be placed without it."""
    out = []

    def scan(where, obj, table):
        for k, (kind, unit, _, meaning) in TABLES[table].items():
            if kind == "ring":
                scan(f"{where}/ring", obj[k], "cell_ring")
            elif k in obj and obj[k] is None and kind not in ("text", "prescription") and k not in ("density_g_cm3", "edge_thickness_mm", "efl_mm", "bfl_mm"):
                out.append({"path": f"{where}/{k}", "unit": unit, "meaning": meaning, "stops_layout": k not in OPTIONAL_FOR_LAYOUT and table != "source"})
    scan("source", config["source"], "source")
    for e in config["lenses"]:
        scan(f"lenses/{e['id']}", e["prescription"], "prescription")
        scan(f"lenses/{e['id']}", {k: v for k, v in e.items() if k != "prescription"}, "lens")
    if config.get("housing"):
        scan("housing", config["housing"], "housing")
    for p in config["stack"]:
        if p["type"] != "lens":
            scan(f"stack/{p['id']}", p, p["type"])
    return out


def is_missing(config: dict, path: str) -> bool:
    """The value at ``path``, or the list that should hold it, is null."""
    return any(path == m["path"] or path.startswith(m["path"] + "/") for m in missing(config))


def json_schema() -> dict:
    """JSON Schema (2020-12) of a configuration.  Rules between fields are only checked by ``validate``."""
    null = lambda d: {"anyOf": [d, {"type": "null"}]}                                            # noqa: E731
    pair = {"type": "array", "items": _NUM, "minItems": 2, "maxItems": 2}
    simple = {"positive": null(_POS), "zero": null({"type": "number", "minimum": 0}), "number": null(_NUM),
              "numbers": null({"type": "array", "items": _POS, "minItems": 1}), "offsets": null(pair), "limits": null(pair),
              "radii": null({"type": "array", "items": {"anyOf": [_NUM, {"const": "plane"}]}, "minItems": 2}), "bool": {"type": "boolean"},
              "name": {"type": "string", "pattern": "^[^/]+$"}, "path": {"type": "string", "minLength": 1}, "text": null({"type": "string", "minLength": 1}),
              "ring": {"$ref": "#/$defs/cell_ring"}, "prescription": null({"$ref": "#/$defs/prescription"})}

    def table(name, t):
        props = {}
        for k, (kind, unit, _, meaning) in t.items():
            body = {"const": "lens" if name == "lens_part" else name} if kind == "part" else {"enum": list(ENUMS[kind])} if kind in ENUMS else dict(simple[kind])
            props[k] = {**body, "description": meaning + (f" ({unit})" if unit else "")}
        return {"type": "object", "properties": props, "required": [k for k, d in t.items() if d[2]], "additionalProperties": False}
    ref = lambda n: {"$ref": f"#/$defs/{n}"}                                                      # noqa: E731
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": SCHEMA, "type": "object",
            "description": "Coupled optical and mechanical lens assembly. mm, nm, mrad; light along +z; z = 0 at datum A; null = not known.",
            "properties": {"schema": {"const": SCHEMA}, "name": simple["name"], "description": {"type": "string"}, "source": ref("source"),
                           "lenses": {"type": "array", "minItems": 1, "items": ref("lens")}, "housing": null(ref("housing")),
                           "stack": {"type": "array", "minItems": 1, "items": {"anyOf": [ref("lens_part" if p == "lens" else p) for p in PARTS]}},
                           "target": null(ref("target")), "constraints": null(ref("constraints")),
                           "tolerances": {"type": "array", "items": ref("tolerance")}},
            "required": ["schema", "name", "source", "lenses", "stack"], "additionalProperties": False,
            "$defs": {n: table(n, t) for n, t in TABLES.items()}}
