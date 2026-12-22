"""``python -m opticalagent.selection "Design a 4x beam expander at 1064 nm with a 2 mm input beam"``"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ..components import Catalog, CatalogError
from .engine import bill_of_materials, select
from .report import bom_csv, to_text
from .request import CRITERIA, DEFAULTS, REQUIRED, RequestError, make_request, read_request


def _value(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opticalagent.selection", description="Select two catalogue lenses for a beam expander.")
    ap.add_argument("request", nargs="?", default="", help="request in English; can be left out when --set gives everything")
    ap.add_argument("--catalog", type=Path, action="append", default=[], help="additional catalogue file; can be repeated")
    ap.add_argument("--set", nargs="+", action="extend", default=[], metavar="NAME=VALUE", help="names: " + ", ".join([*REQUIRED, *DEFAULTS]))
    ap.add_argument("--weights", nargs="+", action="extend", default=[], metavar="CRITERION=WEIGHT",
                    help="ranking weights, default 1 each: " + ", ".join(CRITERIA) + "; 0 leaves a criterion out of the score")
    ap.add_argument("--json", type=Path, help="write the complete result to a new file")
    ap.add_argument("--bom", type=Path, help="write the parts of the recommended pair to a new CSV file")
    a = ap.parse_args(argv)
    try:
        if any("=" not in x for x in a.set):
            raise RequestError("--set needs NAME=VALUE")
        fixed = {k: _value(v) for k, v in (x.split("=", 1) for x in a.set)}
        if a.weights:
            if "weights" in fixed or any("=" not in x for x in a.weights):
                raise RequestError("--weights needs CRITERION=WEIGHT, and not --set weights as well")
            pairs = [x.split("=", 1) for x in a.weights]
            if len({k for k, _ in pairs}) != len(pairs):
                raise RequestError("--weights names a criterion twice")
            fixed["weights"] = {k: _value(v) for k, v in pairs}
        r = read_request(a.request) if a.request else {"values": {}, "questions": [], "notes": [], "assumptions": []}
        open_ = [q for q in r["questions"] if not any(q == REQUIRED.get(k) for k in fixed)]
        if open_:
            for q in open_:
                print(f"question: {q}", file=sys.stderr)
            return 3
        q = make_request(**{**r["values"], **fixed})
        q["assumptions"] = r["assumptions"] + r["notes"] + q["assumptions"]
        cat = Catalog.load(a.catalog)
        res = select(cat, q)
        if a.json:
            with a.json.open("x", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(res, indent=1, ensure_ascii=False) + "\n")
        if a.bom:
            if res["recommendation"]:
                with a.bom.open("x", encoding="utf-8", newline="") as f:
                    f.write(bom_csv(res, bill_of_materials(res, cat)))
            else:
                print("no pair is recommended, so no bill of materials was written", file=sys.stderr)
        print(to_text(res), end="")
    except (OSError, RequestError, CatalogError) as exc:
        for m in getattr(exc, "problems", [str(exc)]):
            print(f"error: {m}", file=sys.stderr)
        return 2
    return 0 if res["outcome"] != "none" else 1


if __name__ == "__main__":
    raise SystemExit(main())
