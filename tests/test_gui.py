"""Application tests: calculation modules, projects, reports and the local HTTP interface (no browser needed)."""
import copy
import http.client
import json
import math
import re
import socket
import tempfile
import threading
import time
import unittest
import zipfile
from io import BytesIO
from pathlib import Path

import numpy as np

import opticalagent
from optomechanicaldesigner import assembly as asm
from optomechanicaldesigner.lenscell import cadquery_available
from opticalagent.gui import modules as md
from opticalagent.gui import reporting
from opticalagent.gui.server import EXAMPLES, STATIC, serve
from opticalagent.gui.workspace import TEMPLATES, Workspace
from opticalagent.optics import system as sy
from opticalagent.optics.raytrace import Surface
from opticalagent_core.figure import Figure, ticks, to_svg
from opticalagent.report.pdf import Pdf


def metric(module, name, **inputs):
    return md.compute(module, inputs)["outputs"]["metrics"][name]


class Calculations(unittest.TestCase):
    def test_every_module_passes_its_independent_checks(self):
        for m in ("system", "beam", "psf", "microscope", "ao"):
            v = md.compute(m, {})["outputs"]["verification"]
            self.assertTrue(v and all(c["pass"] for c in v), m)

    def test_single_surface_focus_closed_form(self):
        # one refracting surface: paraxial focus at n R / (n - 1)
        s = [Surface(50.0, 1.5, 150.0, 10.0)]
        m = sy.analyse(s, 0, 587.6, 2.0, 0.0, 1.0, 5)["metrics"]
        self.assertAlmostEqual(m["bfl_mm"], 150.0, places=9)

    def test_singlet_focal_length_matches_lensmaker(self):
        x = md.SYSTEM_PRESETS["Biconvex singlet, 100 mm"]
        n, r, d = 1.52, 103.3, 4.0
        f = 1 / ((n - 1) * (2 / r - (n - 1) * d / (n * r * r)))
        self.assertAlmostEqual(metric("system", "efl_mm", **x), f, places=6)

    def test_all_presets_give_finite_images(self):
        for name, x in md.SYSTEM_PRESETS.items():
            m = md.compute("system", x)["outputs"]["metrics"]
            self.assertEqual(m["lost_rays"], 0, name)
            self.assertLess(m["rms_axis_um"], 50, name)

    def test_beam_expander_closed_form(self):
        o = md.compute("beam", {})["outputs"]
        self.assertAlmostEqual(o["metrics"]["output_diameter_mm"], 12.0, places=3)
        w0 = o["metrics"]["output_waist_diameter_mm"] / 2
        self.assertAlmostEqual(o["metrics"]["half_divergence_mrad"], 1e3 * 1.03e-3 / (math.pi * w0), places=9)

    def test_changed_inputs_change_results(self):
        cases = (("system", {"field_deg": 10.0}), ("beam", {"input_diameter_mm": 4.0}), ("psf", {"z11": 0.6}),
                 ("microscope", {"scan_half_angle_deg": 4.0}), ("ao", {"seed": 4}), ("cad", {"wall_mm": 4.0}))
        for m, x in cases:
            a, b = md.compute(m, {}), md.compute(m, x)
            self.assertNotEqual(a["result_digest"], b["result_digest"], m)
            self.assertNotEqual(a["input_digest"], b["input_digest"], m)
            self.assertEqual(a["result_digest"], md.compute(m, {})["result_digest"], m)

    def test_multiphoton_widths_and_aberration(self):
        a, b = md.compute("psf", {})["outputs"], md.compute("psf", {"z11": 0.6})["outputs"]
        w = [a["widths"][f"{n}P"]["fwhm_z_um"] for n in (1, 2, 3)]
        self.assertTrue(w[0] > w[1] > w[2])
        self.assertAlmostEqual(a["metrics"]["strehl_1P"], 1.0, places=9)
        self.assertLess(b["metrics"]["strehl_1P"], 0.9)

    def test_hollow_focus_has_no_width(self):
        o = md.compute("psf", {"polarization": "azimuthal"})["outputs"]
        self.assertTrue(all(v is None for w in o["widths"].values() for v in w.values()))

    def test_microscope_scaling(self):
        a, b = md.compute("microscope", {}), md.compute("microscope", {"scan_half_angle_deg": 1.5})
        ratio = b["outputs"]["metrics"]["fov_full_um"] / a["outputs"]["metrics"]["fov_full_um"]
        self.assertAlmostEqual(ratio, math.tan(math.radians(1.5)) / math.tan(math.radians(2.5)), places=3)

    def test_input_validation_names_the_field(self):
        for m, x, key in (("beam", {"wavelength_nm": -1}, "wavelength_nm"), ("beam", {"wavelength_nm": "abc"}, "wavelength_nm"),
                          ("psf", {"NA": 1.4}, "NA"), ("beam", {"wavelength_nm": float("nan")}, "wavelength_nm"),
                          ("ao", {"seed": 1.5}, "seed"), ("psf", {"polarization": "q"}, "polarization")):
            with self.assertRaises(md.ViewError) as c:
                md.compute(m, x)
            self.assertIn(key, c.exception.fields, (m, x))
        with self.assertRaises(md.ViewError):
            md.compute("beam", {"not_an_input": 1})

    def test_tolerance_yield_is_the_share_of_passing_samples(self):
        done = []
        x = {"samples": 60}
        o = md.compute("tolerance", x, progress=lambda a, b: done.append((a, b)))["outputs"]
        for r in o["runs"]:
            self.assertAlmostEqual(r["yield_pct"], 100 * r["passed"] / 60)
            self.assertTrue(r["wilson95_pct"][0] <= r["yield_pct"] <= r["wilson95_pct"][1])
            self.assertTrue(r["recomputed"]["matches_stored"])
            self.assertTrue(all(sum(h["counts"]) == 60 for h in r["histograms"].values()))
        self.assertEqual(done[-1][0], done[-1][1])
        with self.assertRaises(md.Cancelled):
            md.compute("tolerance", x, cancelled=lambda: True)


