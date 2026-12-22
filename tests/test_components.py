import contextlib
import copy
import io
import json
import math
import tempfile
import unittest
from pathlib import Path

from opticalagent import components as oc
from opticalagent.components import __main__ as cli
from opticalagent.components import catalog, importers, schema
from opticalagent.optics.raytrace import Surface, paraxial_efl, trace_ray

ROOT = Path(__file__).resolve().parents[1]
ID = "syn:Synthetic/SYN-"
CAT = oc.synthetic()
LOCAL = {"status": "local_only", "basis": "test"}
HOSTS = {"Example Optics": ["optics.example"]}


def verified(**fields):
    """A verified record of an invented manufacturer on a reserved example domain."""
    f = {"efl_mm": 50.0, "center_thickness_mm": 4.0} | fields
    return {"schema": schema.SCHEMA, "record_class": "manufacturer_verified", "kind": "plano_convex", "manufacturer": "Example Optics",
            "part_number": "EX-50", "description": "", "fields": {k: {"value": v, "status": "verified", "source": "page"} for k, v in f.items()},
            "provenance": {"confidence": "manufacturer_page", "sources": {"page": {"url": "https://www.optics.example/EX-50", "retrieved": "2026-01-31"}}}}


def errors(c, hosts=("optics.example",)):
    return " | ".join(oc.validate_component(c, hosts)[0])


class Synthetic(unittest.TestCase):
    def test_every_record_is_labelled_and_valid(self):
        data = oc.load_file(catalog.SYNTHETIC_FILE)
        self.assertEqual(catalog.check(data), ([], []))
        self.assertEqual({c["kind"] for c in data["components"]}, set(oc.KINDS))
        for c in data["components"]:
            self.assertTrue(oc.component_id(c).startswith(ID))
            self.assertIn("Invented", c["description"])
            self.assertEqual(c["provenance"]["sources"], {})
            self.assertLessEqual({f["status"] for f in c["fields"].values()}, {"synthetic", "derived", "unknown", "not_applicable"})
            self.assertEqual(set(c["fields"]), set(schema.fields_of(c["kind"])))

    def test_synthetic_cannot_look_commercial(self):
        c = copy.deepcopy(CAT.get(ID + "PCX-24-48-NIR"))
        self.assertEqual(errors(c), "")
        self.assertIn("belong to synthetic", errors({**c, "manufacturer": "Example Optics"}))
        self.assertIn("belong to synthetic", errors({**c, "part_number": "PCX-48"}))
        self.assertIn("belong to synthetic", errors({**verified(), "manufacturer": "synthetic"}))
        self.assertIn("belong to synthetic", errors({**verified(), "part_number": "syn-1"}))
        s = copy.deepcopy(c)
        s["provenance"]["sources"] = {"page": {"url": "https://www.optics.example/x", "retrieved": "2026-01-31"}}
        self.assertIn("no source", errors(s))
        s = copy.deepcopy(c)
        s["fields"]["efl_mm"]["status"] = "verified"
        self.assertIn("not allowed in class synthetic", errors(s))


