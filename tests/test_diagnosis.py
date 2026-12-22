"""Diagnosis: models against closed forms, injected faults, honest failure, analytic limits, reproducibility."""
import ast
import contextlib
import copy
import io
import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

import opticalagent.diagnosis as dg
from opticalagent.diagnosis.__main__ import main
from opticalagent.microscope.scanning import ScanMicroscope, analyse

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "diagnosis"
FOCALS = [-50.0, -25.0, 20.0, 25.0, 30.0, 40.0, 50.0, 60.0, 75.0, 100.0, 125.0, 150.0, 200.0, 250.0, 300.0]
RELAY = sorted(FOCALS[5:] + [225.0])
SIZES, LENSES = [5.0, 7.5, 11.4, 15.0, 22.9, 30.0, 45.7], [12.7, 19.05, 25.4, 38.1, 50.8]

DESIGN = {
    "beam_focus": {"wavelength_nm": 1064.0, "input_diameter_mm": 4.0, "waist_to_lens_mm": 200.0, "f_mm": 100.0,
                   "lens_to_target_mm": 100.0, "ca_mm": 11.4},
    "expander": {"wavelength_nm": 1064.0, "input_diameter_mm": 2.0, "f1_mm": 50.0, "f2_mm": 200.0, "spacing_mm": 250.0,
                 "ca1_mm": 7.5, "ca2_mm": 22.9},
    "expander_tube": {"wavelength_nm": 1064.0, "input_diameter_mm": 2.0, "f1_mm": 50.0, "f2_mm": 200.0, "spacing_mm": 250.0,
                      "lens1_diameter_mm": 12.7, "lens2_diameter_mm": 19.05, "edge1_mm": 4.0, "edge2_mm": 4.0, "wall_mm": 2.5,
                      "tube_wall_mm": 2.5},
    "expander_tol": {"wavelength_nm": 1064.0, "input_diameter_mm": 2.0, "f1_mm": 50.0, "f2_mm": 200.0,
                     "focal_tolerance_rel": 0.002, "spacing_tolerance_mm": 0.05, "decentre_tolerance_mm": 0.02,
                     "focus_adjusted": False, "max_defocus_waves": 0.25, "max_pointing_mrad": 0.5},
    "scan": {"wavelength_nm": 1300.0, "objective_NA": 0.95, "objective_magnification": 25.0, "tube_reference_mm": 210.0,
             "n_medium": 1.333, "beam_diameter_galvo_mm": 4.25, "scan_lens_f_mm": 75.0, "tube_lens_f_mm": 225.0,
             "scan_lens_ca_mm": 15.0, "tube_lens_ca_mm": 30.0, "scan_half_angle_deg": 2.5, "galvo_separation_mm": 5.0,
             "galvo_to_scan_lens_mm": 75.0, "relay_spacing_mm": 300.0, "tube_to_objective_mm": 225.0},
}
LIMITS = {
    "beam_focus": {"spot_diameter_um": (30, 38), "clip_loss_max": (None, 1e-3)},
    "expander": {"magnification": (3.8, 4.2), "output_diameter_mm": (7.5, 8.5), "defocus_waves": (None, 0.25),
                 "divergence_mrad": (None, 0.11), "clip_loss_max": (None, 1e-3), "length_mm": (None, 280)},
    "expander_tube": {"magnification": (3.8, 4.2), "output_diameter_mm": (7.5, 8.5), "defocus_waves": (None, 0.25),
                      "clip_loss_max": (None, 1e-3), "buildable": (1, None), "tube_length_mm": (None, 280),
                      "tube_outer_diameter_mm": (None, 31), "min_beam_clearance_mm": (0.5, None)},
    "expander_tol": {"magnification": (3.8, 4.2), "length_mm": (None, 280), "yield": (0.9, None)},
    "scan": {"na_margin": (0.001, None), "pupil_fill": (0.75, 0.85), "fov_full_um": (230, None), "pupil_walk_pct": (None, 5),
             "transmission": (0.94, None), "exit_defocus_waves": (None, 0.25), "pupil_conjugate_shift_mm": (None, 10),
             "telecentricity_mrad": (None, 5), "relay_length_mm": (None, 670)},
}
TWO_LENS = {"input_diameter_mm": {"min": 0.5, "max": 8.0}, "f1_mm": {"values": FOCALS}, "f2_mm": {"values": FOCALS[2:]}}
ADJUSTABLE = {
    "beam_focus": {"input_diameter_mm": {"min": 0.5, "max": 10}, "f_mm": {"values": FOCALS[2:]},
                   "lens_to_target_mm": {"min": 5, "max": 900}, "ca_mm": {"values": SIZES}},
    "expander": TWO_LENS | {"spacing_mm": {"min": 5, "max": 900}, "ca1_mm": {"values": SIZES}, "ca2_mm": {"values": SIZES}},
    "expander_tube": TWO_LENS | {"spacing_mm": {"min": 5, "max": 900}, "lens1_diameter_mm": {"values": LENSES},
                                 "lens2_diameter_mm": {"values": LENSES}, "edge1_mm": {"min": 1.5, "max": 10},
                                 "edge2_mm": {"min": 1.5, "max": 10}, "wall_mm": {"min": 1.6, "max": 8},
                                 "tube_wall_mm": {"min": 1, "max": 8}},
    "expander_tol": TWO_LENS | {"focal_tolerance_rel": {"min": 1e-4, "max": 0.05}, "spacing_tolerance_mm": {"min": 0.005, "max": 5},
                                "decentre_tolerance_mm": {"min": 0.002, "max": 1}, "focus_adjusted": {"values": [False, True]}},
    "scan": {"beam_diameter_galvo_mm": {"min": 1, "max": 8}, "scan_lens_f_mm": {"values": RELAY},
             "tube_lens_f_mm": {"values": RELAY}, "scan_lens_ca_mm": {"values": SIZES}, "tube_lens_ca_mm": {"values": SIZES},
             "scan_half_angle_deg": {"min": 0.5, "max": 8}, "galvo_separation_mm": {"min": 3, "max": 25},
             "galvo_to_scan_lens_mm": {"min": 10, "max": 400}, "relay_spacing_mm": {"min": 50, "max": 700},
             "tube_to_objective_mm": {"min": 10, "max": 400}},
}


