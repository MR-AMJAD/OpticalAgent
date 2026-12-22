"""The request of a beam expander selection: checked values, stated assumptions, and reading an English sentence.

Nothing is guessed silently.  A value that was not given is either a documented default, listed under ``assumptions``, or a
question.  Numbers are read by the strict tokenizer of the design assistant, so a malformed number is reported and never read in part.
"""
from __future__ import annotations

import math
import re

from ..assistant.numerics import LENGTH, SourceText, resolve_ranges, scale, tokenize
from ..components import CLASSES

OBJECTIVES = {"balanced": "sum of the normalised penalties for magnification error, length, clipping, aberration and evidence",
              "clipping": "clipping loss first, where all losses below one part per million count as equal, then balanced",
              "length": "shortest first, then balanced", "magnification": "smallest magnification error first, then balanced"}
# ranking criteria, in this order everywhere: what is compared, and what a penalty of 1 means
CRITERIA = {
    "magnification": ("magnification error", "the allowed magnification error"),
    "length": ("length between the outer surfaces", "the length limit; without a limit, the longest pair in the result"),
    "clipping": ("summed clipping loss", "the clipping limit; a loss below one part per million counts as zero"),
    "aberration": ("aberration angle of the exact edge ray", "the diffraction angle of the output beam, or more; 0.5 when it is not known"),
    "evidence": ("focal lengths taken as stated", "both focal lengths taken as stated, none recalculated at this wavelength")}
EQUAL_WEIGHTS = dict.fromkeys(CRITERIA, 1.0)
MAX_WEIGHT = 100
CONFIGURATIONS = ("any", "keplerian", "galilean")
# name: (default, assumption text shown when the default is used)
DEFAULTS = {
    "m2": (1.0, "ideal beam, M^2 = 1"),
    "magnification_tolerance": (0.05, "a magnification within 5 % of the request is accepted"),
    "max_clipping": (1e-3, "at most 0.1 % of the power may be lost at the two clear apertures together"),
    "max_length_mm": (None, None), "configuration": ("any", None), "objective": ("balanced", None), "weights": (EQUAL_WEIGHTS, None), "classes": (None, None),
    "manufacturer": (None, None), "allow_uncoated": (False, "lenses without an antireflection coating are rejected"),
    "require_tube": (False, None), "pulse_duration_fs": (None, None), "pulse_energy_uj": (None, None)}
REQUIRED = {"wavelength_nm": "Which wavelength (nm)?", "magnification": "Which magnification, or which output beam diameter?",
            "input_diameter_mm": "Which input beam diameter (1/e^2, mm)?"}


class RequestError(ValueError):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("; ".join(self.problems))