class Assembly(unittest.TestCase):
    def test_volumes_against_closed_form(self):
        a = md.build_assembly(md.resolve(md.MODULES["cad"], {}))
        for p in a["parts"]:
            pr = np.array(p["profile"])
            r, z = pr[:, 0], pr[:, 1]
            r1, z1 = np.roll(r, -1), np.roll(z, -1)
            v = abs(math.pi / 3 * np.sum((r * r + r * r1 + r1 * r1) * (z1 - z)))
            self.assertAlmostEqual(p["volume_mm3"] / v, 1.0, places=9, msg=p["label"])

    def test_wide_beam_is_reported_as_clipping(self):
        ok = md.compute("cad", {})["outputs"]
        self.assertTrue(ok["ok"])
        bad = md.compute("cad", {"input_diameter_mm": 7.5})["outputs"]
        self.assertFalse(bad["ok"])
        self.assertIn("clipping", {c["state"] for c in bad["clearances"]})

    def test_polygon_distance(self):
        sq = [[0, 0], [1, 0], [1, 1], [0, 1]]
        far = [[3, 0], [4, 0], [4, 1], [3, 1]]
        self.assertAlmostEqual(asm.polygon_distance(sq, far)["distance_mm"], 2.0)

    @unittest.skipUnless(cadquery_available(), "CadQuery not installed")
    def test_profiles_match_cad_solids(self):
        r = asm.cad_check(md.build_assembly(md.resolve(md.MODULES["cad"], {})))
        self.assertTrue(r["pass"])
        self.assertLess(r["max_volume_rel_diff"], 1e-9)


