import math
import unittest

import numpy as np

from opticalagent.app.registry import default_registry
from opticalagent.assistant.spec import TASKS
from opticalagent.gui.modules import MODULES
from opticalagent.microscope import scanning as sc
from opticalagent.optics import raytrace as rt
from opticalagent.optics.expander import ExpanderSpec, design


class Expander(unittest.TestCase):
    def test_feasible_1030(self):
        r = design(ExpanderSpec(1030, 3.0, 12.0))
        self.assertEqual(r["status"], "feasible")
        best = r["candidates"][0]
        self.assertTrue(best["feasible"])
        self.assertAlmostEqual(best["magnification"], 4.0)
        self.assertLess(abs(best["diameter_error_rel"]), 0.02)
        self.assertLess(best["verification"]["matrix_max_abs_diff"], 1e-12)

    def test_infeasible_reported(self):
        r = design(ExpanderSpec(1030, 3.0, 12.0, max_length_mm=20.0))
        self.assertEqual(r["status"], "infeasible")
        self.assertTrue(r["reasons"])
        r = design(ExpanderSpec(1030, 3.0, 12.0, kinds=("keplerian",), library=({"f_mm": 50, "clear_aperture_mm": 25},)))
        self.assertEqual(r["status"], "infeasible")

    def test_invalid(self):
        self.assertEqual(design(ExpanderSpec(-1, 3.0, 12.0))["status"], "invalid")


class RayTrace(unittest.TestCase):
    def test_thick_lens_efl(self):
        n, R, t = 1.5, 50.0, 5.0
        s = [rt.Surface(R, n, t), rt.Surface(-R, 1.0, 0.0)]
        expect = 1 / ((n - 1) * (2 / R - (n - 1) * t / (n * R * R)))
        self.assertAlmostEqual(rt.paraxial_efl(s), expect, places=9)

    def test_spherical_aberration_grows_with_aperture(self):
        s = [rt.Surface(50.0, 1.5, 5.0, 12.5), rt.Surface(-50.0, 1.0, 49.0, 12.5)]
        a = rt.spot(s, 1.0)["rms_radius_mm"]
        b = rt.spot(s, 4.0)["rms_radius_mm"]
        self.assertGreater(b, a)

    def test_vignetting(self):
        s = [rt.Surface(50.0, 1.5, 5.0, 2.0), rt.Surface(-50.0, 1.0, 49.0, 2.0)]
        self.assertGreater(rt.spot(s, 4.0)["lost"], 0)


class DemonstrationLimits(unittest.TestCase):
    """The limits of the examples follow from closed forms, not from an instrument (docs/VALIDITY.md)."""

    @staticmethod
    def through_disc(fill, offset, n=4000):
        """Power of a displaced Gaussian beam in a disc of diameter 1 as one radial integral with the Bessel function I0
        (independent of the two-dimensional quadrature in microscope.scanning)."""
        w = fill / 2
        r = (np.arange(n) + 0.5) * 0.5 / n
        return float(np.sum(4 * r / w ** 2 * np.exp(-2 * (r ** 2 + offset ** 2) / w ** 2) * np.i0(4 * r * offset / w ** 2)) * 0.5 / n)

    def test_transmission_limit(self):
        largest_fill = next(f.default for f in TASKS["relay_optimization"].fields if f.name == "fill_max")
        bound = 1 - math.exp(-2 / largest_fill ** 2)
        self.assertAlmostEqual(self.through_disc(largest_fill, 0.0), bound, places=6)
        self.assertLess(sc.DEMO_MIN_TRANSMISSION, bound)
        self.assertLess(bound - sc.DEMO_MIN_TRANSMISSION, 0.001)

    def test_walk_limit(self):
        s = sc.DEMO_MAX_WALK_PCT / 100
        centred, moved = self.through_disc(1.0, 0.0), self.through_disc(1.0, s)
        self.assertAlmostEqual(moved, sc.gaussian_in_disc(0.5, s, 0.5), places=6)
        self.assertAlmostEqual(100 * (1 - moved / centred), 2.5, delta=0.05)

    def test_one_source_for_every_default(self):
        t, w = sc.DEMO_MIN_TRANSMISSION, sc.DEMO_MAX_WALK_PCT
        d = {f.name: f.default for f in MODULES["microscope"].fields}
        self.assertEqual((d["min_transmission_pct"], d["max_walk_pct"]), (100 * t, w))
        d = {f.name: f.default for f in TASKS["assembly_yield"].fields}
        self.assertEqual((d["min_transmission"], d["max_walk_pct"]), (t, w))
        d = default_registry(load_extensions=False).get("scan_tolerance").inputs
        self.assertEqual((d["min_transmission"]["default"], d["max_walk_pct"]["default"]), (t, w))


if __name__ == "__main__":
    unittest.main()
