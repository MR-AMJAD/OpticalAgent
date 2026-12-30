"""Tests of the page Practical alignment: stored data against new calculations, input checks, the small yield run and the server."""
import http.client
import json
import math
import re
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from opticalagent.alignment import study
from opticalagent.alignment.decision import FAIL, INCONCLUSIVE, PASS, decide
from opticalagent.gui import alignment as al
from opticalagent.gui import modules as md
from opticalagent.gui.modules import Cancelled, ViewError
from opticalagent.gui.server import STATIC, serve

ROOT = Path(__file__).resolve().parents[1]
STORED = json.loads((STATIC / "alignment_example.json").read_text(encoding="utf-8"))
EXAMPLE = ROOT / "examples" / "alignment" / "galilean_4x_156.json"


class Stored(unittest.TestCase):
    """The file behind the charts belongs to this version of the calculation."""

    @classmethod
    def setUpClass(cls):
        cls.bench = al.Bench()

    def test_single_assemblies_equal_the_stored_run(self):
        for i in (0, 1, 2, 3, 57, 132, 799):
            r = self.bench.assembly(i)["states"]
            for k in ("none", "axial", "practical"):
                x, y, ok = STORED["conditions"][k]["first"][i]
                self.assertEqual(r[k]["passes"], bool(ok), (i, k))
                self.assertLess(math.dist(r[k]["pointing_mrad"], (x, y)), 0.00072, (i, k))

    @unittest.skipUnless(EXAMPLE.is_file(), "examples not present next to the tests")
    def test_numbers_of_the_published_example(self):
        e = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.assertEqual(STORED["study_sha256"], e["study_sha256"])
        for q in STORED["conditions"].values():
            for k in ("passed", "samples", "lower_bound", "upper_bound"):
                self.assertAlmostEqual(q[k], e["verified"][q["title"]][k], 6)
            self.assertEqual(q["decision"], e["verified"][q["title"]]["decision"]["state"])
        for k, q in STORED["confirmed"].items():
            self.assertEqual(q["decision"], e["verified"][k]["decision"]["state"], k)
        for k, s in STORED["sweeps"].items():
            self.assertEqual((s["levels"], s["classification"]), (e["sweeps"][k]["levels"], {a: b for a, b in e["sweeps"][k]["classification"].items() if a != "bounds"}))
            self.assertEqual([p["passed"] for p in s["points"]], [p["passed"] for p in e["sweeps"][k]["points"]])

    def test_histograms_hold_all_assemblies(self):
        for k, q in STORED["conditions"].items():
            self.assertEqual(sum(q["histogram"]), 10000, k)
        within = sum(STORED["conditions"]["practical"]["histogram"][:25])          # bins below 0.5 mrad
        self.assertEqual(within, 10000)

    def test_estimate_agrees_with_the_simulation(self):
        b = self.bench.assembly(0)["budget"][-1]["sigma_mrad"]
        self.assertLess(abs(b / STORED["conditions"]["practical"]["sigma_axis_mrad"] - 1), 0.05)

    def test_labels(self):
        self.assertIn("Simulation", STORED["note"])
        self.assertIn("Invented", STORED["note"])
        self.assertIn("Nothing here was built or measured", (STATIC / "alignment.js").read_text(encoding="utf-8"))


class Assembly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bench = al.Bench()

    def test_overview(self):
        o = self.bench.overview()
        self.assertAlmostEqual(o["metrics"]["magnification"], 4, 2)
        self.assertEqual(o["limits"]["output_pointing_mrad"]["max"], 0.5)
        self.assertTrue(o["drawing"].startswith("data:image/svg+xml;base64,"))
        h = study(al.NAME)["hardware"]
        self.assertEqual({q["key"]: q["value"] for q in o["hardware"]}["lateral/resolution_mm"], 1000 * h["lateral"]["resolution_mm"])

    def test_steps_end_in_the_final_state(self):
        r = self.bench.assembly(132)
        self.assertEqual(r["steps"][-1]["true_pointing_mrad"], r["states"]["practical"]["pointing_mrad"])
        self.assertEqual({s["call"][0] for s in r["steps"]}, {"curvature", "pointing", "move", "lock"})
        self.assertFalse(r["states"]["axial"]["passes"])
        self.assertTrue(r["states"]["practical"]["passes"])
        self.assertLess(math.hypot(*r["states"]["ideal"]["pointing_mrad"]), 1e-12)

    def test_readings_differ_from_the_truth(self):
        r = self.bench.assembly(5)
        s = next(s for s in r["steps"] if s["call"][0] == "pointing")
        self.assertNotEqual(s["seen"], s["true_pointing_mrad"])

    def test_perfect_hardware_reaches_the_ideal(self):
        r = self.bench.assembly(132, {k: 0 for k in al.HARDWARE})
        self.assertLess(math.hypot(*r["states"]["practical"]["pointing_mrad"]), 0.06)      # what remains is the scale error of 1 %

    def test_coarse_hardware_changes_only_the_practical_state(self):
        a, b = self.bench.assembly(9), self.bench.assembly(9, {"lateral/lock_shift_mm": 200})
        self.assertEqual(a["errors"], b["errors"])
        self.assertEqual(a["states"]["none"], b["states"]["none"])
        self.assertNotEqual(a["states"]["practical"], b["states"]["practical"])

    def test_refused(self):
        for n in (-1, 10000, 1.5, True, None, "3"):
            with self.assertRaises(ViewError):
                self.bench.assembly(n)
        for h in ({"other": 1}, [], {"lateral/resolution_mm": -1}, {"lateral/resolution_mm": math.nan}, {"lateral/resolution_mm": True}, {"lateral/resolution_mm": "5"}, {"lateral/resolution_mm": 1e6}):
            with self.assertRaises(ViewError, msg=str(h)):
                al.hardware(h)
        with self.assertRaises(ViewError) as e:
            al.hardware({"axial/backlash_mm": -2})
        self.assertIn("axial/backlash_mm", e.exception.fields)


