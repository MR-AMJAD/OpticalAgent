"""Redesign: corrections, fixed parameters, honest failure, relaxed designs, budget, verification and replay."""
import ast
import contextlib
import copy
import io
import json
import math
import tempfile
import unittest
from pathlib import Path

import opticalagent.redesign as rd
from opticalagent.diagnosis import KINDS, evaluate
from opticalagent.redesign.__main__ import main
from opticalagent.redesign.search import Engine, with_noise_margin
from opticalagent.redesign.space import Space
from opticalagent.redesign.verify import verify
from test_diagnosis import FAULTS, case

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "redesign"


def locked(c, *names):
    for n in names:
        del c["adjustable"][n]
    return c


class Checks(unittest.TestCase):
    def sound(self, c, r):
        """Every proposal, recalculated here against the original case."""
        for p in [r["recommended"]] + r["alternatives"]:
            m = evaluate(c["kind"], p["design"])["metrics"]
            for q in c["requirements"]:
                if q.get("hard", True):
                    self.assertTrue(q["min"] is None or m[q["metric"]] >= q["min"], q)
                    self.assertTrue(q["max"] is None or m[q["metric"]] <= q["max"], q)
            self.assertEqual(Space(c).errors(p["design"]), [])
            self.assertEqual({k: v["to"] for k, v in p["changes"].items()},
                             {k: v for k, v in p["design"].items() if v != c["design"][k]})
            self.assertTrue(p["verification"]["ok"])


class Corrections(Checks):
    def test_compliant_design_is_left_alone(self):
        for kind in KINDS:
            r = rd.redesign(case(kind))
            self.assertEqual((r["status"], r["recommended"], r["alternatives"], r["evaluations"]), ("compliant", None, [], 1), kind)

    def test_every_injected_fault_is_corrected(self):
        for kind, change, _, parameters in FAULTS:
            with self.subTest(kind=kind, change=change):
                c = case(kind, change)
                r = rd.redesign(c, alternatives=1)
                self.assertEqual(r["status"], "corrected")
                self.sound(c, r)
                self.assertLessEqual(r["recommended"]["changed_parameters"], len(change))
                if len(change) == 1:                        # the cause is removed, not compensated elsewhere
                    self.assertLessEqual(set(r["recommended"]["changes"]), set(parameters))

    def test_correction_against_closed_forms(self):
        d = rd.redesign(case("expander", {"spacing_mm": 256.0, "ca2_mm": 11.4}))["recommended"]["design"]
        self.assertAlmostEqual(d["spacing_mm"], d["f1_mm"] + d["f2_mm"], places=9)
        w = d["input_diameter_mm"] / 2 * d["f2_mm"] / d["f1_mm"]
        self.assertLess(math.exp(-2 * (d["ca2_mm"] / 2 / w) ** 2), 1e-3)
        d = rd.redesign(case("scan", {"galvo_separation_mm": 12.0}))["recommended"]["design"]
        t, pupil = math.tan(math.radians(d["scan_half_angle_deg"])), 2 * 0.95 * 210 / 25
        self.assertLess(100 * 3 * d["galvo_separation_mm"] / 2 * t * math.sqrt(2) / pupil, 5)

    def test_locked_cause_needs_another_correction(self):
        for c in (locked(case("scan", {"tube_lens_ca_mm": 15.0}, {"transmission": (0.85, None)}), "tube_lens_ca_mm"),
                  locked(case("scan", {"galvo_separation_mm": 11.0}), "galvo_separation_mm"),
                  locked(case("scan", {"tube_to_objective_mm": 231.0, "galvo_separation_mm": 10.0}), "tube_to_objective_mm")):
            r = rd.redesign(c)
            self.assertEqual(r["status"], "corrected")
            self.sound(c, r)
        c = locked(case("expander", {"spacing_mm": 256.0}, {"magnification": (3.5, 4.6)}), "spacing_mm")
        c["adjustable"]["f1_mm"] = {"values": [50.0, 56.0]}
        r = rd.redesign(c)
        self.assertEqual(r["recommended"]["design"]["f1_mm"], 56.0)
        self.sound(c, r)

    def test_alternatives_differ_and_name_their_trade_offs(self):
        c = case("scan", {"tube_lens_ca_mm": 15.0})
        r = rd.redesign(c)
        self.assertTrue(r["alternatives"])
        self.sound(c, r)
        sets = [frozenset(p["changes"]) for p in [r["recommended"]] + r["alternatives"]]
        self.assertEqual(len(sets), len(set(sets)))
        self.assertTrue(all(p["trade_offs"] for p in r["alternatives"]))
        # the recommendation does not depend on whether alternatives are asked for
        self.assertEqual(rd.redesign(c, alternatives=0)["recommended"], r["recommended"])


