"""Component record ``opticalagent.component/1``: fields, units, status of every value, and validation.

A record holds identity (class, kind, manufacturer, part number), ``fields`` and ``provenance``.  Every field of the kind is
present and carries a status, so an unknown value is written down as unknown and never filled in.

Conventions.  Lengths in mm, wavelengths in nm.  Light travels to the right and enters surface 1, which is the side meant to
face the collimated beam: the curved side of a plano lens, the more strongly curved side of a doublet.  A focal length is
positive for a converging lens.  A radius is positive when its centre of curvature lies to the right of the surface; a flat
surface is written "plane".  The back focal length runs from the last surface to the rear focal point and has its sign.
"""
from __future__ import annotations

import math
import re
from urllib.parse import urlsplit

SCHEMA = "opticalagent.component/1"
CLASSES = {"synthetic": "Synthetic demonstration component", "manufacturer_verified": "Verified manufacturer specification",
           "user_entered": "User-entered component"}
PREFIX = {"synthetic": "syn", "manufacturer_verified": "mfr", "user_entered": "usr"}
SYNTHETIC_MAKER = "Synthetic"

KINDS = {"plano_convex": "Plano-convex lens", "plano_concave": "Plano-concave lens", "achromatic_doublet": "Achromatic doublet",
         "beam_expander_pair": "Beam expander lens pair", "mounting_tube": "Mounting tube"}
LENSES = ("plano_convex", "plano_concave", "achromatic_doublet")
_L, _T, _P = frozenset(LENSES), frozenset({"mounting_tube"}), frozenset({"beam_expander_pair"})

# name: (type, unit, kinds, meaning).  Types: positive, signed, range (two rising numbers), offsets (two numbers around 0),
# numbers (list), radii (list of numbers or "plane"), texts (list), text, choice, object, reference
FIELDS = {
    "efl_mm": ("signed", "mm", _L, "effective focal length at the design wavelength"),
    "bfl_mm": ("signed", "mm", _L, "back focal length from the last surface, light entering surface 1"),
    "diameter_mm": ("positive", "mm", _L, "outer diameter"),
    "clear_aperture_mm": ("positive", "mm", _L | _T, "clear aperture diameter; of a tube: free diameter in front of a held optic"),
    "center_thickness_mm": ("positive", "mm", _L, "thickness on the axis, all elements together"),
    "edge_thickness_mm": ("positive", "mm", _L, "thickness at the edge"),
    "element_thicknesses_mm": ("numbers", "mm", _L, "thickness on the axis of each element"),
    "radii_mm": ("radii", "mm", _L, "surface radii from surface 1 on"),
    "glasses": ("texts", "", _L, "glass of each element"),
    "design_wavelengths_nm": ("numbers", "nm", _L, "wavelengths for which the focal length or the correction is stated"),
    "coating_type": ("choice", "", _L, "uncoated, broadband or laser_line"),
    "coating_range_nm": ("range", "nm", _L, "wavelength range of the antireflection coating"),
    "coating_line_nm": ("positive", "nm", _L, "wavelength of a laser-line coating"),
    "coating_reflectance_max": ("positive", "", _L, "stated upper limit of the average reflectance per surface over the coating range"),
    "working_distance_mm": ("positive", "mm", _L, "free distance from the lens or its mount to the focus"),
    "efl_tolerance_rel": ("positive", "", _L, "symmetric tolerance of the focal length as a fraction"),
    "diameter_tolerance_mm": ("offsets", "mm", _L, "lower and upper deviation of the diameter"),
    "center_thickness_tolerance_mm": ("positive", "mm", _L, "symmetric tolerance of the thickness"),
    "centration_arcmin": ("positive", "arcmin", _L, "largest centration error"),
    "damage_threshold": ("object", "", _L, "fluence_j_cm2, wavelength_nm, pulse_ns, rate_hz of the stated test"),
    "gdd_fs2": ("signed", "fs^2", _L, "group delay dispersion of the component"),
    "mount_requirement": ("text", "", _L | _P, "mount or thread the source asks for"),
    "accepts_diameter_mm": ("positive", "mm", _T, "diameter of the optic the tube is made for"),
    "thread": ("text", "", _T, "thread designation"),
    "length_mm": ("positive", "mm", _T, "outer length"),
    "thread_depth_mm": ("positive", "mm", _T, "depth of the internal thread"),
    "max_optic_thickness_mm": ("positive", "mm", _T, "largest thickness of an optic that can be held"),
    "retaining_rings": ("text", "", _T, "retaining rings that belong to the tube"),
    "lens_1": ("reference", "", _P, "id of the lens at the input"),
    "lens_2": ("reference", "", _P, "id of the lens at the output"),
    "tube": ("reference", "", _P, "id of the tube meant for the pair"),
}
COATINGS = ("uncoated", "broadband", "laser_line")
DAMAGE = ("fluence_j_cm2", "wavelength_nm", "pulse_ns", "rate_hz")

