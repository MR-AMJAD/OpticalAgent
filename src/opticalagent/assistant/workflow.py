"""Design session state machine: interpret -> edit -> confirm -> execute -> report -> save / replay.

States (``DesignSession.state``):

  refused             the request asks to run code, shell commands or commercial applications; nothing is run
  unsupported         no supported task, or a requested feature/method is not supported
  needs_input         required inputs are missing or the request is ambiguous; questions are listed
  infeasible_request  the stated requirements are impossible before any optimisation (for example NA above the
                      immersion index); reported, never repaired
  needs_confirmation  complete specification; the user must confirm its digest before anything is computed
  confirmed           confirmed and unchanged since confirmation
  completed           tools ran; ``result['status']`` tells whether every requirement was met

Every user action is appended to ``events``; ``replay`` rebuilds a saved session from the original text and the
recorded user actions and checks that the result digest is identical.
"""
from __future__ import annotations

import json
import math
import platform
import sys
from pathlib import Path

from .. import __version__
from ..app.project import Item, Project
from ..app.registry import Registry, default_registry
from opticalagent_core.digest import digest, file_sha256, pretty_json
from opticalagent_core.provenance import Status
from opticalagent_core.units import UnitError, convert, parse_quantity
from . import extract as ex
from .numerics import LENGTH, scale
from .provider import DeterministicProvider, spec_from_proposal
from .report import render_html, render_markdown
from .spec import ASM, MEAS, REQ, TASKS, DesignSpec, SpecItem
from .tools import BudgetError, run_tool

DEFAULT_BUDGET = 10000
SESSION_SCHEMA = "opticalagent.design_session/1"


class WorkflowError(RuntimeError):
    pass


