"""``python -m opticalagent.diagnosis CASE.json [--json OUT.json]``: diagnose a case file and print the summary."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import diagnose, render_text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opticalagent.diagnosis", description="Diagnose an optical design.")
    ap.add_argument("case", type=Path)
    ap.add_argument("--json", type=Path, help="write the complete result to this file")
    a = ap.parse_args(argv)
    try:
        r = diagnose(json.loads(a.case.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if a.json:
        a.json.write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(render_text(r), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