class Reports(unittest.TestCase):
    def test_pdf_offsets_and_text(self):
        d = Pdf("Title", "footer")
        d.heading("Heading (one)", 1)
        d.figures([Figure("Plot", "x", "y", [{"name": "a", "x": [0, 1], "y": [0, 1]}])], 1)
        b = d.result()
        self.assertTrue(b.startswith(b"%PDF-1."))
        start = int(re.search(rb"startxref\s+(\d+)", b)[1])
        self.assertEqual(b[start:start + 4], b"xref")
        rows = re.findall(rb"(\d{10}) 00000 n", b[start:])
        for k, off in enumerate(rows, 1):
            self.assertTrue(b[int(off):].startswith(f"{k} 0 obj".encode()))

    def test_svg_escapes_text(self):
        s = to_svg(Figure("<b>&", "x", "y", [{"name": "", "x": [0, 1], "y": [0, 1]}]))
        self.assertNotIn("<b>", s)
        self.assertIn("&lt;b&gt;&amp;", s)

    def test_ticks_are_inside_the_range(self):
        for a, b in ((0, 1), (-3e-7, 2e-7), (995, 1003)):
            t = ticks(a, b)
            self.assertTrue(all(a - 1e-9 * abs(b - a) <= v <= b + 1e-9 * abs(b - a) for v in t) and len(t) > 1)

    def test_report_follows_the_saved_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Workspace(Path(d))
            p = ws.load(ws.create("Report <test>", next(iter(TEMPLATES))))
            stale = {"beam": md.compute("beam", {"input_diameter_mm": 5.0})}       # belongs to other inputs: not reused
            c = reporting.content(p, ["beam"], stale)
            self.assertEqual(c["results"]["beam"]["result_digest"], md.compute("beam", p["modules"]["beam"])["result_digest"])
            page = reporting.to_html(c)
            self.assertIn("Report &lt;test&gt;", page)
            for t in ("SIMULATION", "No measured data were used", "synthetic reference", "Reproducibility"):
                self.assertIn(t, page)
            p["status"]["beam.input_diameter_mm"] = "measured"
            self.assertIn("1 input value(s) are marked by the user as measured", reporting.to_html(reporting.content(p, ["beam"])))


