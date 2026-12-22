"""Optional specification providers.

The default provider is the deterministic extractor.  A caller may supply another provider (for example one backed by
a language model) that proposes a specification as JSON.  The package ships NO networked provider and makes no
external calls; a provider that declares ``external = True`` is refused unless the caller passes
``allow_external=True`` explicitly.

A proposal is untrusted data.  It may only name a known task and typed fields of that task with numbers or listed
choices.  Unknown keys, unknown fields, code-like strings and non-finite numbers reject the whole proposal.  A value
the proposal labels as a requirement is kept as a requirement only if the deterministic extractor found the same value
in the user's text; otherwise it is downgraded to an assumption that the user must confirm, so a provider can never
invent a requirement.
"""
from __future__ import annotations

import math
import re
from typing import Protocol

from .extract import NUMERIC_PROBLEM, extract
from .spec import ASM, MEAS, REQ, TASKS, DesignSpec, SpecItem

PROPOSAL_KEYS = {"task", "values"}
VALUE_KEYS = {"value", "unit", "status"}
_CODE = re.compile(r"[`;$|<>{}]|\b(?:import|exec|eval|system|sub\s*process|powershell|bash|cmd)\b", re.I)


class ProposalError(ValueError):
    pass


class SpecProvider(Protocol):
    name: str
    external: bool

    def propose(self, text: str) -> dict | DesignSpec:
        ...


class DeterministicProvider:
    name = "deterministic"
    external = False

    def propose(self, text: str) -> DesignSpec:
        return extract(text)


class StaticProposalProvider:
    """Returns a fixed JSON proposal (offline replay of a recorded proposal, and tests)."""

    external = False

    def __init__(self, proposal: dict, name: str = "static-proposal"):
        self.proposal, self.name = proposal, name

    def propose(self, text: str) -> dict:
        return self.proposal


def validate_proposal(p: dict) -> list[str]:
    errs = []
    if not isinstance(p, dict):
        return ["proposal must be a JSON object"]
    extra = set(p) - PROPOSAL_KEYS
    if extra:
        errs.append(f"unknown proposal keys {sorted(extra)}")
    task = p.get("task")
    if task not in TASKS:
        return errs + [f"unknown task {task!r}"]
    vals = p.get("values", {})
    if not isinstance(vals, dict):
        return errs + ["values must be an object"]
    for name, item in vals.items():
        try:
            f = TASKS[task].field(name)
        except KeyError as exc:
            errs.append(str(exc))
            continue
        if not isinstance(item, dict) or set(item) - VALUE_KEYS or "value" not in item:
            errs.append(f"{name}: expected {{value, unit, status}}")
            continue
        v = item["value"]
        if isinstance(v, str) and _CODE.search(v):
            errs.append(f"{name}: code-like text rejected")
            continue
        if isinstance(v, float) and not math.isfinite(v):
            errs.append(f"{name}: non-finite number")
            continue
        if item.get("unit", f.unit) != f.unit:
            errs.append(f"{name}: unit must be {f.unit!r} (canonical)")
        if item.get("status", REQ) not in (REQ, ASM, MEAS):
            errs.append(f"{name}: status must be requirement, assumption or measured")
        prob = f.check(v)
        if prob:
            errs.append(prob)
    return errs


def spec_from_proposal(text: str, p: dict) -> DesignSpec:
    errs = validate_proposal(p)
    if errs:
        raise ProposalError("; ".join(errs))
    det = extract(text)
    spec = DesignSpec(p["task"], text)
    spec.refused, spec.unsupported = det.refused, det.unsupported
    if det.task is not None and det.task != p["task"]:
        spec.ambiguities.append(f"the provider proposed task {p['task']} but the text reads as {det.task}")
    # a provider may not paper over a number in the request that could not be read
    spec.ambiguities += [a for a in det.ambiguities if a.startswith(NUMERIC_PROBLEM)]
    seen = det.values() if det.task == p["task"] else {}
    for name, item in p.get("values", {}).items():
        st = item.get("status", REQ)
        note = ""
        if st in (REQ, MEAS) and seen.get(name) != item["value"]:
            st, note = ASM, "proposed by the provider but not found in the request text; confirm or edit"
        spec.items[name] = SpecItem(name, item["value"], TASKS[p["task"]].field(name).unit, st,
                                    "provider proposal", note)
    return spec
