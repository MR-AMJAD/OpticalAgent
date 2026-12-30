"""Coupled assemblies: values worked out by hand, independent numerical checks, missing data, and the stored examples.

The hand calculations use radii for which the sag is a whole number: 25 mm at height 7 mm gives 25 - sqrt(625 - 49) = 1 mm, 26 mm at height
10 mm gives 26 - sqrt(676 - 100) = 2 mm."""
import contextlib
import copy
import io
import json
import math
import random
import tempfile
import unittest
from pathlib import Path

import numpy as np

from opticalagent.coupled import (ConfigError, adjusted, evaluate, example, examples, json_schema, resolve, toleranced, validate, with_values)
from opticalagent.coupled import cad, layout, lens, optics
from opticalagent.coupled.__main__ import main
from opticalagent.coupled.diagram import svg
from opticalagent.coupled.schema import TABLES, from_component
from opticalagent.components import Catalog
from opticalagent.optics.raytrace import Surface, paraxial_efl, trace_ray
from opticalagent.optics.system import paraxial_bfl
from optomechanicaldesigner.lenscell import cadquery_available

ROOT = Path(__file__).resolve().parents[1]
STORED = ROOT / "examples" / "coupled"
B = {"basis": "synthetic_demonstration"}


def rx(radii, thick, n=1.5, dia=20.0, ca=12.0, **k):
    return {"radii_mm": radii, "thicknesses_mm": thick if isinstance(thick, list) else [thick], "indices": n if isinstance(n, list) else [n], "diameter_mm": dia,
            "diameter_tolerance_mm": [-0.1, 0.0], "clear_aperture_mm": ca, **B, **k}


def ln(name, p, reverse=False, dec=0.0, tilt=0.0):
    return {"id": name, "prescription": p, "reversed": reverse, "decenter_mm": dec, "tilt_mrad": tilt}


def tube(kind, name, length, inner=14.0, outer=20.0, **k):
    return {"type": kind, "id": name, "length_mm": length, "inner_diameter_mm": inner, "outer_diameter_mm": outer, **B, **k}


def config(lenses, stack, length=40.0, thread_start=30.0, housing=True, **k):
    h = {"id": "H", "length_mm": length, "front_wall_mm": 3.0, "opening_diameter_mm": 14.0, "bore_diameter_mm": 20.2, "thread_diameter_mm": 22.2,
         "outer_diameter_mm": 28.0, "thread_start_mm": thread_start, "thread": "T", **B}
    source = {"wavelength_nm": 1064.0, "input_diameter_mm": 2.0, "m2": 1.0, "waist_from_first_vertex_mm": 0.0, "offset_mm": 0.0, "angle_mrad": 0.0} | k.pop("source", {})
    return {"schema": "opticalagent.coupled_assembly/1", "name": "test", "source": source, "lenses": lenses, "housing": h if housing else None, "stack": stack, **k}


def ring(inner=14.0): return tube("ring", "R", 4.0, inner, 22.0, thread="T")
def bare(name): return {"type": "lens", "lens": name}
def check(r, name, part=None): return next(c for c in r["checks"] if c["check"] == name and part in (None, c["part"]))


BICONVEX = rx([25.0, -25.0], 6.0)


