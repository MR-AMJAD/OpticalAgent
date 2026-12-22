"""Contradictory specifications, input order, locked parts, margins, and the clipping of small off-centre beams."""
import copy
import json
import math
import random
import unittest

import numpy as np

import opticalagent.diagnosis as dg
import opticalagent.redesign as rd
from opticalagent.microscope.scanning import gaussian_in_disc
from test_diagnosis import case, names


def locked(c, *keys):
    for k in keys:
        del c["adjustable"][k]
    return c


def shuffled(x, rnd):
    """The same case written in another way: keys, requirements and listed values in another order, whole numbers as integers."""
    if isinstance(x, dict):
        return {k: rnd.sample(x[k], len(x[k])) + x[k][:1] if k == "values" else shuffled(x[k], rnd) for k in rnd.sample(list(x), len(x))}
    if isinstance(x, list):
        return [shuffled(v, rnd) for v in rnd.sample(x, len(x))]
    return int(x) if isinstance(x, float) and x == int(x) and rnd.random() < 0.5 else x


class Contradictions(unittest.TestCase):
    def test_contradiction_alone_names_no_cause(self):
        for c, core in ((case("expander", limits={"divergence_mrad": (None, 0.07)}), {"R2", "R4"}),
                        (case("expander", limits={"length_mm": (None, 60)}), {"R1", "R6"}),
                        (case("scan", {"beam_diameter_galvo_mm": 6.4}, {"pupil_fill": (1.2, 1.3)}), {"R2", "R5"}),
                        (case("scan", limits={"fov_full_um": (1600, None)}), {"R2", "R3"}),
                        (case("beam_focus", limits={"spot_diameter_um": (1, 2)}), {"R1"})):
            r = dg.diagnose(c)
            self.assertEqual((r["status"], r["root_causes"]), ("requirements_conflict", []))
            f = r["findings"]
            self.assertEqual([set(x["requirements"]) for x in f["contradictory_specifications"]], [core])
            self.assertEqual(f["supported_root_causes"], [])
            self.assertTrue(all(p["reason"] for p in f["possible_contributing_factors"]))

    def test_independent_fault_beside_a_contradiction_is_kept(self):
        for change, cause in (({"spacing_mm": 256.0}, ("relay_spacing_error", ["spacing_mm"])),
                              ({"ca2_mm": 11.4}, ("aperture_undersized", ["ca2_mm"]))):
            r = dg.diagnose(case("expander", change, {"divergence_mrad": (None, 0.07)}))
            self.assertEqual((r["status"], names(r)), ("requirements_conflict", [cause]))
            self.assertNotIn("R4", r["root_causes"][0]["explains"])
            self.assertIn("outside the contradiction", r["root_causes"][0]["explanation"])
            self.assertIn("R4", [u["requirement"] for u in r["findings"]["unresolved_causes"]])
            self.assertTrue(all(not c["sufficient"] for c in r["tested_causes"]))        # no change meets contradictory requirements

    def test_several_faults_that_one_driven_parameter_explains_are_not_claimed(self):
        """The scan angle was raised for a field that the scanner cannot give; walk and clipping only follow from it."""
        r = dg.diagnose(case("scan", {"scan_half_angle_deg": 7.5}, {"fov_full_um": (1600, None)}))
        self.assertIn("R4", r["failed"])
        self.assertEqual((r["status"], r["root_causes"]), ("requirements_conflict", []))
        self.assertTrue(r["findings"]["possible_contributing_factors"])
        self.assertIn("R4", [v["requirement"] for v in r["findings"]["demonstrated_violations"]])

    def test_a_fixed_part_is_no_contradiction(self):
        c = locked(case("expander", {"ca2_mm": 7.5}), "ca2_mm")
        r = dg.diagnose(c)
        self.assertEqual(names(r), [("aperture_undersized", ["ca2_mm"])])
        self.assertEqual((r["limits"][0]["scope"], r["limits"][0]["depends_on"]), ("fixed_parts", ["ca2_mm"]))
        self.assertEqual(r["findings"]["contradictory_specifications"], [])
        self.assertEqual(rd.redesign(c)["status"], "infeasible")

    def test_a_design_on_every_limit_is_never_excluded(self):
        rng, n = np.random.default_rng(5), 0
        for kind in dg.KINDS[:3] + ("scan",):
            for _ in range(60):
                c = case(kind)
                for k, a in c["adjustable"].items():
                    if "values" not in a:
                        c["design"][k] *= float(rng.uniform(0.9, 1.1))
                for k in rng.choice(list(c["adjustable"]), 4, replace=False):
                    del c["adjustable"][str(k)]
                r = dg.evaluate(kind, c["design"])
                if r["valid"]:
                    c["requirements"] = [{"id": k, "metric": k, "min": v if i % 2 else None, "max": None if i % 2 else v}
                                         for i, (k, v) in enumerate(r["metrics"].items())]
                    self.assertEqual(dg.analytic_limits(dg.canonical_case(c)), [], (kind, c))
                    n += 1
        self.assertGreater(n, 200)


