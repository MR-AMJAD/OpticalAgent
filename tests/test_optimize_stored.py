"""Stored results of the optimizer are reproduced."""
import json
import unittest
from pathlib import Path

from opticalagent.components import Catalog
from opticalagent.optimize import metrics, optimize, problem, problems

STORED = Path(__file__).resolve().parents[1] / "examples" / "optimize"
CAT = Catalog.load()


def quick(name):
    p = problem(name)
    p["budget"] = p.get("budget", {}) | {"yield_designs": 2, "yield_samples": 60, "robustness_designs": 12}
    return optimize(p, CAT)


@unittest.skipUnless(STORED.is_dir(), "examples not present next to the tests")
class Stored(unittest.TestCase):
    def test_stored_values_are_reproduced(self):
        """The search part of every stored result; robustness and yield are stored with a larger budget than the tests use."""
        s = json.loads((STORED / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(s), problems())
        for name, x in s.items():
            r = quick(name)
            self.assertEqual((r["status"], r["combinations"]["outcomes"]), (x["status"], x["outcomes"]), name)
            for c, v in x["nominal_best"].items():
                got = min(metrics.cost_of(c, d["costs"][c]) for d in r["feasible"] if d["costs"][c] is not None)
                self.assertAlmostEqual(got / v if v else got, 1.0 if v else 0.0, delta=2e-3, msg=f"{name} {c}")


if __name__ == "__main__":
    unittest.main()