class ByHand(unittest.TestCase):
    """Every expected number is derived in the comment next to it."""

    def near(self, a, b, places=9):
        self.assertAlmostEqual(a, b, places=places)

    def test_symmetric_thick_lens(self):
        # powers 0.5/50 = 0.01 each; total 0.02 - (6/1.5) 0.0001 = 0.0196; A = D = 1 - (6/1.5) 0.01 = 0.96
        c = lens.cardinal(lens.matrix([50.0, -50.0], [6.0], [1.5]))
        self.near(c["efl_mm"], 1 / 0.0196)
        self.near(c["bfl_mm"], 0.96 / 0.0196)
        self.near(c["ffl_mm"], -0.96 / 0.0196)
        self.near(c["front_principal_from_first_vertex_mm"], 0.04 / 0.0196)
        self.near(c["rear_principal_from_last_vertex_mm"], -0.04 / 0.0196)

    def test_meniscus_and_its_reverse(self):
        # powers 0.025 and -0.0125; total 0.0125 + (5/1.5) 0.0003125 = 13/960; A = 11/12, D = 25/24
        c = lens.cardinal(lens.matrix([20.0, 40.0], [5.0], [1.5]))
        for k, v in (("efl_mm", 960), ("bfl_mm", 880), ("ffl_mm", -1000), ("front_principal_from_first_vertex_mm", -40), ("rear_principal_from_last_vertex_mm", -80)):
            self.near(c[k], v / 13)
        p = rx([20.0, 40.0], 5.0)
        self.assertEqual(lens.radii(p, True), [-40.0, -20.0])
        r = lens.cardinal(lens.matrix(lens.radii(p, True), [5.0], [1.5]))
        self.near(r["efl_mm"], 960 / 13)
        self.near(r["bfl_mm"], 1000 / 13)                       # front and back focal lengths change places

    def test_spacer_length_is_not_the_air_gap(self):
        # The seat (z = 3) touches lens 1 at height 7, 1 mm behind its vertex: vertices at 2 and 8.  The spacer starts at 8 - 1 = 7 and ends at 27;
        # lens 2 has its vertex at 26: air gap 18 for a 20 mm spacer.  Its rear vertex is at 32, the ring starts at 31, 1 mm behind the thread start.
        r = evaluate(config([ln("L1", BICONVEX), ln("L2", BICONVEX)], [bare("L1"), tube("spacer", "S", 20.0), bare("L2"), ring()]))
        self.assertEqual([[round(z, 9) for z in x["vertices_z_mm"]] for x in r["layout"]["lenses"]], [[2.0, 8.0], [26.0, 32.0]])
        q = {k: v["value"] for k, v in r["quantities"].items()}
        self.near(q["air_gap_L1_L2_mm"], 18.0)
        self.near(q["vertex_length_mm"], 30.0)
        self.near(q["optical_path_mm"], 6 * 1.5 + 18 + 6 * 1.5)
        self.near(q["mechanical_envelope_length_mm"], 40.0)
        self.near(q["seat_L1_mm"], -1.0)
        self.near(check(r, "ring_reaches_stack")["value"], 1.0)
        self.near(check(r, "thread_engagement")["value"], 4.0)
        self.near(check(r, "radial_clearance", "L1")["value"], 0.1)
        self.near(check(r, "seat_overlap", "L1")["value"], 10 - 7 - 0.1)
        self.near(check(r, "seat_outside_clear_aperture", "L1")["value"], 7 - 6)
        # edge thickness 6 - 2 (25 - sqrt(525)); edges from 2 + sag to 8 - sag and from 26 + sag to 32 - sag = 29.91, all in the plain bore (3 to 30)
        s = 25 - math.sqrt(525)
        self.near(check(r, "edge_thickness", "L1")["value"], 6 - 2 * s)
        self.near(check(r, "guided_by_bore", "L1")["value"], 6 - 2 * s)
        self.near(check(r, "guided_by_bore", "L2")["value"], 6 - 2 * s)
        r = evaluate(with_values(config([ln("L1", BICONVEX), ln("L2", BICONVEX)], [bare("L1"), tube("spacer", "S", 20.0), bare("L2"), ring()]), {"housing/thread_start_mm": 29.0}))
        self.near(check(r, "guided_by_bore", "L2")["value"], 29 - (26 + s))

    def test_concave_lens_touches_with_its_edge(self):
        # R = -26 at the lens edge (height 10): the vertex lies 2 mm behind the contact plane z = 3
        r = evaluate(config([ln("L1", rx([-26.0, "plane"], 3.0))], [bare("L1"), ring()], length=14.0, thread_start=7.0))
        x = r["layout"]["lenses"][0]
        self.near(x["vertices_z_mm"][0], 5.0)
        self.assertEqual(x["seat"]["radius_mm"], 10.0)
        self.near(x["edge_front_z_mm"], 3.0)

    def test_cell_with_the_shoulder_behind_the_lens(self):
        # Cell 12 mm long from z = 3, shoulder 2 mm thick at its rear: seat at z = 13.  Flat rear side on it: vertices 13 - 6 = 7 and 13.
        # The ring (inner height 7) touches the front at 7 + 1 = 8 and is 3 mm long: 5 to 8.  Thread starts 6 mm from the shoulder end: z = 9.
        cell = {"type": "cell", "id": "C", "lens": "L1", "length_mm": 12.0, "outer_diameter_mm": 20.0, "seat_side": "rear", "seat_thickness_mm": 2.0, "opening_diameter_mm": 14.0,
                "bore_diameter_mm": 16.1, "thread_diameter_mm": 18.1, "thread_start_mm": 6.0, "thread": "T",
                "ring": {"length_mm": 3.0, "inner_diameter_mm": 14.0, "outer_diameter_mm": 18.0, "thread": "T"}, **B}
        r = evaluate(config([ln("L1", rx([25.0, "plane"], 6.0, dia=16.0))], [cell, ring()], length=20.0, thread_start=14.0))
        x = r["layout"]["lenses"][0]
        self.near(x["vertices_z_mm"][0], 7.0)
        self.near(x["vertices_z_mm"][1], 13.0)
        self.near(x["ring"]["z_mm"], 8.0)
        self.near(x["ring_to_thread_start_mm"], 1.0)
        self.near(x["thread_engagement_mm"], 3.0)
        p = next(p for p in r["layout"]["parts"] if p["id"] == "C.ring")
        self.assertEqual((round(p["z_front_mm"], 9), round(p["z_rear_mm"], 9)), (5.0, 8.0))
        self.assertEqual(r["status"], "feasible", [c for c in r["checks"] if c["state"] not in ("pass", "not_requested")])

    def test_lens_volume(self):
        # diameter 14: caps of height 1 with pi (3 49 + 1)/6 = 148 pi/6 each, and a cylinder of 49 pi times the edge thickness 5 - 2 = 3
        self.near(lens.shape(rx([25.0, -25.0], 5.0, dia=14.0), False)["volume_mm3"], math.pi * (49 * 3 + 2 * 148 / 6))
        # meniscus with equal radii: every line parallel to the axis has the same length
        self.near(lens.shape(rx([25.0, 25.0], 5.0, dia=14.0), False)["volume_mm3"], math.pi * 49 * 5)

    def test_expander_spacing(self):
        # plano-convex: f = R/0.5 = 50 and 200, back focal lengths 50 - 6/1.5 = 46 and 200 - 4.5/1.5 = 197.  Gap 243, magnification -4.
        def make(length):
            return config([ln("L1", rx([25.0, "plane"], 6.0)), ln("L2", rx([100.0, "plane"], 4.5), True)],
                          [bare("L1"), tube("adjuster", "A", length, travel_mm=[240.0, 245.0]), bare("L2"), ring()], length=270.0, thread_start=254.0,
                          target={"kind": "collimated_output", "adjuster": "A", "max_setting_error_mm": 0.01})
        r = evaluate(make(241.0))
        self.near(r["adjustment"]["required_setting_mm"], 243.0)
        self.near(r["adjustment"]["travel_left_mm"], 2.0)
        self.assertEqual(check(r, "target_setting")["state"], "fail")
        s = evaluate(adjusted(make(241.0)))
        self.near(s["optics"]["system"]["beam_size_ratio"], -4.0)
        self.near(s["optics"]["system"]["angular_magnification"], -0.25)
        self.near(s["optics"]["system"]["power_per_mm"], 0.0, 12)
        self.assertTrue(s["optics"]["system"]["afocal"])
        self.assertIsNone(s["quantities"]["effective_focal_length_mm"]["value"])
        self.assertEqual(check(s, "target_setting")["state"], "pass")

    def test_focus_in_a_plane(self):
        # f = 50, rear focus 46 behind the flat side.  Front vertex at 3 + a - 1, flat side at 8 + a, focus at 54 + a: 70 needs a = 16.
        r = evaluate(config([ln("L1", rx([25.0, "plane"], 6.0))], [tube("adjuster", "A", 12.0, travel_mm=[10.0, 15.0]), bare("L1"), ring()], length=40.0, thread_start=20.0,
                            target={"kind": "focus_at", "adjuster": "A", "z_mm": 70.0}))
        self.near(r["adjustment"]["required_setting_mm"], 16.0)
        self.near(r["adjustment"]["travel_left_mm"], -1.0)
        self.assertEqual(check(r, "target_reachable")["state"], "fail")
        q = r["quantities"]
        self.near(q["effective_focal_length_mm"]["value"], 50.0)
        self.near(q["back_focal_length_mm"]["value"], 46.0)
        self.near(q["optical_track_length_mm"]["value"], 52.0)
        self.near(r["optics"]["system"]["cardinal"]["rear_focus_z_mm"], 66.0)

    def test_gaussian_waist_behind_a_lens(self):
        # waist at the front principal plane (the curved vertex): behind H' at f / (1 + (f/zR)^2), radius w f / sqrt(zR^2 + f^2)
        r = evaluate(config([ln("L1", rx([25.0, "plane"], 6.0))], [bare("L1"), ring()], length=14.0, thread_start=7.5, source={"input_diameter_mm": 0.2}))
        zr = math.pi * 0.1 ** 2 / 1064e-6
        b, h2 = r["optics"]["beam"], r["layout"]["lenses"][0]["vertices_z_mm"][1] - 4.0
        self.near(b["output_waist_z_mm"], h2 + 50 / (1 + (50 / zr) ** 2))
        self.near(b["output_waist_diameter_mm"], 0.2 * 50 / math.hypot(zr, 50))

    def test_clipping_of_a_centred_beam(self):
        # opening diameter = beam diameter removes exp(-2); 1.5 times the beam diameter exp(-4.5)
        for k, want in ((1.0, math.exp(-2)), (1.5, math.exp(-4.5))):
            c = config([ln("L1", rx(["plane", "plane"], 3.0, n=1.0))], [{"type": "stop", "id": "D", "length_mm": 1.0, "aperture_diameter_mm": 2.0 * k, "outer_diameter_mm": 20.0, **B},
                       bare("L1"), ring()], length=14.0, thread_start=6.0, source={"waist_from_first_vertex_mm": -0.5})
            row = next(a for a in evaluate(c)["optics"]["clipping"]["apertures"] if a["aperture"] == "stop")
            self.assertAlmostEqual(row["loss"], want, places=6)            # the beam grows by 1e-8 inside the 1 mm plate

    def test_decentred_lens_and_tilted_plate(self):
        # deflection = decentre / f = 0.1 / 50 = 2 mrad
        r = evaluate(config([ln("L1", rx([25.0, "plane"], 6.0), dec=0.1)], [bare("L1"), ring()], length=14.0, thread_start=7.5))
        self.near(r["optics"]["beam"]["output_pointing_mrad"], 2.0)
        self.assertEqual(check(r, "decenter_possible")["state"], "pass")       # play 0.1 mm
        # a plate of 6 mm tilted by 10 mrad shifts the beam by 6 (1 - 1/1.5) 0.01 = 0.02 mm and does not turn it
        r = evaluate(config([ln("L1", rx(["plane", "plane"], 6.0), tilt=10.0)], [bare("L1"), ring()], length=14.0, thread_start=8.5))
        self.near(r["optics"]["beam"]["output_center_mm"], 0.02)
        self.near(r["optics"]["beam"]["output_pointing_mrad"], 0.0)

    def test_pupils(self):
        # f = 50, stop 25 mm behind the rear principal plane: virtual image 50 mm behind the front principal plane, twice as large
        c = config([ln("L1", rx([25.0, "plane"], 6.0))], [bare("L1"), tube("spacer", "S", 20.5), {"type": "stop", "id": "D", "length_mm": 1.0, "aperture_diameter_mm": 5.0,
                   "outer_diameter_mm": 20.0, **B}, ring()], length=40.0, thread_start=28.0)
        r = evaluate(c)
        p, v = r["optics"]["pupils"], r["layout"]["lenses"][0]["vertices_z_mm"]
        self.near(p["stop_z_mm"] - (v[1] - 4.0), 25.0)
        self.near(p["entrance"]["z_mm"], v[0] + 50.0)
        self.near(p["entrance"]["diameter_mm"], 10.0)
        self.assertEqual(p["exit"], {"z_mm": p["stop_z_mm"], "diameter_mm": 5.0})

    def test_mass(self):
        # spacer: 2 g/cm^3, pi (100 - 49) 10 mm^3
        c = config([ln("L1", rx(["plane", "plane"], 6.0))], [bare("L1"), tube("spacer", "S", 10.0, density_g_cm3=2.0), ring()], length=30.0, thread_start=18.0)
        r = evaluate(c)
        self.near(next(p["mass_g"] for p in r["layout"]["parts"] if p["id"] == "S"), math.pi * 510 * 2e-3)
        self.assertIsNone(r["mass_g"])                                         # the other densities are not known


