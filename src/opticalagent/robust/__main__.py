"""Command line: ``python -m opticalagent.robust <studies|show|run>``."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from opticalagent_core.digest import pretty_json

from ..components import Catalog
from ..coupled import evaluate
from ..coupled.diagram import svg
from . import StudyError, run_study, studies, study
from .plot import CONDITION, margin_svg, sensitivity_svg, yield_svg

EXIT = {"reached": 0, "not reached": 1, "open": 2, "unresolved": 2}


def summary(r: dict) -> str:
    out = [f"{r['name']}: {r['status']}", f"  {r['summary']}"]
    for k, m in r["methods"].items():
        if m["design"] is None:
            out.append(f"\n  {m['title']}: none. {m['reason']}")
            continue
        n = str(m["design"])
        d, v = r["designs"][n], r["verified"][n]
        e = m["effort"]
        out += [f"\n  {m['title']}: design {n}, {d['architecture']}, " + ", ".join(d["options"].values()) + "".join(f", {a} {x:.4g}" for a, x in d["values"].items()),
                f"    length {d['metrics']['envelope_length_mm']:g} mm, mean share of the optical limits {100 * d['optical_figure']:.1f} %, adjustments: {', '.join(m['adjustments']) or 'none'}",
                f"    effort: {e['nominal_calculations']} calculations, {e['simulated_assemblies']} simulated assemblies for the selection"]
        for c, t in CONDITION.items():
            q = v["conditions"][c]
            out.append(f"    {t:18s}{q['passed']:>7d} of {q['samples']} = {100 * q['yield']:6.2f} %   95 % interval {100 * q['wilson95'][0]:.2f} to {100 * q['wilson95'][1]:.2f} %")
        out.append(f"    required yield {v['decision']['state']}: {v['decision']['text']}")
        out += [f"    fails: {f['limit']} in {f['assemblies']} assemblies, {f['only_reason']} times as the only reason" for f in v["conditions"]["adjusted"]["failure_modes"][:4]]
    for c in r["comparison"]:
        a, b = c["interval95"]
        out.append(f"\n  {c['first']} minus {c['second']}: " + ("the same design" if c["same_design"] else f"{100 * c['difference']:+.2f} points of yield (95 % interval {100 * a:+.2f} to {100 * b:+.2f}), "
                   f"optical share {100 * c['optical_figure_change']:+.1f} points, length {c['length_change_mm']:+.1f} mm"))
    for c in r["scenarios"]:
        out.append(f"  design {c['design']}, {c['scenario']}: {100 * c['yield']:.1f} % instead of {100 * c['as_stated']:.1f} %")
    origin = [b for v in r["variation"] for b in v["basis"]]
    return "\n".join(out + [f"\n  origin of the tolerances: {origin.count('manufacturer_specification')} of {len(origin)} from manufacturers, {origin.count('assumed_demonstration')} assumed for the demonstration"]) if r["methods"] else "\n".join(out)


def save(folder, s: dict, r: dict, samples: dict, catalog=None) -> None:
    """study.json, result.json, samples.npz, the charts and a drawing of every verified design in a new folder."""
    d = Path(folder)
    d.mkdir(parents=True)                                     # never writes into an existing folder
    files = {"study.json": pretty_json(s), "result.json": pretty_json(r), "summary.txt": summary(r) + "\n"} | charts(r)
    files |= {f"design_{n}.svg": svg(evaluate(x["config"], catalog)) for n, x in r["designs"].items()}
    for name, text in files.items():
        (d / name).write_text(text, encoding="utf-8", newline="\n")
    if samples:
        np.savez_compressed(d / "samples.npz", **samples)


def charts(r: dict) -> dict:
    if not r["methods"]:
        return {}
    return {"yield.svg": yield_svg(r), "margins.svg": margin_svg(r)} | {f"sensitivity_{k}.svg": sensitivity_svg(r, k) for k, m in r["methods"].items() if m["design"] is not None}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opticalagent.robust", description="Simulated manufacturing yield and robust design of coupled assemblies")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("studies", help="names of the synthetic studies")
    sub.add_parser("show", help="a synthetic study as JSON").add_argument("name")
    e = sub.add_parser("run", help="run a study; exit code 0 yield shown, 1 not reached, 2 open or unresolved, 3 unusable")
    e.add_argument("study", help="JSON file or name of a synthetic study")
    e.add_argument("--catalog", action="append", default=[], help="additional component catalogue file")
    e.add_argument("--samples", type=int, help="verification samples for every design instead of the number in the study")
    e.add_argument("--out", help="new folder for the result, the samples, the charts and the drawings")
    a = ap.parse_args(argv)
    try:
        if a.command == "studies":
            print("\n".join(studies()))
        elif a.command == "show":
            print(json.dumps(study(a.name), indent=1))
        else:
            s = study(a.study) if a.study in studies() else json.loads(Path(a.study).read_text(encoding="utf-8"))
            if a.samples is not None and isinstance(s, dict):
                s["budget"] = s.get("budget", {}) | {"verify_samples": a.samples}
            cat = Catalog.load(a.catalog)
            r, samples = run_study(s, cat, log=lambda t: print(t, file=sys.stderr))
            print(summary(r))
            if a.out:
                save(a.out, s, r, samples, cat)
            return EXIT[r["status"]]
    except StudyError as exc:
        print("The study cannot be used:\n  " + "\n  ".join(exc.errors), file=sys.stderr)
        return 3
    except (OSError, KeyError, ValueError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
