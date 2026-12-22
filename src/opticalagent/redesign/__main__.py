"""``python -m opticalagent.redesign CASE.json [--json OUT.json]`` or ``--replay RESULT.json``."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import redesign, render_text, replay


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opticalagent.redesign", description="Correct an optical design.")
    ap.add_argument("case", type=Path, help="case file, or a stored result with --replay")
    ap.add_argument("--json", type=Path, help="write the complete result to this file")
    ap.add_argument("--replay", action="store_true", help="calculate a stored result again and compare")
    ap.add_argument("--max-evaluations", type=int, default=300)
    ap.add_argument("--ranking", choices=("fewest_changes", "robust"), default="fewest_changes", help="which correction is recommended")
    a = ap.parse_args(argv)
    try:
        data = json.loads(a.case.read_text(encoding="utf-8"))
        r = replay(data) if a.replay else redesign(data, max_evaluations=a.max_evaluations, ranking=a.ranking)
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if a.json:
        a.json.write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(r, indent=1) + "\n" if a.replay else render_text(r), end="")
    return 0 if not a.replay or (r["file_intact"] and r["equal_within_1e-9"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
