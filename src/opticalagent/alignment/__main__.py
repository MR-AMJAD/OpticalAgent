"""Command line: ``python -m opticalagent.alignment <studies|show|run>``."""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from opticalagent_core.digest import pretty_json

from . import AlignmentError, run_alignment, studies, study
from .decision import FAIL, INCONCLUSIVE, PASS, sentence
from .plot import charts, curves_csv

EXIT = {PASS: 0, FAIL: 1, INCONCLUSIVE: 2}


def summary(r: dict) -> str:
    out = [f"{r['name']}: {r['status']}", f"  {r['summary']}", "  invented hardware and assumed tolerances; simulation only, no physical validation", *(f"  {t}" for t in r["rule"]), "", f"  verified with new random numbers; {r['simultaneous']}"]
    for k, v in r["verified"].items():
        out.append(f"    {k.replace(': required, ', ', ').replace(': next coarser, ', ', '):74s}{v['passed']:>7d} of {v['samples']}  bounds {100 * v['lower_bound']:6.2f} to {100 * v['upper_bound']:6.2f} %  {v['decision']['state']}")
    out += ["", f"  least demanding tested level demonstrated to meet {100 * r['required_yield']:g} % under the stated assumptions, and the levels after it",
            "  (verification): new assemblies, the bounds above; (curve): fewer assemblies, not confirmed with new ones", f"  {r['curve_simultaneous']}"]
    for s in r["sweeps"].values():
        out.append(f"    {s['title']:58s}{sentence(s['levels'], s['classification'], s['unit'])}")
    return "\n".join(out)


def save(folder, r: dict, samples: dict) -> None:
    d = Path(folder)
    d.mkdir(parents=True)                                     # never writes into an existing folder
    for name, text in ({"result.json": pretty_json(r), "summary.txt": summary(r) + "\n", "curves.csv": curves_csv(r)} | charts(r)).items():
        (d / name).write_text(text, encoding="utf-8", newline="\n")
    np.savez_compressed(d / "samples.npz", **samples)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opticalagent.alignment", description="Yield of a practical alignment with simulated observations and imperfect adjusters")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("studies", help="names of the synthetic studies")
    sub.add_parser("show", help="a synthetic study as JSON").add_argument("name")
    e = sub.add_parser("run", help="run a study; exit code 0 PASS, 1 FAIL, 2 INCONCLUSIVE, 3 unusable")
    e.add_argument("study", help="JSON file or name of a synthetic study")
    e.add_argument("--samples", type=int, help="verification samples instead of the number in the study; the curves use a fifth of it")
    e.add_argument("--workers", type=int, default=1, help="processes, 1 to 60")
    e.add_argument("--out", help="new folder for result, samples, curves and charts")
    a = ap.parse_args(argv)
    try:
        if a.command == "studies":
            print("\n".join(studies()))
        elif a.command == "show":
            print(json.dumps(study(a.name), indent=1))
        else:
            s = study(a.study) if a.study in studies() else json.loads(Path(a.study).read_text(encoding="utf-8"))
            if a.samples is not None and isinstance(s, dict):
                s["budget"] = s.get("budget", {}) | {"verify_samples": a.samples, "sweep_samples": max(1, a.samples // 5)}
            log = lambda t: print(t, file=sys.stderr)                                                        # noqa: E731
            if a.workers > 1:
                with ProcessPoolExecutor(min(a.workers, 60)) as pool:
                    r, samples = run_alignment(s, log, pool.map)
            else:
                r, samples = run_alignment(s, log)
            print(summary(r))
            if a.out:
                save(a.out, r, samples)
            return EXIT[r["status"]]
    except AlignmentError as exc:
        print("The study cannot be used:\n  " + "\n  ".join(exc.errors), file=sys.stderr)
        return 3
    except (OSError, KeyError, ValueError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