class Independent(unittest.TestCase):
    def random_lens(self, rng, elements):
        while True:
            p = rx([rng.choice((-1, 1)) * rng.uniform(15, 120) if rng.random() > 0.2 else "plane" for _ in range(elements + 1)], [rng.uniform(2, 7) for _ in range(elements)],
                   [rng.uniform(1.4, 1.9) for _ in range(elements)])
            if lens.shape(p, False)["edge_thickness_mm"] > 0.5:
                return p

    def test_against_the_sequential_ray_trace(self):
        """Focal lengths against the y-nu trace, beam centre against exact rays near the axis."""
        rng = random.Random(11)
        for k in range(60):
            p, rev = self.random_lens(rng, 1 + k % 2), bool(k % 3)
            r, t, n = lens.radii(p, rev), lens.ordered(p["thicknesses_mm"], rev), lens.ordered(p["indices"], rev)
            c = lens.cardinal(lens.matrix(r, t, n))
            surf = [Surface(a, b, d) for a, b, d in zip(r, [*n, 1.0], [*t, 10.0])]
            if c is None or abs(c["efl_mm"]) > 1e5:
                continue
            self.assertAlmostEqual(c["efl_mm"] / paraxial_efl(surf), 1, places=9)
            self.assertAlmostEqual((c["bfl_mm"] - paraxial_bfl(surf)) / c["efl_mm"], 0, places=9)
            y, u = 1e-3, 2e-4
            pts = trace_ray(surf, (0.0, y, 0.0), (0.0, math.sin(u), math.cos(u)))
            s = [{"z": z, "radius": a, "n1": n1, "n2": n2, "offset": 0.0, "tilt": 0.0} for z, a, n1, n2 in
                 zip(np.cumsum([0.0, *t]), r, [1.0, *n], [*n, 1.0])]
            self.assertAlmostEqual(optics.ray_after(s, s[-1]["z"] + 10.0, (y, u))[0], pts[-1][1], places=8)

    def test_contacts_by_brute_force(self):
        """The faces are compared on 4001 heights: they touch, and they do not overlap."""
        rng, h = random.Random(5), np.linspace(0, 10, 4001)
        z = lambda r: np.zeros_like(h) if r == "plane" else np.sign(r) * (abs(r) - np.sqrt(r * r - h * h))              # noqa: E731
        for _ in range(40):
            p, q = self.random_lens(rng, 1), self.random_lens(rng, 1)
            r = evaluate(config([ln("L1", p), ln("L2", q)], [bare("L1"), tube("spacer", "S", 20.0), bare("L2"), ring()], length=60.0, thread_start=20.0), interference=False)
            a, b = r["layout"]["lenses"]
            s = next(x for x in r["layout"]["parts"] if x["id"] == "S")
            m = h >= 7
            before = s["z_front_mm"] - (a["vertices_z_mm"][1] + z(a["shape"]["radii"][1]))[m]
            after = (b["vertices_z_mm"][0] + z(b["shape"]["radii"][0]))[m] - s["z_rear_mm"]
            self.assertAlmostEqual(before.min(), 0, places=9)
            self.assertAlmostEqual(after.min(), 0, places=9)

    def test_displaced_lens_as_a_rigid_body(self):
        """Surface-by-surface displacement against the ray matrix of the lens in its own rotated coordinates."""
        p, d, a = rx([30.0, -60.0], 5.0, 1.6), 0.07, 0.004
        r = evaluate(config([ln("L1", p, dec=d, tilt=1e3 * a)], [bare("L1"), ring()], length=14.0, thread_start=7.5, source={"offset_mm": 0.02, "angle_mrad": 3.0}))
        m = np.array(lens.matrix([30.0, -60.0], [5.0], [1.6]))
        y, u = m @ [0.02 - d, 0.003 - a] + [d + 5.0 * a, a]
        self.assertAlmostEqual(r["optics"]["beam"]["output_center_mm"], y, places=12)
        self.assertAlmostEqual(r["optics"]["beam"]["output_pointing_mrad"], 1e3 * u, places=9)

    def test_offset_beam_against_strips(self):
        """Exact in one direction (error function), midpoint rule in the other."""
        c = config([ln("L1", rx(["plane", "plane"], 3.0, n=1.0, ca=3.0))], [bare("L1"), ring()], length=14.0, thread_start=5.0, source={"offset_mm": 0.8})
        row = next(a for a in evaluate(c)["optics"]["clipping"]["apertures"] if a["part"] == "L1")
        n = 20000
        y = [3.0 * (i + 0.5) / n - 1.5 for i in range(n)]
        kept = sum(math.sqrt(2 / math.pi) * math.exp(-2 * (v - 0.8) ** 2) * math.erf(math.sqrt(2 * (2.25 - v * v))) for v in y) * 3.0 / n
        self.assertAlmostEqual(row["loss"], 1 - kept, places=6)

    @unittest.skipUnless(cadquery_available(), "CadQuery not installed")
    def test_against_cad_solids(self):
        for name in ("keplerian_4x_cells", "galilean_4x_barrel", "relay_2x_with_stop"):
            r = evaluate(example(name))
            c = cad.check(r)
            self.assertTrue(c["pass"], (name, c["largest_volume_difference"], c["largest_distance_difference_mm"]))
        with tempfile.TemporaryDirectory() as d:
            cad.export_step(r, Path(d) / "a.step")
            self.assertGreater((Path(d) / "a.step").stat().st_size, 10000)


