"""Complete robust studies with small samples: comparison of the methods, separate samples, limits, and the stored results."""
import json
import unittest
from pathlib import Path
from xml.etree import ElementTree

import numpy as np

from opticalagent.components import Catalog
from opticalagent.optimize.model import Architecture
from opticalagent.optimize.problem import prepare
from opticalagent.robust import run_study, study, studies
from opticalagent.robust.__main__ import charts, main, summary
from opticalagent.robust.asbuilt import AsBuilt
from opticalagent.robust.engine import Simulator
from opticalagent.robust.study import prepare as prepare_study

CAT = Catalog.load()
STORED = Path(__file__).resolve().parents[1] / "examples" / "robust"


def small(name, **budget):
    s = study(name)
    s["scenarios"] = []
    s["budget"] = {"stages": [20, 60], "refine_samples": 80, "verify_samples": 200, "sensitivity_samples": 10} | budget
    return s


class Focus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.study = small("gaussian_focus")
        cls.r, cls.samples = run_study(cls.study, CAT)

    def verified(self, method):
        return self.r["verified"][str(self.r["methods"][method]["design"])]["conditions"]["adjusted"]

    def test_robust_design_moves_into_the_window(self):
        """The nominal optimum lies on the limit of the focus, so about half of the assemblies fail; a slightly wider beam fails almost never."""
        self.assertAlmostEqual(self.verified("nominal")["yield"], 0.5, delta=0.12)
        self.assertGreater(self.verified("robust")["yield"], 0.95)
        n, r = (self.r["designs"][str(self.r["methods"][m]["design"])] for m in ("nominal", "robust"))
        self.assertGreater(r["values"]["input beam"], n["values"]["input beam"])
        self.assertLessEqual(r["optical_figure"], n["optical_figure"] + self.r["max_optical_loss"])
        self.assertGreater(r["optical_figure"], n["optical_figure"])                                 # the price is reported

    def test_selection_and_verification_are_separate(self):
        q = self.r["effort"]["simulated_assemblies"]
        self.assertEqual(q["verification"], 200 * len(self.r["designs"]))
        self.assertGreater(q["selection"], 0)
        self.assertEqual(self.r["methods"]["nominal"]["effort"]["simulated_assemblies"], 0)
        d = self.r["verified"][str(self.r["methods"]["robust"]["design"])]
        self.assertEqual(d["conditions"]["adjusted"]["samples"], 200)
        self.assertNotEqual(d["yield_seen_in_selection"]["samples"], 200)

    def test_result_is_plain_and_consistent(self):
        json.dumps(self.r, allow_nan=False)
        for n, v in self.r["verified"].items():
            for c, q in v["conditions"].items():
                ok = self.samples[f"design_{n}_{c}_pass"]
                self.assertEqual((int(ok.sum()), len(ok)), (q["passed"], q["samples"]))
                m = self.samples[f"design_{n}_{c}_margins"]
                self.assertTrue(((np.nanmin(m, 1) >= -1e-6) >= ok).all())                           # a passing assembly has no violated margin
                self.assertEqual(sum(f["only_reason"] for f in q["failure_modes"]) <= q["samples"] - q["passed"], True)
        self.assertIn("simulated", summary(self.r))
        for name, text in charts(self.r).items():
            ElementTree.fromstring(text)
            self.assertNotIn("nan", text, name)

    def test_missing_baseline_is_explained(self):
        self.assertIsNone(self.r["methods"]["baseline"]["design"])
        self.assertIn("starting values", self.r["methods"]["baseline"]["reason"])

    def test_same_study_same_result(self):
        """Also when the blocks are calculated in another order."""
        def backwards(f, jobs):
            return [r for r in [f(j) for j in reversed(jobs)][::-1]]
        r, _ = run_study(self.study, CAT, mapper=backwards)
        self.assertEqual(json.dumps(r, sort_keys=True), json.dumps(self.r, sort_keys=True))