class Validation(unittest.TestCase):
    def test_verified_needs_official_source(self):
        self.assertEqual(errors(verified()), "")
        self.assertIn("not an https page", errors(verified(), ()))
        for url in ("http://optics.example/a", "https://optics.example.org/a", "https://notoptics.example/a", "https://optics.example" + chr(64) + "evil.example/",
                    "https://evil.example/?optics.example", "https://optics.example/a b", None, 5):
            c = verified()
            c["provenance"]["sources"]["page"]["url"] = url
            self.assertIn("not an https page", errors(c), url)
        for day in ("2026-02-29", "2026-13-01", "31.01.2026", "", None):
            c = verified()
            c["provenance"]["sources"]["page"]["retrieved"] = day
            self.assertIn("YYYY-MM-DD", errors(c), day)
        c = verified()
        del c["fields"]["efl_mm"]["source"]
        self.assertIn("must name its source", errors(c))
        c = verified()
        c["fields"]["bfl_mm"] = {"value": 47.0, "status": "derived"}
        self.assertIn("must state its rule", errors(c))

    def test_unknown_is_explicit(self):
        c = schema.complete(verified())
        self.assertEqual(c["fields"]["clear_aperture_mm"], {"value": None, "status": "unknown"})
        c["fields"]["clear_aperture_mm"] = {"value": 20.0, "status": "unknown"}
        self.assertIn("must not carry a value", errors(c))
        c["fields"]["clear_aperture_mm"] = {"value": None, "status": "verified", "source": "page"}
        self.assertIn("must be a positive number", errors(c))
        c["fields"]["clear_aperture_mm"] = {"value": None, "status": "withheld"}
        self.assertEqual(errors(c), "")

    def test_bad_values(self):
        for name, v in (("efl_mm", -50.0), ("efl_mm", 0), ("efl_mm", True), ("efl_mm", "50"), ("efl_mm", math.nan), ("diameter_mm", -1), ("coating_range_nm", [1700, 1050]),
                        ("coating_range_nm", [1050]), ("radii_mm", [25.0, 0]), ("radii_mm", ["plane", 25.0]), ("radii_mm", [-25.0, "plane"]), ("radii_mm", [200.0, "plane"]),
                        ("glasses", ["A", "B"]), ("glasses", [""]), ("diameter_tolerance_mm", [0.1, -0.1]), ("coating_type", "gold"), ("damage_threshold", {"wavelength_nm": 1}),
                        ("center_thickness_mm", [1]), ("radii_mm", [[1], 2]), ("coating_type", ["broadband"])):
            self.assertNotEqual(errors(verified(**{name: v})), "", (name, v))
        self.assertIn("larger than the diameter", errors(verified(diameter_mm=20.0, clear_aperture_mm=21.0)))
        self.assertIn("uncoated", errors(verified(coating_type="uncoated", coating_range_nm=[1000, 1100])))
        self.assertIn("not a field", errors(verified(thread="x")))
        for broken in (None, [], {}, {**verified(), "fields": []}, {**verified(), "kind": ["x"]}, {**verified(), "provenance": 3}, {**verified(), "extra": 1}):
            self.assertNotEqual(errors(broken), "")

    def test_inconsistent_values_are_reported(self):
        good = {"radii_mm": [25.84, "plane"], "bfl_mm": 47.36, "diameter_mm": 24.0, "edge_thickness_mm": 1.0}
        self.assertEqual(oc.validate_component(verified(**good), ["optics.example"]), ([], []))
        self.assertIn("bfl_mm", oc.validate_component(verified(**good | {"bfl_mm": 50.0}), ["optics.example"])[1][0])
        self.assertIn("edge_thickness_mm", oc.validate_component(verified(**good | {"edge_thickness_mm": 3.0}), ["optics.example"])[1][0])