class Checks(unittest.TestCase):
    def base(self, **k):
        return config([ln("L1", BICONVEX), ln("L2", BICONVEX)], [bare("L1"), tube("spacer", "S", 20.0), bare("L2"), ring()], **k)

    def test_the_base_is_feasible(self):
        r = evaluate(self.base())
        self.assertEqual(r["status"], "feasible", [c for c in r["checks"] if c["state"] not in ("pass", "not_requested")])

    def test_every_fault_is_found_by_its_check(self):
        cases = {
            "radial_clearance": {"lenses/L1/diameter_mm": 20.3}, "radial_clearance_largest_lens": {"lenses/L1/diameter_tolerance_mm": [0.0, 0.3]},
            "housing_clearance": {"stack/S/outer_diameter_mm": 20.4}, "ring_reaches_stack": {"stack/S/length_mm": 18.0}, "thread_engagement": {"housing/length_mm": 31.0},
            "ring_wider_than_bore": {"stack/R/outer_diameter_mm": 20.1}, "thread_match": {"stack/R/thread": "other"}, "seat_outside_clear_aperture": {"lenses/L1/clear_aperture_mm": 14.5},
            "ring_outside_clear_aperture": {"lenses/L1/clear_aperture_mm": 14.5}, "decenter_possible": {"lenses/L1/decenter_mm": 0.2}, "guided_by_bore": {"housing/thread_start_mm": 26.5},
            "lens_to_lens_gap": {"stack/S/length_mm": 1.5, "housing/thread_start_mm": 10.0}, "clipping": {"constraints/max_clipping": 0}}
        for name, change in cases.items():
            c = self.base(constraints={"max_clipping": 1e-3})
            if name == "clipping":
                change = {"source/input_diameter_mm": 9.0}
            r = evaluate(with_values(c, change))
            self.assertEqual(r["status"], "infeasible", name)
            self.assertIn("fail", {x["state"] for x in r["checks"] if x["check"] == name}, name)

    def test_interference_of_a_deep_lens_with_the_next_part(self):
        """A strongly curved surface reaches through the opening of the closing ring into a plate behind it."""
        c = config([ln("L1", rx(["plane", -11.0], 9.0, dia=20.0))], [bare("L1"), tube("spacer", "S", 1.0), {"type": "stop", "id": "D", "length_mm": 1.0, "aperture_diameter_mm": 3.0,
                   "outer_diameter_mm": 20.0, **B}, ring()], length=20.0, thread_start=7.0)
        r = evaluate(c)
        bad = [s for s in r["separations"] if s["state"] == "interference"]
        self.assertEqual([(s["a"], s["b"]) for s in bad], [("D", "L1")] if bad[0]["a"] == "D" else [("L1", "D")])
        self.assertEqual(check(r, "interference")["state"], "fail")

    def test_limits_that_are_not_given_are_not_reported_as_passed(self):
        r = evaluate(self.base())
        for n in ("envelope_length", "envelope_diameter", "clipping", "aperture_ratio", "edge_thickness"):
            self.assertEqual(check(r, n)["state"], "not_requested")
        r = evaluate(self.base(constraints={"max_envelope_length_mm": 39.0, "max_envelope_diameter_mm": 28.0}))
        self.assertEqual((check(r, "envelope_length")["state"], check(r, "envelope_diameter")["state"]), ("fail", "pass"))
        self.assertAlmostEqual(check(r, "envelope_length")["margin"], -1.0)

    def test_sum_of_losses_is_only_an_upper_limit(self):
        c = self.base(source={"input_diameter_mm": 7.0})
        s = evaluate(c)["optics"]["clipping"]
        self.assertGreater(s["sum"], s["largest_single"])
        between = (s["sum"] + s["largest_single"]) / 2
        states = [check(evaluate({**c, "constraints": {"max_clipping": x}}), "clipping")["state"] for x in (0.9 * s["largest_single"], between, 1.1 * s["sum"])]
        self.assertEqual(states, ["fail", "unknown", "pass"])

    def test_nothing_holds_the_stack_without_a_ring(self):
        c = self.base()
        c["stack"].pop()
        r = evaluate(c)
        self.assertEqual(check(r, "stack_closed")["state"], "fail")
        self.assertEqual(check(r, "ring_contact", "L2")["state"], "fail")

    def test_parts_without_common_annulus(self):
        c = self.base()
        c["housing"]["opening_diameter_mm"] = 20.1
        r = evaluate(c)
        self.assertEqual((r["status"], r["layout"]), ("infeasible", None))
        self.assertIn("no common annulus", r["checks"][0]["text"])


