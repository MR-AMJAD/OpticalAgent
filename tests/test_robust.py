"""As-built assemblies, random numbers and confidence bounds: hand calculations and independent methods."""
import copy
import math
import unittest

import numpy as np

from opticalagent.components import Catalog
from opticalagent.coupled import evaluate, example, resolve, validate, with_values
from opticalagent.coupled import optics as op
from opticalagent.coupled.engine import required_lateral
from opticalagent.coupled.layout import place
from opticalagent.optimize.model import Architecture
from opticalagent.optimize.problem import prepare
from opticalagent.robust import statistics as st, study, studies, validate as check_study
from opticalagent.robust.asbuilt import AsBuilt, NoTolerance, stream
from opticalagent.robust.engine import verdict
from opticalagent.robust.study import StudyError, prepare as prepare_study

CAT = Catalog.load()


def design(name="galilean_4x", movable=True, only=None, pick=None):
    """A design of a study and its as-built model; ``only`` keeps some variations."""
    s = prepare_study(study(name))
    p = prepare(s["problem"], CAT)
    i = 1 if name in ("galilean_4x", "tight_magnification") else 0
    a = Architecture(p["architectures"][i], p, CAT)
    if pick is None:
        want = {"lens L1": "SYN-PCV-24-48-NIR", "lens L2": "SYN-PCX-24-192-NIR", "orientation L1": "L1 reversed", "orientation L2": "L2 reversed",
                "thread margin": "thread starts 3 mm before the ring", "spacer": "stock spacer", "holder of 2": "cell adjustable sideways" if movable else "fixed cell"}
        pick = tuple([o["label"] for o in v["options"]].index(want[v["name"]]) for v in a.choices)
    d = a.evaluate(pick, tuple(v.get("start", (v["min"] + v["max"]) / 2) for v in a.ranges))
    d["facts"] = a.facts(pick, 0)
    return a, d, AsBuilt(a, d, [v for v in s["variation"] if only is None or v["id"] in only])


def movable_config():
    c = resolve(example("keplerian_4x_cells"), CAT)
    c["stack"][3].update(outer_diameter_mm=31.2, lateral_travel_mm=0.35)
    return c


# an independent exact ray trace through spheres and planes that may be displaced and tilted
def skew_trace(surf, p, d):
    p, d = np.array(p, float), np.array(d, float) / np.linalg.norm(d)
    for s in surf:
        v, r = np.array([s["offset"], s["offset_y"], s["z"]]), s["radius"]
        axis = np.array([s["tilt"], s["tilt_y"], 1.0]) / math.sqrt(1 + s["tilt"] ** 2 + s["tilt_y"] ** 2)      # positive tilt: rear end of the lens towards +x
        if math.isinf(r):
            t, n = np.dot(v - p, axis) / np.dot(d, axis), axis
            p = p + t * d
        else:
            c = v + r * axis
            b, q = np.dot(p - c, d), np.dot(p - c, p - c) - r * r
            root = math.sqrt(b * b - q)
            t = min((-b - root, -b + root), key=lambda t: abs((p + t * d)[2] - s["z"]))
            p = p + t * d
            n = (p - c) / r
        n = n if np.dot(n, d) > 0 else -n
        k = s["n1"] / s["n2"]
        cos = np.dot(n, d)
        d = k * d + (math.sqrt(1 - k * k * (1 - cos * cos)) - k * cos) * n
    return p, d