class Expander(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = small("tight_magnification", stages=[10, 30])
        cls.r, _ = run_study(s, CAT)

    def test_unreachable_yield_is_reported(self):
        """Two focal lengths within 1 % cannot give a magnification within 0.5 % in 95 % of the cases, whatever is adjusted."""
        self.assertEqual(self.r["status"], "not reached")
        v = self.r["verified"][str(self.r["methods"]["robust"]["design"])]
        self.assertAlmostEqual(v["conditions"]["adjusted"]["yield"], 0.71, delta=0.11)
        self.assertEqual({f["limit"] for f in v["conditions"]["adjusted"]["failure_modes"][:2]}, {"magnification min", "magnification max"})

    def test_effect_of_the_lateral_adjustment_is_separate(self):
        m = self.r["methods"]
        self.assertEqual(m["robust"]["adjustments"], ["axial", "lateral"])
        self.assertEqual(m["robust_fixed"]["adjustments"], ["axial"])
        y = {k: self.r["verified"][str(q["design"])]["conditions"]["adjusted"]["yield"] for k, q in m.items()}
        self.assertGreater(y["robust"], y["robust_fixed"])
        self.assertGreaterEqual(y["robust_fixed"], y["nominal"])
        self.assertEqual({(c["first"], c["second"]) for c in self.r["comparison"]} >= {("robust", "nominal"), ("robust", "baseline"), ("robust", "robust_fixed")}, True)


class Limits(unittest.TestCase):
    def test_exhausted_budget_is_visible(self):
        r, _ = run_study(small("gaussian_focus", assemblies=100, verify_samples=50), CAT)
        self.assertFalse(r["complete"])
        self.assertLessEqual(r["effort"]["simulated_assemblies"]["selection"], 100)
        self.assertIn("a limit ended the search", r["summary"])

    def test_impossible_request(self):
        s = small("gaussian_focus")
        s["problem"] = "impossible_focus"
        r, samples = run_study(s, CAT)
        self.assertEqual((r["status"], samples, r["verified"]), ("unresolved", {}, {}))
        self.assertIn("no design meets the nominal requirements", summary(r))

    def test_command_line(self):
        self.assertEqual(main(["studies"]), 0)
        self.assertEqual(main(["run", "no such file"]), 3)


@unittest.skipUnless(STORED.is_dir(), "examples not present next to the tests")
class Stored(unittest.TestCase):
    def test_stored_samples_are_reproduced(self):
        """The first 150 verification samples of every stored design, built again from the stored configuration."""
        for name in studies():
            old = json.loads((STORED / f"{name}.json").read_text(encoding="utf-8"))
            s = prepare_study(study(name))
            p = prepare(s["problem"], CAT)
            for n, d in old["designs"].items():
                a = Architecture(next(x for x in p["architectures"] if x["name"] == d["architecture"]), p, CAT)
                pick = tuple([o["label"] for o in v["options"]].index(d["options"][v["name"]]) for v in a.choices)
                new = a.evaluate(pick, tuple(d["values"][v["name"]] for v in a.ranges))
                self.assertEqual(new["config"]["stack"], d["config"]["stack"])
                new.update(facts=a.facts(pick, d["metrics"]["made_to_measure_parts"]), number=int(n), arch=0)
                sim = Simulator([a], s["variation"], old["seed"], map, None)
                ok = sim.run([(new, (), None)], 150, "verification")[0]["adjusted"]["ok"]
                bits = np.unpackbits(np.frombuffer(bytes.fromhex(old["pass_bits"][n]), np.uint8))
                self.assertLessEqual(int((bits[:150].astype(bool) != ok).sum()), 1, f"{name} {n}")    # one assembly may lie on a limit to the last digit
                self.assertEqual(int(bits.sum()), old["verified"][n]["conditions"]["adjusted"]["passed"])
                self.assertFalse(AsBuilt(a, new, s["variation"]).rows == [])


if __name__ == "__main__":
    unittest.main()