class Compatibility(unittest.TestCase):
    def test_equal_diameter_is_not_enough(self):
        good, bad = evaluate(example("keplerian_4x_cells")), evaluate(example("same_diameter_misfit"))
        self.assertEqual((good["status"], bad["status"]), ("feasible", "infeasible"))
        self.assertEqual([check(r, "radial_clearance", "L1")["state"] for r in (good, bad)], ["pass", "pass"])
        self.assertEqual([check(r, "thread_engagement", "L1")["state"] for r in (good, bad)], ["pass", "fail"])

    def test_unknown_tolerance_leaves_the_fit_open(self):
        c = config([ln("L1", BICONVEX), ln("L2", BICONVEX)], [bare("L1"), tube("spacer", "S", 20.0), bare("L2"), ring()])
        r = evaluate(with_values(c, {"lenses/L1/diameter_tolerance_mm": None}))
        self.assertEqual((r["status"], check(r, "radial_clearance_largest_lens", "L1")["state"]), ("undetermined", "unknown"))

    def test_catalogue_mount(self):
        c = example("keplerian_4x_cells")
        states = []
        for mount in ("syn:Synthetic/SYN-TUBE-24-60", "syn:Synthetic/SYN-TUBE-36-60", "syn:Synthetic/SYN-NONE"):
            c["stack"][0]["mount_component"] = mount
            states.append(check(evaluate(c), "mount_compatibility", "C1")["state"])
        self.assertEqual(states, ["pass", "fail", "unknown"])
        c["stack"][0]["mount_component"] = "syn:Synthetic/SYN-TUBE-24-60"
        self.assertEqual(check(evaluate(resolve(c)), "mount_compatibility", "C1")["state"], "pass")


