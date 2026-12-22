"""Component selection for the application: the request form, part records, figures and exports.

The search, ranking and independent check are those of ``opticalagent.selection``, unchanged.  This module prepares their result
for the page.  Every figure is drawn from the component records and the calculated beam profile, never from other data.
"""
from __future__ import annotations

import json
import math

from ..components import CLASSES, Catalog, value
from ..components.schema import FIELDS, KINDS, LENSES
from ..selection import CRITERIA, OBJECTIVES, RequestError, bill_of_materials, make_request, read_request, select, to_text
from ..selection.report import bom_csv
from ..selection.request import CONFIGURATIONS, DEFAULTS, REQUIRED, check_weights
from .modules import ViewError
from .redesign import _both, _fig

EXAMPLES = (
    ("4x expander for 1064 nm", "Design a 4x beam expander at 1064 nm with a 2 mm input beam, minimum clipping, and a maximum optical length of 300 mm."),
    ("Shortest layout without a focus", "4x expander at 1064 nm, 2 mm beam, no internal focus, as compact as possible."),
    ("Some data missing", "4x beam expander at 1200 nm, 2 mm input beam."),
    ("Short pulses", "4x beam expander at 1064 nm for a 2 mm beam, 150 fs pulses, 10 uJ."),
    ("Too short to be possible here", "4x beam expander at 1064 nm, 2 mm input beam, maximum length 100 mm."))
TEXT_KEYS = ("configuration", "objective", "manufacturer")
FLAGS = ("allow_uncoated", "require_tube")
MAX_TEXT = 2000


# ------------------------------------------------------------------ request
def default_classes(cat: Catalog) -> list[str]:
    """The classes the engine uses when none is requested."""
    loaded = {f["record_class"] for f in cat.files if f["ids"]}
    return sorted(loaded - {"synthetic"}) or ["synthetic"]


def description(cat: Catalog) -> dict:
    items = {}
    for f in cat.files:
        for i in f["ids"]:
            items.setdefault(f["record_class"], []).append(cat.get(i))
    real = [c for c in items if c != "synthetic"]
    choices = [{"classes": [c], "title": CLASSES[c], "lenses": sum(x["kind"] in LENSES for x in v), "tubes": sum(x["kind"] == "mounting_tube" for x in v)}
               for c, v in sorted(items.items())]
    if len(real) > 1:
        choices.append({"classes": sorted(real), "title": "All real components", "lenses": sum(c["lenses"] for c in choices if c["classes"][0] in real),
                        "tubes": sum(c["tubes"] for c in choices if c["classes"][0] in real)})
    return {"choices": choices, "default_classes": default_classes(cat), "objectives": OBJECTIVES, "criteria": {k: {"measures": a, "penalty_1_means": b} for k, (a, b) in CRITERIA.items()}, "configurations": list(CONFIGURATIONS),
            "defaults": {k: d for k, (d, _) in DEFAULTS.items()}, "required": REQUIRED, "examples": [{"title": t, "text": x} for t, x in EXAMPLES],
            "files": [{"name": f["name"], "class": f["record_class"], "parts": len(f["ids"]), "redistribution": f["redistribution"]["status"]} for f in cat.files]}


def check_values(values) -> dict:
    """Known entries with the right type; numbers as float, so that 1064 and 1064.0 are the same request."""
    if not isinstance(values, dict):
        raise ViewError("the request values must be an object")
    out, bad = {}, {}
    for k, v in values.items():
        if k not in REQUIRED and k not in DEFAULTS:
            raise ViewError(f"unknown request entry {str(k)[:60]!r}")
        if v is None:
            continue
        if k == "classes":
            ok = isinstance(v, list) and v and all(isinstance(c, str) and c in CLASSES for c in v)
        elif k == "weights":
            v, wrong = check_weights(v)
            if wrong:
                bad[k] = "; ".join(wrong)
                continue
            ok = True
        elif k in FLAGS:
            ok = isinstance(v, bool)
        elif k in TEXT_KEYS:
            ok = isinstance(v, str) and len(v) <= 120
        else:
            ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            v = float(v) if ok else v
        if ok:
            out[k] = v
        else:
            bad[k] = "not a valid value"
    if bad:
        raise ViewError("; ".join(f"{k}: {m}" for k, m in bad.items()), bad)
    return out


