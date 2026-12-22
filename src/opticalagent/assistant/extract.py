"""Deterministic requirement extraction from English text (no language model, no network).

The extractor recognises a small, documented vocabulary.  It never guesses silently: a number without a unit, a
quantity whose role cannot be identified, a value stated twice with different numbers, or a request for two tasks
at once becomes an ambiguity that blocks the workflow until the user resolves it.  Numbers are read by the strict
tokenizer in ``numerics.py``: a malformed expression is reported whole and never read in part.  Interpretations that are
conventional but not stated (for example that a beam size given without "radius" or "diameter" is a 1/e2 diameter)
are recorded as editable assumptions.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from ..adapters.capability import TOOLS as _EXTERNAL_TOOLS
from opticalagent_core.units import UnitError
from .numerics import LENGTH, SourceText, Token, resolve_ranges, scale, tokenize
from .spec import (ASM, DENSITY, IMMERSION_N, MEAS, REQ, TASKS, DesignSpec, SpecItem)

# ------------------------------------------------------------------ normalisation and tokens
NUMERIC_PROBLEM = "numeric expression"
_LEN = set(LENGTH)
_CLAUSE = re.compile(r",|;|:|\band\b|\bwith\b|\bwhile\b|\bbut\b|\busing\b|\.(?!\d)")


def normalise(text: str) -> str:
    return SourceText(text).t


@dataclass
class Q:
    value: float
    unit: str
    start: int
    end: int
    clause: str
    prev: str
    plusminus: bool
    used: bool = False
    local: str = ""
    after: str = ""
    before: str = ""
    number: str = ""          # signed number as written (normalised), for exact conversion
    expr: str = ""            # complete original expression, verbatim

    def to(self, unit: str) -> float:
        return scale(self.number, self.unit, unit)

    def mm(self) -> float:
        return self.to("mm")


def _clause_of(t: str, start: int, end: int) -> str:
    bounds = [0] + [m.end() for m in _CLAUSE.finditer(t)] + [len(t)]
    lo = max(b for b in bounds if b <= start)
    hi_cands = [m.start() for m in _CLAUSE.finditer(t) if m.start() >= end]
    hi = min(hi_cands) if hi_cands else len(t)
    return t[lo:hi]


def _to_q(src: SourceText, toks: list[Token]) -> list[Q]:
    """Quantities and bare numbers with their neighbouring words (never across another numeric expression)."""
    t, out = src.t, []
    for i, k in enumerate(toks):
        if k.kind == "rejected":
            continue
        words = t[: k.start].split()
        q = Q(k.value, k.unit, k.start, k.end, _clause_of(t, k.start, k.end), words[-1] if words else "",
              k.plusminus, number=k.number, expr=src.original(k.start, k.end))
        lo = max(toks[i - 1].end if i else 0, q.start - 20)
        hi = min(toks[i + 1].start if i + 1 < len(toks) else len(t), q.end + 30)
        q.local, q.before, q.after = t[lo:hi], t[lo:q.start], t[q.end:hi]
        out.append(q)
    return out


def pct(v: float) -> float:
    return round(v / 100.0, 12)


def _has(s: str, *words: str) -> bool:
    return any(re.search(rf"\b{w}", s) for w in words)


# ------------------------------------------------------------------ safety and scope
_EXTERNAL_TOOL_NAMES = sorted({re.escape(n.lower()).replace(r"\ ", r"\s?") for n, _ in _EXTERNAL_TOOLS.values()}
                              | {re.escape(k) for k in _EXTERNAL_TOOLS})
REFUSE = [
    (r"```|\bimport\s+[a-z_]+|\bsub\s*process\b|\bos\s*\.\s*system\b|\bexec\s*\(|\beval\s*\(|__import__",
     "the request contains program code; the assistant never executes code supplied in a request"),
    (r"\brm\s+-rf\b|\bpowershell\b|\bcmd\.exe\b|\bbash\b|\bshell command\b|\bdel\s+/[a-z]",
     "the request asks for shell commands; the assistant never runs shell commands"),
    (r"\b(?:run|execute|eval)\s+(?:this|the following|my|a|some|arbitrary)?\s*(?:python|script|code|macro|command)",
     "the request asks to execute code or commands; only validated built-in tools are run"),
    (r"\b(?:launch|open|start|run|drive|automate)\s+(?:the\s+)?(?:" + "|".join(_EXTERNAL_TOOL_NAMES) +
     r"|(?:a\s+|any\s+)?commercial\s+(?:application|software|program|package))\b",
     "the request asks to launch a commercial application; the assistant never launches commercial software"),
]
UNSUPPORTED = [
    (r"\bm2\b|\bbeam quality\b", "non-ideal beam quality (M2) is not supported by the workflow; the expander "
                                 "engine assumes a TEM00 beam"),
    (r"\bthermal\b", "thermal effects are not modelled"),
    (r"\bzoom\b", "zoom (variable-magnification) systems are not supported"),
    (r"\baspher", "aspheric surface design is not supported by the workflow"),
    (r"\bfib(?:er|re)[- ]coupl", "fibre coupling is not supported by the workflow"),
]
SUPPORTED_METHODS = ("exhaustive", "library", "grid", "monte carlo", "deterministic", "pareto", "parabolic", "spsa")


def _task_candidates(t: str) -> list[str]:
    found = []
    if _has(t, "yield", "monte carlo", "tolerance analysis", "tolerancing"):
        found.append("assembly_yield")
    if re.search(r"\blens (?:cell|mount|holder|barrel)|\bcell for\b|\bmount for\b", t):
        found.append("lens_cell")
    if _has(t, "relay") and "assembly_yield" not in found:
        found.append("relay_optimization")
    if "three-photon" in t and _has(t, "microscop") and "assembly_yield" not in found:
        found.append("three_photon_microscope")
    if re.search(r"\bbeam expander|\bexpand(?:er|s|ing)?\b", t):
        found.append("beam_expander")
    return found


# ------------------------------------------------------------------ extraction
class _Builder:
    def __init__(self, spec: DesignSpec, t: str, qs: list[Q]):
        """``qs`` holds every accepted number; those without a unit are kept apart as ``nums``."""
        self.spec, self.t = spec, t
        self.qs, self.nums = [q for q in qs if q.unit], [q for q in qs if not q.unit]
        self.task = TASKS[spec.task]

    def put(self, name: str, value, unit: str = "", status: str = REQ, source: str = "", note: str = "",
            q: Q | None = None):
        f = self.task.field(name)
        if q is not None:
            q.used = True
            status = MEAS if "measured" in q.clause else (ASM if re.search(r"\bassum", q.clause) else status)
            source = source or f"stated: '{q.expr}'"
        old = self.spec.items.get(name)
        if old is not None and old.status in (REQ, MEAS) and not _same(old.value, value):
            self.spec.ambiguities.append(f"{f.title} is stated more than once with different values "
                                         f"({old.value} and {value}{' ' if f.unit else ''}{f.unit}); which one applies?")
            return
        self.spec.items[name] = SpecItem(name, value, unit or f.unit, status, source, note)

    def length_mm(self, q: Q, name: str):
        v = q.mm()
        if q.unit != "mm":
            self.spec.conversions.append(f"{q.value:.12g} {q.unit} -> {v:.12g} mm ({self.task.field(name).title})")
        return v

    def percent(self, q: Q, name: str, as_fraction: bool):
        if q.unit != "%":
            self.spec.ambiguities.append(f"'{q.expr}' was expected as a percentage for "
                                         f"{self.task.field(name).title}")
            q.used = True
            return None
        return pct(q.value) if as_fraction else q.value


def _same(a, b) -> bool:
    """Equal values; the same length written in two units may differ in the last digit."""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or math.isclose(a, b, rel_tol=1e-12)
    return a == b


# a size or field named directly after the number is not a wavelength, whatever its unit
_NOT_WAVELENGTH = re.compile(r"\s*(?:1/e2\s+)?(?:(?:minimum|full|diameter|radius)\s+)?(?:(?:input|output|incoming|expanded)"
                             r"(?!\s+(?:laser|light|wavelength))|(?:scan\w*\s+)?(?:field|fov)\b)")
_IS_WAVELENGTH = re.compile(r"\s*(?:(?:laser|light|source|excitation|pump)\s+)?wavelength\b|\s*laser\b(?!\s+beam)")


def _wavelength(b: _Builder):
    for q in b.qs:
        if q.used or q.unit not in _LEN or _NOT_WAVELENGTH.match(q.after):
            continue
        named = _IS_WAVELENGTH.match(q.after) or re.search(r"\bwavelength\s*(?:of|is|=|:|at)?\s*$", q.before)
        if q.unit == "nm" or named or (q.unit == "um" and q.value < 20 and
                                       _has(q.clause, "wavelength", "laser", "excitation", "light", "source",
                                            "lambda", "pump")):
            v = q.to("nm")
            if q.unit != "nm":
                b.spec.conversions.append(f"{q.value:.12g} {q.unit} -> {v:.12g} nm (wavelength)")
            b.put("wavelength_nm", v, q=q)


def _na(b: _Builder, name: str):
    for q in b.nums:
        before = re.search(r"\b(?:na|numerical aperture)\s*(?:of|=|:|is)?\s*$", b.t[:q.start])
        after = re.match(r"\s*-?\s*na\b", b.t[q.end:])
        if not q.used and not q.plusminus and (before or after):
            lo = before.start() if before else q.start
            hi = q.end if before else q.end + after.end()
            b.put(name, q.value, source=f"stated: '{b.src.original(lo, hi)}'", q=q)


def _magnification_objective(b: _Builder):
    for q in b.qs:
        if not q.used and q.unit == "x" and _has(q.clause, "objective"):
            b.put("objective_magnification", q.value, q=q)


def _fov(b: _Builder):
    for q in b.qs:
        if not q.used and q.unit in _LEN and _has(q.clause, "field", "fov", "scan range", "scan area"):
            if _has(q.clause, "maximum", "at most", "no more than", "<="):
                b.spec.unsupported.append("an upper limit on the scan field is not supported (only a minimum)")
                q.used = True
                continue
            b.length_mm(q, "min_fov_um")                     # records the conversion
            b.put("min_fov_um", q.to("um"), q=q)


def _percent_constraints(b: _Builder, fields: dict):
    """fields: keyword-regex -> (field name, as_fraction)."""
    for q in b.qs:
        if q.used or q.unit != "%":
            continue
        for kw, (name, frac) in fields.items():
            if re.search(kw, q.clause):
                v = b.percent(q, name, frac)
                if v is not None:
                    b.put(name, v, q=q)
                break


def _beam_scanner(b: _Builder):
    for q in b.qs:
        if not q.used and q.unit in _LEN and _has(q.clause, "beam") and not _has(q.clause, "field", "fov"):
            v = b.length_mm(q, "beam_diameter_galvo_mm")
            if _has(q.clause, "radius"):
                b.spec.conversions.append(f"beam radius {v:g} mm -> diameter {2 * v:g} mm")
                v *= 2
            b.put("beam_diameter_galvo_mm", v, q=q)


def _scan_angle(b: _Builder):
    for q in b.qs:
        if not q.used and q.unit in ("deg", "mrad") and _has(q.clause, "scan", "angle"):
            v = q.value if q.unit == "deg" else q.value * 1e-3 * 180 / 3.141592653589793
            b.put("scan_half_angle_deg", v, q=q)


def _x_beam_expander(b: _Builder):
    _wavelength(b)
    t = b.t
    first = next((q for q in b.qs if re.search(r"\bfrom (?:an? )?$", t[:q.start])), None)
    second = next((q for q in b.qs if first and q.start > first.start and
                   re.search(r"\bto (?:an? )?$", t[:q.start])), None)
    if second:
        first.prev, second.prev = "from", "to"
    if re.search(r"\bgalilean\b", t) and not re.search(r"\bkeplerian\b", t):
        b.put("kinds", ["galilean"], source="stated: 'galilean'")
    elif re.search(r"\bkeplerian\b", t) and not re.search(r"\bgalilean\b", t):
        b.put("kinds", ["keplerian"], source="stated: 'keplerian'")
    for q in b.qs:
        if q.used:
            continue
        c = q.clause
        if q.unit == "%" and _has(c, "tolerance", "within", "accuracy", "error"):
            b.put("tolerance_rel", pct(q.value), q=q)
            continue
        if q.unit == "x" and not _has(c, "objective"):
            b.put("magnification", q.value, q=q)
            continue
        if q.unit not in _LEN:
            continue
        if _has(c, "length", "long", "separation", "spacing", "footprint", "track"):
            b.put("max_length_mm", b.length_mm(q, "max_length_mm"), q=q)
            continue
        role = None
        loc = q.local
        IN, OUT = ("input", "incoming", "initial"), ("output", "expanded", "target", "final", "exit")
        for part in (q.after, None, q.before):
            if part is None:
                is_in, is_out = q.prev == "from", q.prev in ("to", "into")
            else:
                is_in, is_out = _has(part, *IN), _has(part, *OUT)
            if is_in != is_out:
                role = "input_diameter_mm" if is_in else "output_diameter_mm"
                break
        if role is None:
            b.spec.ambiguities.append(f"cannot tell whether '{q.expr}' is the input or the output beam "
                                      f"size; please state 'input' or 'output'")
            q.used = True
            continue
        v = b.length_mm(q, role)
        if _has(loc, "radius", "radii") and not _has(loc, "diameter"):
            b.spec.conversions.append(f"{v:g} mm 1/e2 radius -> {2 * v:g} mm 1/e2 diameter ({role})")
            b.put(role, 2 * v, q=q, note="stated as a radius")
        elif _has(loc, "diameter") and not _has(loc, "radius"):
            b.put(role, v, q=q, note="stated as a diameter")
        else:
            b.put(role, v, q=q, note="radius/diameter not stated; see size_convention")
            b.spec.convention_dependent[role] = v
    conflict = _magnification_conflict(b.spec)
    if conflict:
        b.spec.ambiguities.append(conflict + "; which of them applies?")
    if b.spec.convention_dependent:
        b.put("size_convention", "1/e2 diameter", status=ASM,
              source="convention: beam sizes stated without 'radius' or 'diameter' are read as 1/e2 diameters")


def _x_three_photon(b: _Builder):
    _wavelength(b)
    _na(b, "objective_NA")
    found = [k for k in IMMERSION_N if re.search(rf"\b{k}\b", b.t)]
    if re.search(r"\bdry\b", b.t):
        found.append("air")
    if len(set(found)) == 1:
        b.put("immersion", found[0], source=f"stated: '{found[0]}'")
    elif len(set(found)) > 1:
        b.spec.ambiguities.append(f"more than one immersion medium mentioned ({', '.join(sorted(set(found)))})")
    for p in ("circular", "radial", "azimuthal"):
        if re.search(rf"\b{p}(?:ly)? polari", b.t):
            b.put("polarization", p, source=f"stated: '{p} polarization'")
    _magnification_objective(b)
    _fov(b)
    _beam_scanner(b)
    _scan_angle(b)
    _percent_constraints(b, {r"transmi|throughput": ("min_transmission", True)})


def _x_relay(b: _Builder):
    _na(b, "objective_NA")
    _magnification_objective(b)
    _percent_constraints(b, {r"transmi|throughput": ("min_transmission", True),
                             r"walk": ("max_walk_pct", False)})
    _fov(b)
    _beam_scanner(b)
    _scan_angle(b)


def _x_lens_cell(b: _Builder):
    for q in b.qs:
        if q.used or q.unit not in _LEN:
            continue
        c = q.clause
        if _has(c, "wall") and not _has(c, "edge"):
            b.put("wall_mm", b.length_mm(q, "wall_mm"), q=q)
        elif _has(c, "edge thickness", "thick"):
            b.put("lens_edge_thickness_mm", b.length_mm(q, "lens_edge_thickness_mm"), q=q)
        elif _has(c, "clear aperture"):
            b.put("min_clear_aperture_mm", b.length_mm(q, "min_clear_aperture_mm"), q=q)
        elif _has(c, "outer", "outside", "envelope"):
            b.put("max_outer_diameter_mm", b.length_mm(q, "max_outer_diameter_mm"), q=q)
        elif _has(c, "lens", "diameter", "optic"):
            v = b.length_mm(q, "lens_diameter_mm")
            if _has(c, "radius"):
                b.spec.conversions.append(f"lens radius {v:g} mm -> diameter {2 * v:g} mm")
                v *= 2
            b.put("lens_diameter_mm", v, q=q)
    mats = {"aluminium": r"\balumin(?:i)?um\b", "steel": r"\b(?:stainless )?steel\b", "brass": r"\bbrass\b",
            "titanium": r"\btitanium\b"}
    found = [k for k, p in mats.items() if re.search(p, b.t)]
    if len(found) == 1:
        b.put("material", found[0], status=REQ, source=f"stated: '{found[0]}'")
    elif len(found) > 1:
        b.spec.ambiguities.append(f"more than one material mentioned ({', '.join(found)})")


def _x_yield(b: _Builder):
    t = b.t
    for q in b.nums:
        after = re.match(r"\s*(?:monte carlo )?(?:samples|trials|realisations|realizations|runs)\b", t[q.end:])
        before = re.search(r"\bseed\s*(?:=|of|is|:)?\s*$", t[:q.start])
        if q.plusminus or not (after or before):
            continue
        v = int(q.value) if q.value == int(q.value) else q.value      # a fraction is reported by the range check
        if after:
            b.put("samples", v, source=f"stated: '{b.src.original(q.start, q.end + after.end())}'", q=q)
        else:
            b.put("seed", v, source=f"stated: '{b.src.original(before.start(), q.end)}'", q=q)
    for q in b.qs:
        if q.used:
            continue
        c = q.clause
        if q.unit == "%" and _has(c, "focal"):
            b.put("focal_tolerance_rel", pct(q.value), q=q)
        elif q.unit in _LEN and _has(c, "separation", "spacing", "mirror", "galvo") and (q.plusminus or
                                                                                        _has(c, "toleran")):
            b.put("separation_tolerance_mm", b.length_mm(q, "separation_tolerance_mm"), q=q)
        elif q.unit in _LEN and _has(c, "beam") and (q.plusminus or _has(c, "toleran")):
            b.put("beam_tolerance_mm", b.length_mm(q, "beam_tolerance_mm"), q=q)
        elif q.unit == "%" and _has(c, "yield"):
            b.put("min_yield", pct(q.value), q=q)
    _percent_constraints(b, {r"transmi|throughput": ("min_transmission", True), r"walk": ("max_walk_pct", False)})
    _fov(b)


EXTRACTORS = {"beam_expander": _x_beam_expander, "three_photon_microscope": _x_three_photon,
              "relay_optimization": _x_relay, "lens_cell": _x_lens_cell, "assembly_yield": _x_yield}


def extract(text: str, task: str | None = None) -> DesignSpec:
    """Read ``text`` and return a DesignSpec (task may be None when it cannot be identified).

    ``task`` is the user's explicit choice when the text names no task or several tasks.
    """
    src = SourceText(text)
    t = src.t
    spec = DesignSpec(None, text)
    for pat, why in REFUSE:
        if re.search(pat, t) or re.search(pat, text):
            spec.refused.append(why)
    if spec.refused:
        return spec
    for pat, why in UNSUPPORTED:
        if re.search(pat, t):
            spec.unsupported.append(why)
    m = re.search(r"\b(?:using|with|via|by) (?:an? |the )?([a-z][a-z\- ]{2,40}?) (?:algorithm|optimi[sz]er|method|"
                  r"optimi[sz]ation)\b", t)
    if m and not any(s in m.group(1) for s in SUPPORTED_METHODS):
        spec.unsupported.append(f"optimisation method '{m.group(1)}' is not available; the workflow uses "
                                "exhaustive library or grid search and Monte Carlo sampling")
    cands = _task_candidates(t)
    spec.task_candidates = cands
    several = task is not None and any(c != task for c in cands)
    if task is not None:
        cands = [task]
    if not cands:
        if _has(t, "microscop"):
            spec.ambiguities.append("which microscope task is meant: a three-photon microscope design, a scan relay "
                                    "optimisation or an assembly-yield estimate?")
        else:
            spec.unsupported.append("no supported design task recognised; supported tasks: "
                                    + ", ".join(v.title for v in TASKS.values()))
        return spec
    if len(cands) > 1:
        spec.ambiguities.append("the request names more than one task (" + ", ".join(TASKS[c].title for c in cands)
                                + "); please submit one task per request")
        return spec
    spec.task = cands[0]
    toks = resolve_ranges(tokenize(src), allow_from_to=spec.task == "beam_expander")
    qs = _to_q(src, toks)
    b = _Builder(spec, t, qs)
    b.src = src
    for q in qs:                # a tolerance is never a value; only tolerance inputs may be written with +/-
        if q.plusminus and spec.task != "assembly_yield" and not (spec.task == "beam_expander" and q.unit == "%"):
            q.used = True
            spec.ambiguities.append(f"'{q.expr}' is a tolerance, but this task needs a value there; please restate it")
    try:
        EXTRACTORS[spec.task](b)
    except UnitError as exc:
        spec.ambiguities.append(str(exc))
    for k in toks:              # rejected expressions: reported whole, nothing was read from them
        if k.kind == "rejected":
            spec.ambiguities.append(f"{NUMERIC_PROBLEM} '{src.original(k.start, k.end)}' was not read: it is {k.reason}; "
                                    "please restate it as one number with a unit")
    # numbers that were not used: unit-less numbers and quantities whose role was not identified
    for q in qs:
        if q.used or (not q.unit and re.search(r"\bm2\s*(?:=|of|is)?\s*$", t[max(0, q.start - 8):q.start])):
            continue
        if several:             # the user chose one of several tasks; the other task's numbers are listed, not used
            spec.conversions.append(f"'{q.expr}' was not used for the chosen task")
        elif q.unit:
            spec.ambiguities.append(f"'{q.expr}' was not understood for this task; what does it refer to?")
        else:
            spec.ambiguities.append(f"the number {q.expr} has no unit or recognised meaning; please add a unit "
                                    "or rephrase")
    return spec


# ------------------------------------------------------------------ magnification and sizes
_DERIVED = "derived from the stated magnification"


def _magnification_conflict(spec: DesignSpec) -> str | None:
    m, a, b = (spec.items.get(n) for n in ("magnification", "input_diameter_mm", "output_diameter_mm"))
    if m is None or a is None or b is None or _DERIVED in (a.note, b.note):
        return None
    if min(m.value, a.value, b.value) > 0 and abs(b.value / a.value / m.value - 1.0) > 1e-3:
        f = TASKS["beam_expander"].field
        return (f"the {f('magnification').title} ({m.value:g}x) conflicts with the {f('input_diameter_mm').title} "
                f"({a.value:g} mm) and the {f('output_diameter_mm').title} ({b.value:g} mm), whose ratio is "
                f"{b.value / a.value:.4g}x")
    return None


def _derive_from_magnification(spec: DesignSpec) -> list[str]:
    """Compute the one size that was not stated; returns the sizes that follow from the magnification."""
    pair = ("input_diameter_mm", "output_diameter_mm")
    for n in pair:
        if n in spec.items and spec.items[n].note == _DERIVED:
            del spec.items[n]
    m = spec.items.get("magnification")
    known = [n for n in pair if n in spec.items]
    if m is None or len(known) != 1:
        return []
    src, dst = known[0], pair[1 - pair.index(known[0])]
    v = spec.items[src].value
    if all(isinstance(x, (int, float)) and 0 < x < math.inf for x in (m.value, v)):
        out = v * m.value if dst == pair[1] else v / m.value
        op = "times the input" if dst == pair[1] else "applied to the output"
        spec.items[dst] = SpecItem(dst, out, "mm", REQ, f"{m.source} {op} diameter", _DERIVED)
    return [dst]


def complete(spec: DesignSpec) -> DesignSpec:
    """Fill offered defaults as assumptions, list missing inputs, check ranges and obvious infeasibility."""
    if spec.task is None or spec.refused:
        return spec
    task = TASKS[spec.task]
    spec.missing = []
    apply_convention(spec)
    implied = _derive_from_magnification(spec) if spec.task == "beam_expander" else []
    for f in task.fields:
        if f.name in spec.items or f.name in implied:
            continue
        if f.required:
            spec.missing.append({"field": f.name, "question": f.question or f"Please state the {f.title}.",
                                 "offered_default": f.default, "unit": f.unit})
        elif f.default is not None:
            spec.items[f.name] = SpecItem(f.name, f.default, f.unit, f.default_status, "offered default", f.note)
    spec.infeasible = [p for p in validate(spec)]
    return spec


def apply_convention(spec: DesignSpec) -> None:
    conv = spec.items.get("size_convention")
    if conv is None:
        return
    for name, stated in spec.convention_dependent.items():
        if name in spec.items:
            spec.items[name].value = stated * (2.0 if conv.value == "1/e2 radius" else 1.0)


def validate(spec: DesignSpec) -> list[str]:
    """Range checks and physically impossible requirement combinations (reported, never repaired)."""
    task = TASKS[spec.task]
    probs = []
    for name, it in spec.items.items():
        p = task.field(name).check(it.value)
        if p:
            probs.append(p)
    if probs:                   # relations are only checked between individually valid values
        return probs
    v = spec.values()
    if spec.task == "three_photon_microscope" and "objective_NA" in v and "immersion" in v:
        n = IMMERSION_N[v["immersion"]]
        if v["objective_NA"] >= n:
            probs.append(f"NA {v['objective_NA']:g} is not achievable in {v['immersion']} (refractive index "
                         f"{n:g}); NA must be below the immersion index")
    if v.get("fill_min", 0) > v.get("fill_max", 9):
        probs.append("minimum pupil fill exceeds maximum pupil fill")
    if spec.task == "beam_expander" and "input_diameter_mm" in v and "output_diameter_mm" in v:
        if v["input_diameter_mm"] == v["output_diameter_mm"]:
            probs.append("input and output diameters are equal; no expander is needed")
        conflict = _magnification_conflict(spec)
        if conflict and not any(a.startswith(conflict) for a in spec.ambiguities):
            probs.append(conflict)
    if spec.task == "lens_cell" and "material" in v and v["material"] not in DENSITY:
        probs.append(f"unknown material {v['material']}")
    return probs
