"""Canonical form of a case and reproducible digests.

A case file holds unordered parts (design parameters, adjustable parameters, listed values of a part) and one ordered part
(the list of requirements).  All calculations use the canonical form below, so the order of the unordered parts, the order of
the requirements, 250 instead of 250.0 and repeated catalogue values cannot influence a result.  The order in which the user
wrote the requirements is kept in the stored case, because it can mean something to the reader.
"""
from __future__ import annotations

import hashlib
import json

from .systems import METRICS, PARAMETERS

SIGNIFICANT = 12          # digits that enter the semantic digest; the last ones differ between processors


def number(v):
    """Integers as float and -0.0 as 0.0; true, false and None stay."""
    return v if v is None or isinstance(v, bool) else float(v) + 0.0


def _bound(name, a):
    if a.get("values"):
        v = {bool(x) if name == "focus_adjusted" else number(x) for x in a["values"]}
        return {"values": sorted(v)}
    return {"min": number(a["min"]), "max": number(a["max"])}


def canonical_case(case: dict) -> dict:
    """The validated ``case`` with parameters in the order of ``PARAMETERS`` and requirements in the order of ``METRICS``."""
    kind, design, adjustable = case["kind"], case["design"], case.get("adjustable") or {}
    order = {m: i for i, m in enumerate(METRICS[kind])}
    reqs = [{"id": q["id"], "metric": q["metric"], "min": number(q.get("min")), "max": number(q.get("max")),
             "hard": bool(q.get("hard", True))} for q in case["requirements"]]
    return {"kind": kind,
            "design": {k: bool(design[k]) if k == "focus_adjusted" else number(design[k]) for k in PARAMETERS[kind]},
            "requirements": sorted(reqs, key=lambda q: (order.get(q["metric"], len(order)), str(q["metric"]))),
            "adjustable": {k: _bound(k, adjustable[k]) for k in PARAMETERS[kind] if k in adjustable}}


def _rounded(x):
    if isinstance(x, float):
        return float(f"{x:.{SIGNIFICANT}g}") + 0.0
    if isinstance(x, dict):
        return {k: _rounded(v) for k, v in x.items()}
    return [_rounded(v) for v in x] if isinstance(x, (list, tuple)) else x


def semantic_digest(x) -> str:
    """SHA-256 of the meaning: keys sorted, floats to 12 significant digits, sequences in their order."""
    return hashlib.sha256(json.dumps(_rounded(x), sort_keys=True, allow_nan=False).encode()).hexdigest()