def case(kind, change=None, limits=None, adjustable=True):
    q = LIMITS[kind] | (limits or {})
    return {"kind": kind, "design": DESIGN[kind] | (change or {}), "adjustable": copy.deepcopy(ADJUSTABLE[kind]) if adjustable else {},
            "requirements": [{"id": f"R{i}", "metric": k, "min": v[0], "max": v[1]} for i, (k, v) in enumerate(q.items(), 1) if v]}


def names(result):
    return [(c["cause"], c["parameters"]) for c in result["root_causes"]]


class Models(unittest.TestCase):
    def test_scan_equals_the_scanning_engine_at_ideal_distances(self):
        d = DESIGN["scan"]
        a = analyse(ScanMicroscope(**{k: d[k] for k in ScanMicroscope.__dataclass_fields__}))
        m = dg.evaluate("scan", d)["metrics"]
        for x, y in ((m["pupil_fill"], a["pupil_fill"]), (m["fov_full_um"], a["fov_full_um"]),
                     (m["pupil_walk_pct"], a["pupil_walk_pct"]), (m["transmission"], a["transmission"]["total_worst_corner"])):
            self.assertAlmostEqual(x / y, 1, places=10)
        self.assertLess(max(m["exit_defocus_waves"], m["pupil_conjugate_shift_mm"], m["telecentricity_mrad"]), 1e-9)

    def test_scan_departures_against_closed_forms(self):
        d, t = DESIGN["scan"], math.tan(math.radians(2.5))
        m = dg.evaluate("scan", d | {"galvo_to_scan_lens_mm": 87.0})["metrics"]
        self.assertAlmostEqual(m["pupil_conjugate_shift_mm"], 12 * 3 ** 2, places=8)       # longitudinal magnification M^2
        self.assertAlmostEqual(m["telecentricity_mrad"], 1e3 * t * 12 / 75, places=8)
        m = dg.evaluate("scan", d | {"relay_spacing_mm": 303.0})["metrics"]
        w = 2.125 * abs((1 - 303 / 75) + 225 * 3 / (75 * 225))                             # A of the relay matrix
        slope = 2.125 * 3 / (75 * 225)                                                     # C = error / (f_scan f_tube)
        self.assertAlmostEqual(m["exit_defocus_waves"], w * slope / (2 * 1300e-6), places=8)

    def test_focus_against_closed_form(self):
        lam, w, f = 1064e-6, 2.0, 100.0
        zr, s = math.pi * w * w / lam, 200.0
        where = f + (s - f) * f * f / ((s - f) ** 2 + zr ** 2)                            # Self's formula
        r = dg.evaluate("beam_focus", DESIGN["beam_focus"])
        self.assertAlmostEqual(r["details"]["lens_to_waist_mm"], where, places=9)
        self.assertAlmostEqual(r["metrics"]["waist_offset_mm"], abs(100 - where), places=9)
        self.assertAlmostEqual(r["details"]["waist_diameter_um"], 2e3 * w * f / math.hypot(s - f, zr), places=9)

    def test_expander_and_rejected_designs(self):
        m = dg.evaluate("expander", DESIGN["expander"])["metrics"]
        self.assertAlmostEqual(m["clip_loss_max"], math.exp(-2 * (22.9 / m["output_diameter_mm"]) ** 2), places=12)
        self.assertAlmostEqual(m["output_diameter_mm"], 8, places=2)
        self.assertEqual(m["magnification"], 4)
        bad = dg.evaluate("expander_tube", DESIGN["expander_tube"] | {"f1_mm": 6.0, "f2_mm": 24.0, "spacing_mm": 30.0})
        self.assertFalse(bad["valid"])
        self.assertTrue(bad["errors"])
        self.assertEqual(bad["metrics"]["buildable"], 0)
        self.assertIsNone(bad["metrics"]["tube_length_mm"])
        self.assertFalse(dg.evaluate("scan", DESIGN["scan"] | {"objective_NA": 1.4})["valid"])