class Yield(unittest.TestCase):
    def test_small_run(self):
        b, seen = al.Bench(), []
        with mock.patch.object(al, "SAMPLES", (40,)):
            r = b.yields(None, 40, lambda d, t, note="": seen.append((d, t)))
            self.assertEqual(r["cases"], b.yields(None, 40)["cases"])
            coarse = b.yields({"lateral/lock_shift_mm": 300}, 40)
        self.assertEqual(seen[-1], (160, 160))
        self.assertGreaterEqual(r["cases"]["practical"]["passed"], 38)
        self.assertLess(r["cases"]["none"]["passed"], 5)
        self.assertEqual(coarse["decision"], FAIL)
        self.assertEqual(r["decision"], INCONCLUSIVE)                              # 40 assemblies can never show 95 %
        self.assertEqual(coarse["cases"]["ideal"], r["cases"]["ideal"])
        for q in r["cases"].values():
            self.assertLessEqual(q["lower_bound"], q["yield"])
            self.assertGreaterEqual(q["upper_bound"], q["yield"])

    def test_cancel_and_sample_size(self):
        with self.assertRaises(Cancelled):
            al.Bench().yields(None, 250, cancelled=lambda: True)
        for n in (0, 3, True, "250", None, 10 ** 9):
            with self.assertRaises(ViewError):
                al.Bench().yields(None, n)


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.httpd, cls.app, _ = serve(0, cls.dir.name)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.dir.cleanup()

    def ask(self, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=60)
        c.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), {"Content-Type": "application/json"})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def test_page_files(self):
        self.assertEqual(self.ask("/static/alignment.js")[0], 200)
        self.assertEqual(json.loads(self.ask("/static/alignment_example.json")[1])["schema"], "opticalagent.alignment_page/2")
        self.assertIn(b"static/alignment.js", self.ask("/")[1])

    def test_requests(self):
        self.assertEqual(self.ask("/api/action/alignment_overview", {})[0], 200)
        code, data = self.ask("/api/action/alignment_assembly", {"assembly": 3})
        self.assertEqual((code, json.loads(data)["assembly"]), (200, 3))
        code, data = self.ask("/api/action/alignment_assembly", {"assembly": -3})
        self.assertEqual(code, 422)
        self.assertIn("whole number", json.loads(data)["error"])

    def test_job_and_cancel(self):
        self.assertEqual(self.ask("/api/jobs/alignment_yield", {"hardware": {"x": 1}, "samples": 250})[0], 422)
        code, data = self.ask("/api/jobs/alignment_yield", {"hardware": {}, "samples": 2000})
        self.assertEqual(code, 202)
        job = json.loads(data)["id"]
        self.ask(f"/api/jobs/{job}/cancel", {})
        for _ in range(300):
            s = json.loads(self.ask(f"/api/jobs/{job}")[1])["status"]
            if s != "running":
                break
            time.sleep(0.1)
        self.assertEqual(s, "cancelled")


class FocusAccuracy(unittest.TestCase):
    """Error estimate of ThreePhotonSim on the page Optical performance."""

    def test_estimate(self):
        if not hasattr(md.vf, "sampling_for"):
            self.skipTest("this ThreePhotonSim has no error estimate")
        for x in ({}, {"lateral_half_um": 12.0, "axial_half_um": 20.0, "grid": 21}):
            q = md.compute("psf", x)["outputs"]["sampling"]
            self.assertTrue(q["converged"])
            self.assertLess(q["error"], 1e-9)
        self.assertGreater(q["nphi"], 64)

    def test_version_without_estimate(self):
        class Old:
            pass
        with mock.patch.object(md, "vf", Old()):
            self.assertIsNone(md._sampling(None, 1.0, 1.0))


class Script(unittest.TestCase):
    def test_every_case_and_curve_has_a_name(self):
        t = (STATIC / "alignment.js").read_text(encoding="utf-8")
        for k in [*al.CASES, *STORED["sweeps"]]:
            self.assertTrue(re.search(rf"\b{k}: ", t), k)

    def test_three_states_and_no_old_words(self):
        t = (STATIC / "alignment.js").read_text(encoding="utf-8")
        for s in (PASS, FAIL, INCONCLUSIVE):
            self.assertIn(f"{s}: [", t)
        for word in ("not reached", '"shown"', '"open"', "sufficient"):
            self.assertNotIn(word, t)
        self.assertEqual({q["decision"] for q in STORED["confirmed"].values()}, {PASS, FAIL, INCONCLUSIVE})
        self.assertEqual(decide(40, 40, 0.95, 0.95)["state"], INCONCLUSIVE)


if __name__ == "__main__":
    unittest.main()