class MissingData(unittest.TestCase):
    def test_every_null_is_reported_and_never_feasible(self):
        c = resolve(example("keplerian_4x_cells"))
        paths = [f"source/{k}" for k in c["source"]] + [f"housing/{k}" for k in c["housing"] if k.endswith("_mm")]
        paths += [f"stack/{p['id']}/{k}" for p in c["stack"] for k in p if k.endswith("_mm")] + ["stack/C1/ring/length_mm"]
        paths += [f"lenses/L1/{k}" for k in ("radii_mm", "thicknesses_mm", "indices", "diameter_mm", "clear_aperture_mm", "diameter_tolerance_mm", "decenter_mm", "tilt_mrad")]
        self.assertGreater(len(paths), 45)
        for p in paths:
            r = evaluate(with_values(c, {p: None}))
            self.assertEqual(r["status"], "undetermined", p)
            self.assertIn(p, [m["path"] for m in r["missing"]])

    def test_example_without_radii(self):
        r = evaluate(example("doublet_without_radii"))
        self.assertEqual((r["status"], r["layout"], r["optics"]), ("undetermined", None, None))
        self.assertIn("lenses/L1/radii_mm", r["checks"][0]["text"])
        with self.assertRaises(ValueError):
            svg(r)

    def test_mechanics_without_optics(self):
        r = evaluate(with_values(resolve(example("keplerian_4x_cells")), {"lenses/L1/indices": None}))
        self.assertIsNotNone(r["layout"])
        self.assertIsNone(r["optics"])
        self.assertEqual(r["status"], "undetermined")
        self.assertIn("<svg", svg(r))

    def test_catalogue_values_keep_their_origin(self):
        c = Catalog.load().get("syn:Synthetic/SYN-ACH-24-48-NIR")
        p = from_component(c, 1064.0)
        self.assertEqual((p["radii_mm"], p["indices"], p["basis"]), (None, None, "synthetic_demonstration"))