FAULTS = [
    ("beam_focus", {"lens_to_target_mm": 104.0}, "focus_position_error", ["lens_to_target_mm"]),
    ("beam_focus", {"ca_mm": 5.0}, "aperture_undersized", ["ca_mm"]),
    ("expander", {"spacing_mm": 256.0}, "relay_spacing_error", ["spacing_mm"]),
    ("expander", {"f2_mm": 150.0, "spacing_mm": 200.0}, "wrong_magnification", ["f1_mm", "f2_mm"]),
    ("expander", {"input_diameter_mm": 3.0}, "beam_diameter_error", ["input_diameter_mm"]),
    ("expander", {"ca2_mm": 11.4}, "aperture_undersized", ["ca2_mm"]),
    ("expander_tube", {"wall_mm": 5.0}, "mechanical_dimension_error", ["wall_mm"]),
    ("expander_tube", {"tube_wall_mm": 5.0}, "mechanical_dimension_error", ["tube_wall_mm"]),
    ("expander_tube", {"lens1_diameter_mm": 38.1}, "mechanical_dimension_error", ["lens1_diameter_mm"]),
    ("expander_tube", {"f1_mm": -50.0, "spacing_mm": 150.0, "edge1_mm": 1.0}, "mechanical_dimension_error", ["edge1_mm"]),
    ("expander_tol", {"focal_tolerance_rel": 0.02}, "tolerance_too_loose", ["focal_tolerance_rel"]),
    ("expander_tol", {"spacing_tolerance_mm": 3.0}, "tolerance_too_loose", ["spacing_tolerance_mm"]),
    ("expander_tol", {"decentre_tolerance_mm": 0.3}, "tolerance_too_loose", ["decentre_tolerance_mm"]),
    ("scan", {"relay_spacing_mm": 312.0}, "relay_spacing_error", ["relay_spacing_mm"]),
    ("scan", {"galvo_to_scan_lens_mm": 87.0}, "pupil_conjugation_error", ["galvo_to_scan_lens_mm"]),
    ("scan", {"tube_to_objective_mm": 255.0}, "pupil_conjugation_error", ["tube_to_objective_mm"]),
    ("scan", {"tube_lens_f_mm": 300.0, "relay_spacing_mm": 375.0, "tube_to_objective_mm": 300.0}, "wrong_magnification",
     ["scan_lens_f_mm", "tube_lens_f_mm"]),
    ("scan", {"beam_diameter_galvo_mm": 5.9}, "beam_diameter_error", ["beam_diameter_galvo_mm"]),
    ("scan", {"galvo_separation_mm": 12.0}, "mirror_separation_excess", ["galvo_separation_mm"]),
    ("scan", {"scan_half_angle_deg": 1.7}, "scan_angle_error", ["scan_half_angle_deg"]),
    ("scan", {"scan_lens_ca_mm": 7.5}, "aperture_undersized", ["scan_lens_ca_mm"]),
    ("scan", {"tube_lens_ca_mm": 15.0}, "aperture_undersized", ["tube_lens_ca_mm"]),
]


