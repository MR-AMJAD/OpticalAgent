"""Command line for the design assistant (deterministic; no network).

  python -m opticalagent.assistant design "TEXT" [--task T] [--provide f=v[unit] ...] [--assume f=v[unit] ...]
                                       [--accept-defaults] [--budget N] [--confirm DIGEST|yes] [--out DIR]
      Without --confirm the specification, assumptions and questions are printed and nothing is computed.
      --confirm takes the spec digest printed by the previous call ('yes' confirms whatever is shown now and is
      intended for scripted use only).
  python -m opticalagent.assistant replay DIR       rebuild a saved project and compare digests
  python -m opticalagent.assistant examples OUT     run the five reference requests into OUT/<n>_<task>/
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from opticalagent_core.units import UnitError, parse_quantity
from .workflow import DesignSession, WorkflowError, interpret, replay
from .tools import BudgetError

REFERENCE_REQUESTS = [
    ("Design a Gaussian beam expander for a 1030 nm laser with a 3 mm input beam and a 12 mm output beam.", {}),
    ("Design a three-photon microscope with a 1700 nm excitation wavelength, NA 0.95 water immersion objective "
     "and a minimum 300 µm scanning field.", {}),
    ("Optimize a microscope relay for at least 75% transmission while limiting pupil walk to 10%.", {}),
    ("Design a lens cell for a 25.4 mm reference lens.", {}),
    ("Estimate assembly yield for a microscope with specified manufacturing tolerances.",
     {"provide": {"focal_tolerance_rel": (1.0, "%"), "beam_tolerance_mm": (0.2, "mm"),
                  "separation_tolerance_mm": (0.5, "mm")}}),
]


def _kv(s: str):
    if "=" not in s:
        raise SystemExit(f"expected field=value[unit], got {s!r}")
    k, v = s.split("=", 1)
    try:
        value, unit = parse_quantity(v)
    except UnitError:           # a choice such as 'brass'; for a numeric field the workflow rejects the text whole
        return k, v, None
    return k, value, unit or None


def run_design(sess: DesignSession, provide=(), assume=(), accept=False, confirm=None) -> DesignSession:
    for k, v, u in provide:
        sess.provide(k, v, u)
    for k, v, u in assume:
        sess.edit_assumption(k, v, u)
    if accept:
        sess.accept_defaults()
    if confirm and sess.state == "needs_confirmation":
        sess.confirm(None if confirm == "yes" else confirm)
        try:
            sess.execute()
        except BudgetError:
            pass
    return sess


def examples(out: Path) -> list[Path]:
    paths = []
    for i, (text, extra) in enumerate(REFERENCE_REQUESTS, 1):
        sess = interpret(text)
        for k, (v, u) in extra.get("provide", {}).items():
            sess.provide(k, v, u)
        sess.confirm(sess.spec.digest())
        sess.execute()
        paths.append(sess.save(Path(out) / f"{i}_{sess.spec.task}"))
    return paths


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opticalagent.assistant")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("design")
    d.add_argument("text")
    d.add_argument("--task")
    d.add_argument("--provide", nargs="*", default=[])
    d.add_argument("--assume", nargs="*", default=[])
    d.add_argument("--accept-defaults", action="store_true")
    d.add_argument("--budget", type=int, default=10000)
    d.add_argument("--confirm")
    d.add_argument("--out", type=Path)
    r = sub.add_parser("replay")
    r.add_argument("folder", type=Path)
    e = sub.add_parser("examples")
    e.add_argument("out", type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "replay":
        try:
            res = replay(a.folder)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"not a saved project: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(res, indent=1))
        return 0 if res["ok"] else 1
    if a.cmd == "examples":
        try:
            for p in examples(a.out):
                print(p)
        except (WorkflowError, OSError) as exc:
            print(f"not saved: {exc}", file=sys.stderr)
            return 2
        return 0
    try:
        sess = interpret(a.text, budget=a.budget)
        if a.task:
            sess.choose_task(a.task)
        run_design(sess, [_kv(x) for x in a.provide], [_kv(x) for x in a.assume], a.accept_defaults, a.confirm)
    except WorkflowError as exc:
        print(f"workflow error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(sess.summary(), indent=1, default=str))
    if a.out:
        try:
            print(f"saved: {sess.save(a.out)}")
        except (WorkflowError, OSError) as exc:
            print(f"not saved: {exc}", file=sys.stderr)
            return 2
    return 0 if sess.state in ("completed", "needs_confirmation") else 3


if __name__ == "__main__":
    sys.exit(main())