class TwoPlanes(unittest.TestCase):
    """The extension of the coupled model to the second transverse plane and to a lateral adjustment."""

    def test_both_planes_behave_alike(self):
        c = resolve(example("keplerian_4x_cells"), CAT)
        a = evaluate(with_values(c, {"lenses/L1/decenter_mm": 0.03, "lenses/L2/tilt_mrad": 2.0, "source/angle_mrad": 0.4}), CAT)["optics"]
        c["lenses"][0]["decenter_y_mm"], c["lenses"][1]["tilt_y_mrad"], c["source"]["angle_y_mrad"] = 0.03, 2.0, 0.4
        b = evaluate(c, CAT)["optics"]
        self.assertAlmostEqual(abs(a["beam"]["output_pointing_mrad"]), abs(b["beam"]["output_pointing_mrad"]), 12)
        self.assertAlmostEqual(a["beam"]["output_center_mm"], b["beam"]["output_center_y_mm"], 12)
        for x, y in zip(a["clipping"]["apertures"], b["clipping"]["apertures"]):
            self.assertAlmostEqual(x["loss"], y["loss"], 14)

    def test_displacement_by_hand(self):
        """A thin lens displaced by d turns the beam by d / f.  3 and 4 in the two planes give 5."""
        c = resolve(example("focusing_with_stop"), CAT)
        f = evaluate(c, CAT)["quantities"]["effective_focal_length_mm"]["value"]
        c["lenses"][0].update(decenter_mm=0.03, decenter_y_mm=0.04)
        b = evaluate(c, CAT)["optics"]["beam"]
        self.assertAlmostEqual(b["output_pointing_mrad"], 1e3 * 0.05 / f, 10)
        self.assertAlmostEqual(b["output_pointing_y_mrad"] / b["output_pointing_x_mrad"], 4 / 3, 10)

    def test_lateral_adjustment_is_exact(self):
        c = movable_config()
        c["lenses"][0].update(decenter_mm=0.05, decenter_y_mm=-0.02, tilt_y_mrad=1.0)
        c["source"].update(angle_mrad=0.3)
        r = required_lateral(c)
        self.assertAlmostEqual(abs(r["factor_mrad_per_mm"]), 1e3 / 192.0, delta=0.03)          # 1 / f of the second lens alone
        c["lenses"][1].update(decenter_mm=r["required_mm"][0], decenter_y_mm=r["required_mm"][1])
        self.assertLess(abs(evaluate(c, CAT)["optics"]["beam"]["output_pointing_mrad"]), 1e-10)
        self.assertIsNone(required_lateral(resolve(example("keplerian_4x_cells"), CAT)))

    def test_travel_needs_room(self):
        c = movable_config()                                     # bore 32.1, cell 31.2: 0.45 mm of clearance, 0.35 mm of travel, 0.02 mm to be left
        row = next(k for k in evaluate(c, CAT)["checks"] if k["check"] == "lateral_travel_room")
        self.assertAlmostEqual(row["margin"], 0.45 - 0.35 - 0.02, 9)
        c["stack"][3]["lateral_travel_mm"] = 0.44
        self.assertEqual(evaluate(c, CAT)["status"], "infeasible")
        c["stack"][3]["lateral_travel_mm"] = None
        self.assertEqual(next(k for k in evaluate(c, CAT)["checks"] if k["check"] == "lateral_travel_room")["state"], "unknown")
        c["stack"][0]["lateral_travel_mm"] = c["stack"][3]["lateral_travel_mm"] = 0.1
        self.assertTrue(any("only one cell" in e for e in validate({k: v for k, v in c.items()})))

    def test_direction_agrees_with_exact_skew_rays(self):
        """The first-order beam direction of 40 random assemblies against exact rays through displaced and tilted spheres."""
        rng = np.random.default_rng(3)
        c0 = movable_config()
        for _ in range(40):
            c = copy.deepcopy(c0)
            for e in c["lenses"]:
                e.update(dict(zip(("decenter_mm", "decenter_y_mm"), rng.uniform(-0.2, 0.2, 2))), tilt_mrad=rng.uniform(-2, 2), tilt_y_mrad=rng.uniform(-2, 2))
            c["source"].update(offset_mm=rng.uniform(-0.1, 0.1), angle_mrad=rng.uniform(-0.3, 0.3), offset_y_mm=rng.uniform(-0.1, 0.1), angle_y_mrad=rng.uniform(-0.3, 0.3))
            surf = op.surfaces(c, place(c, 1))
            end, s = op.Beam(c["source"], surf).segments[-1], c["source"]
            u = (s["angle_mrad"] * 1e-3, s["angle_y_mrad"] * 1e-3)
            p, d = skew_trace(surf, (s["offset_mm"] - 5 * u[0], s["offset_y_mm"] - 5 * u[1], surf[0]["z"] - 5), (*u, 1.0))
            self.assertAlmostEqual(1e3 * d[0] / d[2], 1e3 * end[4], delta=2e-3)
            self.assertAlmostEqual(1e3 * d[1] / d[2], 1e3 * end[6], delta=2e-3)