EMPTY = {"unknown": "nobody has looked it up, or it is not known",
         "not_published": "looked for in the source and not found there",
         "withheld": "shown by the source but not copied because of its terms of use",
         "not_applicable": "has no meaning for this component"}
FILLED = {"synthetic": {"synthetic", "derived"}, "manufacturer_verified": {"verified", "derived"}, "user_entered": {"user", "derived"}}
ALLOWED_EMPTY = {"synthetic": {"unknown", "not_applicable"}, "manufacturer_verified": set(EMPTY),
                 "user_entered": {"unknown", "not_published", "not_applicable"}}
CONFIDENCE = {"manufacturer_page": "read on the manufacturer's own product page", "manufacturer_datasheet": "read in the manufacturer's datasheet",
              "user_statement": "stated by the user, not checked", "invented": "invented for demonstrations"}
CONFIDENCE_OF = {"synthetic": {"invented"}, "manufacturer_verified": {"manufacturer_page", "manufacturer_datasheet"},
                 "user_entered": {"user_statement"}}
_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def fields_of(kind: str) -> list[str]:
    return [n for n, d in FIELDS.items() if kind in d[2]]


def component_id(c: dict) -> str:
    """Identity across catalogues.  The class is part of it, so a synthetic part can never stand in for a real one."""
    return f"{PREFIX[c['record_class']]}:{c['manufacturer']}/{c['part_number']}"


def value(c: dict, name: str):
    """The value of a field, or None when it is not known."""
    return (c["fields"].get(name) or {}).get("value")


def complete(c: dict) -> dict:
    """A copy with every field of the kind; missing ones are marked unknown."""
    known = c.get("fields") if isinstance(c.get("fields"), dict) else {}
    names = [*fields_of(c.get("kind")), *(n for n in known if n not in fields_of(c.get("kind")))]
    return {**c, "fields": {n: known.get(n, {"value": None, "status": "unknown"}) for n in names}}


