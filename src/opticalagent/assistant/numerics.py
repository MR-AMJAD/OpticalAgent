"""Strict numeric tokenizer for engineering requests.

Every digit of the request ends up in exactly one of four places:

* a quantity (number and unit),
* a bare number (its meaning, for example a numerical aperture, is decided by the extractor),
* a rejected expression, reported with the complete original text and a reason, or
* a known non-numeric name such as ``1/e2``, ``BK7`` or ``4f``.

A rejected expression never contributes a value: the tokenizer works on whole whitespace-delimited expressions and
joins neighbours that belong together ("3e -3 m", "3 - 5 mm", "3 mm 500 um"), so a valid-looking part of a malformed
expression is never read on its own.  Signs are kept; whether a negative value is allowed is decided per field.

Accepted numbers: ``3``, ``-3``, ``+3``, ``.3``, ``3e-3``, ``3E+2``, ``3 x 10^-3`` (also with superscripts), any Unicode
minus or dash directly before the number, ``minus 3``.  Always reported, never read: digit grouping and decimal commas,
fractions, arithmetic, ranges, separated signs, powers of units, compound quantities, NaN, infinity, overflow and
underflow.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

UNITS = r"nm|um|mm|cm|m|inches|inch|in|%|deg|mrad|x"
INCH_MM = 25.4
_POWER = {"nm": -6, "um": -3, "mm": 0, "cm": 1, "m": 3}          # power of ten relative to 1 mm
LENGTH = {**{u: 10.0 ** p for u, p in _POWER.items()}, "in": INCH_MM, "inch": INCH_MM, "inches": INCH_MM}
_NUMBER = r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:e[+-]?[0-9]+)?"
_SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")

_LITERAL = [("µ", "u"), ("μ", "u"), ("㎛", "um"), ("㎚", "nm"), ("㎜", "mm"), ("㎝", "cm"), ("±", "+/-"), ("≥", ">="),
            ("≤", "<="), ("°", " deg"), ("’", "'"), ("“", '"'), ("”", '"'), ("×", "x"), ("ø", "diameter "),
            ("％", "%"), ("＋", "+"), ("·", "*"), ("⋅", "*"), ("∙", "*"), ("⁄", "/"), ("∕", "/"), ("∞", "inf")] + \
           [(c, "-") for c in "−–‐‑‒—―﹣－"]
_PATTERNS = [
    (r"[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+", lambda m: "^" + m.group(0).translate(_SUPER)),
    (r"\bmicrons?\b", "um"), (r"\bmicro[- ]?met(?:er|re)s?\b", "um"), (r"\bmillimet(?:er|re)s?\b", "mm"),
    (r"\bnanomet(?:er|re)s?\b", "nm"), (r"\bcentimet(?:er|re)s?\b", "cm"), (r"\bmet(?:er|re)s?\b", "m"),
    (r"\bdegrees?\b", "deg"), (r"\bper ?cent\b", "%"), (r"\bplus(?:\s+or\s+|\s*/\s*|-)minus\b", "+/-"),
    (r"1/e\^?2", "1/e2"),
    (r"\b(?:3|three)[- ]?(?:photon|p)\b", "three-photon"), (r"\b(?:2|two)[- ]?(?:photon|p)\b", "two-photon"),
    (r"\b(?:1|one)[- ]?(?:photon|p)\b", "one-photon"),
    (r"(?<![0-9.] )(?<![0-9.])\bm\^?2\b|\bm-squared\b", "m2"),
    (r"\bna(?=[+-]?\.?[0-9])", "na "),
    # powers of ten written out: 3 x 10^-3 -> 3e-3, 10^-3 -> 1e-3
    (r"(?<![\w.^])([+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+))\s*[x*]\s*10\s?\^\s?([+-]?[0-9]+)(?![0-9^]|\.[0-9])",
     lambda m: f"{m.group(1)}e{m.group(2)}"),
    (r"(?<![\w.^*/])([+-]?)10\^([+-]?[0-9]+)(?![0-9^]|\.[0-9])", lambda m: f"{m.group(1)}1e{m.group(2)}"),
    (r"\s+", " "), (r"^ | $", ""),
]


class SourceText:
    """Normalised request text ``t`` that remembers which original characters every character came from."""

    def __init__(self, text: str):
        self.text = text
        out = [(d, i) for i, c in enumerate(text) for d in c.lower()]
        self.t = "".join(d for d, _ in out)
        self._map = [(i, i + 1) for _, i in out]
        for a, b in _LITERAL:
            self._sub(re.escape(a), b)
        for a, b in _PATTERNS:
            self._sub(a, b)

    def _sub(self, pattern: str, repl) -> None:
        parts, spans, pos = [], [], 0
        for m in re.finditer(pattern, self.t):
            new = repl(m) if callable(repl) else repl
            parts += [self.t[pos:m.start()], new]
            spans += self._map[pos:m.start()]
            spans += [(self._map[m.start()][0], self._map[m.end() - 1][1])] * len(new)
            pos = m.end()
        if parts:
            self.t = "".join(parts) + self.t[pos:]
            self._map = spans + self._map[pos:]

    def original(self, start: int, end: int) -> str:
        """The unmodified request text behind ``t[start:end]``."""
        return self.text[self._map[start][0]:self._map[end - 1][1]].strip() if end > start else ""


@dataclass
class Token:
    kind: str                 # quantity | number | rejected
    start: int
    end: int
    number: str = ""          # normalised signed number text
    unit: str = ""
    signed: bool = False
    plusminus: bool = False
    spaced_x: bool = False
    reason: str = ""
    to_next: bool = False     # "from A to B" between two lengths; an expander reads it as input to output

    @property
    def value(self) -> float:
        return float(self.number)


def scale(number: str | float, unit: str, to_unit: str) -> float:
    """Length conversion.  Between metric units only the decimal exponent changes, so the result is the float nearest
    to the exact value (3e-3 m is exactly 3.0 mm); inches use the exact definition 25.4 mm."""
    s = number if isinstance(number, str) else repr(float(number))
    if float(s) == 0.0 or not math.isfinite(float(s)):
        return float(s)
    if unit not in _POWER:
        s, unit = repr(float(s) * INCH_MM), "mm"
    target = to_unit if to_unit in _POWER else "mm"
    mantissa, _, exponent = s.partition("e")
    v = float(f"{mantissa}e{int(exponent or 0) + _POWER[unit] - _POWER[target]}")
    return v if to_unit in _POWER else v / INCH_MM


_CHUNK = re.compile(r"""(?:[^\s;()\[\]"'!?=<>~…,:]|(?<=[0-9])[,:](?=[0-9]))+""")
_NAMES = re.compile(r"1/e2(?:-[a-z]+)*|[1-4]-?[dfw]|6al-4v")
_LEAD = re.compile(rf"(\+/-)?([+-]?)({_NUMBER})(.*)", re.S)
_UNIT_TAIL = re.compile(rf"-?({UNITS})(?:-[a-z][a-z-]*)?(?:\.[a-z].*)?", re.S)
_UNIT_THEN_JUNK = re.compile(rf"-?(?:{UNITS})[^a-z.]")
_RANGE_TAIL = re.compile(rf"(?:-?(?:{UNITS}))?(?:-|\.\.+)[+-]?{_NUMBER}.*", re.S)
_IN_PREPOSITION = re.compile(r"\s+(?:a|an|the|total|air|water|oil|glycerol|silicone|vacuum|brass|steel|stainless|"
                             r"alumin\w*|titanium|length|diameter|thickness|size)\b|-(?:line|house|plane|situ)\b")
_LABEL_BEFORE = re.compile(r"\b(?:na|numerical aperture|seed|m2)\s*(?:of|=|:|is)?\s*$")
_LABEL_AFTER = re.compile(r"\s*-?\s*na\b")
_OPERATOR_GAP = re.compile(r"(?:\s*(?:\+/-|[-+*/^x]|times|plus|minus|over|divided by)|\s+[.:])\s*")
_SEPARATED_SIGN = re.compile(r"(?:^|(?<=[\s;:,(=]))(\+/-|[-+]|minus|negative|plus)\s+$")
RANGE = "a range or a list of alternatives, not one value"
UNKNOWN = "not a valid number with a supported unit"


def _reject_number(num: str, unit: str) -> str:
    """Reason why a syntactically valid number cannot be used, or an empty string."""
    mantissa = num.lstrip("+-").split("e")[0]
    if mantissa.endswith("."):
        return "incomplete (no digit after the decimal point)"
    if re.match(r"0[0-9]", mantissa):
        return "written with a leading zero, which suggests a split or grouped number"
    v = float(num)
    if not math.isfinite(v):
        return "too large to represent (numerical overflow)"
    nonzero = re.search(r"[1-9]", mantissa) is not None
    if nonzero and v == 0.0:
        return "too small to represent (numerical underflow)"
    if unit in LENGTH:
        for u in ("nm", "mm"):
            w = scale(num, unit, u)
            if not math.isfinite(w) or (nonzero and w == 0.0):
                return "outside the representable range after unit conversion"
    return ""


def _bad_unit_case(orig: str, unit: str) -> bool:
    """'Mm', 'M', 'mM', 'Nm' are other units than mm, m and nm; only all-lower or all-upper spellings pass."""
    return unit in ("nm", "um", "mm", "cm", "m", "mrad") and len(orig) <= 4 and orig != orig.lower() and \
        not (orig.isupper() and len(orig) > 1)


def _read_chunks(src: SourceText) -> list[Token]:
    t, out, chunks = src.t, [], []
    for m in _CHUNK.finditer(t):
        end = m.end()
        while end > m.start() and t[end - 1] == ".":
            end -= 1
        if end > m.start():
            chunks.append((m.start(), end))
    used = -1                                # end of the text already consumed by the previous token
    for k, (a, b) in enumerate(chunks):
        c = t[a:b]
        if a < used or _NAMES.fullmatch(c):
            continue
        nxt = chunks[k + 1] if k + 1 < len(chunks) and t[b:chunks[k + 1][0]].isspace() else None
        nc = t[nxt[0]:nxt[1]] if nxt else ""
        if re.fullmatch(rf"[+-]?(?:nan|inf)(?:{UNITS})?", c) or \
                re.fullmatch(r"[+-]?infinit[ey]", c) and re.fullmatch(UNITS, nc):
            out.append(Token("rejected", a, b, reason="not a finite number"))
            continue
        if not any(ch.isnumeric() for ch in c):
            continue
        if "a" <= c[0] <= "z":
            glued = re.search(rf"[0-9]-?(?:{UNITS})$", c) or (re.search(r"[0-9]$", c) and nc not in ("in", "x") and
                                                              re.fullmatch(UNITS, nc))
            if glued or re.fullmatch(r"e[+-]?[0-9]+|x[0-9.]+", c) or re.search(r"[-+*/^_][+-]?\.?[0-9]", c):
                out.append(Token("rejected", a, b, reason="attached to a word or symbol, so its meaning is unclear"))
            continue
        m = _LEAD.fullmatch(c)
        if not m or (m.group(1) and m.group(2)):
            used = nxt[1] if _UNIT_TAIL.fullmatch(nc) else b
            out.append(Token("rejected", a, used, reason=UNKNOWN))
            continue
        num, tail, end, unit, spaced, u_at, reason = m.group(2) + m.group(3), m.group(4), b, "", False, 0, ""
        tok = Token("number", a, b, num, "", bool(m.group(2)), bool(m.group(1)))
        um = _UNIT_TAIL.fullmatch(tail)
        if um:
            unit, u_at = um.group(1), b - len(tail) + um.start(1)
        elif _RANGE_TAIL.fullmatch(tail):
            reason = RANGE
        elif tail and not re.fullmatch(r"-[a-z][a-z-]*", tail):
            reason = UNKNOWN
        elif not tail and nxt:
            um = _UNIT_TAIL.fullmatch(nc)
            if um:
                unit, u_at, spaced = um.group(1), nxt[0] + um.start(1), True
            elif _UNIT_THEN_JUNK.match(nc):
                reason, end = "followed by a compound or powered unit, which is not supported", nxt[1]
        if unit:
            tok.kind, tok.unit, tok.spaced_x = "quantity", unit, spaced and unit == "x"
            end = u_at + len(unit)
            rest = t[end:]
            again = re.match(r"\s+(?:nm|um|mm|cm|m|%|deg|mrad)(?![a-z0-9])", rest)
            if again:
                reason, end = "followed by two units", end + again.end()
            elif unit == "in" and _IN_PREPOSITION.match(rest):
                reason = "ambiguous: 'in' may be the unit inch or a preposition (write 'inch')"
            elif unit == "deg" and re.match(r"\s+[cfk]\b", rest):
                reason = "a temperature, which is not used here"
            elif _bad_unit_case(src.original(u_at, u_at + len(unit)), unit):
                reason = "written with an ambiguous unit capitalisation"
        tok.end = used = end
        reason = reason or _reject_number(num, unit)
        if reason and not unit and end == b and _UNIT_TAIL.fullmatch(nc):
            tok.end = used = nxt[1]          # report the malformed number together with its unit
        if reason:
            tok.kind, tok.reason = "rejected", reason
        out.append(tok)
    return out


def _attach_signs(t: str, toks: list[Token]) -> None:
    """Signs separated from the number: '+/- 0.2 mm' and 'minus 3 mm' are read, '- 3 mm' is ambiguous."""
    for k, tok in enumerate(toks):
        lo = toks[k - 1].end if k else 0
        m = _SEPARATED_SIGN.search(t[lo:tok.start])
        if not m:
            continue
        s, tok.start = m.group(1), lo + m.start(1)
        if tok.kind == "rejected":
            continue
        if tok.signed or tok.plusminus or s in ("+", "-"):
            tok.kind = "rejected"
            tok.reason = "ambiguous: a separated dash or sign may be punctuation, a range or a sign"
        elif s == "+/-":
            tok.plusminus = True
        else:
            tok.signed = True
            tok.number = ("" if s == "plus" else "-") + tok.number


def _kind(tok: Token) -> str:
    return "length" if tok.unit in LENGTH else tok.unit


def _joined(t: str, a: Token, b: Token) -> str | None:
    """Reason why two neighbouring tokens form one unusable expression, or None if they are independent."""
    gap = t[a.end:b.start]
    labelled = a.kind == "number" and bool(_LABEL_BEFORE.search(t[:a.start]) or _LABEL_AFTER.match(t[a.end:]))
    if not gap.strip():
        if "rejected" in (a.kind, b.kind):
            return a.reason or b.reason
        if a.kind == "number":
            independent = labelled and b.kind == "quantity" and not (b.signed or b.plusminus)
            return None if independent else "two numbers in a row"
        if b.signed:
            return "ambiguous: a range, a subtraction or a sign"
        if b.plusminus and not a.plusminus and _kind(a) == _kind(b):
            return "a value with a tolerance; state the value and the tolerance separately"
        if a.spaced_x:
            return "a product or a pair of dimensions, not one value"
        if b.kind == "quantity" and not b.plusminus and _kind(a) == _kind(b) == "length" and \
                LENGTH[a.unit] > LENGTH[b.unit] and abs(scale(b.number, b.unit, a.unit)) < 1:
            return "a compound quantity in two units; use one unit"
        return None
    if a.kind == "number" and not labelled and re.fullmatch(r"\s*[.,:]+\s*", gap):
        return "a split number or a list of numbers without units"
    if _OPERATOR_GAP.fullmatch(gap):
        return RANGE if gap.strip() == "-" else "an arithmetic expression, ratio or product, not one value"
    word = gap.strip()
    if word in ("to", "through", "thru", "until", "or"):
        if a.kind == "number":
            return "a range or list, or its first number has no unit"
        if "rejected" in (a.kind, b.kind) or b.kind == "number":
            return RANGE
        if _kind(a) == _kind(b):
            if word == "to" and _kind(a) == "length" and "nm" not in (a.unit, b.unit) and \
                    re.search(r"\bfrom (?:an? )?$", t[:a.start]) and \
                    not re.match(r"\s*(?:input|incoming|initial)\b", t[b.end:]):
                a.to_next = True
                return None
            return RANGE
        return None
    if word == "and" and not labelled:
        if re.search(r"\bbetween\s+$", t[:a.start]):
            return RANGE
        if a.kind == "number":
            return "a list of numbers without units"
    return None


def tokenize(src: SourceText) -> list[Token]:
    """All numeric expressions of the request in reading order."""
    toks = _read_chunks(src)
    _attach_signs(src.t, toks)
    out: list[Token] = []
    for tok in toks:
        why = _joined(src.t, out[-1], tok) if out else None
        if why:
            out[-1] = Token("rejected", out[-1].start, tok.end, reason=why)
        else:
            out.append(tok)
    return out


def resolve_ranges(toks: list[Token], allow_from_to: bool) -> list[Token]:
    """'A to B' is input-to-output only for a beam expander; for any other task it is an ambiguous range."""
    out: list[Token] = []
    for tok in toks:
        if out and out[-1].to_next and not allow_from_to:
            out[-1] = Token("rejected", out[-1].start, tok.end, reason=RANGE, to_next=tok.to_next)
        else:
            out.append(tok)
    return out