class Bounds(unittest.TestCase):
    def test_closed_forms(self):
        """All n pass: the lower bound is alpha^(1/n).  None passes: the upper bound is 1 - alpha^(1/n)."""
        for n in (10, 400, 10000):
            self.assertAlmostEqual(st.lower_bound(n, n, 0.95), 0.05 ** (1 / n), 10)
            self.assertAlmostEqual(st.upper_bound(0, n, 0.95), 1 - 0.05 ** (1 / n), 10)
        self.assertEqual((st.lower_bound(0, 9, 0.9), st.upper_bound(9, 9, 0.9)), (0.0, 1.0))

    def test_defining_equation(self):
        """At the bound, the observed number or more has exactly the probability alpha; summed here with whole numbers."""
        for k, n in ((95, 100), (19, 20), (57, 60)):
            p = st.lower_bound(k, n, 0.95)
            self.assertAlmostEqual(math.fsum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1)), 0.05, 10)

    def test_against_scipy(self):
        try:
            from scipy.stats import beta
        except ImportError:
            self.skipTest("scipy is not installed")
        for k, n in ((9512, 10000), (9999, 10000), (300, 1000), (1, 50)):
            self.assertAlmostEqual(st.lower_bound(k, n, 0.9875), beta.ppf(0.0125, k, n - k + 1), 9)
            self.assertAlmostEqual(st.upper_bound(k, n, 0.9875), beta.ppf(0.9875, k + 1, n - k), 9)

    def test_coverage(self):
        """With a true yield of 95 % the statement 'at least 95 %' is wrong in at most 5 % of the cases."""
        k = np.random.default_rng(1).binomial(500, 0.95, 3000)
        wrong = np.mean([st.lower_bound(int(x), 500, 0.95) > 0.95 for x in np.unique(k) for _ in range((k == x).sum())])
        self.assertLess(wrong, 0.055)

    def test_a_high_estimate_alone_is_not_enough(self):
        self.assertEqual(verdict(96, 100, 0.95, 0.95)["state"], "open")                  # estimate 96 %, lower bound 91 %
        self.assertEqual(verdict(9600, 10000, 0.95, 0.95)["state"], "shown")
        self.assertEqual(verdict(9400, 10000, 0.95, 0.95)["state"], "not reached")

    def test_margin_histogram_separates_pass_and_fail(self):
        v = np.concatenate([np.random.default_rng(5).normal(0.01, 0.02, 4000), [-3.0, 0.0, np.nan]])
        h = st.margin_histogram(v)
        zero = h["edges"].index(0.0)
        self.assertEqual(sum(h["counts"][zero:]), int((v >= 0).sum()))
        self.assertEqual(h["below"] + sum(h["counts"][:zero]), int((v < 0).sum()))
        for few in ([0.2] * 5, [-0.2] * 5, [0.0]):
            h = st.margin_histogram(np.array(few))
            self.assertEqual(h["below"] + sum(h["counts"]), len(few))

    def test_paired_difference(self):
        a, b = np.array([1, 1, 1, 0, 1] * 40, bool), np.array([1, 0, 1, 1, 1] * 40, bool)
        r = st.paired(a, b)
        self.assertEqual((r["only_first_passes"], r["only_second_passes"], r["difference"]), (40, 40, 0.0))
        self.assertAlmostEqual(r["interval95"][1], 1.959964 * math.sqrt(80) / 200, 12)


