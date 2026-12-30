"""Command line: ``python -m opticalagent.optimize <problems|show|run>``."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from opticalagent_core.digest import pretty_json

from ..components import Catalog
from ..coupled.diagram import svg
from . import ProblemError, assembly, optimize, problem, problems
from .plot import front_svg

EXIT = {"solved": 0, "infeasible": 1, "incomplete": 2, "unresolved": 2}


def summary(r: dict) -> str:
    out = [f"{r['name']}: {r['status']}", f"  {r['summary']}", "  combinations: " + ", ".join(f"{n} {k}" for k, n in r["combinations"]["outcomes"].items()),
           f"  calculations: {r['calculations']['search']} of at most {r['calculations']['limit']}"]
    for x in r["recommendations"]:
        d = r["designs"].get(str(x["design"]))
        out.append(f"\n  {x['title']}: " + (f"design {d['number']}, {d['architecture']}, " + ", ".join(d["options"].values()) if d else "none")
                   + (f" (same design as {x['same_design_as']})" if x.get("same_design_as") else ""))
        if d:
            out += [f"    {o['metric']:34s}{'-' if d['metrics'][o['metric']] is None else format(d['metrics'][o['metric']], '.5g'):>12s} {o['unit']}" for o in r["objectives"]]
        out += [f"    - {t}" for t in x["reasons"]]
    if not r["recommendations"]:
        out += [f"  ruled out, {g['count']} combinations: {g['example']}" for g in r["combinations"]["ruled_out_because"]]
        out += [f"  closest: design {d['number']}, {d['architecture']}, {', '.join(d['options'].values())}; not met: {', '.join(d['failed'] or d['unknown'])}" for d in r["closest"]]
    return "\n".join(out + [f"  note: {n}" for n in r["notes"]])


def save(folder, p: dict, r: dict, catalog=None) -> None:
    """problem.json, result.json, pareto.svg and a drawing of every recommended design in a new folder."""
    d = Path(folder)
    d.mkdir(parents=True)                                     # never writes into an existing folder
    files = {"problem.json": pretty_json(p), "result.json": pretty_json(r)}
    if len(r["objectives"]) > 1 and r["front"]:
        files["pareto.svg"] = front_svg(r)
    files |= {f"design_{n}.svg": svg(assembly(x, catalog)) for n, x in r["designs"].items()}
    for name, text in files.items():
        (d / name).write_text(text, encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opticalagent.optimize", description="Trade-offs of coupled optical and mechanical designs")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("problems", help="names of the synthetic benchmark problems")
    sub.add_parser("show", help="a benchmark problem as JSON").add_argument("name")
    e = sub.add_parser("run", help="optimize a problem file or a benchmark problem; exit code 0 solved, 1 proven infeasible, 2 incomplete or unresolved, 3 unusable")
    e.add_argument("problem", help="JSON file or name of a benchmark problem")
    e.add_argument("--catalog", action="append", default=[], help="additional component catalogue file")
    e.add_argument("--out", help="new folder for problem.json, result.json and the drawings")
    a = ap.parse_args(argv)
    try:
        if a.command == "problems":
            print("\n".join(problems()))
        elif a.command == "show":
            print(json.dumps(problem(a.name), indent=1))
        else:
            p = problem(a.problem) if a.problem in problems() else json.loads(Path(a.problem).read_text(encoding="utf-8"))
            cat = Catalog.load(a.catalog)
            r = optimize(p, cat, log=lambda t: print(t, file=sys.stderr))
            print(summary(r))
            if a.out:
                save(a.out, p, r, cat)
            return EXIT[r["status"]]
    except ProblemError as exc:
        print("The problem cannot be used:\n  " + "\n  ".join(exc.errors), file=sys.stderr)
        return 3
    except (OSError, KeyError, ValueError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