class Projects(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.ws = Workspace(Path(self.dir.name))

    def tearDown(self):
        self.dir.cleanup()

    def test_round_trip_and_outside_edit(self):
        pid = self.ws.create("A", next(iter(TEMPLATES)))
        p = self.ws.load(pid)
        p["modules"]["beam"]["input_diameter_mm"] = 3.5
        self.ws.save(pid, p)
        q = self.ws.load(pid)
        self.assertEqual(q["modules"]["beam"]["input_diameter_mm"], 3.5)
        self.assertFalse(q["changed_outside"])
        f = self.ws.path(pid)
        f.write_text(f.read_text(encoding="utf-8").replace("3.5", "3.6"), encoding="utf-8")
        self.assertTrue(self.ws.load(pid)["changed_outside"])

    def test_rejects_bad_projects(self):
        good = self.ws.load(self.ws.create("A"))
        for change in ({"schema": "other/1"}, {"name": " "}, {"modules": {"nope": {}}}, {"status": {"beam.m2": "verified"}},
                       {"modules": {"beam": {"m2": 0.2}}}):
            with self.assertRaises(md.ViewError, msg=str(change)):
                self.ws.add({**copy.deepcopy(good), **change})
        for pid in ("../x", "a/b", "", "A B"):
            with self.assertRaises(KeyError):
                self.ws.load(pid)


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.httpd, cls.app, cls.url = serve(0, cls.dir.name)
        cls.port = cls.httpd.server_port
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.dir.cleanup()

    def call(self, method, path, body=None, headers=None, raw=False):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        h = {"Content-Type": "application/json"} if body is not None else {}
        c.request(method, path, None if body is None else body if isinstance(body, (str, bytes)) else json.dumps(body),
                  {**h, **(headers or {})})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data if raw else json.loads(data), dict(r.getheaders())

    def wait(self, jid):
        for _ in range(1200):
            j = self.call("GET", f"/api/jobs/{jid}")[1]
            if j["status"] != "running":
                return j
            time.sleep(0.1)
        self.fail("job did not finish")

    def test_page_is_self_contained(self):
        st, page, h = self.call("GET", "/", raw=True)
        self.assertEqual(st, 200)
        self.assertIn("default-src 'self'", h["Content-Security-Policy"])
        for f in STATIC.iterdir():
            self.assertEqual(self.call("GET", f"/static/{f.name}", raw=True)[0], 200)
            hosts = set(re.findall(r"https?://([\w.-]+)", f.read_text(encoding="utf-8")))
            self.assertLessEqual(hosts, {"www.w3.org"}, f.name)          # XML namespace identifier only

    def test_running_version_is_reported(self):
        b = self.call("GET", "/api/bootstrap")[1]
        self.assertEqual(b["version"], opticalagent.__version__)
        self.assertEqual(b["packages"]["opticalagent"], opticalagent.__version__)
        self.assertEqual(set(b["packages"]), {"opticalagent", "opticalagent-core", "threephotonsim", "wavefrontlab", "optomechanicaldesigner"})
        self.assertIn('id="appversion"', self.call("GET", "/", raw=True)[1].decode())

    def test_second_copy_cannot_share_the_port(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(OSError):
            serve(self.port, d)

    def test_dark_centre_is_not_a_feasible_focus(self):
        text = ("Design a three-photon microscope with a 1700 nm excitation wavelength, azimuthal polarization, NA 0.95 water "
                "immersion objective and a minimum 300 um scanning field.")
        for polarization, status in (("azimuthal", "verification_failed"), ("circular", "feasible")):
            d = self.call("POST", "/api/assistant/new", {"text": text.replace("azimuthal", polarization)})[1]
            self.assertEqual(d["summary"]["state"], "needs_confirmation")
            d = self.call("POST", f"/api/assistant/{d['id']}/confirm", {"spec_digest": d["summary"]["spec_digest"]})[1]
            if d["result"] is None:
                d = self.call("POST", f"/api/assistant/{d['id']}/run", {})[1]
            self.assertEqual(d["result"]["status"], status)

    def test_refuses_foreign_requests(self):
        self.assertEqual(self.call("GET", "/api/bootstrap", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.call("POST", "/api/projects", {"name": "x"}, {"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.call("POST", "/api/projects", "name=x", {"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.call("POST", "/api/projects", "{", {})[0], 400)
        for p in ("/static/../server.py", "/static/%2e%2e/server.py", "/files/reports/..%5c..%5cx/y", "/files/other/x", "/nope"):
            self.assertEqual(self.call("GET", p)[0], 404, p)

    def refused(self, length, body):
        """Raw request of a foreign page; the answer is read only after everything was sent."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=30) as c:
            c.sendall(f"POST /api/projects HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nOrigin: http://evil.example\r\n"
                      f"Content-Type: application/json\r\nContent-Length: {length}\r\n\r\n".encode())
            time.sleep(0.2)
            c.sendall(body)
            time.sleep(0.2)
            return c.makefile("rb").readline()

    def test_refusal_reaches_the_sender(self):
        before = len(self.app.ws.list())
        self.assertIn(b" 403 ", self.refused(300_000, b" " * 300_000))
        self.assertIn(b" 403 ", self.refused(300_000, b"{"))               # the announced body never arrives
        self.assertIn(b" 403 ", self.refused("many", b""))
        self.assertEqual(len(self.app.ws.list()), before)

    def test_compute_and_errors(self):
        st, r, _ = self.call("POST", "/api/compute/beam", {"input_diameter_mm": 4.0})
        self.assertEqual((st, r["kind"]), (200, "simulation"))
        self.assertAlmostEqual(r["outputs"]["metrics"]["output_diameter_mm"], 16.0, places=2)
        st, r, _ = self.call("POST", "/api/compute/beam", {"m2": 0.5})
        self.assertEqual(st, 422)
        self.assertIn("m2", r["fields"])
        self.assertEqual(self.call("POST", "/api/compute/none", {})[0], 422)

    def test_tool_states_are_not_overstated(self):
        b = self.call("GET", "/api/bootstrap")[1]
        for t in b["tools"]:
            if t["tool"] != "CadQuery":
                self.assertNotIn(t["state"], ("available", "verified_for_analysis"), t)
                self.assertEqual(t["verified_analyses"], [])
        self.assertEqual(b["extensions"], [])
        self.assertEqual(len(b["modules"]), 7)

    def test_project_life_cycle(self):
        pid = self.call("POST", "/api/projects", {"name": "Life cycle", "template": next(iter(TEMPLATES))})[1]["id"]
        p = self.call("GET", f"/api/projects/{pid}")[1]
        p["modules"]["psf"]["NA"] = 0.8
        self.assertEqual(self.call("POST", f"/api/projects/{pid}/save", p)[0], 200)
        exported = self.call("GET", f"/api/projects/{pid}/export")[1]
        self.assertEqual(exported["modules"]["psf"]["NA"], 0.8)
        other = self.call("POST", "/api/projects/import", exported)[1]["id"]
        self.assertNotEqual(other, pid)
        self.assertEqual(self.call("GET", f"/api/projects/{other}")[1]["modules"], exported["modules"])

    def test_tolerance_job_and_cancel(self):
        jid = self.call("POST", "/api/jobs/tolerance", {"inputs": {"samples": 50}, "scope": {}})[1]["id"]
        j = self.wait(jid)
        self.assertEqual((j["status"], j["done"]), ("finished", j["total"]))
        jid = self.call("POST", "/api/jobs/tolerance", {"inputs": {"samples": 20000}, "scope": {}})[1]["id"]
        self.call("POST", f"/api/jobs/{jid}/cancel", {})
        j = self.wait(jid)
        self.assertEqual((j["status"], j["result"]), ("cancelled", None))
        self.assertEqual(self.call("POST", "/api/jobs/tolerance", {"inputs": {"samples": 1}, "scope": {}})[0], 422)

    def test_report_job(self):
        pid = self.call("POST", "/api/projects", {"name": "Report", "template": next(iter(TEMPLATES))})[1]["id"]
        j = self.wait(self.call("POST", "/api/jobs/report", {"project": pid, "sections": ["beam", "cad"]})[1]["id"])
        self.assertEqual(j["status"], "finished", j["error"])
        base = f"/files/reports/{pid}/{j['result']['folder']}"
        st, page, _ = self.call("GET", f"{base}/report.html", raw=True)
        self.assertEqual(st, 200)
        self.assertNotIn(b"<script", page)
        st, pdf, h = self.call("GET", f"{base}/report.pdf?download", raw=True)
        self.assertTrue(pdf.startswith(b"%PDF") and "attachment" in h["Content-Disposition"])
        again = self.wait(self.call("POST", "/api/jobs/report", {"project": pid, "sections": ["beam", "cad"]})[1]["id"])
        self.assertEqual(again["result"]["digest"], j["result"]["digest"])
        self.assertEqual(len(self.call("GET", f"/api/projects/{pid}/reports")[1]), 2)

    def test_assistant_calculates_only_after_confirmation(self):
        d = self.call("POST", "/api/assistant/new", {"text": EXAMPLES[0]})[1]
        a = f"/api/assistant/{d['id']}"
        self.assertEqual((d["summary"]["state"], d["result"]), ("needs_confirmation", None))
        self.assertEqual(self.call("POST", f"{a}/run", {})[0], 422)
        self.assertEqual(self.call("POST", f"{a}/confirm", {"spec_digest": "0" * 64})[0], 422)
        self.assertEqual(self.call("POST", f"{a}/confirm", {"spec_digest": d["summary"]["spec_digest"]})[0], 200)
        d = self.call("POST", f"{a}/run", {})[1]
        self.assertEqual(d["result"]["status"], "feasible")
        folder = self.call("POST", f"{a}/save", {})[1]["saved"]
        self.assertTrue(self.call("POST", f"{a}/replay", {"folder": folder})[1]["replay"]["ok"])
        z = zipfile.ZipFile(BytesIO(self.call("GET", f"/api/designs/{folder}/zip", raw=True)[1]))
        self.assertIn(f"{folder}/report.html", z.namelist())
        d = self.call("POST", f"{a}/provide", {"field": "output_diameter_mm", "value": 15, "unit": "mm"})[1]
        self.assertEqual((d["summary"]["state"], d["result"]), ("needs_confirmation", None))

    def test_assistant_asks_for_missing_inputs(self):
        d = self.call("POST", "/api/assistant/new", {"text": "Design a beam expander for a 1030 nm laser with a 3 mm input beam."})[1]
        self.assertEqual(d["summary"]["state"], "needs_input")
        self.assertIn("output_diameter_mm", [m["field"] for m in d["missing"]])

    def test_step_export(self):
        st, data, _ = self.call("POST", "/api/action/step", {}, raw=True)
        if cadquery_available():
            self.assertTrue(st == 200 and data.startswith(b"ISO-10303-21"))
        else:
            self.assertEqual(st, 422)

    def test_searches(self):
        r = self.call("POST", "/api/action/expander_search", {})[1]["outputs"]
        self.assertEqual(r["status"], "feasible")
        r = self.call("POST", "/api/action/relay_search", {"min_transmission_pct": 100, "max_walk_pct": 0.1})[1]["outputs"]
        self.assertEqual((r["status"], r["feasible"]), ("infeasible", 0))


if __name__ == "__main__":
    unittest.main()
