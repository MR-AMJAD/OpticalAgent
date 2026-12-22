"""``python -m opticalagent.components``: list, show, sources, pair, fit, validate, import, template."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .catalog import Catalog, CatalogError, check, load_file, save_file
from .importers import import_csv, template
from .mounting import check_lens
from .pairs import lens_pair
from .optics import missing_for
from .schema import CLASSES, KINDS, LENSES, value


def _show(c: dict) -> str:
    lines = [f"{c['manufacturer']} {c['part_number']}: {KINDS[c['kind']]} [{CLASSES[c['record_class']]}]"]
    for n, f in c["fields"].items():
        v = "-" if f["value"] is None else json.dumps(f["value"], ensure_ascii=False)
        lines.append(f"  {n:30} {v:32} {f['status']}{' (' + f['bound'].replace('_', ' ') + ')' if f.get('bound') else ''}")
    lines += [f"  source: {s.get('url')} (retrieved {s['retrieved']})" for s in c["provenance"].get("sources", {}).values()]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opticalagent.components", description="Optical component catalogue.")
    ap.add_argument("--catalog", type=Path, action="append", default=[], help="additional catalogue file; can be repeated")
    ap.add_argument("--no-synthetic", action="store_true", help="leave out the built-in synthetic components")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list")
    p.add_argument("--kind", choices=KINDS)
    p.add_argument("--class", dest="cls", choices=CLASSES)
    sub.add_parser("show").add_argument("id")
    sub.add_parser("sources")
    p = sub.add_parser("pair")
    p.add_argument("lens_1")
    p.add_argument("lens_2")
    p.add_argument("--wavelength-nm", type=float, required=True)
    p = sub.add_parser("fit")
    p.add_argument("lens")
    p.add_argument("tube")
    sub.add_parser("validate").add_argument("file", type=Path)
    p = sub.add_parser("import", help="CSV table to a catalogue file of user-entered components")
    p.add_argument("csv", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--name", default="User components")
    sub.add_parser("template").add_argument("kind", nargs="?", choices=KINDS)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "template":
            print(template(a.kind), end="")
        elif a.cmd == "validate":
            data = load_file(a.file)
            for w in check(data)[1]:
                print(f"warning: {w}")
            print(f"{a.file.name}: {len(data['components'])} components, {CLASSES[data['record_class']]}, "
                  f"redistribution {data['redistribution']['status']}")
        elif a.cmd == "import":
            if a.out.exists():
                raise CatalogError(f"{a.out.name} exists already")
            d = save_file(a.out, a.name, "user_entered", import_csv(a.csv.read_text(encoding="utf-8")),
                          {"status": "unknown", "basis": "entered by the user"})
            print(f"{len(d['components'])} user-entered components written to {a.out.name}")
            for w in check(d)[1]:
                print(f"warning: {w}")
            for c in d["components"]:
                lack = [x["field"] for k in ("beam_expander", "spacing", "wavelength_shift") for x in missing_for(c, k)] if c["kind"] in LENSES else []
                if lack:
                    print(f"{c['part_number']}: still unknown and needed for a beam expander: {', '.join(lack)}")
        else:
            cat = Catalog.load(a.catalog, include_synthetic=not a.no_synthetic)
            if a.cmd == "list":
                for f in cat.files:
                    for cid in f["ids"]:
                        c = cat.get(cid)
                        if a.kind in (None, c["kind"]) and a.cls in (None, c["record_class"]):
                            size = value(c, "efl_mm") if "efl_mm" in c["fields"] else value(c, "length_mm")
                            unit = "f" if "efl_mm" in c["fields"] else "L"
                            print(f"{cid:34} {KINDS[c['kind']]:26} {'' if size is None else f'{unit} = {size:g} mm':16} {CLASSES[c['record_class']]}")
            elif a.cmd == "show":
                print(_show(cat.get(a.id)))
            elif a.cmd == "sources":
                print(json.dumps(cat.source_table(), indent=1))
            elif a.cmd == "pair":
                print(json.dumps(lens_pair(cat.get(a.lens_1), cat.get(a.lens_2), a.wavelength_nm), indent=1))
            else:
                print(json.dumps(check_lens(cat.get(a.lens), cat.get(a.tube)), indent=1))
    except (OSError, UnicodeDecodeError, CatalogError, KeyError, ValueError) as exc:
        for m in getattr(exc, "problems", [exc.args[0] if isinstance(exc, KeyError) else str(exc)]):
            print(f"error: {m}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
