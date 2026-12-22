"""Command line shared by the packages: ``python -m <package> <command>``.

Commands
  engines                         list engines, origin and availability
  tools                           external tool capability states (detection only; packages with external tools)
  run ENGINE [--set k=v ...] [--json FILE] [--out DIR]
                                  run one engine with validated inputs (values parsed as JSON when possible)
  examples [--out DIR]            run every reference input shipped with the package
  verify RUN_DIR                  check hashes and re-run a saved run
  demo [--out DIR]                illustrated report (packages with a demonstration)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Callable

from .digest import pretty_json
from .registry import Registry
from .runs import InputError, execute, run_to_folder, verify_folder


def parse_set(items: list[str]) -> dict:
    out = {}
    for it in items or []:
        if "=" not in it:
            raise SystemExit(f"--set expects key=value, got {it!r}")
        k, v = it.split("=", 1)
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            out[k] = v
    return out


def run_cli(argv: list[str] | None, prog: str, registry: Callable[[], Registry], examples: Callable[[Path], list],
            tools: Callable | None = None, demo: Callable[[Path], Path] | None = None) -> int:
    ap = argparse.ArgumentParser(prog=prog)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("engines")
    if tools:
        sub.add_parser("tools").add_argument("--records", type=Path)
    r = sub.add_parser("run")
    r.add_argument("engine")
    r.add_argument("--set", nargs="*", default=[])
    r.add_argument("--json", type=Path)
    r.add_argument("--out", type=Path)
    sub.add_parser("examples").add_argument("--out", type=Path, default=Path("example_runs"))
    sub.add_parser("verify").add_argument("run_dir", type=Path)
    if demo:
        sub.add_parser("demo").add_argument("--out", type=Path, default=Path("demo_report"))
    a = ap.parse_args(argv)

    reg = registry()
    if reg.extension_errors:
        print("extension errors: " + json.dumps(reg.extension_errors), file=sys.stderr)
    if a.cmd == "engines":
        for s in reg.list():
            print(f"{s['name']:18s} {s['status']:12s} {s['origin']:20s} {s['title']}")
    elif a.cmd == "tools":
        for s in tools(a.records):
            print(f"{s['tool']:12s} {s['label']:34s} {s['detail']}")
    elif a.cmd == "run":
        if a.engine not in reg.engines:
            print(f"unknown engine {a.engine!r}; available: {', '.join(sorted(reg.engines))}", file=sys.stderr)
            return 2
        try:
            inputs = json.loads(a.json.read_text(encoding="utf-8")) if a.json else {}
            inputs.update(parse_set(a.set))
            if a.out:
                print(run_to_folder(reg, a.engine, inputs, a.out))
            else:
                sys.stdout.write(pretty_json(execute(reg, a.engine, inputs)["outputs"]))
        except (InputError, OSError, json.JSONDecodeError) as exc:
            print(f"input error: {exc}", file=sys.stderr)
            return 2
    elif a.cmd == "examples":
        for p in examples(a.out):
            print(p)
    elif a.cmd == "verify":
        try:
            res = verify_folder(reg, a.run_dir)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"not a saved run: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(res))
        return 0 if res["ok"] else 1
    else:
        print(demo(a.out))
    return 0