class DesignSession:
    def __init__(self, text: str, spec: DesignSpec, budget: int = DEFAULT_BUDGET, provider: str = "deterministic"):
        self.text, self.spec, self.budget, self.provider = text, spec, int(budget), provider
        self.events: list[dict] = [{"event": "interpreted", "provider": provider, "spec_digest": spec.digest()}]
        self.confirmed_digest: str | None = None
        self.result: dict | None = None
        self.error: str | None = None

    # -------------------------------------------------------------- state
    @property
    def state(self) -> str:
        s = self.spec
        if s.refused:
            return "refused"
        if s.unsupported:
            return "unsupported"
        if s.task is None or s.missing or s.ambiguities:
            return "needs_input"
        if s.infeasible:
            return "infeasible_request"
        if self.result is not None:
            return "completed"
        if self.confirmed_digest == s.digest():
            return "confirmed"
        return "needs_confirmation"

    def questions(self) -> list[str]:
        q = [m["question"] + (f" (offered default: {m['offered_default']} {m['unit']})".rstrip()
                              if m["offered_default"] is not None else "") for m in self.spec.missing]
        return q + list(self.spec.ambiguities)

    def _field(self, name: str):
        if not self.spec.task:
            raise WorkflowError("choose a task first")
        return TASKS[self.spec.task].field(name)

    def _clear_ambiguities(self, name: str, title: str) -> None:
        self.spec.ambiguities = [a for a in self.spec.ambiguities if title not in a and name not in a]

    def _touch(self, event: dict) -> None:
        self.result, self.error = None, None
        ex.complete(self.spec)
        event["spec_digest"] = self.spec.digest()
        self.events.append(event)

    # -------------------------------------------------------------- user actions
    def choose_task(self, task: str) -> "DesignSession":
        """Resolve an ambiguous or unrecognised task; the request text is re-read for that task."""
        if task not in TASKS:
            raise WorkflowError(f"unknown task {task!r}; tasks: {sorted(TASKS)}")
        self.spec = ex.extract(self.text, task)
        self._touch({"event": "choose_task", "task": task})
        return self

    def provide(self, name: str, value, unit: str | None = None, measured: bool = False) -> "DesignSession":
        """The user states a requirement (or a measured value).  Units are converted explicitly."""
        f = self._field(name)
        v = _convert(value, unit, f.unit, f.kind)
        old = self.spec.items.get(name)
        self.spec.items[name] = SpecItem(name, v, f.unit, MEAS if measured else REQ, "user input",
                                         "" if unit in (None, f.unit) else f"converted from {value} {unit}")
        self.spec.convention_dependent.pop(name, None)
        self._clear_ambiguities(name, f.title)
        self._touch({"event": "provide", "field": name, "value": value, "unit": unit, "measured": measured,
                     "previous": None if old is None else old.value})
        return self

    def edit_assumption(self, name: str, value, unit: str | None = None) -> "DesignSession":
        f = self._field(name)
        old = self.spec.items.get(name)
        if old is not None and old.status in (REQ, MEAS):
            raise WorkflowError(f"{name} is a user {old.status}; change it with provide(), not as an assumption")
        v = _convert(value, unit, f.unit, f.kind)
        self.spec.items[name] = SpecItem(name, v, f.unit, ASM, "user-edited assumption")
        self._touch({"event": "edit_assumption", "field": name, "value": value, "unit": unit,
                     "previous": None if old is None else old.value})
        return self

    def accept_defaults(self, names: list[str] | None = None) -> "DesignSession":
        """Accept offered defaults for missing inputs; they are recorded as assumptions, never as requirements."""
        acc = []
        for m in list(self.spec.missing):
            if (names is None or m["field"] in names) and m["offered_default"] is not None:
                self.spec.items[m["field"]] = SpecItem(m["field"], m["offered_default"], m["unit"], ASM,
                                                       "offered default accepted by the user")
                acc.append(m["field"])
        self._touch({"event": "accept_defaults", "fields": acc})
        return self

    def set_budget(self, budget: int) -> "DesignSession":
        self.budget = int(budget)
        self.result, self.error = None, None
        self.events.append({"event": "set_budget", "budget": self.budget})
        return self

    def confirm(self, spec_digest: str | None = None) -> "DesignSession":
        st = self.state
        if st not in ("needs_confirmation", "confirmed"):
            raise WorkflowError(f"cannot confirm in state {st}: " + "; ".join(self.questions() + self.spec.infeasible
                                                                             + self.spec.unsupported
                                                                             + self.spec.refused))
        d = self.spec.digest()
        if spec_digest is not None and spec_digest != d:
            raise WorkflowError("the specification changed since it was shown; review it again before confirming")
        self.confirmed_digest = d
        self.events.append({"event": "confirm", "spec_digest": d})
        return self

    # -------------------------------------------------------------- execution
    def execute(self, reg: Registry | None = None) -> dict:
        if self.state != "confirmed":
            raise WorkflowError(f"execute needs a confirmed specification (state is {self.state})")
        reg = reg or default_registry(load_extensions=False)
        values = self.spec.values()
        before = digest(values)
        try:
            res = run_tool(self.spec.task, values, self.budget, reg)
        except BudgetError as exc:
            self.error = str(exc)
            self.events.append({"event": "budget_refused", "detail": str(exc)})
            raise
        if digest(self.spec.values()) != before:      # tools must never alter the specification
            raise WorkflowError("internal error: a tool modified the specification")
        res["spec_digest"] = self.spec.digest()
        res["result_digest"] = digest({k: v for k, v in res.items() if k != "result_digest"})
        self.result = res
        self.events.append({"event": "executed", "status": res["status"], "result_digest": res["result_digest"]})
        return res

    # -------------------------------------------------------------- outputs
    def summary(self) -> dict:
        s = self.spec
        out = {"state": self.state, "task": s.task, "task_title": TASKS[s.task].title if s.task else None,
               "spec_digest": s.digest(), "questions": self.questions(), "unsupported": s.unsupported,
               "refused": s.refused, "infeasible": s.infeasible, "conversions": s.conversions,
               "requirements": {i.name: [i.value, i.unit] for i in s.by_status(REQ)},
               "measured": {i.name: [i.value, i.unit] for i in s.by_status(MEAS)},
               "assumptions": {i.name: [i.value, i.unit] for i in s.by_status(ASM)}}
        if s.task:
            out["engines"] = list(TASKS[s.task].engines)
        if self.result is not None:
            out["result_status"] = self.result["status"]
            out["calculated"] = self.result["calculated"]
            out["verification_pass"] = self.result["verification"]["pass"]
        if self.error:
            out["error"] = self.error
        return out

    def report_markdown(self) -> str:
        return render_markdown(self)

    def report_html(self) -> str:
        return render_html(self)

    def to_dict(self) -> dict:
        return {"schema": SESSION_SCHEMA, "package_version": __version__, "text": self.text,
                "provider": self.provider, "budget": self.budget, "state": self.state, "spec": self.spec.to_dict(),
                "events": self.events, "result": self.result, "error": self.error,
                "environment": {"python": sys.version.split()[0], "platform": platform.system()}}

    def project(self) -> Project:
        s = self.spec
        items = [Item(i.name, i.value, i.unit, i.status, i.source) for i in s.items.values()]
        if self.result:
            items += [Item(k, v[0], v[1], Status.CALCULATED.value, f"engine {self.result['engine']}")
                      for k, v in self.result["calculated"].items()]
        notes = [f"request: {self.text}"] + [f"conversion: {c}" for c in s.conversions]
        notes += ["commercial verification: not performed (no commercial application was launched)"]
        return Project(f"design_{s.task}", self.result["engine"] if self.result else (s.task or "none"), items,
                       {"status": self.result["status"], "result_digest": self.result["result_digest"]}
                       if self.result else {}, notes)

    def save(self, folder: Path) -> Path:
        folder = Path(folder)
        if folder.exists() and any(folder.iterdir()):
            raise WorkflowError(f"refusing to overwrite non-empty folder {folder}")
        folder.mkdir(parents=True, exist_ok=True)
        w = lambda n, t: (folder / n).write_text(t, encoding="utf-8", newline="\n")  # noqa: E731
        w("session.json", pretty_json(self.to_dict()))
        self.project().save(folder / "project.json")
        w("report.md", self.report_markdown())
        w("report.html", self.report_html())
        man = {"schema": "opticalagent.design_manifest/1", "package_version": __version__,
               "spec_digest": self.spec.digest(), "result_digest": (self.result or {}).get("result_digest"),
               "files": {p.name: file_sha256(p) for p in sorted(folder.iterdir()) if p.name != "manifest.json"}}
        w("manifest.json", pretty_json(man))
        return folder