class InjectedFaults(unittest.TestCase):
    def test_reference_designs_are_compliant(self):
        for kind in dg.KINDS:
            r = dg.diagnose(case(kind))
            self.assertEqual((r["status"], r["root_causes"], r["limits"], r["evaluations"]), ("compliant", [], [], 1), kind)

    def test_single_faults(self):
        for kind, change, cause, parameters in FAULTS:
            with self.subTest(kind=kind, change=change):
                r = dg.diagnose(case(kind, change))
                self.assertIn(r["status"], ("identified", "ambiguous"))
                self.assertEqual(names(r), [(cause, parameters)])
                self.assertEqual(r["limits"], [])
                best = r["corrective_candidates"][0]
                self.assertTrue(best["sufficient"])
                fixed = r["design"] | {k: v["to"] for k, v in best["changes"].items()}    # recalculated here again
                again = dg.diagnose(case(kind) | {"design": fixed})
                self.assertEqual(again["status"], "compliant")

    def test_two_faults_and_a_hidden_fault(self):
        r = dg.diagnose(case("scan", {"relay_spacing_mm": 312.0, "galvo_separation_mm": 14.0}))
        self.assertEqual({c for c, _ in names(r)}, {"relay_spacing_error", "mirror_separation_excess"})
        by = {c["cause"]: c["explains"] for c in r["root_causes"]}
        self.assertIn("R6", by["relay_spacing_error"])
        self.assertNotIn("R6", by["mirror_separation_excess"])
        # the converging beam is small at lens 2, so the small aperture shows only after the spacing is right
        c = case("expander", {"spacing_mm": 200.0, "ca2_mm": 11.4}, {"divergence_mrad": None})
        self.assertNotIn("R4", dg.diagnose(c)["failed"])
        self.assertEqual({c for c, _ in names(dg.diagnose(c))}, {"relay_spacing_error", "aperture_undersized"})

    def test_every_diagnosis_is_complete(self):
        r = dg.diagnose(case("scan", {"galvo_to_scan_lens_mm": 87.0}))
        self.assertEqual([d["requirement"] for d in r["diagnoses"]], r["failed"])
        for d in r["diagnoses"]:
            self.assertEqual(d["required"]["unit"], dg.METRICS["scan"][d["metric"]][0])
            self.assertAlmostEqual(d["violation"]["absolute"], abs(d["calculated"]["value"] - d["violation"]["limit"]))
            self.assertTrue(d["explanation"] and d["assumptions"] and d["corrective_parameters"])
            self.assertTrue(d["evidence"]["controlled_changes"] and d["evidence"]["sensitivities"])
        walk = {s["parameter"]: s["elasticity"] for s in dg.diagnose(case("scan", {"galvo_separation_mm": 12.0}))["sensitivities"]
                if s["metric"] == "pupil_walk_pct"}
        self.assertAlmostEqual(walk["galvo_separation_mm"], 1, places=6)                  # walk is linear in the separation
        self.assertAlmostEqual(walk["tube_lens_f_mm"], 1, places=2)

    def test_loosest_tolerance_is_a_real_boundary(self):
        c = case("expander_tol", {"focal_tolerance_rel": 0.02})
        best = dg.diagnose(c)["corrective_candidates"][0]["changes"]["focal_tolerance_rel"]["to"]
        self.assertGreaterEqual(dg.evaluate("expander_tol", c["design"] | {"focal_tolerance_rel": best})["metrics"]["yield"], 0.9)
        self.assertLess(dg.evaluate("expander_tol", c["design"] | {"focal_tolerance_rel": best + 0.02 / 64})["metrics"]["yield"], 0.9)


