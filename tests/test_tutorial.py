"""The beam expander tutorial: stored files, tables in the text, the empty worksheet and the documented import."""
import contextlib
import csv
import importlib.util
import io
import re
import tempfile
import unittest
from pathlib import Path

from opticalagent.components import Catalog, CatalogError, value
from opticalagent.components import __main__ as components_cli
from opticalagent.components.importers import import_csv

ROOT = Path(__file__).resolve().parents[1]
DIR, DOC = ROOT / "examples" / "tutorial", ROOT / "docs" / "TUTORIAL_BEAM_EXPANDER.md"
WORKSHEET = DIR / "commercial_parts_worksheet.csv"
HEAD = ("kind", "manufacturer", "part_number", "description", "source_url", "retrieved")


def quiet(f, *args):
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        return f(*args), o.getvalue(), e.getvalue()


@unittest.skipUnless(DIR.is_dir() and DOC.is_file(), "examples and docs not present next to the tests")
class Tutorial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("beam_expander_tutorial", DIR / "beam_expander_tutorial.py")
        cls.t = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.t)
        cls.text = DOC.read_text(encoding="utf-8")

    def filled(self, **change):
        """The worksheet with invented numbers (those of synthetic lenses), so that the workflow is tested without manufacturer data."""
        cat, like = Catalog.load(), {"LC1715-C": "PCV-24-48-NIR", "LA1131-C": "PCX-24-48-NIR", "LA1951-C": "PCX-24-30-NIR", "LA1509-C": "PCX-24-96-NIR",
                                     "LA1708-C": "PCX-24-192-NIR", "SM1L40": "TUBE-24-60"}
        rows = list(csv.DictReader(io.StringIO(WORKSHEET.read_text(encoding="utf-8"))))
        for r in rows:
            c = cat.get("syn:Synthetic/SYN-" + like[r["part_number"]])
            r["retrieved"] = "2026-01-31"
            for n in r:
                v = None if n in HEAD else value(c, n)
                if v is not None:
                    r[n] = ";".join(map(str, v)) if isinstance(v, list) else (">=" if n == "clear_aperture_mm" and c["kind"] != "mounting_tube" else "") + str(v)
            r.update({k: v for k, v in change.items() if k in r})
        out = io.StringIO()
        w = csv.DictWriter(out, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        return out.getvalue()

    def test_stored_files(self):
        with tempfile.TemporaryDirectory() as d:
            code, shown, _ = quiet(self.t.main, [str(Path(d) / "new")])
            self.assertEqual(code, 0)
            new = {p.name: p.read_text(encoding="utf-8") for p in (Path(d) / "new").iterdir()}
        old = {p.name: p.read_text(encoding="utf-8") for p in (DIR / "synthetic").iterdir()}
        self.assertEqual(set(new), set(old))
        ids = lambda s: re.sub(r"clip\d+", "clip", s)                                                               # noqa: E731
        for n in new:
            self.assertEqual(ids(new[n]), ids(old[n]), n)
            self.assertTrue(n == "comparison.md" or "ynthetic" in new[n], n)
        self.assertIn(new["comparison.md"], self.text)
        self.assertIn("nothing here can be bought", shown)

    def test_links(self):
        local = [t for t in re.findall(r"\]\(([^)]+)\)", self.text) if not t.startswith("https://")]
        self.assertEqual([t for t in local if not (DOC.parent / t).is_file()], [])

    def test_worksheet_holds_no_specification(self):
        rows = list(csv.DictReader(io.StringIO(WORKSHEET.read_text(encoding="utf-8"))))
        self.assertEqual(len(rows), 6)
        for r in rows:
            self.assertEqual({n for n, v in r.items() if v} - {"kind", "manufacturer", "part_number", "source_url"}, set())
            self.assertIn(r["part_number"], self.text)
            self.assertIn(r["source_url"], self.text)
        with self.assertRaises(CatalogError) as c:
            import_csv(WORKSHEET.read_text(encoding="utf-8"))
        self.assertIn("retrieved", str(c.exception))

    def test_import_workflow(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "w.csv").write_text(self.filled(), encoding="utf-8")
            self.assertEqual(quiet(components_cli.main, ["import", str(d / "w.csv"), str(d / "p.json")])[0], 0)
            code, shown, _ = quiet(self.t.main, [str(d / "r"), "--catalog", str(d / "p.json")])
            self.assertEqual(code, 0)
            self.assertIn("user entries are not checked", shown)
            self.assertIn("Recommended: usr:Thorlabs/LC1715-C + usr:Thorlabs/LA1708-C", shown)
            self.assertNotIn("SYN-", shown)
            self.assertIn("clipping at most", (d / "r" / "report.txt").read_text(encoding="utf-8"))                  # >= became a lower limit
            for n in ("ranking.svg", "beam_diameter.svg"):
                self.assertIn("local use only", (d / "r" / n).read_text(encoding="utf-8"))
            cat = Catalog.load([d / "p.json"])
            with self.assertRaises(CatalogError):
                cat.export_public(["usr:Thorlabs/LC1715-C"])

    def test_wrong_file_or_used_folder_is_named(self):
        with tempfile.TemporaryDirectory() as d:
            for args, said in (([str(Path(d) / "new"), "--catalog", str(Path(d) / "none.json")], "No such file"), ([d], "choose a new folder")):
                with self.assertRaises(SystemExit) as c, contextlib.redirect_stderr(io.StringIO()) as err:
                    self.t.main(args)
                self.assertEqual(c.exception.code, 2)
                self.assertIn(said, err.getvalue())
            self.assertFalse((Path(d) / "new").exists())

    def test_import_names_problems(self):
        with self.assertRaises(CatalogError) as c:
            import_csv(self.filled(efl_mm="48"))
        self.assertIn("the sign does not fit", str(c.exception))
        for bad in (">= 21,6", ">21.6", ">="):
            with self.assertRaises(CatalogError):
                import_csv(self.filled(clear_aperture_mm=bad))
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "w.csv").write_text(self.filled(coating_type="", coating_range_nm=""), encoding="utf-8")
            _, shown, _ = quiet(components_cli.main, ["import", str(Path(d) / "w.csv"), str(Path(d) / "p.json")])
        self.assertIn("LA1708-C: still unknown and needed for a beam expander: coating_type", shown)


if __name__ == "__main__":
    unittest.main()