class Order(unittest.TestCase):
    CASES = [case("beam_focus", {"lens_to_target_mm": 104.0}), case("expander", {"spacing_mm": 256.0, "ca2_mm": 11.4}),
             case("expander_tube", {"wall_mm": 5.0, "spacing_mm": 254.0}), case("expander_tol", {"focal_tolerance_rel": 0.02}),
             case("scan", {"relay_spacing_mm": 312.0, "galvo_separation_mm": 14.0}), case("scan", {"tube_lens_ca_mm": 15.0}),
             case("expander", {"spacing_mm": 256.0}, {"divergence_mrad": (None, 0.07)}),
             locked(case("scan", {"galvo_separation_mm": 11.0}), "galvo_separation_mm")]

    def test_the_order_of_a_case_does_not_matter(self):
        rnd = random.Random(20261222)
        for i, c in enumerate(self.CASES):
            ranking = ("fewest_changes", "robust")[i % 2]
            a = rd.redesign(c, ranking=ranking)
            for _ in range(3):
                b = rd.redesign(shuffled(c, rnd), ranking=ranking)
                self.assertEqual((b["semantic_sha256"], b["case_sha256"]), (a["semantic_sha256"], a["case_sha256"]), c["kind"])
                for k in ("status", "recommended", "alternatives", "relaxed_alternatives", "diagnosis", "trace"):
                    self.assertEqual(json.dumps(b[k], sort_keys=True), json.dumps(a[k], sort_keys=True), k)

    def test_a_different_case_has_a_different_digest(self):
        c = copy.deepcopy(self.CASES[1])
        a = rd.redesign(c)
        c["requirements"][0]["max"] += 0.001
        self.assertNotEqual(rd.redesign(c)["semantic_sha256"], a["semantic_sha256"])

    def test_meaningful_sequences_keep_their_order(self):
        c = copy.deepcopy(self.CASES[1])
        c["requirements"].reverse()
        r = rd.redesign(c)
        self.assertEqual(r["case"], c)
        self.assertEqual([t["n"] for t in r["trace"]], list(range(1, r["evaluations"] + 1)))
        self.assertTrue(rd.replay(json.loads(json.dumps(r, sort_keys=True)))["semantically_identical"])
        self.assertNotEqual(dg.semantic_digest([1, 2]), dg.semantic_digest([2, 1]))
        self.assertEqual(dg.semantic_digest({"a": 1, "b": 0.1 + 0.2}), dg.semantic_digest({"b": 0.3, "a": 1}))

    def test_no_runtime_in_a_result(self):
        r = rd.redesign(self.CASES[1])
        self.assertTrue(r["reproducible"])
        self.assertFalse([k for k in json.loads(json.dumps(r)) if "time" in k or "date" in k])
        self.assertFalse(rd.redesign(self.CASES[1], time_limit_s=0.0)["reproducible"])


class LockedParts(unittest.TestCase):
    def test_compensation_with_the_only_free_parameter(self):
        """Lens, target and aperture are fixed; the beam must be found between two regions where the spot is too small."""
        c = case("beam_focus", {"wavelength_nm": 1700.0, "input_diameter_mm": 5.9, "waist_to_lens_mm": 216.0, "f_mm": 50.0,
                                "lens_to_target_mm": 46.8}, {"spot_diameter_um": (284, 347), "clip_loss_max": (None, 2e-3)})
        r = rd.redesign(locked(c, "f_mm", "lens_to_target_mm", "ca_mm"))
        self.assertEqual((r["status"], list(r["recommended"]["changes"])), ("corrected", ["input_diameter_mm"]))

    def test_compensation_of_a_fixed_faulty_distance(self):
        c = locked(case("scan", {"galvo_to_scan_lens_mm": 87.0}, {"telecentricity_mrad": (None, 10)}), "galvo_to_scan_lens_mm")
        r = rd.redesign(c)
        self.assertEqual(r["status"], "corrected")
        self.assertNotIn("galvo_to_scan_lens_mm", r["recommended"]["changes"])
        self.assertEqual(names(r["diagnosis"]), [("pupil_conjugation_error", ["galvo_to_scan_lens_mm"])])

    def test_an_exhausted_budget_never_proves_infeasibility(self):
        c = locked(case("scan", {"tube_lens_ca_mm": 15.0, "galvo_separation_mm": 14.0}, {"transmission": (0.85, None)}), "tube_lens_ca_mm")
        full = rd.redesign(c)
        self.assertEqual(full["status"], "corrected")
        for n in (1, 2, 3, 5, 8, 12, 20):
            r = rd.redesign(c, max_evaluations=n)
            self.assertIn(r["status"], ("corrected", "unresolved"))
            self.assertFalse(r["search"]["infeasibility_proven"])

    def test_complete_enumeration_is_a_proof(self):
        c = case("expander", {"ca2_mm": 11.4, "input_diameter_mm": 2.3}, {"output_diameter_mm": (7.5, 9.5), "clip_loss_max": (None, 1e-3)})
        c["adjustable"] = {"ca1_mm": {"values": [7.5, 11.4]}, "ca2_mm": {"values": [11.4, 15.0]}}
        r = rd.redesign(c)
        self.assertEqual(r["status"], "infeasible")
        self.assertTrue(r["search"]["infeasibility_proven"])
        for a in (7.5, 11.4):
            for b in (11.4, 15.0):
                m = dg.evaluate("expander", c["design"] | {"ca1_mm": a, "ca2_mm": b})["metrics"]
                self.assertGreater(m["clip_loss_max"], 1e-3)


