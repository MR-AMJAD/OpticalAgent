import math
import unittest

from opticalagent_core import gaussian as g
from opticalagent_core import paraxial as px
from opticalagent_core import units
from opticalagent_core import zernike as z
from opticalagent_core.digest import canonical_json, digest
from opticalagent_core.provenance import Status, check_status

import numpy as np


class Units(unittest.TestCase):
    def test_conversions(self):
        self.assertAlmostEqual(units.convert(1030, "nm", "mm"), 1.03e-3)
        self.assertAlmostEqual(units.convert(25.4, "mm", "in"), 1.0)
        self.assertAlmostEqual(units.convert(180, "deg", "rad"), math.pi)
        self.assertAlmostEqual(units.convert(85, "%", ""), 0.85)
        with self.assertRaises(units.UnitError):
            units.convert(1, "mm", "deg")
        with self.assertRaises(units.UnitError):
            units.convert(1, "furlong", "mm")

    def test_parse(self):
        self.assertEqual(units.parse_quantity("3 mm"), (3.0, "mm"))
        self.assertEqual(units.parse_quantity("300 µm"), (300.0, "µm"))
        self.assertEqual(units.parse_quantity("1.05"), (1.05, ""))
        with self.assertRaises(units.UnitError):
            units.parse_quantity("three mm")

    def test_quantity_status(self):
        q = units.Quantity(12, "mm", Status.REQUIREMENT.value)
        self.assertAlmostEqual(q.to("um"), 12000)
        with self.assertRaises(ValueError):
            units.Quantity(1, "mm", "guess")
        self.assertEqual(check_status("measured"), "measured")

    def test_digest_stable(self):
        self.assertEqual(canonical_json({"b": 1, "a": [1.5, float("inf")]}), '{"a":[1.5,"inf"],"b":1}')
        self.assertEqual(digest({"x": 1}), digest({"x": 1}))


class Paraxial(unittest.TestCase):
    def test_two_lens_matches_closed_form(self):
        for f1, d, f2 in [(25, 125, 100), (-25, 75, 100), (50, 10, 80)]:
            a, b = px.two_lens(f1, d, f2), px.two_lens_closed_form(f1, d, f2)
            for i in range(2):
                for j in range(2):
                    self.assertAlmostEqual(a[i][j], b[i][j], places=12)
            self.assertAlmostEqual(px.det(a), 1.0, places=12)

    def test_afocal(self):
        m = px.two_lens(25, 125, 100)
        self.assertAlmostEqual(m[1][0], 0.0, places=15)
        self.assertAlmostEqual(m[0][0], -4.0, places=12)


class Gaussian(unittest.TestCase):
    def test_free_space_closed_form(self):
        lam = g.nm_to_mm(1030)
        q = g.propagate(g.q_at_waist(1.5, lam), 2500.0)
        self.assertAlmostEqual(g.radius(q, lam), g.radius_free_space(1.5, 2500.0, lam), places=12)

    def test_waist_after_lens(self):
        lam = g.nm_to_mm(1064)
        q = g.lens(g.q_at_waist(1.0, lam), 100.0)
        w = g.waist(q, lam)
        zr = g.rayleigh_range(1.0, lam)
        self.assertAlmostEqual(w.distance_mm, 100.0 / (1 + (100.0 / zr) ** 2), places=9)

    def test_clipping(self):
        self.assertAlmostEqual(g.clipping_loss(1.0, 1.0), math.exp(-2))


class Zernike(unittest.TestCase):
    def test_noll_and_normalisation(self):
        self.assertEqual([z.noll_to_nm(j) for j in (1, 2, 3, 4, 5, 6, 11)],
                         [(0, 0), (1, 1), (1, -1), (2, 0), (2, -2), (2, 2), (4, 0)])
        rho, th, m = z.unit_disk_grid(256)
        for j in (4, 7, 11):
            self.assertLess(abs(np.sqrt(np.mean(z.zernike(j, rho[m], th[m]) ** 2)) - 1), 0.01)

    def test_fit_recovers_coefficients(self):
        rho, th, m = z.unit_disk_grid(128)
        c = {4: 0.3, 6: -0.2, 8: 0.15, 11: 0.1}
        f = z.fit(z.phase_map(c, rho, th), rho, th, m, 15)
        for j, val in c.items():
            self.assertAlmostEqual(f[j], val, places=6)


if __name__ == "__main__":
    unittest.main()