class Configuration(unittest.TestCase):
    def test_errors_name_their_place(self):
        good = example("keplerian_4x_cells")
        self.assertEqual(validate(good), [])

        def errors(change):
            c = copy.deepcopy(good)
            change(c)
            return " | ".join(validate(c))
        for change, text in (
                (lambda c: c["source"].pop("m2"), "source/m2: missing"), (lambda c: c["source"].update(m2=0.9), "source/m2: must be 1 or more"),
                (lambda c: c["source"].update(wavelength_nm=float("nan")), "source/wavelength_nm"), (lambda c: c["source"].update(wavelength_um=1), "source/wavelength_um: unknown entry"),
                (lambda c: c["stack"].reverse(), "retaining ring closes the stack"), (lambda c: c["lenses"].reverse(), "in the order of 'lenses'"),
                (lambda c: c["stack"][1].update(id="C1"), "C1: the name is used more than once"), (lambda c: c["stack"][1].update(inner_diameter_mm=40.0), "stack/S1/inner_diameter_mm"),
                (lambda c: c["stack"][1].update(type="wedge"), "stack/2: type must be one of"), (lambda c: c["target"].update(adjuster="A9"), "no adjuster 'A9'"),
                (lambda c: c["target"].update(kind="focus_at"), "target/z_mm"), (lambda c: c["stack"][0].update(basis="manufacturer_specification"), "must name its document"),
                (lambda c: c["lenses"][0].update(prescription=BICONVEX), "either component or prescription"), (lambda c: c["tolerances"][0].update(sigma_k=None), "sigma_k"),
                (lambda c: c["tolerances"].append(c["tolerances"][0]), "listed more than once"), (lambda c: c["housing"].update(bore_diameter_mm=20.0), "housing/opening_diameter_mm"),
                (lambda c: c.update(schema="x"), "schema: must be"), (lambda c: c.update(stack=[]), "stack: must be a list"), (lambda c: c.update(extra=1), "extra: unknown entry"),
                (lambda c: c["stack"][0].update(seat_side="left"), "seat_side: must be one of")):
            self.assertIn(text, errors(change))
        for bad in (None, [], "x", {}, {"lenses": [None], "stack": [3]}, {**good, "lenses": [3]}, {**good, "stack": [{}]}, {**good, "source": 3}, {**good, "tolerances": 3}, {**good, "housing": 5}):
            self.assertTrue(validate(bad))
            with self.assertRaises(ConfigError):
                resolve(bad)

    def test_unknown_catalogue_lens_and_tolerance_path(self):
        c = example("keplerian_4x_cells")
        c["lenses"][0]["component"] = "syn:Synthetic/SYN-NONE"
        with self.assertRaisesRegex(ConfigError, "no lens"):
            resolve(c)
        c = example("keplerian_4x_cells")
        c["tolerances"][0]["parameter"] = "stack/S9/length_mm"
        with self.assertRaisesRegex(ConfigError, "no such value"):
            resolve(c)

    def test_input_is_not_changed_and_results_repeat(self):
        c = example("galilean_4x_barrel")
        before = copy.deepcopy(c)
        a, b = evaluate(c), evaluate(resolve(c))
        self.assertEqual(c, before)
        self.assertEqual(json.dumps(a["layout"]), json.dumps(b["layout"]))
        self.assertEqual(json.dumps(a["checks"]), json.dumps(b["checks"]))
        for n in examples():
            json.dumps(evaluate(example(n)), allow_nan=False)                    # finite numbers only

    def test_tolerances_for_the_monte_carlo_functions(self):
        t = {x.name: x for x in toleranced(example("keplerian_4x_cells"))}
        self.assertEqual((t["stack/S1/length_mm"].nominal, t["stack/S1/length_mm"].tolerance), (215.0, 0.05))
        self.assertEqual(t["lenses/L1/decenter_mm"].distribution, "uniform")

    def test_tolerance_of_an_unknown_value(self):
        c = with_values(resolve(example("keplerian_4x_cells")), {"lenses/L1/thicknesses_mm": None})
        self.assertEqual(evaluate(c)["status"], "undetermined")
        with self.assertRaisesRegex(ValueError, "lenses/L1/thicknesses_mm/0"):
            toleranced(c)

    def test_adjusted_refuses_what_it_cannot_reach(self):
        for name in ("same_diameter_misfit", "doublet_without_radii"):
            with self.assertRaises(ValueError):
                adjusted(example(name))
        c = example("keplerian_4x_cells")
        c["stack"][2]["travel_mm"] = [10.0, 14.0]
        c["stack"][2]["length_mm"] = 13.0
        with self.assertRaisesRegex(ValueError, "outside the travel"):
            adjusted(c)

    def test_skipping_the_part_comparison_is_never_feasible(self):
        self.assertEqual(evaluate(example("keplerian_4x_cells"), interference=False)["status"], "undetermined")