class Files(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def save(self, name="a.json", comps=None, red=LOCAL):
        catalog.save_file(self.dir / name, "test", "manufacturer_verified", comps or [verified()], red, HOSTS)
        return self.dir / name

    def test_edit_is_detected(self):
        p = self.save()
        self.assertEqual(len(oc.Catalog.load([p])), len(CAT) + 1)
        p.write_text(p.read_text(encoding="utf-8").replace("50.0", "51.0"), encoding="utf-8")
        with self.assertRaisesRegex(oc.CatalogError, "digest"):
            oc.load_file(p)
        for text in ("{", "[]", '{"schema": NaN}', '{"a": 1, "a": 2}'):
            p.write_text(text, encoding="utf-8")
            with self.assertRaises(oc.CatalogError):
                oc.load_file(p)

    def test_classes_do_not_mix(self):
        with self.assertRaisesRegex(oc.CatalogError, "in a file of class"):
            self.save(comps=[verified(), CAT.get(ID + "PCX-24-48-NIR")])
        with self.assertRaisesRegex(oc.CatalogError, "listed twice"):
            self.save(comps=[verified(), verified()])
        p = self.save()
        with self.assertRaisesRegex(oc.CatalogError, "already"):
            oc.Catalog.load([p, p])

    def test_redistribution(self):
        cat = oc.Catalog.load([self.save()])
        self.assertEqual(len(cat.export_public([ID + "PCX-24-48-NIR"])), 1)
        with self.assertRaisesRegex(oc.CatalogError, "not permitted"):
            cat.export_public(["mfr:Example Optics/EX-50"])
        cat = oc.Catalog.load([self.save("b.json", red={"status": "unknown", "basis": "no terms found"})])
        self.assertFalse(cat.may_redistribute("mfr:Example Optics/EX-50"))
        with self.assertRaisesRegex(oc.CatalogError, "redistribution"):
            self.save(red={"status": "permitted"})

    def test_source_table(self):
        row, = oc.Catalog.load([self.save()]).source_table()
        self.assertEqual(row["sources"], [{"url": "https://www.optics.example/EX-50", "retrieved": "2026-01-31"}])
        self.assertEqual(row["fields"]["verified"], ["efl_mm", "center_thickness_mm"])
        self.assertFalse(row["may_redistribute"])

    def test_pair_references(self):
        p = copy.deepcopy(CAT.get(ID + "PAIR-K4"))
        for bad, text in ((ID + "NONE", "not loaded"), (ID + "TUBE-24-60", "right kind"), ("mfr:Example Optics/EX-50", "only refer")):
            q = copy.deepcopy(p)
            q["fields"]["lens_2"]["value"] = bad
            with self.assertRaisesRegex(oc.CatalogError, text):
                catalog.save_file(self.dir / "p.json", "t", "synthetic", [q], {"status": "permitted", "basis": "test"})
                oc.Catalog([oc.load_file(self.dir / "p.json")])

    def test_select(self):
        r = CAT.select(kinds=["plano_convex"], efl_range_mm=(90, 200), min_clear_aperture_mm=20, coated_for_nm=1064)
        self.assertIn(ID + "PCX-24-192-NIR", [x["id"] for x in r["match"]])
        self.assertIn(ID + "PCX-24-192-L1064", [x["id"] for x in r["match"]])
        self.assertEqual([x["id"] for x in r["unknown"]], [ID + "PCX-36-96-NIR"])
        no = {x["id"]: x["reasons"] for x in r["rejected"]}
        self.assertIn("coating range", no[ID + "PCX-24-192-VIS"][0])
        self.assertIn("no antireflection", no[ID + "PCX-24-192-BARE"][0])
        self.assertEqual(sum(map(len, r.values())), 13)

    def test_command_line(self):
        out = self.dir / "mine.json"
        table = ROOT / "examples" / "components" / "user_components.csv"
        for args, text in ((["import", str(table), str(out)], "3 user-entered"), (["validate", str(out)], "redistribution unknown"),
                           (["--catalog", str(out), "--no-synthetic", "list"], "User-entered"), (["--catalog", str(out), "show", "usr:Example Workshop/EW-60"], "57.88"),
                           (["fit", ID + "PCX-24-48-NIR", ID + "TUBE-24-60"], '"compatible"'), (["template", "mounting_tube"], "thread_depth_mm"), (["sources"], "[]"),
                           (["pair", ID + "PCX-24-48-NIR", ID + "PCX-24-192-NIR", "--wavelength-nm", "1064"], "keplerian")):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(cli.main(args), 0, args)
            self.assertIn(text, buf.getvalue())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["import", str(table), str(out)]), 2)
            self.assertEqual(cli.main(["show", "syn:nothing"]), 2)


class Import(unittest.TestCase):
    HEAD = "kind,manufacturer,part_number,efl_mm,radii_mm,source_url,retrieved\n"

    def fails(self, text, message, **k):
        with self.assertRaisesRegex(oc.CatalogError, message):
            importers.import_csv(text, **k)

    def test_rows(self):
        a, b = importers.import_csv("\ufeff" + self.HEAD + "plano_convex,M,1,50,25.8;plane,,\n\nplano_concave,M,2,-50,,,\n")
        self.assertEqual((a["record_class"], a["fields"]["radii_mm"]), ("user_entered", {"value": [25.8, "plane"], "status": "user"}))
        self.assertNotIn("radii_mm", b["fields"])

    def test_nothing_is_guessed(self):
        for cell in ("50 mm", '"1,000"', "5O", "nan", "inf", "0", "-50", "0x10", "1_0"):
            self.fails(self.HEAD + f"plano_convex,M,1,{cell},,,\n", "line 2: efl_mm")
        self.fails(self.HEAD + "plano_convex,M,1,50\n", "4 cells instead of 7")
        self.fails(self.HEAD + "plano_convex,M,1,50,,,\nplano_convex,m,1,60,,,\n", "same component as line 2")
        self.fails(self.HEAD + "mirror,M,1,50,,,\n", "kind must be")
        self.fails("kind,manufacturer,part_number,focal\n", "unknown column 'focal'")
        self.fails("kind,manufacturer\n", "part_number is missing")
        self.fails(self.HEAD, "no component")
        self.fails("", "missing")
        self.fails(self.HEAD + "plano_convex,Synthetic,SYN-1,50,,,\n", "belong to synthetic")

    def test_verified_table_needs_source(self):
        row = self.HEAD + "plano_convex,Example Optics,1,50,,{},{}\n"
        k = {"record_class": "manufacturer_verified", "hosts": HOSTS}
        c, = importers.import_csv(row.format("https://optics.example/1", "2026-01-31"), **k)
        self.assertEqual(c["fields"]["efl_mm"]["status"], "verified")
        self.fails(row.format("", ""), "needs a source", **k)
        self.fails(row.format("https://shop.example/1", "2026-01-31"), "not an https page", **k)
        self.fails(row.format("https://optics.example/1", ""), "YYYY-MM-DD", **k)
        self.fails(row.format("", ""), "can hold", record_class="synthetic")


