"""Import of components from a CSV table.

One row per component.  Columns: kind, manufacturer, part_number, and optionally description, source_url, retrieved and any
field of ``schema.FIELDS``.  Units belong to the column names, so cells hold plain numbers.  Lists use a semicolon; an empty
cell means unknown.  A clear aperture that the source states as a lower limit is written with ">=", for example ">=21.6".  A row that cannot be read exactly is an error; nothing is corrected or guessed.
"""
from __future__ import annotations

import csv
import io
import re

from .catalog import CatalogError
from .schema import DAMAGE, EMPTY, FIELDS, SCHEMA, validate_component

HEAD = ("kind", "manufacturer", "part_number", "description", "source_url", "retrieved")
_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")


def _number(s: str) -> float:
    s = s.strip()
    if not _NUMBER.fullmatch(s):
        raise ValueError(f"{s!r} is not a plain number (no units, no thousands separators, decimal point)")
    return float(s)


def _cell(kind: str, s: str):
    parts = [p.strip() for p in s.split(";")]
    if kind in ("positive", "signed"):
        return _number(s)
    if kind in ("range", "offsets", "numbers"):
        return [_number(p) for p in parts]
    if kind == "radii":
        return [p if p == "plane" else _number(p) for p in parts]
    if kind == "texts":
        return parts
    if kind == "object":
        pairs = [p.split("=", 1) for p in parts]
        if any(len(p) != 2 or p[0].strip() not in DAMAGE for p in pairs):
            raise ValueError("write it as fluence_j_cm2=5; wavelength_nm=1064; pulse_ns=10; rate_hz=10")
        return {k.strip(): _number(v) for k, v in pairs}
    return s.strip()


def import_csv(text: str, record_class: str = "user_entered", hosts=None) -> list[dict]:
    """Components of the table.  Raises CatalogError listing every problem with its line.

    ``record_class`` is user_entered, or manufacturer_verified when the person who made the table read each value on the
    manufacturer's page; then source_url and retrieved are required and the address must be on ``hosts[manufacturer]``."""
    if record_class not in ("user_entered", "manufacturer_verified"):
        raise CatalogError("a table can hold user_entered or manufacturer_verified components")
    status = "user" if record_class == "user_entered" else "verified"
    rows = csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
    errs, out, seen = [], [], {}
    try:
        head = [h.strip() for h in next(rows, [])]
        bad = [h for h in head if h not in HEAD and h not in FIELDS]
        lack = [h for h in HEAD[:3] if h not in head]
        if bad or lack or len(set(head)) != len(head):
            raise CatalogError([*(f"unknown column {h!r}" for h in bad), *(f"column {h} is missing" for h in lack),
                                *(["a column is written twice"] if len(set(head)) != len(head) else [])])
        for row in rows:
            line = rows.line_num
            if not any(x.strip() for x in row):
                continue
            if len(row) != len(head):
                errs.append(f"line {line}: {len(row)} cells instead of {len(head)}")
                continue
            r, fields, wrong = dict(zip(head, row)), {}, []
            url = r.get("source_url", "").strip()
            for n in head:
                s = r[n].strip()
                if n in HEAD or not s:
                    continue
                if s in EMPTY:
                    fields[n] = {"value": None, "status": s}
                    continue
                limit = n == "clear_aperture_mm" and s.startswith(">=")
                try:
                    fields[n] = {"value": _cell(FIELDS[n][0], s[2:] if limit else s), "status": status} | ({"bound": "at_least"} if limit else {}) | ({"source": "page"} if status == "verified" else {})
                except ValueError as exc:
                    wrong.append(f"{n}: {exc}")
            c = {"schema": SCHEMA, "record_class": record_class, "kind": r["kind"].strip(), "manufacturer": r["manufacturer"].strip(),
                 "part_number": r["part_number"].strip(), "description": r.get("description", "").strip(), "fields": fields,
                 "provenance": {"confidence": "user_statement" if status == "user" else "manufacturer_page",
                                "sources": {"page": {"url": url, "retrieved": r.get("retrieved", "").strip()}} if url else {}}}
            wrong = wrong or validate_component(c, (hosts or {}).get(c["manufacturer"], ()))[0]
            key = (c["manufacturer"].casefold(), c["part_number"].casefold())
            if key in seen:
                wrong.append(f"same component as line {seen[key]}")
            seen[key] = line
            errs += [f"line {line}: {w}" for w in wrong]
            out.append(c)
    except csv.Error as exc:
        errs.append(f"line {rows.line_num}: {exc}")
    if errs:
        raise CatalogError(errs)
    if not out:
        raise CatalogError("the table holds no component")
    return out


def template(kind: str | None = None) -> str:
    """Header line of an empty table, for one kind or for all."""
    return ",".join([*HEAD, *(n for n, d in FIELDS.items() if kind is None or kind in d[2])]) + "\n"