def _pos(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def check_weights(w) -> tuple[dict, list[str]]:
    """(weights of all criteria, problems).  Criteria that are not named keep the weight 1; only the ratios matter."""
    if not isinstance(w, dict):
        return dict(EQUAL_WEIGHTS), ["weights must name criteria with a number each: " + ", ".join(CRITERIA)]
    bad = [f"weights: unknown criterion {str(k)[:40]!r}; use {', '.join(CRITERIA)}" for k in w if k not in CRITERIA]
    bad += [f"weights: {k} must be a number from 0 to {MAX_WEIGHT}" for k, x in w.items() if k in CRITERIA
            and not (isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and 0 <= x <= MAX_WEIGHT)]
    if bad:
        return dict(EQUAL_WEIGHTS), bad
    full = {k: float(w.get(k, 1.0)) for k in CRITERIA}
    return full, [] if any(full.values()) else ["weights: at least one criterion needs a weight above 0"]


def make_request(**values) -> dict:
    """A complete request {'values', 'assumptions'}.  Raises RequestError with every problem found.

    ``magnification`` is the size ratio output/input without a sign; the sign follows from the configuration."""
    bad = [f"unknown entry {k!r}" for k in sorted(set(values) - set(REQUIRED) - set(DEFAULTS))]
    bad += [q for k, q in REQUIRED.items() if values.get(k) is None]
    v = {**{k: d for k, (d, _) in DEFAULTS.items()}, **{k: x for k, x in values.items() if x is not None}}
    for k in ("wavelength_nm", "magnification", "input_diameter_mm", "m2", "magnification_tolerance", "max_clipping", "max_length_mm",
              "pulse_duration_fs", "pulse_energy_uj"):
        if v.get(k) is not None and not _pos(v[k]):
            bad.append(f"{k} must be a positive number")
    if bad:
        raise RequestError(bad)
    if v["magnification"] <= 1:
        bad.append("magnification must be larger than 1: only expanders are selected")
    if not 150 <= v["wavelength_nm"] <= 20000:
        bad.append("wavelength_nm must lie between 150 and 20000")
    if v["m2"] < 1:
        bad.append("m2 cannot be smaller than 1")
    if v["magnification_tolerance"] >= 0.5:
        bad.append("magnification_tolerance is a fraction below 0.5")
    if v["max_clipping"] >= 1:
        bad.append("max_clipping is a fraction below 1")
    for k, allowed in (("configuration", CONFIGURATIONS), ("objective", tuple(OBJECTIVES))):
        if v[k] not in allowed:
            bad.append(f"{k} must be one of {', '.join(allowed)}")
    for k in ("allow_uncoated", "require_tube"):
        if not isinstance(v[k], bool):
            bad.append(f"{k} must be true or false")
    v["weights"], wrong = check_weights(v["weights"])
    bad += wrong
    if v["classes"] is not None:
        cl = [v["classes"]] if isinstance(v["classes"], str) else list(v["classes"])
        v["classes"] = sorted(set(cl)) if all(isinstance(c, str) for c in cl) else cl
        if not cl or any(c not in CLASSES for c in cl):
            bad.append(f"classes must be taken from {', '.join(CLASSES)}")
        elif "synthetic" in cl and len(set(cl)) > 1:
            bad.append("synthetic components are never compared with real ones: request them alone")
    if bad:
        raise RequestError(bad)
    given = {k for k, x in values.items() if x is not None}
    notes = [t for k, (_, t) in DEFAULTS.items() if t and k not in given]
    return {"values": v, "assumptions": notes}


_SPLIT = re.compile(r",|;|\band\b|\bwith\b|\bwhile\b|\bbut\b|\busing\b|\bat\b|\.(?!\d)")
_PULSE = {"fs": 1.0, "ps": 1e3}
_ENERGY = {"nj": 1e-3, "uj": 1.0, "mj": 1e3}
NOT_ASSESSED = [(r"femtosecond|ultrafast|ultrashort|\bfs\b|short pulse", "suitability for short pulses is not assessed; dispersion and damage data are listed instead"),
                (r"diffraction[- ]limited|aberration|wavefront", "aberrations and diffraction-limited performance are not assessed from catalogue values"),
                (r"achromat|broadband|tunable", "colour correction is not a selection criterion; one wavelength is evaluated"),
                (r"\bzoom\b|variable", "variable magnification is not supported"), (r"\bcheap|\bcost|\bprice|budget", "prices are not in the catalogue")]


def _clause(t: str, a: int, b: int) -> str:
    cuts = [(m.start(), m.end()) for m in _SPLIT.finditer(t)]
    return t[max([e for _, e in cuts if e <= a], default=0):min([s for s, _ in cuts if s >= b], default=len(t))]


def read_request(text: str) -> dict:
    """{'values', 'questions', 'notes', 'assumptions'} of an English request.  ``values`` can be passed to ``make_request`` when
    ``questions`` is empty; every number that was not understood becomes a question."""
    src = SourceText(re.sub(r"(?i)(?<=\d)(fs|ps|[nuµμm]j)\b", r" \1", text))
    t, values, ask, notes, assume = src.t, {}, [], [], []

    def put(k, v, shown):
        if k in values and not math.isclose(values[k], v, rel_tol=1e-9):
            ask.append(f"{k} is stated twice ({values[k]:g} and {v:g}); which one applies?")
        values.setdefault(k, v)

    toks = resolve_ranges(tokenize(src), True)
    for i, k in enumerate(toks):
        shown = src.original(k.start, k.end)
        if k.kind == "rejected":
            ask.append(f"'{shown}' was not read: {k.reason}")
            continue
        c = _clause(t, k.start, k.end)
        before = t[toks[i - 1].end if i else 0:k.start]
        after = t[k.end:toks[i + 1].start if i + 1 < len(toks) else len(t)]
        word = (re.match(r"[\s-]*([a-z]+)", after) or [None, ""])[1]
        num = float(k.number)
        if k.unit == "x" or (not k.unit and word in ("times", "fold")):
            put("magnification", num, shown)
        elif k.unit in LENGTH:
            mm = scale(k.number, k.unit, "mm")
            if k.unit == "nm" or (k.unit == "um" and re.search(r"wavelength|laser|\bat\s*$", c + before)):
                put("wavelength_nm", scale(k.number, k.unit, "nm"), shown)
            elif re.search(r"\blength|\blong\b|\btrack\b|\bspace\b", c) and not re.search(r"focal", c):
                if re.search(r"at least|minimum|longer than|more than", c):
                    ask.append(f"'{shown}': a minimum length is not supported; which maximum applies?")
                else:
                    put("max_length_mm", mm, shown)
            elif re.search(r"\boptics?\b|\blens|\btube\b|focal", c):
                ask.append(f"'{shown}' describes a lens or a mount; such a limit is not supported in a sentence. Leave it out or say what it limits")
            elif re.search(r"\bbeam|\binput|\boutput|\bexpand|\bdiameter|\bradius|\bwaist", c) or k.to_next or (i and toks[i - 1].to_next):
                size = mm * (2 if re.search(r"\bradius|\bwaist", c) else 1)
                if size != mm:
                    assume.append(f"'{shown}' was read as a radius, so the diameter is {size:g} mm")
                out = (re.search(r"\boutput|\bexpanded beam", c) and not re.search(r"\binput", c)) or re.search(r"\b(?:in)?to (?:an? )?$", before)
                put("output_diameter_mm" if out else "input_diameter_mm", size, shown)
            else:
                ask.append(f"what does '{shown}' describe?")
        elif k.unit == "%":
            if re.search(r"clip|loss|lost|trunc", c):
                put("max_clipping", num / 100, shown)
            elif re.search(r"magnif|toler|accura|error|within|\+/-", c) or k.plusminus:
                put("magnification_tolerance", abs(num) / 100, shown)
            else:
                ask.append(f"what does '{shown}' limit?")
        elif not k.unit and word in _PULSE:
            put("pulse_duration_fs", num * _PULSE[word], shown)
        elif not k.unit and word in _ENERGY:
            put("pulse_energy_uj", num * _ENERGY[word], shown)
        elif not k.unit and re.search(r"\bm2\s*(?:of|=|is|:)?\s*$", before):
            put("m2", num, shown)
        elif not k.unit and re.search(r"magnif\w*\s*(?:of|=|is|:|factor)*\s*$", before):
            put("magnification", num, shown)
        else:
            ask.append(f"what does '{shown}' describe? A unit may be missing")
    for w, r in (("keplerian", r"keplerian"), ("galilean", r"galilean")):
        if re.search(rf"\b(?:not?|non|avoid|without|except)[\s-]+(?:an?\s+)?{r}", t):
            ask.append(f"should the configuration be {'galilean' if w == 'keplerian' else 'keplerian'}?")
        elif re.search(rf"\b{r}", t):
            values["configuration"] = "any" if "configuration" in values else w
    if re.search(r"\b(?:no|without|avoid\w*)\s+(?:an?\s+|any\s+)?(?:internal|intermediate|real)\s+focus", t):
        if values.get("configuration") == "keplerian":
            ask.append("a Keplerian expander always has an internal focus; which of the two applies?")
        values["configuration"] = "galilean"
    goals = [o for o, r in (("clipping", r"\b(?:minim\w+|lowest|least|low|little)\s+(?:beam\s+|aperture\s+)?(?:clipping|truncation)"),
                            ("length", r"\b(?:shortest|compact|as short as|minim\w+ (?:optical |total |overall )?length)"),
                            ("magnification", r"\b(?:exact|most accurate|closest) magnification")) if re.search(r, t)]
    if len(goals) == 1:
        values["objective"] = goals[0]
    elif goals:
        assume.append(f"several goals were named ({', '.join(goals)}): the balanced ranking is used")
    out = values.pop("output_diameter_mm", None)
    if out and values.get("input_diameter_mm"):
        ratio = out / values["input_diameter_mm"]
        if "magnification" in values and not math.isclose(ratio, values["magnification"], rel_tol=1e-3):
            ask.append(f"the output diameter {out:g} mm asks for {ratio:g}x, the magnification says {values['magnification']:g}x; which one applies?")
        values.setdefault("magnification", ratio)
    ask += [q for k, q in REQUIRED.items() if k not in values]
    if re.search(r"\bbeam\b", t) and "input_diameter_mm" in values and not re.search(r"1/e2|fwhm", t):
        assume.append("beam sizes are 1/e^2 intensity diameters")
    if "fwhm" in t:
        ask.append("beam sizes are needed as 1/e^2 diameters (FWHM times 1.699 for a Gaussian beam)")
    if "max_length_mm" in values:
        assume.append("the length limit is applied to the distance between the outer lens surfaces")
    if re.search(r"\bminim\w+ (?:beam |aperture )?clipping", t) and "max_clipping" not in values:
        assume.append("'minimum clipping' orders the results; losses below one part per million count as equal, and the limit itself is the default")
    notes += [n for r, n in NOT_ASSESSED if re.search(r, t)]
    return {"values": values, "questions": ask, "notes": notes, "assumptions": assume}