class Examples(unittest.TestCase):
    STATUS = {"doublet_without_radii": "undetermined", "focusing_with_stop": "feasible", "galilean_4x_barrel": "feasible", "keplerian_4x_cells": "feasible",
              "relay_2x_with_stop": "feasible", "same_diameter_misfit": "infeasible"}

    def test_status(self):
        self.assertEqual({n: evaluate(example(n))["status"] for n in examples()}, self.STATUS)

    def test_the_examples_are_synthetic(self):
        for n in examples():
            self.assertEqual(set(evaluate(example(n))["bases"].values()), {"synthetic_demonstration"}, n)

    def test_drawing_uses_the_calculated_positions(self):
        r = evaluate(example("galilean_4x_barrel"))
        text = svg(r)
        self.assertIn(f"air gap L1 to L2 {r['quantities']['air_gap_L1_L2_mm']['value']:.3f} mm", text)
        self.assertIn("mechanical envelope 163.000 mm", text)
        self.assertEqual(text.count("<polygon"), 4 * 2 + 2 + 1)      # both halves of housing, spacer, adjuster and ring; two lenses; the beam

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(["examples"]), 0)
            self.assertEqual(main(["evaluate", "galilean_4x_barrel", "--out", f"{d}/a"]), 0)
            self.assertEqual({p.name for p in Path(d, "a").iterdir()}, {"config.json", "result.json", "assembly.svg"})
            self.assertEqual(main(["evaluate", f"{d}/a/config.json"]), 0)
            self.assertEqual(main(["evaluate", "same_diameter_misfit"]), 1)
            self.assertEqual(main(["evaluate", "doublet_without_radii"]), 2)
            self.assertEqual(main(["evaluate", "galilean_4x_barrel", "--out", f"{d}/a"]), 3)       # an existing folder is never written to
            self.assertEqual(main(["evaluate", f"{d}/missing.json"]), 3)
        self.assertIn("feasible", out.getvalue())
        self.assertIn("missing.json", err.getvalue())

    @unittest.skipUnless(STORED.is_dir(), "examples not present next to the tests")
    def test_stored_results(self):
        def close(a, b):
            if isinstance(a, dict):
                return a.keys() == b.keys() and all(close(a[k], b[k]) for k in a)
            if isinstance(a, list):
                return len(a) == len(b) and all(map(close, a, b))
            return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-9) if isinstance(a, (int, float)) and isinstance(b, (int, float)) else a == b
        self.assertEqual(json.loads((STORED / "schema.json").read_text(encoding="utf-8")), json_schema())
        for n in examples():
            r = json.loads(json.dumps(evaluate(example(n))))
            old = json.loads((STORED / n / "result.json").read_text(encoding="utf-8"))
            for k in ("status", "checks", "quantities", "adjustment", "missing", "warnings"):
                self.assertTrue(close(r[k], old[k]), f"{n}: {k}")

    def test_schema_covers_every_table(self):
        s = json_schema()
        self.assertEqual(set(s["$defs"]), set(TABLES))
        for n in examples():
            self.assertLessEqual(set(example(n)), set(s["properties"]))


if __name__ == "__main__":
    unittest.main()