def check_block(b) -> dict | None:
    """The request stored in a project: the sentence and the values, possibly still incomplete.  Results are never stored."""
    if b is None:
        return None
    if not isinstance(b, dict) or set(b) - {"text", "values"} or not isinstance(b.get("text", ""), str):
        raise ViewError("the component selection of this project is not readable")
    return {"text": b.get("text", "")[:MAX_TEXT], "values": check_values(b.get("values", {}))}


def read(text) -> dict:
    if not isinstance(text, str) or not text.strip():
        raise ViewError("enter a request first")
    return read_request(text[:MAX_TEXT])


def prepare(cat: Catalog, block) -> dict:
    """The complete request.  A sentence that was not changed afterwards gives the same request as the command line."""
    b = check_block(block)
    if b is None:
        raise ViewError("no request")
    r = read(b["text"]) if b["text"].strip() else {"values": {}, "questions": [], "notes": [], "assumptions": []}
    v = b["values"]
    loaded = {f["record_class"] for f in cat.files if f["ids"]}
    if v.get("classes") and not set(v["classes"]) <= loaded:
        raise ViewError("this project asks for components that are not loaded: " + ", ".join(CLASSES[c].lower() for c in v["classes"] if c not in loaded)
                        + ". Start the application with --catalog FILE, or choose other components.", {"classes": "not loaded"})
    if v.get("classes") and sorted(set(v["classes"])) == default_classes(cat):
        v.pop("classes")
    said = {k: float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else x for k, x in r["values"].items()}
    v = {k: x for k, x in v.items() if k in said or k not in DEFAULTS or x != DEFAULTS[k][0]}
    own = {k: x for k, x in v.items() if k not in ("classes", "manufacturer", "weights")}        # these change no value of the sentence
    try:
        q = make_request(**v)
    except RequestError as e:
        fields = {k: p for p in e.problems for k in (*REQUIRED, *DEFAULTS) if p.startswith(k + " ") or p == REQUIRED.get(k)}
        raise ViewError("; ".join(e.problems), fields) from e
    left = [f"open question, not applied: {x}" for x in r["questions"] if x not in REQUIRED.values()]
    edited = bool(b["text"].strip()) and own != said
    q["assumptions"] = ((["the values were changed after the sentence was read; the values apply"] if edited else r["assumptions"])
                        + r["notes"] + left + q["assumptions"])
    return q


# ------------------------------------------------------------------ figures
def _sag(y: float, r: float) -> float:
    return r - math.copysign(math.sqrt(r * r - y * y), r)


def lens_outline(c: dict, z0: float, reverse: bool, semi: float) -> tuple[list, bool]:
    """Series of the drawn surfaces of one lens with its first vertex at ``z0``, and whether the real curvatures were used."""
    t, radii = value(c, "center_thickness_mm"), value(c, "radii_mm")
    parts = value(c, "element_thicknesses_mm") or [t]
    r = [math.inf if x == "plane" else x for x in radii] if radii else []
    known = len(r) == len(parts) + 1 and all(math.isinf(x) or abs(x) >= semi for x in r)
    if not known:
        r, parts = [math.inf, math.inf], [t]
    if reverse:
        r, parts = [-x for x in reversed(r)], list(reversed(parts))
    z = [z0 + sum(parts[:i]) for i in range(len(r))]
    ys = [semi * k / 12 for k in range(-12, 13)]
    curves = [[a + (0.0 if math.isinf(x) else _sag(y, x)) for y in ys] for a, x in zip(z, r)]
    outline = {"x": curves[0] + curves[-1][::-1] + curves[0][:1], "y": ys + ys[::-1] + ys[:1], "role": "lens", "width": 1.6}
    return [outline] + [{"x": k, "y": ys, "role": "lens", "width": 1.0} for k in curves[1:-1]], known


