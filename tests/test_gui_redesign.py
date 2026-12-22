"""Tests of the diagnosis and redesign page: figures against the engine metrics, projects, acceptance, report and replay."""
import copy
import http.client
import json
import math
import tempfile
import threading
import time
import unittest
from pathlib import Path

from opticalagent.diagnosis import evaluate
from opticalagent.gui import modules as md
from opticalagent.gui import redesign as rv
from opticalagent.gui.server import serve
from opticalagent.gui.workspace import Workspace, _digest

CASES = {e["id"]: e for e in rv.EXAMPLES}
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def study(name):
    return rv.run(CASES[name]["case"])


class View(unittest.TestCase):
    def test_examples_are_the_public_example_files(self):
        files = [json.loads(p.read_text(encoding="utf-8")) for d in ("redesign", "diagnosis") for p in (EXAMPLES / d).glob("*.json")]
        for e in rv.EXAMPLES:
            self.assertIn(e["case"], files, e["id"])
        self.assertEqual(sum(e["headline"] for e in rv.EXAMPLES), 3)

    def test_examples_give_the_stated_outcome(self):
        for name in CASES:
            v = rv.view(study(name))
            self.assertEqual(v["status"], "infeasible" if name == "conflict" else "corrected", name)
            for p in v["proposals"]:
                unmet = [q["id"] for q in p["after"]["requirements"] if not q["met"]]
                self.assertEqual(unmet, [p["relaxed_requirement"]["id"]] if p["relaxed"] else [], (name, p["key"]))
                for q in p["after"]["requirements"]:
                    self.assertEqual(q["value"], evaluate(v["kind"], p["after"]["design"])["metrics"][q["metric"]])

    def test_digest_does_not_depend_on_the_number_format(self):
        def browser(x):
            if isinstance(x, dict):
                return {k: browser(v) for k, v in x.items()}
            if isinstance(x, list):
                return [browser(v) for v in x]
            return int(x) if isinstance(x, float) and x == int(x) else x

        for e in rv.EXAMPLES:
            self.assertEqual(rv.run(e["case"])["result_sha256"], rv.run(browser(e["case"]))["result_sha256"], e["id"])

    def test_view_does_not_change_the_result(self):
        r = study("tube")
        before = copy.deepcopy(r)
        rv.view(r)
        self.assertEqual(r, before)

    def test_two_lens_figure_agrees_with_the_metrics(self):
        for name in ("expander", "tube"):
            c = CASES[name]["case"]
            near, far = rv.optics(c["kind"], c["design"])
            beam, m = near["series"][0], evaluate(c["kind"], c["design"])["metrics"]
            at_lens = beam["y"][min(range(len(beam["x"])), key=lambda i: abs(beam["x"][i] - c["design"]["spacing_mm"]))]
            self.assertAlmostEqual(2 * at_lens, m["output_diameter_mm"], places=6)
            self.assertAlmostEqual(2 * far["series"][0]["y"][0], m["output_diameter_mm"], places=6)

    def test_scan_figure_agrees_with_the_metrics(self):
        c = CASES["microscope"]["case"]
        relay, pupil = rv.optics("scan", c["design"])
        r = evaluate("scan", c["design"])
        m, diameter = r["metrics"], r["details"]["back_aperture_diameter_mm"]
        outer, centre, corner = pupil["series"]
        size = [max(s["x"]) - min(s["x"]) for s in (outer, centre)]
        self.assertAlmostEqual(size[0], diameter, places=9)
        self.assertAlmostEqual(size[1] / size[0], m["pupil_fill"], places=9)
        middle = [(max(corner[a]) + min(corner[a])) / 2 for a in "xy"]
        self.assertAlmostEqual(100 * math.hypot(*middle) / diameter, m["pupil_walk_pct"], places=9)
        self.assertAlmostEqual(relay["series"][0]["x"][-1], m["relay_length_mm"], places=9)

    def test_mechanics_agrees_with_the_diagnosis_model(self):
        r = study("tube")
        for d in (r["case"]["design"], r["recommended"]["design"]):
            a, m = rv.mechanics("expander_tube", d), evaluate("expander_tube", d)["metrics"]
            self.assertEqual((a["metrics"]["outer_diameter_mm"], a["metrics"]["length_mm"], a["metrics"]["min_beam_clearance_mm"]),
                             (m["tube_outer_diameter_mm"], m["tube_length_mm"], m["min_beam_clearance_mm"]))
        bad = rv.mechanics("expander_tube", r["case"]["design"] | {"spacing_mm": 3.0})
        self.assertFalse(bad["buildable"])
        self.assertTrue(bad["reason"])

    def test_no_yield_or_mechanics_is_invented(self):
        p = rv.view(study("microscope"))["proposals"][0]["after"]
        self.assertFalse(p["mechanics"]["supported"] or p["manufacturing"]["supported"])

    def test_causes_beside_a_conflict_are_explained(self):
        r = study("conflict")
        self.assertEqual(rv.view(r)["causes_note"], "")
        r["diagnosis"]["root_causes"] = study("expander")["diagnosis"]["root_causes"]
        self.assertIn("outside the conflict alone", rv.view(r)["causes_note"])
        self.assertIn("outside the conflict alone", str(rv.content("x", r, None)["blocks"]))

    def test_case_from_the_microscope_page(self):
        x = {f.name: f.default for f in md.MODULES["microscope"].fields}
        c = rv.case_from_page("microscope", x)["case"]
        m, page = evaluate("scan", c["design"])["metrics"], md.compute("microscope", x)["outputs"]["metrics"]
        self.assertAlmostEqual(m["pupil_walk_pct"], page["pupil_walk_pct"], places=9)
        self.assertAlmostEqual(100 * m["transmission"], page["transmission_pct"], places=9)
        self.assertEqual(rv.run(c)["original_outside_bounds"], [])
        self.assertEqual(rv.case_from_page("beam", {})["case"]["kind"], "expander")

    def test_wrong_cases_are_refused(self):
        good = CASES["expander"]["case"]
        for change in ({"kind": "x"}, {"design": {}}, {"requirements": []}, {"adjustable": {"f1_mm": {"values": []}}},
                       {"adjustable": {"spacing_mm": {"min": 9, "max": 1}}}, {"adjustable": {"zz": {"min": 0, "max": 1}}},
                       {"design": good["design"] | {"f1_mm": "50"}}, {"requirements": [good["requirements"][0] | {"hard": False}]}):
            with self.assertRaises(md.ViewError, msg=str(change)[:60]):
                rv.check_case(good | change)