class RandomNumbers(unittest.TestCase):
    def test_streams(self):
        a = stream(5, "selection", "lens_focal_length/L1|", 500)
        self.assertTrue((a[:100] == stream(5, "selection", "lens_focal_length/L1|", 100)).all())       # a longer sample continues a shorter one
        for other in (stream(5, "verification", "lens_focal_length/L1|", 500), stream(6, "selection", "lens_focal_length/L1|", 500), stream(5, "selection", "lens_focal_length/L2|", 500)):
            self.assertLess(abs(np.corrcoef(a, other)[0, 1]), 0.2)
            self.assertFalse((a == other).any())

    def test_designs_share_their_parts(self):
        x, y = (design(movable=m)[2].draw(9, "selection", 50)[0] for m in (True, False))
        self.assertTrue((x["lens_focal_length/L1"] == y["lens_focal_length/L1"]).all() and (x["beam_angle"] == y["beam_angle"]).all())
        self.assertIn("lateral_setting", x)
        self.assertNotIn("lateral_setting", y)

    def test_distributions_and_shared_causes(self):
        b = design()[2]
        n = 40000
        x, _ = b.draw(11, "sensitivity", n)
        u, v = x["lenses/L1/diameter_mm"], x["lenses/L2/diameter_mm"]              # uniform from 23.9 to 24.0 according to the record, loading 0.5
        self.assertTrue(23.9 <= u.min() and u.max() <= 24.0)
        self.assertAlmostEqual(u.mean(), 23.95, delta=0.001)
        self.assertAlmostEqual(u.std(), 0.1 / math.sqrt(12), delta=3e-4)
        self.assertAlmostEqual(np.corrcoef(u, v)[0, 1], 6 / math.pi * math.asin(0.25 / 2), delta=0.02)
        p, q = x["stack/C1/bore_diameter_mm"], x["stack/C2/bore_diameter_mm"]       # normal, loading 0.8 each: correlation 0.64
        self.assertAlmostEqual(p.std(), 0.02 / 3, delta=1e-4)
        self.assertAlmostEqual(np.corrcoef(p, q)[0, 1], 0.64, delta=0.015)
        r = np.hypot(*x["lens_in_bore/L1"].T)                                      # every point of the circle equally likely: mean radius 2/3
        self.assertLessEqual(r.max(), 1.0)
        self.assertAlmostEqual(r.mean(), 2 / 3, delta=0.005)
        free, _ = b.draw(11, "sensitivity", n, common={"cell bore": None})
        self.assertLess(abs(np.corrcoef(free["stack/C1/bore_diameter_mm"], free["stack/C2/bore_diameter_mm"])[0, 1]), 0.02)
        still, _ = b.draw(11, "sensitivity", 10, frozen=("cell bore", "beam angle", "input beam angle"))
        self.assertTrue((still["stack/C1/bore_diameter_mm"] == 24.1).all() and (still["beam_angle"] == 0).all())

    def test_tolerance_of_the_record_is_named(self):
        b = design()[2]
        r = {q["name"]: q for q in b.rows}
        self.assertEqual(r["lens_focal_length/L1"]["half"], 0.01)
        self.assertEqual({q["basis"] for q in b.rows}, {"assumed_demonstration"})                  # synthetic lenses never count as a manufacturer specification

    def test_missing_record_value_is_not_replaced(self):
        a, d, _ = design()
        class Bare:
            def get(self, i):
                c = copy.deepcopy(CAT.get(i))
                c["fields"]["efl_tolerance_rel"].update(value=None, status="unknown")
                return c
        a.catalog = Bare()
        with self.assertRaises(NoTolerance):
            AsBuilt(a, d, study("galilean_4x")["variation"])


class Assembly(unittest.TestCase):
    def test_position_of_a_lens_by_hand(self):
        """Bore 24.10, lens 23.94: clearance 0.08.  Housing 32.12, cell 31.20: clearance 0.46.  All parts of the sum along x:
        0.5 * 0.08 + 0.01 (runout) - 0.25 * 0.46 = 0.04 + 0.01 - 0.115 = -0.065, and f * 1 arcmin from the centration."""
        _, _, b = design()
        x = {"lenses/L2/diameter_mm": 23.94, "stack/C2/bore_diameter_mm": 24.10, "housing/bore_diameter_mm": 32.12, "stack/C2/outer_diameter_mm": 31.20,
             "lens_in_bore/L2": (0.5, 0.0), "cell_runout/C2": (0.01, 0.0), "cell_in_housing/C2": (-0.25, 0.5), "lens_tilt/L2": (0.7, -0.2)}
        c, moved = b.build(x)
        e = c["lenses"][1]
        self.assertAlmostEqual(e["decenter_mm"], -0.065, 12)
        self.assertAlmostEqual(e["decenter_y_mm"], 0.23, 12)
        self.assertEqual((e["tilt_mrad"], e["tilt_y_mrad"]), (0.7, -0.2))
        self.assertAlmostEqual(moved[0], -0.115, 12)
        f = evaluate(b.config, CAT)["optics"]["lenses"][1]["cardinal"]["efl_mm"]
        c, _ = b.build(x | {"lens_centration/L2": (1.0, 0.0)})
        self.assertAlmostEqual(c["lenses"][1]["decenter_mm"], -0.065 + f * math.pi / 180 / 60, 9)

    def test_focal_length_scales(self):
        _, _, b = design()
        f0 = evaluate(b.config, CAT)["optics"]["lenses"][1]["cardinal"]["efl_mm"]
        c, _ = b.build({"lens_focal_length/L2": 0.01})
        self.assertAlmostEqual(evaluate(c, CAT)["optics"]["lenses"][1]["cardinal"]["efl_mm"] / f0, 1.01, 9)     # exact for a lens with one flat side

    def test_adjustment_stays_inside_its_limits(self):
        _, _, b = design()
        r = b.assembly({"lens_centration/L1": (3.0, 0.0), "lens_centration/L2": (-20.0, 0.0), "beam_angle": (3.0, 0.0)}, ("axial", "adjusted"))
        self.assertTrue(r["lateral_use"]["limited"])
        self.assertIn("output_pointing_mrad", r["adjusted"]["failed"])
        self.assertLess(abs(r["adjusted"]["metrics"]["output_pointing_mrad"]), abs(r["axial"]["metrics"]["output_pointing_mrad"]))
        cell_shift = r["config"]["lenses"][1]["decenter_mm"] - (-20.0 * math.pi / 10800 * b._focal("L2"))
        self.assertAlmostEqual(math.hypot(cell_shift, r["config"]["lenses"][1]["decenter_y_mm"]), 0.35, 9)
        r = b.assembly({"lens_focal_length/L2": 0.05})
        self.assertTrue(r["axial_use"]["limited"])
        self.assertEqual(r["config"]["stack"][2]["length_mm"], 20.0)
        self.assertFalse(r["adjusted"]["ok"])

    def test_impossible_parts_count_as_failures(self):
        r = design()[2].assembly({"stack/C1/ring/inner_diameter_mm": 25.0})
        self.assertEqual(r["adjusted"]["failed"], ["cannot be assembled"])

    def test_nominal_parts_pass(self):
        r = design()[2].assembly({}, ("as_assembled", "axial", "adjusted"))
        self.assertTrue(r["axial"]["ok"] and r["adjusted"]["ok"])

    def test_yield_of_the_magnification_by_hand(self):
        """Only the focal lengths vary.  |M| = f2 / f1 has the relative deviation sqrt(2) * 0.01 / 3, the limits are 4 +- 0.02."""
        a, d, b = design("tight_magnification", only=("focal length",))
        x, _ = b.draw(1, "sensitivity", 1500)
        ok = np.mean([b.assembly({k: v[i] for k, v in x.items()})["adjusted"]["ok"] for i in range(1500)])
        m, s = d["metrics"]["magnification"], 4 * math.sqrt(2) * 0.01 / 3
        cdf = lambda t: 0.5 * math.erfc(-t / math.sqrt(2))
        self.assertAlmostEqual(ok, cdf((4.02 - m) / s) - cdf((3.98 - m) / s), delta=0.036)            # three standard errors