def figures(cat: Catalog, e: dict) -> list[dict]:
    """Optical layout and beam diameter along the axis of one evaluated pair; none when the layout is not calculable."""
    b = e["beam"]
    if not b:
        return []
    z, d = [p["z_mm"] for p in b["profile"]], [p["diameter_mm"] for p in b["profile"]]
    s, marks, series, flat = b["surfaces_z_mm"], [], _both(z, [x / 2 for x in d]), []
    for i, (cid, x) in enumerate(zip((e["lens_1"], e["lens_2"]), e["clipping"]["lenses"])):
        c, a, ca = cat.get(cid), s[2 * i], x["clear_aperture_mm"]
        size = value(c, "diameter_mm") or ca or 1.5 * x["beam_diameter_mm"]
        lines, known = lens_outline(c, a, i == 1, size / 2)
        series += lines
        if not known:
            flat.append(str(i + 1))
        if ca:
            series += [{"x": [a, s[2 * i + 1]], "y": [k * ca / 2] * 2, "role": "aperture", "width": 2.4} for k in (1, -1)]
        marks.append((a, f"lens {i + 1}"))
    if b["internal_focus"]:
        marks.append((b["internal_focus"]["z_mm"], "focus"))
    note = "Beam: 1/e2 radius. Short bars: clear apertures. Heights are enlarged."
    if flat:
        note += f" Lens {' and '.join(flat)}: surfaces not known, drawn flat."
    top = 1.5 * max(max(map(abs, x["y"])) for x in series)
    return [_fig("Optical layout", "z from the first surface (mm)", "height (mm)", series, note, marks) | {"ylim": [-top, top]},
            _fig("Beam diameter along the axis", "z from the first surface (mm)", "1/e2 diameter (mm)", [{"x": z, "y": d, "role": "beam"}], "", marks)]


# ------------------------------------------------------------------ result for the page
def _shown(v) -> str:
    if isinstance(v, dict):
        return ", ".join(f"{k} {_shown(x)}" for k, x in v.items() if x is not None)
    if isinstance(v, list):
        return ", ".join(map(_shown, v))
    return f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)


def part(cat: Catalog, cid: str) -> dict:
    c = cat.get(cid)
    return {"id": cid, "manufacturer": c["manufacturer"], "part_number": c["part_number"], "kind": KINDS[c["kind"]], "class": c["record_class"],
            "class_title": CLASSES[c["record_class"]], "may_redistribute": cat.may_redistribute(cid),
            "sources": [{"url": s.get("url"), "retrieved": s["retrieved"]} for s in c["provenance"].get("sources", {}).values()],
            "fields": [{"name": n, "meaning": FIELDS[n][3], "unit": FIELDS[n][1], "status": f["status"],
                        "text": None if f.get("value") is None else ("at least " if f.get("bound") == "at_least" else "") + _shown(f["value"])} for n, f in c["fields"].items()]}


def view(cat: Catalog, result: dict) -> dict:
    ranked = result["accepted"] + result["conditional"]
    ids = {i for e in ranked for i in (e["lens_1"], e["lens_2"])}
    ids |= {t["id"] for e in ranked for v in (e["mounting"] or {}).values() for t in v}
    return result | {"parts": {i: part(cat, i) for i in sorted(ids)}, "figures": {e["id"]: figures(cat, e) for e in ranked}}


def run(cat: Catalog, block) -> dict:
    return select(cat, prepare(cat, block))


def export(cat: Catalog, result: dict, what: str, pair=None, tube=None) -> tuple[bytes, str, str]:
    """(content, file name, content type) of a download."""
    if what == "bom":
        try:
            rows = bill_of_materials(result, cat, pair or None, tube or None)
        except ValueError as e:
            raise ViewError(str(e)) from e
        return bom_csv(result, rows).encode("utf-8-sig"), "bill_of_materials.csv", "text/csv; charset=utf-8"
    if what == "report":
        return to_text(result).encode(), "component_selection.txt", "text/plain; charset=utf-8"
    if what == "result":
        return (json.dumps(result, indent=1, ensure_ascii=False) + "\n").encode(), "component_selection.json", "application/json"
    raise ViewError(f"unknown export {what!r}")
