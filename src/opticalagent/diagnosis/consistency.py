"""Consistency of a specification, tested before any physical cause is considered.

Every proven limit (``limits``) is reduced to a smallest set of requirements that still conflict, and is given a scope:

  requirements  the conflict remains when every fixed part and every stated range is released
  ranges        it follows from the requirements together with the stated ranges or lists of parts
  fixed_parts   it disappears when the fixed parts are released: the parts block a solution, not the specification

The first two are contradictory specifications.  The third is no statement about the requirements, so the physical diagnosis
goes on as usual.  No engine evaluation is used.
"""
from __future__ import annotations

from .limits import analytic_limits

GIVEN = ("wavelength_nm", "objective_NA", "objective_magnification", "tube_reference_mm", "n_medium", "waist_to_lens_mm",
         "max_defocus_waves", "max_pointing_mrad")        # they define the task and are never released
REMOVALS = 4                                              # ways to resolve a conflict that are followed up


def _wide(name):
    if name == "focus_adjusted":
        return {"values": [False, True]}
    if name in ("f_mm", "f1_mm", "f2_mm", "scan_lens_f_mm", "tube_lens_f_mm"):
        return {"min": -1e5, "max": 1e5}
    return {"min": 1e-6, "max": 89.9 if name.endswith("_deg") else 1e6}


def _fires(case, law, release=(), without=()):
    c = case | {"adjustable": case["adjustable"] | {k: _wide(k) for k in release},
                "requirements": [q for q in case["requirements"] if q["id"] not in without]}
    return any(x["law"] == law for x in analytic_limits(c))


def _needed(case, law, names):
    """The parameters whose release alone removes the finding, or all of them if only their combination does."""
    return [k for k in names if not _fires(case, law, (k,))] or list(names)


def check(case: dict) -> list[dict]:
    """The proven limits of a canonical ``case``, each with ``scope``, ``core`` and ``depends_on``."""
    free = [k for k in case["design"] if k not in GIVEN]
    fixed = [k for k in free if k not in case["adjustable"]]
    out = []
    for x in analytic_limits(case):
        dropped = []
        for rid in x["requirements"]:                     # deletion in a fixed order gives one irreducible set
            if _fires(case, x["law"], without=dropped + [rid]):
                dropped.append(rid)
        core = [r for r in x["requirements"] if r not in dropped] or list(x["requirements"])
        if fixed and not _fires(case, x["law"], fixed):
            scope, names = "fixed_parts", _needed(case, x["law"], fixed)
        elif not _fires(case, x["law"], free):
            scope, names = "ranges", _needed(case, x["law"], [k for k in free if k in case["adjustable"]])
        else:
            scope, names = "requirements", []
        out.append(x | {"scope": scope, "core": core, "depends_on": names})
    return out


def removals(case: dict, conflicts: list) -> list[tuple]:
    """Smallest sets of requirements whose removal leaves no proven contradiction, at most ``REMOVALS`` of them."""
    ids, out = sorted({i for x in conflicts for i in x["requirements"]}, key=[q["id"] for q in case["requirements"]].index), []
    laws = {x["law"] for x in conflicts}
    groups = [()]
    for _ in range(min(3, len(ids))):
        groups = [g + (i,) for g in groups for i in ids if not g or ids.index(i) > ids.index(g[-1])]
        for group in groups:
            if len(out) < REMOVALS and not any(set(g) <= set(group) for g in out) \
                    and not any(_fires(case, law, without=group) for law in sorted(laws)):
                out.append(group)
        if len(out) >= REMOVALS:
            break
    return out