def _surfaces(c, n, reverse):
    r, t = oc.value(c, "radii_mm")[0], oc.value(c, "center_thickness_mm")
    return ([(r, n, t), (math.inf, 1.0, None)] if not reverse else [(math.inf, n, t), (-r, 1.0, None)])


class Optics(unittest.TestCase):
    def test_index_against_published_values(self):
        for glass, lam, n in (("N-BK7", 587.6, 1.51680), ("N-BK7", 1064.0, 1.50663), ("fused silica", 587.6, 1.45846), ("fused silica", 1064.0, 1.44963)):
            self.assertAlmostEqual(oc.refractive_index(glass, lam), n, delta=1.2e-5)
        self.assertIsNone(oc.refractive_index("N-BK7", 5000.0))
        self.assertIsNone(oc.refractive_index("SYN-FLINT", 1064.0))

    def test_focal_length_against_ray_trace(self):
        for part, lam in (("PCX-24-48-NIR", 1064.0), ("PCX-24-192-NIR", 780.0), ("PCV-24-48-NIR", 1550.0)):
            c = CAT.get(ID + part)
            r, n = oc.focal_length_at(c, lam), oc.refractive_index("N-BK7", lam)
            s = [Surface(a, b, t or 0.0) for a, b, t in _surfaces(c, n, False)]
            self.assertEqual(r["basis"], "calculated")
            self.assertAlmostEqual(paraxial_efl(s) / r["efl_mm"], 1.0, delta=1e-3)          # radii are rounded to 0.01 mm
            h = 0.01                                                                        # a real ray crosses the axis at the focus
            p = trace_ray(s, (0.0, h, -1.0), (0.0, 0.0, 1.0))
            q = trace_ray([*s[:-1], Surface(math.inf, 1.0, 1.0)], (0.0, h, -1.0), (0.0, 0.0, 1.0))
            self.assertAlmostEqual(p[-1][1] / (p[-1][1] - q[-1][1]) / r["bfl_mm"], 1.0, delta=2e-3)

    def test_nothing_is_calculated_without_data(self):
        a = CAT.get(ID + "ACH-24-48-NIR")
        r = oc.focal_length_at(a, 1064.0)
        self.assertEqual((r["basis"], r["efl_mm"], r["index"]), ("as_stated", 48.0, None))
        self.assertIn("inside", r["note"])
        self.assertIn("outside", oc.focal_length_at(a, 700.0)["note"])
        self.assertEqual(oc.focal_length_at(schema.complete(verified()), 1064.0)["basis"], "as_stated")

    def test_coating_and_aperture(self):
        s = {p: oc.coating_at(CAT.get(ID + "PCX-24-192-" + p), 1064.0)["state"] for p in ("NIR", "VIS", "BARE", "L1064")}
        self.assertEqual(s, {"NIR": "in_range", "VIS": "out_of_range", "BARE": "uncoated", "L1064": "at_line"})
        self.assertEqual(oc.coating_at(CAT.get(ID + "PCX-24-192-L1064"), 1030.0)["state"], "unknown")
        self.assertEqual(oc.coating_at(schema.complete(verified()), 1064.0)["state"], "unknown")
        self.assertIsNone(oc.clear_aperture(CAT.get(ID + "PCX-36-96-NIR"))["diameter_mm"])
        missing = [m["field"] for m in oc.missing_for(CAT.get(ID + "PCX-24-48-NIR"), "short_pulses")]
        self.assertEqual(missing, ["damage_threshold", "gdd_fs2"])