class Projects(unittest.TestCase):
    def test_acceptance_is_stored_beside_the_original(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Workspace(Path(d))
            pid, case = ws.create("Study"), rv.check_case(CASES["expander"]["case"])
            p = ws.load(pid)
            self.assertIsNone(p["redesign"])
            self.assertEqual(_digest(p), _digest({k: v for k, v in p.items() if k != "redesign"}))    # older projects keep their digest
            r = rv.run(case)
            p["redesign"] = {"title": "T", "case": case, "accepted": rv.accepted_block(r, "0")}
            ws.save(pid, p)
            q = Workspace(Path(d)).load(pid)
            self.assertFalse(q["changed_outside"])
            self.assertEqual(q["redesign"]["case"], case)
            self.assertEqual(q["redesign"]["accepted"]["design"], r["recommended"]["design"])
            self.assertNotEqual(q["redesign"]["accepted"]["design"], case["design"])
            self.assertEqual(rv.run(q["redesign"]["case"])["result_sha256"], q["redesign"]["accepted"]["result_sha256"])
            q["redesign"]["accepted"]["design"].pop("f1_mm")
            with self.assertRaises(md.ViewError):
                ws.save(pid, q)

    def test_relaxed_design_needs_the_named_requirement(self):
        r = study("conflict")
        rid = r["relaxed_alternatives"][0]["relaxed_requirement"]["id"]
        for key, ack in (("0", ""), ("r1", ""), ("r1", "R99"), ("x", ""), ("r9", rid)):
            with self.assertRaises(md.ViewError):
                rv.accepted_block(r, key, ack)
        self.assertEqual(rv.accepted_block(r, "r1", rid)["relaxed_requirement"]["id"], rid)

    def test_report_refuses_an_outdated_or_changed_acceptance(self):
        r = study("expander")
        a = rv.accepted_block(r, "0")
        for bad in (a | {"result_sha256": "0" * 64}, a | {"design": a["design"] | {"f1_mm": 51.0}}):
            with self.assertRaises(md.ViewError):
                rv.content("x", r, bad)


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

    def call(self, path, body=None, raw=False):
        c = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=60)
        c.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), {"Content-Type": "application/json"})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data if raw else json.loads(data)

    def job(self, kind, body):
        st, j = self.call(f"/api/jobs/{kind}", body)
        self.assertEqual(st, 202, j)
        for _ in range(600):
            q = self.call(f"/api/jobs/{j['id']}")[1]
            if q["status"] != "running":
                return q
            time.sleep(0.05)
        self.fail("job did not finish")

    def test_accept_report_and_replay(self):
        pid = self.call("/api/projects", {"name": "Relay study"})[1]["id"]
        self.assertEqual(self.call("/api/jobs/redesign_report", {"project": pid})[0], 422)
        case = CASES["microscope"]["case"]
        v = self.job("redesign", {"case": case})["result"]
        self.assertEqual(v["status"], "corrected")
        self.assertEqual(self.call("/api/action/redesign_accept", {"result_sha256": "0", "proposal": "0"})[0], 422)
        st, a = self.call("/api/action/redesign_accept", {"result_sha256": v["result_sha256"], "proposal": "1"})
        self.assertEqual(st, 200)
        p = self.call(f"/api/projects/{pid}")[1] | {"redesign": {"title": "Relay", "case": case, "accepted": a}}
        self.assertEqual(self.call(f"/api/projects/{pid}/save", p)[0], 200)
        j = self.job("redesign_report", {"project": pid})
        self.assertEqual(j["status"], "finished", j["error"])
        base = f"/files/redesigns/{pid}/{j['result']['folder']}/"
        page = self.call(base + "report.html", raw=True)[1].decode()
        for t in ("SIMULATION", "1. Original design", "3. Physical cause", "5. Optical diagrams", "9. Alternatives", "Alternative 1", v["result_sha256"]):
            self.assertIn(t, page)
        self.assertTrue(self.call(base + "report.pdf", raw=True)[1].startswith(b"%PDF"))
        self.assertEqual(json.loads(self.call(base + "original_design.json", raw=True)[1]), case["design"])
        self.assertEqual(json.loads(self.call(base + "accepted_design.json", raw=True)[1])["design"], a["design"])
        self.assertEqual(self.call(f"/api/projects/{pid}/redesigns")[1][0]["folder"], j["result"]["folder"])
        ask = {"project": pid, "folder": j["result"]["folder"]}
        r = self.job("redesign_replay", ask)["result"]
        self.assertTrue(r["identical"] and r["file_intact"])
        f = self.app.ws.redesigns / pid / j["result"]["folder"] / "result.json"
        x = json.loads(f.read_text(encoding="utf-8"))
        x["recommended"]["design"]["galvo_separation_mm"] += 0.1
        f.write_text(json.dumps(x), encoding="utf-8")
        r = self.job("redesign_replay", ask)["result"]
        self.assertFalse(r["identical"] or r["file_intact"] or r["equal_within_1e-9"])

    def test_bad_requests(self):
        self.assertEqual(self.call("/api/jobs/redesign", {"case": {"kind": "scan"}})[0], 422)
        self.assertEqual(self.call("/api/jobs/redesign", {})[0], 422)
        for b in ({"project": "../x", "folder": "a"}, {"project": "a", "folder": "../../x"}, {"project": "a", "folder": "none"}):
            self.assertIn(self.call("/api/jobs/redesign_replay", b)[0], (404, 422), b)
        self.assertEqual(self.call("/files/redesigns/..%5c..%5cx/y")[0], 404)


if __name__ == "__main__":
    unittest.main()