def is_date(s) -> bool:
    m = _DATE.fullmatch(s) if isinstance(s, str) else None
    if not m:
        return False
    y, mo, d = map(int, m.groups())
    leap = y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)
    return 1990 <= y and 1 <= mo <= 12 and 1 <= d <= (31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[mo - 1]


def official(url, hosts) -> bool:
    """An https address on one of the manufacturer's own hosts."""
    if not isinstance(url, str) or re.search(r"\s", url):
        return False
    try:
        u = urlsplit(url)
        host = (u.hostname or "").lower()
    except ValueError:
        return False
    return u.scheme == "https" and u.username is None and any(host == h or host.endswith("." + h) for h in hosts)


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _type_error(kind: str, v) -> str | None:
    pos = lambda x: _num(x) and x > 0                                                           # noqa: E731
    ok, want = {
        "positive": (lambda: pos(v), "a positive number"),
        "signed": (lambda: _num(v) and v != 0, "a number other than zero"),
        "range": (lambda: isinstance(v, list) and len(v) == 2 and all(map(pos, v)) and v[0] < v[1], "two rising positive numbers"),
        "offsets": (lambda: isinstance(v, list) and len(v) == 2 and all(map(_num, v)) and v[0] <= 0 <= v[1] and v[0] < v[1],
                    "a lower deviation (0 or less) and an upper deviation (0 or more)"),
        "numbers": (lambda: isinstance(v, list) and v and all(map(pos, v)), "a list of positive numbers"),
        "radii": (lambda: isinstance(v, list) and v and all(r == "plane" or (_num(r) and r != 0) for r in v),
                  'a list of radii other than zero or "plane"'),
        "texts": (lambda: isinstance(v, list) and v and all(isinstance(t, str) and t.strip() for t in v), "a list of names"),
        "text": (lambda: isinstance(v, str) and v.strip(), "a text"),
        "reference": (lambda: isinstance(v, str) and v.split(":")[0] in PREFIX.values(), "a component id"),
        "choice": (lambda: v in COATINGS, "one of " + ", ".join(COATINGS)),
        "object": (lambda: isinstance(v, dict) and v and set(v) <= set(DAMAGE) and all(map(pos, v.values())) and "fluence_j_cm2" in v,
                   "an object with fluence_j_cm2 and optionally " + ", ".join(DAMAGE[1:])),
    }[kind]
    try:
        return None if ok() else f"must be {want}"
    except TypeError:
        return f"must be {want}"


def _field_errors(c: dict, sources: set) -> list[str]:
    errs, cls, kind = [], c["record_class"], c["kind"]
    for n, f in c["fields"].items():
        if n not in FIELDS or kind not in FIELDS[n][2]:
            errs.append(f"{n}: not a field of {kind}")
            continue
        if not isinstance(f, dict) or "status" not in f or "value" not in f:
            errs.append(f"{n}: needs value and status")
            continue
        extra = set(f) - {"value", "status", "source", "rule", "bound", "note"}
        if extra:
            errs.append(f"{n}: unknown entries {sorted(extra)}")
        st = f["status"]
        if not isinstance(st, str):
            errs.append(f"{n}: the status must be a text")
        elif st in EMPTY:
            if f["value"] is not None:
                errs.append(f"{n}: status {st} must not carry a value")
            if st not in ALLOWED_EMPTY[cls]:
                errs.append(f"{n}: status {st} is not used in class {cls}")
        elif st not in FILLED[cls]:
            errs.append(f"{n}: status {st!r} is not allowed in class {cls}")
        else:
            bad = _type_error(FIELDS[n][0], f["value"])
            if bad:
                errs.append(f"{n}: {bad}")
            if st == "verified" and f.get("source") not in sources:
                errs.append(f"{n}: a verified value must name its source")
            if st == "derived" and not (isinstance(f.get("rule"), str) and f["rule"].strip()):
                errs.append(f"{n}: a derived value must state its rule")
        if f.get("bound") not in (None, "at_least", "at_most"):
            errs.append(f"{n}: bound must be at_least or at_most")
    return errs


def _provenance_errors(c: dict, hosts) -> tuple[list[str], set]:
    errs, cls, p = [], c["record_class"], c.get("provenance")
    if not isinstance(p, dict):
        return ["provenance is missing"], set()
    if p.get("confidence") not in CONFIDENCE_OF[cls]:
        errs.append(f"provenance: confidence of class {cls} must be one of {sorted(CONFIDENCE_OF[cls])}")
    src = p.get("sources", {})
    if not isinstance(src, dict) or not all(isinstance(s, dict) for s in src.values()):
        return [*errs, "provenance: sources must be an object of named sources"], set()
    if cls == "synthetic" and src:
        errs.append("provenance: a synthetic component has no source; it must not look like commercial data")
    if cls == "manufacturer_verified" and not src:
        errs.append("provenance: a verified component needs a source")
    for k, s in src.items():
        if not is_date(s.get("retrieved")):
            errs.append(f"source {k}: retrieved must be a date YYYY-MM-DD")
        if cls == "manufacturer_verified" and not official(s.get("url"), hosts):
            errs.append(f"source {k}: the address is not an https page on a host listed for {c['manufacturer']}")
        elif cls == "user_entered" and not (isinstance(s.get("url"), str) and re.fullmatch(r"https?://\S+", s["url"])):
            errs.append(f"source {k}: url must start with https:// or http://")
    return errs, set(src)


def _physics(c: dict) -> tuple[list[str], list[str]]:
    """Contradictions inside one record (errors) and values that do not fit together well (warnings)."""
    errs, warn, kind = [], [], c["kind"]
    v = {n: value(c, n) for n in c["fields"]}
    f, bfl, dia, ca, tc, te = (v.get(n) for n in ("efl_mm", "bfl_mm", "diameter_mm", "clear_aperture_mm", "center_thickness_mm",
                                                 "edge_thickness_mm"))
    if kind == "mounting_tube":
        if ca and v["accepts_diameter_mm"] and ca > v["accepts_diameter_mm"]:
            errs.append("clear_aperture_mm: larger than the accepted optic, which would not be held")
        if v["thread_depth_mm"] and v["length_mm"] and v["thread_depth_mm"] > v["length_mm"]:
            errs.append("thread_depth_mm: larger than the length")
        return errs, warn
    if kind == "beam_expander_pair":
        return errs, warn
    if f and (f < 0) != (kind == "plano_concave"):
        errs.append(f"efl_mm: the sign does not fit a {KINDS[kind].lower()}")
    if ca and dia and ca > dia:
        errs.append("clear_aperture_mm: larger than the diameter")
    n_el, r, t, g = (2 if kind == "achromatic_doublet" else 1), v["radii_mm"], v["element_thicknesses_mm"], v["glasses"]
    for name, x, want in (("radii_mm", r, n_el + 1), ("element_thicknesses_mm", t, n_el), ("glasses", g, n_el)):
        if x and len(x) != want:
            errs.append(f"{name}: a {KINDS[kind].lower()} has {want}")
    if t and tc and abs(sum(t) - tc) > 0.051 * len(t):
        errs.append("center_thickness_mm: differs from the sum of the elements")
    if v["coating_type"] == "uncoated" and (v["coating_range_nm"] or v["coating_line_nm"] or v["coating_reflectance_max"]):
        errs.append("coating_type: an uncoated lens has no coating range, line or reflectance")
    if v["coating_type"] == "laser_line" and v["coating_range_nm"]:
        warn.append("coating_range_nm: a laser-line coating with a range; check the source")
    if n_el == 1 and r and len(r) == 2:
        if r[1] != "plane" or r[0] == "plane":
            errs.append('radii_mm: surface 1 is the curved side and surface 2 is "plane"')
        else:
            if (r[0] > 0) != (kind == "plano_convex"):
                errs.append("radii_mm: the sign of the curved side does not fit the kind")
            if dia and abs(r[0]) < dia / 2:
                errs.append("radii_mm: the radius is smaller than half the diameter")
            elif dia and tc and te:
                sag = math.copysign(abs(r[0]) - math.sqrt(r[0] ** 2 - dia ** 2 / 4), r[0])
                if abs(tc - sag - te) > 0.35:
                    warn.append(f"edge_thickness_mm: radius, diameter and centre thickness give {tc - sag:.2f} mm")
            if f and r[0] * f > 0:
                index = 1 + r[0] / f
                if not 1.3 <= index <= 2.6:
                    errs.append(f"radii_mm: radius and focal length need a glass of index {index:.2f}")
                elif bfl and tc and abs(f - tc / index - bfl) > max(0.3, 0.01 * abs(f)):
                    warn.append(f"bfl_mm: focal length, thickness and index give {f - tc / index:.2f} mm")
    return errs, warn


def validate_component(c: dict, hosts=()) -> tuple[list[str], list[str]]:
    """(errors, warnings) of one record.  ``hosts`` are the manufacturer's own web hosts, needed for the verified class."""
    if not isinstance(c, dict):
        return ["a component must be an object"], []
    errs = []
    extra = set(c) - {"schema", "record_class", "kind", "manufacturer", "part_number", "description", "fields", "provenance"}
    if extra:
        errs.append(f"unknown entries {sorted(extra)}")
    if c.get("schema") != SCHEMA:
        errs.append(f"schema must be {SCHEMA}")
    for n, allowed in (("record_class", CLASSES), ("kind", KINDS)):
        if not isinstance(c.get(n), str) or c[n] not in allowed:
            errs.append(f"{n} must be one of {', '.join(allowed)}")
    for n in ("manufacturer", "part_number"):
        if not isinstance(c.get(n), str) or not c[n].strip() or c[n] != c[n].strip() or "/" in c[n]:
            errs.append(f"{n} must be a text without outer spaces and without a slash")
    if not isinstance(c.get("fields"), dict):
        errs.append("fields must be an object")
    if errs:
        return errs, []
    syn = c["record_class"] == "synthetic"
    if syn != (c["manufacturer"].casefold() == SYNTHETIC_MAKER.casefold()) or syn != c["part_number"].upper().startswith("SYN-"):
        errs.append(f"manufacturer {SYNTHETIC_MAKER!r} and part numbers starting with SYN- belong to synthetic components, and only to them")
    c = complete(c)
    perrs, sources = _provenance_errors(c, hosts)
    errs += perrs + _field_errors(c, sources)
    if errs:
        return errs, []
    if c["kind"] == "beam_expander_pair":
        for n in ("lens_1", "lens_2"):
            if value(c, n) is None:
                errs.append(f"{n}: a pair must name both lenses")
        if syn and any(not str(value(c, n) or "syn:").startswith("syn:") for n in ("lens_1", "lens_2", "tube")):
            errs.append("a synthetic pair may only refer to synthetic components")
    e, w = _physics(c)
    return errs + e, w
