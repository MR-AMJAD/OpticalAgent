"""Command line: ``python -m opticalagent.coupled <examples|show|evaluate|schema>``."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from opticalagent_core.digest import pretty_json

from ..components import Catalog
from . import ConfigError, evaluate, example, examples, json_schema
from .diagram import svg

SIGN = {"pass": "ok", "fail": "FAIL", "unknown": "unknown", "not_requested": "-"}


def summary(r: dict) -> str:
    out = [f"{r['name']}: {r['status']}"]
    for c in r["checks"]:
        v = "" if c["value"] is None else f"{c['value']:.4g} {c['unit']}" + ("" if c["limit"] is None else f" (limit {c['limit']:g})")
        out.append(f"  {SIGN[c['state']]:8s}{c['check']:32s}{c['part']:24s}{v or c['text']}")
    for k, q in r["quantities"].items():
        out.append(f"  {k:40s}{'-' if q['value'] is None else format(q['value'], '.4f'):>14s}   {q['from']} to {q['to']}")
    a = r["adjustment"]
    if a and a["required_setting_mm"] is not None:
        out.append(f"  required setting of {a['adjuster']}: {a['required_setting_mm']:.4f} mm, present {a['present_setting_mm']:g} mm")
    return "\n".join(out + [f"  note: {w}" for w in r["warnings"]] + [f"  missing: {m['path']}" for m in r["missing"]])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opticalagent.coupled", description="Coupled optical and mechanical lens assemblies")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("examples", help="names of the synthetic examples")
    sub.add_parser("schema", help="JSON Schema of a configuration")
    sub.add_parser("show", help="configuration of an example").add_argument("name")
    e = sub.add_parser("evaluate", help="evaluate a configuration file or an example")
    e.add_argument("config", help="JSON file or name of an example")
    e.add_argument("--catalog", action="append", default=[], help="additional component catalogue file")
    e.add_argument("--out", help="new folder for config.json, result.json and assembly.svg")
    e.add_argument("--step", action="store_true", help="also write assembly.step (needs CadQuery)")
    a = ap.parse_args(argv)
    try:
        if a.command == "examples":
            print("\n".join(examples()))
        elif a.command == "schema":
            print(json.dumps(json_schema(), indent=1))
        elif a.command == "show":
            print(json.dumps(example(a.name), indent=1))
        else:
            cfg = example(a.config) if a.config in examples() else json.loads(Path(a.config).read_text(encoding="utf-8"))
            r = evaluate(cfg, Catalog.load(a.catalog) if a.catalog else None)
            print(summary(r))
            if a.out:
                d = Path(a.out)
                d.mkdir(parents=True)                      # never writes into an existing folder
                (d / "config.json").write_text(pretty_json(cfg), encoding="utf-8", newline="\n")
                (d / "result.json").write_text(pretty_json(r), encoding="utf-8", newline="\n")
                if r["layout"]:
                    (d / "assembly.svg").write_text(svg(r), encoding="utf-8", newline="\n")
                    if a.step:
                        from .cad import export_step
                        export_step(r, d / "assembly.step")
            return {"feasible": 0, "infeasible": 1}.get(r["status"], 2)
    except ConfigError as exc:
        print("The configuration cannot be used:\n  " + "\n  ".join(exc.errors), file=sys.stderr)
        return 3
    except (OSError, KeyError, ValueError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
