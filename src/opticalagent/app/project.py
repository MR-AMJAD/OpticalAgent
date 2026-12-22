"""Project model: requirements, assumptions and results with explicit provenance; JSON save/load with a digest."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .. import __version__
from opticalagent_core.digest import digest, pretty_json
from opticalagent_core.provenance import Status, check_status

SCHEMA = "opticalagent.project/1"


@dataclass
class Item:
    name: str
    value: object
    unit: str = ""
    status: str = Status.ASSUMPTION.value
    source: str = ""

    def __post_init__(self):
        check_status(self.status)


@dataclass
class Project:
    name: str
    engine: str
    items: list[Item] = field(default_factory=list)
    results: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def inputs(self) -> dict:
        return {i.name: i.value for i in self.items}

    def by_status(self, status: str) -> list[Item]:
        return [i for i in self.items if i.status == status]

    def to_dict(self) -> dict:
        body = {"schema": SCHEMA, "package_version": __version__, "name": self.name, "engine": self.engine,
                "items": [asdict(i) for i in self.items], "results": self.results, "notes": self.notes}
        body["digest"] = digest({k: v for k, v in body.items() if k != "package_version"})
        return body

    def save(self, path: Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(pretty_json(self.to_dict()), encoding="utf-8", newline="\n")
        return path

    @staticmethod
    def load(path: Path) -> "Project":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        problems = validate(d)
        if problems:
            raise ValueError("; ".join(problems))
        return Project(d["name"], d["engine"], [Item(**i) for i in d["items"]], d.get("results", {}),
                       d.get("notes", []))


def validate(d: dict) -> list[str]:
    p = []
    if d.get("schema") != SCHEMA:
        p.append(f"schema must be {SCHEMA}")
    for k in ("name", "engine", "items"):
        if k not in d:
            p.append(f"missing {k}")
    for i in d.get("items", []):
        try:
            check_status(i.get("status", ""))
        except ValueError as e:
            p.append(str(e))
    if "digest" in d:
        body = {k: v for k, v in d.items() if k not in ("digest", "package_version")}
        if digest(body) != d["digest"]:
            p.append("digest mismatch (file edited after saving)")
    return p