class Honesty(Checks):
    def test_conflict_is_infeasible_and_the_relaxed_design_is_separate(self):
        c = case("expander", limits={"divergence_mrad": (None, 0.07)})
        r = rd.redesign(c)
        self.assertEqual((r["status"], r["recommended"], r["alternatives"], r["unresolved"]), ("infeasible", None, [], ["R4"]))
        self.assertEqual(r["case"]["requirements"], c["requirements"])
        self.assertTrue(r["relaxed_alternatives"])
        for i, p in enumerate(r["relaxed_alternatives"], 1):
            x = p["relaxed_requirement"]
            self.assertTrue(p["requires_acceptance"] and p["label"].startswith("NOT A CORRECTION"))
            self.assertFalse(p["verification"]["ok"])
            self.assertEqual(p["verification"]["violated"], [x["id"]])       # exactly the named requirement is missed
            m = evaluate("expander", p["design"])["metrics"]
            missed = [q["id"] for q in c["requirements"] if (q["min"] is not None and m[q["metric"]] < q["min"])
                      or (q["max"] is not None and m[q["metric"]] > q["max"])]
            self.assertEqual(missed, [x["id"]])
            self.assertEqual(rd.accept(r, i, relaxed=True), p["design"])
        with self.assertRaises(ValueError):
            rd.accept(r)                                                     # never accepted silently
        self.assertIn("NOT A CORRECTION", rd.render_text(r))

    def test_physical_law_has_no_relaxed_design(self):
        r = rd.redesign(case("scan", {"objective_NA": 1.4}))
        self.assertEqual((r["status"], r["recommended"], r["relaxed_alternatives"]), ("infeasible", None, []))

    def test_unresolved_is_not_called_impossible(self):
        c = case("expander", {"spacing_mm": 256.0})                  # continuous focal lengths: no tested law excludes them
        c["adjustable"] = {"f1_mm": {"min": 49.0, "max": 51.0}, "f2_mm": {"min": 199.0, "max": 200.0}}
        r = rd.redesign(c)
        self.assertEqual((r["status"], r["recommended"], r["limits"]), ("unresolved", None, []))
        self.assertIn("not a proof", r["statement"])
        self.assertTrue(r["unresolved"])

    def test_unknown_metric_is_never_called_corrected(self):
        c = case("expander", {"spacing_mm": 256.0})
        c["requirements"].append({"id": "X", "metric": "spherical_aberration_waves", "min": None, "max": 0.1})
        r = rd.redesign(c)
        self.assertEqual((r["status"], r["recommended"]), ("not_evaluable", None))

    def test_original_outside_its_bounds_is_not_compliant(self):
        c = case("expander")
        c["adjustable"]["input_diameter_mm"] = {"min": 0.5, "max": 1.95}
        r = rd.redesign(c)
        self.assertEqual(r["status"], "corrected")
        self.assertTrue(r["original_outside_bounds"])
        self.sound(c, r)

    def test_preferences_rank_but_do_not_decide(self):
        c = case("expander", {"spacing_mm": 256.0})
        c["requirements"].append({"id": "P1", "metric": "length_mm", "min": None, "max": 10.0, "hard": False})
        c["requirements"] = [q for q in c["requirements"] if q["id"] != "R6"]
        r = rd.redesign(c)
        self.assertEqual((r["status"], r["recommended"]["unmet_preferences"]), ("corrected", ["P1"]))
        self.sound(c, r)
        with self.assertRaises(ValueError):
            rd.redesign(c | {"requirements": [q | {"hard": False} for q in c["requirements"]]})


class Verification(Checks):
    def test_final_check_is_a_new_calculation(self):
        calls = []

        def counted(design):
            calls.append(dict(design))
            return evaluate("expander", design)
        r = rd.redesign(case("expander", {"spacing_mm": 256.0}), counted, alternatives=0)
        self.assertEqual(len(calls), r["evaluations"])
        self.assertEqual(calls[-1], r["recommended"]["design"])
        self.assertGreaterEqual(calls.count(r["recommended"]["design"]), 2)          # search and verification
        self.assertEqual(r["trace"][-1]["stage"], "verification")

    def test_verification_can_reject_what_the_search_accepts(self):
        """An evaluator that turns worse after the search: no correction may be claimed."""
        seen = set()

        def drifting(design):
            r, key = evaluate("expander", design), json.dumps(design, sort_keys=True)
            if key in seen:
                r["metrics"]["clip_loss_max"] = 0.5
            seen.add(key)
            return r
        r = rd.redesign(case("expander", {"spacing_mm": 256.0}), drifting)
        self.assertEqual((r["status"], r["recommended"]), ("unresolved", None))
        self.assertTrue(r["rejected_by_verification"])

    def test_yield_has_a_margin_and_a_second_monte_carlo(self):
        c = case("expander_tol", {"focal_tolerance_rel": 0.02})
        r = rd.redesign(c)
        self.sound(c, r)
        s = r["recommended"]["verification"]["second_monte_carlo"]
        self.assertGreaterEqual(s["yield"], 0.9)
        self.assertEqual(s["samples"], 20000)
        self.assertAlmostEqual(with_noise_margin(c["requirements"])[-1]["min"], 0.9 + 3 * math.sqrt(0.09 / 2000))
        self.assertEqual(c["requirements"][-1]["min"], 0.9)
        bad = verify(c, c["design"], Engine("expander_tol", c["design"], c["requirements"], None, 50, None))
        self.assertFalse(bad["ok"] or bad["second_monte_carlo"]["met"])

    def test_bounds_and_fixed_parameters_are_checked(self):
        c = locked(case("expander"), "spacing_mm")
        e = Engine("expander", c["design"], c["requirements"], None, 50, None)
        for change in ({"spacing_mm": 250.1}, {"wavelength_nm": 1065.0}, {"ca1_mm": 8.0}, {"input_diameter_mm": 9.0}):
            v = verify(c, c["design"] | change, e)
            self.assertFalse(v["ok"], change)
            self.assertTrue(v["bounds_and_fixed"], change)
        self.assertTrue(verify(c, c["design"], e)["ok"])