class Rules(unittest.TestCase):
    def test_studies_are_valid_and_synthetic(self):
        self.assertEqual(studies(), ["galilean_4x", "gaussian_focus", "keplerian_8mm", "tight_magnification"])
        for n in studies():
            s = study(n)
            self.assertEqual(check_study(s), [])
            self.assertEqual({v["basis"] for v in s["variation"] if "basis" in v}, {"assumed_demonstration"})

    def test_every_error_is_listed(self):
        def bad(change):
            s = study("galilean_4x")
            change(s)
            return "; ".join(check_study(s))
        v = lambda s, i: next(x for x in s["variation"] if x["id"] == i)
        for change, text in (
                (lambda s: s.update(extra=1), "unknown entry"), (lambda s: s.update(variation=[]), "at least one entry"), (lambda s: s.update(problem="none"), "no problem"),
                (lambda s: v(s, "focal length").update(basis="user_entered"), "follows from the record"), (lambda s: v(s, "focal length").update(tolerance=0.1), "either tolerance or record_field"),
                (lambda s: v(s, "cell bore").pop("basis"), "basis"), (lambda s: v(s, "cell bore").update(basis="manufacturer_specification"), "must name its document"),
                (lambda s: v(s, "cell bore")["common"].update(loading=1.2), "between -1 and 1"), (lambda s: v(s, "lens position in the bore").update(tolerance=1.5), "at most 1"),
                (lambda s: v(s, "input beam angle").update(distribution="uniform"), "distribution"), (lambda s: v(s, "cell bore").pop("sigma_k"), "sigma_k"),
                (lambda s: s["acceptance"].update(min_yield=1.0), "between 0 and 1"), (lambda s: s.update(budget={"stages": [100, 50]}), "rising"),
                (lambda s: s["scenarios"].append({"name": "x", "common": {"nothing": None}}), "no such variation"), (lambda s: s["variation"].append(s["variation"][0]), "more than once"),
                (lambda s: s["variation"].append(3), "must be an object"), (lambda s: v(s, "cell bore").update(distribution=["normal"]), "distribution")):
            self.assertIn(text, bad(change))
        with self.assertRaises(StudyError):
            prepare_study({"schema": "x"})


if __name__ == "__main__":
    unittest.main()