class Pairs(unittest.TestCase):
    def test_signs_and_spacing(self):
        k = oc.lens_pair(CAT.get(ID + "PCX-24-48-NIR"), CAT.get(ID + "PCX-24-192-NIR"), 1064.0)
        g = oc.lens_pair(CAT.get(ID + "PCV-24-48-NIR"), CAT.get(ID + "PCX-24-192-NIR"), 1064.0)
        self.assertEqual((k["configuration"], g["configuration"]), ("keplerian", "galilean"))
        self.assertAlmostEqual(k["magnification"], -4.0)
        self.assertAlmostEqual(g["magnification"], 4.0)
        self.assertAlmostEqual(k["thin_lens_spacing_mm"], 240.0)
        self.assertAlmostEqual(g["thin_lens_spacing_mm"], 144.0)

    def test_collimated_beam_by_ray_trace(self):
        """An axis-parallel ray leaves parallel, higher by the signed magnification: separate code from the matrices."""
        for a in ("PCX-24-48-NIR", "PCV-24-48-NIR", "PCX-24-30-NIR"):
            for lam in (1064.0, 1550.0):
                c1, c2 = CAT.get(ID + a), CAT.get(ID + "PCX-24-192-NIR")
                p, n = oc.lens_pair(c1, c2, lam), oc.refractive_index("N-BK7", lam)
                s = _surfaces(c1, n, False) + _surfaces(c2, n, True)
                t = [s[0][2], p["air_gap_mm"], s[2][2], 100.0]
                pts = trace_ray([Surface(r, i, d) for (r, i, _), d in zip(s, t)], (0.0, 0.01, -1.0), (0.0, 0.0, 1.0))
                self.assertAlmostEqual(pts[-2][1] / 0.01 / p["magnification"], 1.0, delta=2e-3)
                self.assertLess(abs(pts[-1][1] - pts[-2][1]) / 100.0, 1e-6)
                self.assertAlmostEqual(p["matrix_check"]["magnification"], pts[-2][1] / 0.01, places=4)

    def test_incomplete_and_impossible(self):
        v = schema.complete(verified())
        p = oc.lens_pair(v, CAT.get(ID + "PCX-24-192-NIR"), 1064.0)
        self.assertEqual((p["missing"], p["air_gap_mm"]), (["back focal length"], None))
        self.assertIsNotNone(p["thin_lens_spacing_mm"])
        p = oc.lens_pair(CAT.get(ID + "PCX-24-48-NIR"), CAT.get(ID + "PCV-24-48-NIR"), 1064.0)
        self.assertIn("converging", p["problems"][0])
        p = oc.lens_pair(CAT.get(ID + "PCV-24-72-NIR"), CAT.get(ID + "PCX-24-48-NIR"), 1064.0)
        self.assertIn("no positive spacing", p["problems"][0])
        with self.assertRaises(ValueError):
            oc.lens_pair(CAT.get(ID + "TUBE-24-60"), v, 1064.0)

    def test_tubes(self):
        lens, big = CAT.get(ID + "PCX-24-48-NIR"), CAT.get(ID + "PCX-36-192-NIR")
        small, long, wide = (CAT.get(ID + "TUBE-" + t) for t in ("24-60", "24-260", "36-60"))
        self.assertEqual(oc.check_lens(lens, small)["verdict"], "compatible")
        self.assertEqual(oc.check_lens(lens, small)["limiting_aperture_mm"], 21.0)
        self.assertEqual(oc.check_lens(big, small)["verdict"], "incompatible")
        self.assertEqual(oc.check_lens(lens, wide)["verdict"], "incompatible")
        self.assertEqual(oc.check_lens(big, wide)["verdict"], "unknown")                    # free aperture of the tube not known
        c = copy.deepcopy(lens)
        c["fields"]["diameter_mm"]["value"] = 23.7
        self.assertEqual(oc.check_lens(c, small)["checks"][0]["state"], "unknown")
        out = CAT.get(ID + "PCX-24-192-NIR")
        p = oc.lens_pair(lens, out, 1064.0)
        self.assertEqual(oc.check_pair(lens, out, p, long)["verdict"], "compatible")
        self.assertEqual(oc.check_pair(lens, out, p, small)["verdict"], "incompatible")

    def test_catalogue_pairs(self):
        for name in ("K4", "G4", "A4"):
            r = CAT.get(ID + "PAIR-" + name)
            a, b, t = (CAT.get(oc.value(r, k)) for k in ("lens_1", "lens_2", "tube"))
            p = oc.lens_pair(a, b, 1064.0)
            self.assertAlmostEqual(abs(p["magnification"]), 4.0)
            self.assertEqual((p["problems"], p["missing"]), ([], []))
            self.assertEqual(oc.check_pair(a, b, p, t)["verdict"], "compatible")


if __name__ == "__main__":
    unittest.main()
