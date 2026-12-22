"""Links of every page of this repository, and the values that docs/DEMONSTRATION.md promises for each recording."""
import json
import math
import re
import unittest
from pathlib import Path

from opticalagent.components import Catalog
from opticalagent.gui import modules as md
from opticalagent.gui import redesign as rd
from opticalagent.selection import make_request, read_request, select

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "docs" / "DEMONSTRATION.md"
PAGES = sorted(p for p in ROOT.rglob("*.md") if p.relative_to(ROOT).parts[0] in ("docs", "packages") or p.parent == ROOT)


def prose(page):
    """The text of a page without its code blocks."""
    return re.sub(r"```.*?```", "", page.read_text(encoding="utf-8"), flags=re.S)


def anchors(page):
    """Heading anchors in the form that GitHub gives them."""
    heads = re.findall(r"^#+ (.+)$", prose(page), re.M)
    return {re.sub(r"[^\w\- ]", "", re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", h).strip().lower()).replace(" ", "-") for h in heads}


def exact(path):
    """The file exists with exactly these upper- and lower-case letters, which matters on Linux and on GitHub."""
    path = path.resolve()
    if not path.is_file() or ROOT not in path.parents:
        return False
    return all(q.name in {c.name for c in q.parent.iterdir()} for q in (path, *path.parents) if ROOT in q.parents)


@unittest.skipUnless(DEMO.is_file(), "docs not present next to the tests")
class Links(unittest.TestCase):
    def test_local_links_images_and_anchors(self):
        bad, seen = [], 0
        for page in PAGES:
            for link in re.findall(r"\]\(([^)\s]+)\)", prose(page)):
                if link.startswith("https://"):
                    continue
                seen += 1
                name, _, anchor = link.partition("#")
                target = page.parent / name if name else page
                if not exact(target) or (anchor and anchor not in anchors(target)):
                    bad.append(f"{page.relative_to(ROOT).as_posix()}: {link}")
        self.assertGreater(seen, 30)
        self.assertEqual(bad, [])

    def test_every_image_is_shown_on_a_page(self):
        text = "".join(prose(p) for p in PAGES)
        self.assertEqual([p.name for p in (ROOT / "docs" / "images").iterdir() if p.name not in text], [])


@unittest.skipUnless(DEMO.is_file(), "docs not present next to the tests")
class DemonstrationPage(unittest.TestCase):
    """Every value is calculated again and must be on the page in the form printed there."""

    @classmethod
    def setUpClass(cls):
        cls.text = " ".join(DEMO.read_text(encoding="utf-8").split())

    def shows(self, *parts):
        for p in parts:
            self.assertIn(p, self.text)

    def rows(self, first):
        return [[c.strip() for c in line.strip("| \n").split("|")] for line in DEMO.read_text(encoding="utf-8").splitlines()
                if line.startswith("| " + first)]

    def test_selection(self):
        request = re.search(r"enter `([^`]+)`", self.text)[1]
        pairs = select(Catalog.load(), make_request(**read_request(request)["values"]))["accepted"]
        a = pairs[0]
        k = next(i for i, p in enumerate(pairs) if p["configuration"] == "keplerian")
        self.assertEqual((a["configuration"], k), ("galilean", 3))
        self.assertIsNone(a["beam"]["internal_focus"])
        self.assertIsNotNone(pairs[k]["beam"]["internal_focus"])
        self.shows(f"{len(pairs)} valid pairs", " with ".join(a[n].rpartition("/")[2] for n in ("lens_1", "lens_2")),
                   f"magnification {a['magnification']:+.0f}", f"length {a['length_mm']:.1f} mm",
                   f"output beam of {a['beam']['output_diameter_mm']:.1f} mm", f"fourth, with {pairs[k]['length_mm']:.1f} mm")

    def test_correction(self):
        cases = json.loads((Path(rd.__file__).parent / "static" / "redesign_examples.json").read_text(encoding="utf-8"))
        case = next(c for c in cases if c["id"] == "expander")
        self.shows(case["title"], next(c["title"] for c in cases if "exclude each other" in c["title"]))
        r = rd.run(case["case"])
        best, other = r["recommended"], r["alternatives"][0]
        p = {q["metric"]: q for q in best["performance"]}
        limit = {q["metric"]: q["max"] for q in best["verification"]["requirements"]}
        for name, metric, scale, unit in (("lens spacing", "length_mm", 1, "mm"), ("output defocus", "defocus_waves", 1, "waves"),
                                          ("half divergence", "divergence_mrad", 1, "mrad"), ("largest clipping loss", "clip_loss_max", 100, "%")):
            (row,) = self.rows(name)
            self.assertEqual(row[1], f"at most {limit[metric] * scale:g} {unit}")
            for shown, key in zip(row[2:], ("before", "after")):
                number, u = shown.split()
                digits = len(number.partition(".")[2])
                self.assertEqual((number, u), (f"{p[metric][key] * scale:.{digits}f}", unit), name)
        (row,) = self.rows("clear aperture of lens 2")
        c = best["changes"]["ca2_mm"]
        self.assertEqual(row[2:], [f"{c['from']:g} mm", f"{c['to']:g} mm"])
        kinds = [[c["kind"] for c in x["changes"].values()].count("exchanged part") for x in (best, other)]
        self.assertEqual(kinds, [1, 2])
        self.shows(f"is {best['design']['spacing_mm'] - other['design']['spacing_mm']:.0f} mm shorter")
        margin = next(m for m in best["verification"]["margins"] if m["metric"] == "clip_loss_max")["normalized_margin"]
        self.shows(f"clipping margin of the recommendation is only {100 * margin:.0f} %")

    def test_lens_tube(self):
        o = md.compute("cad", {})["outputs"]
        m, near = o["metrics"], min((c for c in o["clearances"] if c["kind"] == "beam"), key=lambda c: c["distance_mm"])
        self.assertEqual(near["name"], "Retaining ring 1 / beam envelope")
        self.shows(f"length {m['length_mm']:.2f} mm", f"outer diameter {m['outer_diameter_mm']:.1f} mm",
                   f"beam envelope {near['distance_mm']:.2f} mm, at retaining ring 1")
        wide = md.compute("cad", {"seat_lip_mm": 2.0})["outputs"]["metrics"]["min_beam_clearance_mm"]
        self.shows(f"smallest clearance falls to {wide:.2f} mm")

    def test_yield_table(self):
        runs = md.compute("tolerance", {})["outputs"]["runs"]
        self.shows(f"has {sum(r['samples'] for r in runs)} simulated assemblies")

        def short(v):
            return "100" if v > 99.95 else f"{math.floor(10 * v + 0.5) / 10:.1f}"

        for name in ("coarse", "standard", "precision"):
            (row,) = self.rows(name)
            mine = [r for r in runs if r["class"].lower() == name]
            self.assertEqual(row[1:], [f"{short(r['yield_pct'])} % ({short(r['wilson95_pct'][0])} to {short(r['wilson95_pct'][1])})" for r in mine])


if __name__ == "__main__":
    unittest.main()