def _convert(value, unit, to_unit, kind):
    """Convert a user-supplied value to the canonical unit; numeric text goes through the strict quantity parser."""
    if kind in ("choice", "choices"):
        return list(value) if isinstance(value, tuple) else value
    try:
        if isinstance(value, str):
            value, own = parse_quantity(value)
            if own and unit not in (None, own):
                raise UnitError(f"two different units given: {own!r} and {unit!r}")
            unit = own or unit
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise UnitError(f"{value!r} is not a number")
        if unit in (None, to_unit):
            return value
        if to_unit in LENGTH and unit in LENGTH and math.isfinite(value):
            v = scale(value, unit, to_unit)
        else:
            v = convert(value, unit, to_unit)
        if math.isfinite(value) and (not math.isfinite(v) or (v == 0) != (value == 0)):
            raise UnitError(f"{value!r} {unit} is outside the representable range")
        return v
    except (UnitError, OverflowError) as exc:
        raise WorkflowError(f"cannot use {value!r}: {exc}") from exc


def interpret(text: str, provider=None, budget: int = DEFAULT_BUDGET, allow_external: bool = False) -> DesignSession:
    """Read a request.  ``provider`` is optional; external providers need ``allow_external=True``."""
    provider = provider or DeterministicProvider()
    if getattr(provider, "external", True) and not allow_external:
        raise WorkflowError(f"provider {getattr(provider, 'name', provider)!r} is external; pass allow_external=True "
                            "only with explicit authorisation")
    out = provider.propose(text)
    spec = out if isinstance(out, DesignSpec) else spec_from_proposal(text, out)
    ex.complete(spec)
    sess = DesignSession(text, spec, budget, getattr(provider, "name", "custom"))
    if not isinstance(out, DesignSpec):
        sess.events[0]["proposal"] = out
    return sess


# ------------------------------------------------------------------ persistence
def load_project(folder: Path) -> dict:
    folder = Path(folder)
    man = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    bad = [n for n, h in man["files"].items() if file_sha256(folder / n) != h]
    proj = Project.load(folder / "project.json")
    sess = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    return {"files_ok": not bad, "mismatched": bad, "project": proj, "session": sess}


def replay(folder: Path, reg: Registry | None = None) -> dict:
    """Rebuild the session from the saved request text and recorded user actions; compare digests."""
    loaded = load_project(folder)
    s = loaded["session"]
    first = s["events"][0]
    if "proposal" in first:
        from .provider import StaticProposalProvider
        sess = interpret(s["text"], StaticProposalProvider(first["proposal"], s["provider"]), s["budget"])
    else:
        sess = interpret(s["text"], budget=s["budget"])
    for e in s["events"][1:]:
        kind = e["event"]
        if kind == "choose_task":
            sess.choose_task(e["task"])
        elif kind == "provide":
            sess.provide(e["field"], e["value"], e["unit"], e["measured"])
        elif kind == "edit_assumption":
            sess.edit_assumption(e["field"], e["value"], e["unit"])
        elif kind == "accept_defaults":
            sess.accept_defaults(e["fields"])
        elif kind == "set_budget":
            sess.set_budget(e["budget"])
        elif kind == "confirm":
            sess.confirm(e["spec_digest"])
        elif kind == "executed":
            sess.execute(reg)
    res = sess.result or {}
    saved = s.get("result") or {}
    return {"files_ok": loaded["files_ok"],
            "spec_identical": sess.spec.digest() == DesignSpec.from_dict(s["spec"]).digest(),
            "result_identical": res.get("result_digest") == saved.get("result_digest"),
            "state": sess.state, "ok": loaded["files_ok"] and res.get("result_digest") == saved.get("result_digest")}