class Margins(unittest.TestCase):
    def test_every_hard_requirement_has_a_row(self):
        r = rd.redesign(case("scan", {"galvo_separation_mm": 12.0}))
        rows = r["recommended"]["verification"]["margins"]
        self.assertEqual({q["id"] for q in rows}, {f"R{i}" for i in range(1, 10)})
        by = {q["metric"]: q for q in rows}
        m = r["recommended"]["verification"]["metrics"]
        self.assertAlmostEqual(by["pupil_fill"]["normalized_margin"], min(m["pupil_fill"] - 0.75, 0.85 - m["pupil_fill"]) / 0.05)
        self.assertAlmostEqual(by["transmission"]["normalized_margin"], (m["transmission"] - 0.94) / 0.06)
        self.assertAlmostEqual(by["pupil_walk_pct"]["normalized_margin"], (5 - m["pupil_walk_pct"]) / 5)
        self.assertEqual(rows[0]["normalized_margin"], min(q["normalized_margin"] for q in rows))
        tube = dg.diagnose(case("expander_tube"))["margins"]
        self.assertFalse(next(q for q in tube if q["metric"] == "buildable")["applicable"])

    def test_robust_ranking_is_selectable(self):
        for c in (case("scan", {"galvo_separation_mm": 12.0}), case("expander_tube", {"wall_mm": 5.0})):
            a, b = (rd.redesign(c, ranking=k)["recommended"] for k in ("fewest_changes", "robust"))
            self.assertGreater(b["smallest_margin"]["margin"], 1.2 * a["smallest_margin"]["margin"])
            self.assertLessEqual(a["changed_parameters"], b["changed_parameters"])
            self.assertTrue(b["verification"]["ok"])
        with self.assertRaises(ValueError):
            rd.redesign(c, ranking="best")

    def test_nominal_margin_is_not_called_manufacturing_robustness(self):
        p = rd.redesign(case("expander", {"spacing_mm": 256.0}), ranking="robust")["recommended"]
        self.assertTrue(p["nominal_feasibility"])
        self.assertEqual((p["manufacturing"]["state"], p["manufacturing"]["yield"]), ("not assessed", None))
        p = rd.redesign(case("expander_tol", {"focal_tolerance_rel": 0.02}))["recommended"]
        self.assertEqual(p["manufacturing"]["state"], "demonstrated for the stated tolerances")
        self.assertGreaterEqual(p["manufacturing"]["yield"], 0.9)


class Clipping(unittest.TestCase):
    def test_small_beams_off_centre(self):
        """Against strips across the beam: exact in one direction (erf), quadrature in the other."""
        self.assertAlmostEqual(gaussian_in_disc(0.5, 12, 16), 1.0, places=12)
        self.assertAlmostEqual(gaussian_in_disc(0.01, 1.0, 1.0), 0.5, places=2)
        self.assertEqual(gaussian_in_disc(0.5, 40, 16), 0.0)
        x, wgt = np.polynomial.legendre.leggauss(400)
        for w in (0.02, 0.1, 0.4, 1.0, 3.0):
            for h in (0.0, 0.3, 0.9, 1.0, 1.1, 1.5):
                if h - 6 * w >= 1:
                    self.assertLess(gaussian_in_disc(w, h, 1.0), 1e-15)
                    continue
                lo, hi = math.asin(max(-1, h - 6 * w)), math.asin(min(1, h + 6 * w))
                t = lo + (hi - lo) * (x + 1) / 2
                rows = [math.exp(-2 * (math.sin(a) - h) ** 2 / w ** 2) * math.erf(math.sqrt(2) * math.cos(a) / w) * math.cos(a) for a in t]
                self.assertAlmostEqual(gaussian_in_disc(w, h, 1.0), math.sqrt(2 / math.pi) / w * (hi - lo) / 2 * float(wgt @ rows), places=11)


if __name__ == "__main__":
    unittest.main()