class Honesty(unittest.TestCase):
    def test_equivalent_causes_are_reported_as_ambiguous(self):
        r = dg.diagnose(case("beam_focus", {"input_diameter_mm": 2.0, "lens_to_target_mm": 100.0}))
        self.assertEqual(r["status"], "ambiguous")
        found = {c for c, _ in names(r)} | {c for a in r["alternative_explanations"] for c in a["causes"]}
        self.assertEqual(found, {"beam_diameter_error", "wrong_focal_length"})

    def test_unexplained_failure_names_no_cause(self):
        c = case("expander", limits={"length_mm": (None, 70), "output_diameter_mm": None, "divergence_mrad": None})
        r = dg.diagnose(c)                                       # no allowed 4x pair is this short, and no law is tested
        self.assertEqual((r["status"], r["root_causes"], r["limits"]), ("not_identified", [], []))
        self.assertFalse(r["diagnoses"][0]["root_cause_supported"])
        self.assertIn("not identified", r["diagnoses"][0]["explanation"])

    def test_unknown_metric_is_not_evaluated(self):
        c = case("expander")
        c["requirements"].append({"id": "X", "metric": "spherical_aberration_waves", "min": None, "max": 0.1})
        r = dg.diagnose(c)
        self.assertEqual((r["status"], r["not_evaluable"]), ("not_evaluable", ["X"]))

    def test_fixed_parameters_and_bounds(self):
        c = case("scan", {"tube_lens_ca_mm": 15.0})
        del c["adjustable"]["tube_lens_ca_mm"]
        r = dg.diagnose(c)
        self.assertEqual(names(r), [("aperture_undersized", ["tube_lens_ca_mm"])])
        self.assertFalse(r["corrective_candidates"][0]["allowed"])
        self.assertEqual(r["corrective_candidates"][0]["not_allowed_because"], ["tube_lens_ca_mm is fixed"])
        c = case("expander", {"spacing_mm": 256.0})
        c["adjustable"]["spacing_mm"] = {"min": 252.0, "max": 300.0}
        self.assertFalse(dg.diagnose(c)["corrective_candidates"][0]["allowed"])

    def test_evaluation_limit(self):
        r = dg.diagnose(case("scan", {"galvo_separation_mm": 12.0}), max_evaluations=2)
        self.assertFalse(r["search_complete"])
        self.assertLessEqual(r["evaluations"], 2)
        self.assertEqual(r["root_causes"], [])
        with self.assertRaises(ValueError):
            dg.diagnose(case("scan"), max_evaluations=0)

    def test_invalid_cases(self):
        good = case("expander")
        for change in ({"kind": "telescope"}, {"design": {}}, {"design": good["design"] | {"f1_mm": float("nan")}},
                       {"design": good["design"] | {"colour": 1}}, {"requirements": []},
                       {"requirements": [{"id": "A", "metric": "length_mm"}]},
                       {"requirements": [{"id": "A", "metric": "length_mm", "min": 5, "max": 1}]},
                       {"requirements": [{"id": "A", "metric": "length_mm", "max": 1, "units": "m"}]},
                       {"requirements": good["requirements"] + [good["requirements"][0]]},
                       {"adjustable": {"f1_mm": {"min": 3}}}, {"adjustable": {"colour": {"values": [1]}}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                dg.diagnose(good | change)


class Limits(unittest.TestCase):
    def one(self, c, quantity):
        found = {x["quantity"]: x for x in dg.diagnose(c)["limits"]}
        self.assertIn(quantity, found)
        self.assertEqual(dg.diagnose(c)["status"], "requirements_conflict")
        return found[quantity]["best_reachable"]

    def test_laws(self):
        v = self.one(case("expander", limits={"divergence_mrad": (None, 0.07)}), "divergence_mrad")
        self.assertAlmostEqual(v, 1e3 * 1064e-6 / (math.pi * 4.25), places=12)
        self.assertLess(self.one(case("expander", limits={"length_mm": (None, 60)}), "length_mm"), 75)   # -25 and 100 mm
        self.assertAlmostEqual(self.one(case("expander_tube", limits={"tube_outer_diameter_mm": (None, 19)}),
                                        "tube_outer_diameter_mm"), 19.05 + 2 * 2.6 + 0.2)
        self.assertAlmostEqual(self.one(case("scan", {"objective_NA": 1.4}), "na_margin"), -0.067)
        self.assertAlmostEqual(self.one(case("scan", {"beam_diameter_galvo_mm": 6.4}, {"pupil_fill": (1.2, 1.3)}), "transmission"),
                               1 - math.exp(-2 / 1.44), places=12)
        self.assertLess(self.one(case("scan", limits={"fov_full_um": (1600, None)}), "fov_full_um"), 1600)
        self.assertGreater(self.one(case("scan", limits={"fov_full_um": (1000, None), "pupil_walk_pct": (None, 1)}),
                                    "pupil_walk_pct"), 1)

    def test_no_limit_excludes_a_design_that_exists(self):
        """Requirements drawn tightly around random designs, with those designs on the edge of their bounds."""
        rng, tested = np.random.default_rng(20261222), 0
        for kind in ("expander", "expander_tube", "scan"):
            for _ in range(400):
                d = {k: float(rng.choice(ADJUSTABLE[kind][k]["values"])) if "values" in ADJUSTABLE[kind].get(k, {})
                     else v * float(rng.uniform(0.7, 1.4)) for k, v in DESIGN[kind].items()}
                if kind != "scan":
                    d["spacing_mm"] = max(1.0, d["f1_mm"] + d["f2_mm"]) * float(rng.uniform(0.97, 1.03))
                else:
                    d["n_medium"] = 1.6
                    d["galvo_to_scan_lens_mm"] = d["scan_lens_f_mm"] * float(rng.uniform(0.9, 1.1))
                    d["relay_spacing_mm"] = (d["scan_lens_f_mm"] + d["tube_lens_f_mm"]) * float(rng.uniform(0.98, 1.02))
                    d["tube_to_objective_mm"] = d["tube_lens_f_mm"] * float(rng.uniform(0.9, 1.1))
                r = dg.evaluate(kind, d)
                if not r["valid"]:
                    continue
                adjustable = {k: a if "values" in a else {"min": d[k], "max": d[k] * 1.5} if rng.random() < 0.5 else
                              {"min": d[k] / 1.5, "max": d[k]} for k, a in ADJUSTABLE[kind].items()}
                reqs = [{"id": k, "metric": k, "min": v - 1e-9 * abs(v), "max": v + 1e-9 * abs(v)} for k, v in r["metrics"].items()]
                self.assertEqual(dg.analytic_limits({"kind": kind, "design": d, "requirements": reqs, "adjustable": adjustable}), [])
                tested += 1
        self.assertGreater(tested, 700)


class Contract(unittest.TestCase):
    def test_input_untouched_and_repeatable(self):
        c = case("scan", {"galvo_separation_mm": 12.0})
        before = copy.deepcopy(c)
        a, b = dg.diagnose(c), dg.diagnose(c)
        self.assertEqual(c, before)
        self.assertEqual(json.dumps(a, allow_nan=False), json.dumps(b, allow_nan=False))
        self.assertEqual(a["design"], before["design"])

    def test_external_evaluator_sees_every_calculation(self):
        calls = []

        def counted(design):
            calls.append(design)
            r = dg.evaluate("scan", design)
            return {k: r[k] for k in ("valid", "errors", "metrics")}
        r = dg.diagnose(case("scan", {"tube_lens_ca_mm": 15.0}), counted)
        self.assertEqual(len(calls), r["evaluations"])
        self.assertEqual(names(r), [("aperture_undersized", ["tube_lens_ca_mm"])])

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as t:
            f, o = Path(t) / "case.json", Path(t) / "out.json"
            f.write_text(json.dumps(case("expander", {"spacing_mm": 256.0})), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main([str(f), "--json", str(o)]), 0)
            self.assertIn("Lens spacing departs from the afocal spacing", out.getvalue())
            self.assertEqual(json.loads(o.read_text(encoding="utf-8"))["schema"], dg.SCHEMA)
            f.write_text("{}", encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main([str(f)]), 2)

    def test_engines_do_not_import_the_application(self):
        for f in Path(dg.__file__).parent.glob("*.py"):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom):
                    self.assertNotIn((node.module or "").split(".")[0], ("gui", "app", "assistant"), f.name)

    @unittest.skipUnless(EXAMPLES.is_dir(), "examples not present next to the tests")
    def test_stored_examples(self):
        files = sorted(EXAMPLES.glob("*.json"))
        self.assertGreaterEqual(len(files), 6)
        for f in files:
            r = dg.diagnose(json.loads(f.read_text(encoding="utf-8")))
            self.assertEqual(dg.render_text(r), f.with_suffix(".txt").read_text(encoding="utf-8"), f.name)


if __name__ == "__main__":
    unittest.main()
