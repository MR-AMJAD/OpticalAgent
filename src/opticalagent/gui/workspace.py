"""Projects of the application: one JSON file per project with the inputs of every page and their provenance.

Results are never stored as if they were inputs: a project holds inputs only, and every page recalculates from them.  The
optional ``redesign`` part holds the original design with its requirements and, beside it, the design the user accepted; the optional
``selection`` part holds the request of the component selection; the optional ``coupled`` part holds the request of the coupled design and the
design the user chose.  Finished coupled results lie in the folder ``results`` and are only used while their input is unchanged.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from .. import __version__
from opticalagent_core.digest import digest, pretty_json
from opticalagent_core.provenance import Status, check_status
from .coupled import DEMONSTRATION, read
from .coupled import check_block as check_coupled
from .modules import MODULES, SYSTEM_PRESETS, ViewError, resolve
from .redesign import check_block
from .selection import check_block as check_selection

SCHEMA = "opticalagent.workspace/1"
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
INPUT_STATUSES = tuple(s.value for s in (Status.SYNTHETIC_REFERENCE, Status.ASSUMPTION, Status.REQUIREMENT,
                                         Status.CATALOG_REFERENCE, Status.MEASURED))
TEMPLATES = {
    "Beam expander, 1030 nm": {},
    "Three-photon microscope, 1700 nm": {
        "psf": {"wavelength_nm": 1700.0, "NA": 0.95, "fill": 0.9},
        "microscope": {"wavelength_nm": 1700.0, "objective_NA": 0.95, "objective_magnification": 25.0,
                       "beam_diameter_galvo_mm": 5.0, "scan_lens_f_mm": 75.0, "tube_lens_f_mm": 225.0,
                       "scan_half_angle_deg": 4.0, "min_fov_um": 300.0, "scan_lens_ca_mm": 22.0, "tube_lens_ca_mm": 45.0},
        "tolerance": {"min_transmission_pct": 86.0, "max_walk_pct": 8.2, "min_fov_um": 380.0}},
    "Camera triplet, visible": {"system": SYSTEM_PRESETS["Synthetic camera triplet, 50 mm f/5"],
                                "psf": {"wavelength_nm": 587.6, "NA": 0.1, "n_medium": 1.0, "illumination": "uniform"}},
    "Coupled 4x beam expander, 1064 nm": {},
}
COUPLED = {"Coupled 4x beam expander, 1064 nm": DEMONSTRATION}       # templates that start with a request for the coupled design


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _digest(p: dict) -> str:
    keys = ("schema", "name", "modules", "status", "comparison", "notes") + tuple(k for k in ("redesign", "selection", "coupled") if p.get(k))
    return digest({k: p[k] for k in keys})                 # projects without these parts keep their earlier digest


def check(p: dict) -> dict:
    """Validated copy of a project; raises ViewError for any unknown module, input or status."""
    if not isinstance(p, dict) or p.get("schema") != SCHEMA:
        raise ViewError(f"not an application project (schema must be {SCHEMA})")
    name = str(p.get("name", "")).strip()[:120]
    if not name:
        raise ViewError("the project needs a name", {"name": "required"})
    mods = p.get("modules", {})
    unknown = set(mods) - set(MODULES)
    if unknown:
        raise ViewError(f"unknown modules {sorted(unknown)}")
    status = {}
    for k, v in dict(p.get("status", {})).items():
        try:
            check_status(v)
        except ValueError as e:
            raise ViewError(str(e)) from e
        if v not in INPUT_STATUSES:
            raise ViewError(f"{k}: an input cannot have the status {v!r}")
        if k.split(".")[0] not in MODULES:
            raise ViewError(f"status for an unknown input {k!r}")
        status[str(k)[:120]] = v
    out = {"schema": SCHEMA, "package_version": __version__, "name": name, "created": str(p.get("created") or _now()),
           "modified": str(p.get("modified") or _now()), "notes": str(p.get("notes", ""))[:20000], "status": status,
           "modules": {m: resolve(MODULES[m], mods.get(m, {})) for m in MODULES},
           "comparison": [{"name": str(c.get("name", ""))[:80], "inputs": resolve(MODULES["microscope"], c.get("inputs", {}))}
                          for c in list(p.get("comparison", []))[:6]], "redesign": check_block(p.get("redesign")),
           "selection": check_selection(p.get("selection")), "coupled": check_coupled(p.get("coupled"))}
    out["digest"] = _digest(out)
    return out


class Workspace:
    def __init__(self, root: Path):
        self.lock = threading.RLock()                       # Windows refuses to replace a project file that another request is reading
        self.root = Path(root).resolve()
        self.projects, self.reports, self.designs, self.redesigns, self.coupled, self.results = (
            self.root / n for n in ("projects", "reports", "designs", "redesigns", "coupled", "results"))
        for d in (self.projects, self.reports, self.designs, self.redesigns, self.coupled, self.results):
            d.mkdir(parents=True, exist_ok=True)

    def path(self, pid: str) -> Path:
        if not ID.match(pid or ""):
            raise KeyError(pid)
        return self.projects / f"{pid}.json"

    def _new_id(self, name: str) -> str:
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "project"
        pid, k = base, 1
        while self.path(pid).exists():
            k += 1
            pid = f"{base}-{k}"
        return pid

    def _read(self, f: Path) -> str:
        with self.lock:
            return f.read_text(encoding="utf-8")

    def list(self) -> list[dict]:
        out = []
        for f in self.projects.glob("*.json"):
            try:
                p = json.loads(self._read(f))
                out.append({"id": f.stem, "name": p["name"], "modified": p["modified"],
                            "wavelength_nm": p["modules"]["beam"]["wavelength_nm"],
                            "measured_inputs": sum(v == "measured" for v in p["status"].values()),
                            "edited": _digest(p) != p.get("digest")})
            except (ValueError, KeyError, TypeError):
                out.append({"id": f.stem, "name": f.stem, "modified": "", "error": "unreadable file"})
        return sorted(out, key=lambda r: r["modified"], reverse=True)

    def load(self, pid: str) -> dict:
        f = self.path(pid)
        if not f.is_file():
            raise KeyError(pid)
        raw = json.loads(self._read(f))
        p = check(raw)
        p["changed_outside"] = raw.get("digest") != p["digest"]
        return p

    def save(self, pid: str, p: dict) -> dict:
        q = check({**p, "modified": _now()})
        tmp = self.path(pid).with_suffix(".tmp")
        with self.lock:
            try:
                tmp.write_text(pretty_json(q), encoding="utf-8", newline="\n")
                tmp.replace(self.path(pid))
            except OSError:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
        return q

    def create(self, name: str, template: str | None = None) -> str:
        if template is not None and template not in TEMPLATES:
            raise ViewError(f"unknown template {template!r}")
        p = {"schema": SCHEMA, "name": name, "modules": TEMPLATES.get(template, {})}
        if template in COUPLED:
            p["coupled"] = {"text": COUPLED[template], "values": read(COUPLED[template])["values"], "selected": None}
        check(p)
        with self.lock:
            pid = self._new_id(name)
            self.save(pid, p)
        return pid

    def add(self, p: dict, name: str | None = None) -> str:
        q = check({**p, **({"name": name} if name else {}), "created": _now()})
        with self.lock:
            pid = self._new_id(q["name"])
            self.save(pid, q)
        return pid

    def seed(self) -> None:
        if not any(self.projects.glob("*.json")):
            for t in reversed(TEMPLATES):
                self.create(t, t)
