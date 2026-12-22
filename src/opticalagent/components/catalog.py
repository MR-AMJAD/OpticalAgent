"""Catalogue files ``opticalagent.catalog/1`` and the merged catalogue used by calculations.

One file holds one class of components, so synthetic, verified and user-entered records are never mixed in a file, and every
id starts with its class.  A digest detects edits after saving.  ``export_public`` refuses records whose redistribution is not
expressly permitted.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .optics import coating_at
from .schema import CLASSES, LENSES, component_id, complete, validate_component, value

SCHEMA = "opticalagent.catalog/1"
REDISTRIBUTION = {"permitted": "may be passed on", "local_only": "for local use, must not be passed on",
                  "unknown": "rights not clear, treated as local_only"}
SYNTHETIC_FILE = Path(__file__).resolve().parent / "data" / "synthetic.json"


class CatalogError(ValueError):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("; ".join(self.problems))


def digest(data: dict) -> str:
    body = {k: v for k, v in data.items() if k != "content_sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, allow_nan=False).encode()).hexdigest()


def check(data) -> tuple[list[str], list[str]]:
    """(errors, warnings) of a complete catalogue file."""
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return [f"schema must be {SCHEMA}"], []
    errs, warn = [], []
    extra = set(data) - {"schema", "name", "record_class", "redistribution", "manufacturers", "components", "content_sha256"}
    if extra:
        errs.append(f"unknown entries {sorted(extra)}")
    cls, red, makers = data.get("record_class"), data.get("redistribution"), data.get("manufacturers", {})
    if not isinstance(cls, str) or cls not in CLASSES:
        errs.append(f"record_class must be one of {', '.join(CLASSES)}")
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        errs.append("name is missing")
    if not isinstance(red, dict) or red.get("status") not in tuple(REDISTRIBUTION) or not str(red.get("basis") or "").strip():
        errs.append("redistribution needs a status (permitted, local_only, unknown) and its basis")
    if not isinstance(makers, dict) or not all(isinstance(h, list) and all(isinstance(x, str) and "." in x for x in h) for h in makers.values()):
        errs.append("manufacturers must list the web hosts of each manufacturer")
        makers = {}
    if not isinstance(data.get("components"), list):
        errs.append("components must be a list")
    if errs:
        return errs, warn
    seen = set()
    for i, c in enumerate(data["components"]):
        name = f"{c.get('manufacturer')} {c.get('part_number')}" if isinstance(c, dict) else f"component {i + 1}"
        maker = c.get("manufacturer") if isinstance(c, dict) else None
        e, w = validate_component(c, makers.get(maker, ()) if isinstance(maker, str) else ())
        if not e:
            if c["record_class"] != cls:
                e = [f"class {c['record_class']} in a file of class {cls}"]
            elif component_id(c).casefold() in seen:
                e = ["listed twice"]
            seen.add(component_id(c).casefold())
        errs += [f"{name}: {x}" for x in e]
        warn += [f"{name}: {x}" for x in w]
    return errs, warn


def load_file(path) -> dict:
    """A checked catalogue file with every field present.  Raises CatalogError with all problems found."""
    def no_constant(x):
        raise CatalogError(f"{x} is not a number")

    def unique(pairs):
        d = dict(pairs)
        if len(d) != len(pairs):
            raise CatalogError("an entry is written twice in the same object")
        return d
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_constant=no_constant, object_pairs_hook=unique)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise CatalogError(f"{Path(path).name} is not readable JSON: {exc}") from exc
    errs, _ = check(data)
    if not errs and data.get("content_sha256") != digest(data):
        errs = ["the content does not match its digest: edited after saving, or never sealed"]
    if errs:
        raise CatalogError(errs)
    return {**data, "components": [complete(c) for c in data["components"]]}


def save_file(path, name: str, record_class: str, components, redistribution: dict, manufacturers=None) -> dict:
    """Check, seal and write a catalogue file."""
    data = {"schema": SCHEMA, "name": name, "record_class": record_class, "redistribution": redistribution,
            "manufacturers": manufacturers or {}, "components": [complete(c) if isinstance(c, dict) else c for c in components]}
    errs, _ = check(data)
    if errs:
        raise CatalogError(errs)
    data["content_sha256"] = digest(data)
    Path(path).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return data


class Catalog:
    """Several catalogue files together.  Components keep their class and the redistribution state of their file."""

    def __init__(self, files=()):
        self.files, self._items = [], {}
        for f in files:
            self.add(f)

    @classmethod
    def load(cls, paths=(), include_synthetic: bool = True) -> "Catalog":
        return cls([*([load_file(SYNTHETIC_FILE)] if include_synthetic else []), *map(load_file, paths)])

    def add(self, data: dict) -> None:
        new = {component_id(c): c for c in data["components"]}
        twice = sorted(set(new) & set(self._items))
        if twice:
            raise CatalogError(f"{i} is already in the catalogue" for i in twice)
        merged = {**self._items, **new}
        lost = [f"{i}: {n} refers to {value(c, n)}, which is not loaded or not of the right kind" for i, c in new.items()
                if c["kind"] == "beam_expander_pair" for n in ("lens_1", "lens_2", "tube")
                if value(c, n) and (value(c, n) not in merged or
                                    merged[value(c, n)]["kind"] not in (("mounting_tube",) if n == "tube" else LENSES))]
        if lost:
            raise CatalogError(lost)
        self._items = merged
        self.files.append({k: data[k] for k in ("name", "record_class", "redistribution", "content_sha256")} | {"ids": list(new)})

    def __len__(self):
        return len(self._items)

    def get(self, cid: str) -> dict:
        if cid not in self._items:
            raise KeyError(f"{cid} is not in the catalogue")
        return self._items[cid]

    def select(self, kinds=None, classes=None, manufacturer=None, efl_range_mm=None, min_clear_aperture_mm=None,
               coated_for_nm=None) -> dict:
        """{'match', 'unknown', 'rejected'}: lists of {'id', 'reasons'}, sorted by id.

        ``kinds``, ``classes`` and ``manufacturer`` restrict what is looked at.  The other conditions are tested: a record that
        lacks the data goes to 'unknown', never to 'match' and never silently away."""
        kinds, out = set(kinds or LENSES), {"match": [], "unknown": [], "rejected": []}
        for cid, c in sorted(self._items.items()):
            if c["kind"] not in kinds or (classes and c["record_class"] not in classes) or (manufacturer and c["manufacturer"] != manufacturer):
                continue
            bad, open_ = [], []
            for cond, name, ok in ((efl_range_mm, "efl_mm", lambda v: efl_range_mm[0] <= v <= efl_range_mm[1]),
                                   (min_clear_aperture_mm, "clear_aperture_mm", lambda v: v >= min_clear_aperture_mm)):
                if cond is not None:
                    v = value(c, name)
                    if v is None:
                        open_.append(f"{name} not known")
                    elif not ok(v):
                        bad.append(f"{name} {v:g} outside the request")
            if coated_for_nm is not None:
                s = coating_at(c, coated_for_nm)
                if s["state"] == "unknown":
                    open_.append(s["reason"])
                elif s["state"] in ("out_of_range", "uncoated"):
                    bad.append(s["reason"])
            out["rejected" if bad else "unknown" if open_ else "match"].append({"id": cid, "reasons": bad + open_})
        return out

    def may_redistribute(self, cid: str) -> bool:
        self.get(cid)
        return all(f["redistribution"]["status"] == "permitted" for f in self.files if cid in f["ids"])

    def export_public(self, ids) -> list[dict]:
        """Records that may be passed on; raises CatalogError when one of ``ids`` may not."""
        ids = list(ids)
        stop = [f"{i}: redistribution is not permitted" for i in ids if not self.may_redistribute(i)]
        if stop:
            raise CatalogError(stop)
        return [self.get(i) for i in ids]

    def source_table(self, classes=("manufacturer_verified",)) -> list[dict]:
        """One row per component: sources with retrieval dates, and which fields are verified, derived or empty."""
        rows = []
        for cid, c in sorted(self._items.items()):
            if c["record_class"] in classes:
                by = {}
                for n, f in c["fields"].items():
                    by.setdefault(f["status"], []).append(n)
                rows.append({"id": cid, "manufacturer": c["manufacturer"], "part_number": c["part_number"], "kind": c["kind"],
                             "sources": [{"url": s.get("url"), "retrieved": s["retrieved"]} for s in c["provenance"].get("sources", {}).values()],
                             "fields": by, "may_redistribute": self.may_redistribute(cid)})
        return rows


def synthetic() -> Catalog:
    return Catalog.load()