class Contract(Checks):
    def test_budget_is_respected(self):
        two = {"tube_lens_ca_mm": 15.0, "galvo_separation_mm": 14.0}
        for c in (case("scan", two), case("expander_tol", {"focal_tolerance_rel": 0.02}), locked(case("scan", two), "tube_lens_ca_mm"),
                  case("expander", limits={"divergence_mrad": (None, 0.07)})):
            for n in (1, 2, 12, 13, 40, 90):
                r = rd.redesign(c, max_evaluations=n)
                self.assertLessEqual(r["evaluations"], n)
                if r["recommended"]:
                    self.sound(c, r)
        with self.assertRaises(ValueError):
            rd.redesign(case("scan"), max_evaluations=0)

    def test_original_and_input_are_untouched(self):
        c = case("scan", {"relay_spacing_mm": 312.0, "galvo_separation_mm": 14.0})
        before = copy.deepcopy(c)
        r = rd.redesign(c)
        self.assertEqual(c, before)
        self.assertEqual(r["case"]["design"], before["design"])
        rd.accept(r)["scan_lens_f_mm"] = 1.0
        self.assertNotEqual(rd.accept(r)["scan_lens_f_mm"], 1.0)
        self.assertEqual(rd.accept(r, 0), r["recommended"]["design"])
        with self.assertRaises(ValueError):
            rd.accept(r, 99)

    def test_every_design_is_recorded(self):
        r = rd.redesign(case("expander", {"spacing_mm": 256.0, "ca2_mm": 11.4}))
        self.assertEqual([t["n"] for t in r["trace"]], list(range(1, r["evaluations"] + 1)))
        self.assertEqual(r["trace"][0]["changes"], {})
        self.assertTrue(all({"stage", "changes", "failed", "metrics"} <= set(t) for t in r["trace"]))

    def test_replay(self):
        r = rd.redesign(case("scan", {"relay_spacing_mm": 312.0, "galvo_separation_mm": 14.0}))
        stored = json.loads(json.dumps(r, allow_nan=False))
        again = rd.replay(stored)
        self.assertTrue(again["file_intact"] and again["identical"] and again["equal_within_1e-9"], again)
        stored["recommended"]["design"]["galvo_separation_mm"] += 0.1
        again = rd.replay(stored)
        self.assertFalse(again["file_intact"] or again["identical"] or again["equal_within_1e-9"])

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as t:
            f, o = Path(t) / "case.json", Path(t) / "out.json"
            f.write_text(json.dumps(case("expander", {"spacing_mm": 256.0})), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main([str(f), "--json", str(o)]), 0)
                self.assertEqual(main([str(o), "--replay"]), 0)
            self.assertIn("Recommended correction", out.getvalue())
            f.write_text("{}", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main([str(f)]), 2)

    def test_deterministic_code_only(self):
        for f in Path(rd.__file__).parent.glob("*.py"):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                for n in names:
                    self.assertNotIn(n.split(".")[0], ("random", "numpy", "scipy", "gui", "app", "assistant"), f.name)

    @unittest.skipUnless(EXAMPLES.is_dir(), "examples not present next to the tests")
    def test_stored_examples(self):
        files = sorted(EXAMPLES.glob("*.json"))
        self.assertGreaterEqual(len(files), 5)
        for f in files:
            r = rd.redesign(json.loads(f.read_text(encoding="utf-8")))
            self.assertEqual(rd.render_text(r), f.with_suffix(".txt").read_text(encoding="utf-8"), f.name)


if __name__ == "__main__":
    unittest.main()
