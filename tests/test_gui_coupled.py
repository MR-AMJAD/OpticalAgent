"""Tests of the page Coupled design and optimization: request, candidates, simulated yield, stored results, report and the server."""
import copy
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

from opticalagent_core.digest import digest

from opticalagent.components import Catalog, catalog
from opticalagent.coupled import evaluate
from opticalagent.gui import coupled as cd
from opticalagent.gui.modules import Cancelled, ViewError
from opticalagent.gui.server import serve
from opticalagent.gui.workspace import COUPLED, TEMPLATES, Workspace, _digest
from opticalagent.optimize import optimize
from opticalagent.robust import run_study, study, validate, verify_design

SMALL = {"quick": {"rate": 20, "title": "test", "budget": {"stages": [10, 20], "refine_samples": 10, "verify_samples": 250, "sensitivity_samples": 40}}, "full": cd.EFFORT["full"]}
DEMO = {"text": cd.DEMONSTRATION, "values": cd.read(cd.DEMONSTRATION)["values"], "selected": None}


def block(selected=None, **values):
    return {"text": DEMO["text"], "values": {**DEMO["values"], **values}, "selected": selected}


ONE = block(layouts=["galilean"], mounts=["adjustable_cell"])


class Request(unittest.TestCase):
    def test_demonstration_sentence(self):
        r = cd.read(cd.DEMONSTRATION)
        self.assertEqual(r["values"], {"magnification": 4.0, "wavelength_nm": 1064.0, "input_diameter_mm": 2.0, "max_length_mm": 200.0, "min_yield": 0.95})
        self.assertEqual((r["questions"], r["notes"]), ([], []))
        self.assertTrue(any("complete assembly" in a for a in r["assumptions"]))

    def test_yield_wordings(self):
        for text, want in (("yield of at least 90 %", 0.9), ("98 percent yield", 0.98), ("a 97.5% assembly yield", 0.975), ("yield 80%", 0.8)):
            self.assertAlmostEqual(cd.read("4x beam expander at 1064 nm, 2 mm beam, " + text)["values"]["min_yield"], want, msg=text)

    def test_impossible_yield_is_a_question(self):
        r = cd.read("4x beam expander at 1064 nm, 2 mm beam, yield 100%")
        self.assertNotIn("min_yield", r["values"])
        self.assertIn("100 %", r["questions"][0])

    def test_value_outside_the_range_is_a_question(self):
        r = cd.read("4x beam expander at 1064 nm, 2 mm beam, maximum length 900 mm")
        self.assertNotIn("max_length_mm", r["values"])
        self.assertIn("900 mm", r["questions"][0])

    def test_missing_values_are_asked_and_refused(self):
        r = cd.read("Design a 4x beam expander at 1064 nm.")
        self.assertTrue(r["questions"])
        with self.assertRaises(ViewError) as e:
            cd.build(r["values"])
        self.assertEqual(e.exception.fields, {"input_diameter_mm": "required"})

    def test_empty(self):
        for t in ("", "  ", None, 3):
            with self.assertRaises(ViewError):
                cd.read(t)

    def test_bad_values(self):
        for v in ({"wavelength_nm": "1064"}, {"wavelength_nm": math.nan}, {"wavelength_nm": True}, {"min_yield": 1.0}, {"layouts": []}, {"layouts": ["folded"]}, {"mounts": "one_barrel"}, {"effort": "huge"}, {"effort": []},
                  {"weights": {k: 0 for k in cd.WEIGHTS}}, {"weights": {"cost": 1}}, {"tolerances": {"cell bore": 0}}, {"tolerances": {"other": 1}}, {"unknown": 1}, []):
            with self.assertRaises(ViewError, msg=str(v)):
                cd.check_values(v)

    def test_block(self):
        self.assertIsNone(cd.check_block(None))
        for b in ([], {"text": 3}, {"text": "", "extra": 1}, block({"design": "../x"}), block({"design": "0" * 12, "other": 1}), block("0" * 12)):
            with self.assertRaises(ViewError, msg=str(b)):
                cd.check_block(b)
        self.assertEqual(cd.check_block(block({"design": "0" * 12}))["selected"], {"design": "0" * 12, "note": ""})

    def test_assumptions_name_what_was_not_stated(self):
        a = " ".join(cd.assumptions(cd.check_block(block(max_clipping=0.001, tolerances={"cell bore": 0.02}))))
        self.assertIn("magnification tolerance 1.5 %", a)
        self.assertNotIn("clipping loss", a)
        self.assertIn("1 of them were changed by the user", a)
        self.assertIn("assumed for a demonstration", a)


class Build(unittest.TestCase):
    def test_one_problem_for_both_calculations(self):
        p, s = cd.build(DEMO["values"])
        self.assertEqual({k: v for k, v in p.items() if k != "preferences"}, s["problem"])
        self.assertEqual(validate(s), [])
        self.assertEqual([a["name"] for a in p["architectures"]], ["Galilean, one barrel", "Galilean, two cells", "Keplerian, one barrel", "Keplerian, two cells"])

    def test_request_reaches_every_configuration(self):
        v = {**DEMO["values"], "input_diameter_mm": 3, "max_length_mm": 150, "max_diameter_mm": 41, "min_radial_clearance_mm": 0.03, "m2": 1.2}
        for a in cd.build(v)[0]["architectures"]:
            c = a["config"]
            self.assertEqual((c["source"]["input_diameter_mm"], c["source"]["m2"], c["constraints"]["max_envelope_length_mm"], c["constraints"]["max_envelope_diameter_mm"], c["constraints"]["min_radial_clearance_mm"]), (3, 1.2, 150, 41, 0.03))
            self.assertNotIn("range", [x["kind"] for x in a["variables"]])

    def test_choices(self):
        p = cd.build({**DEMO["values"], "layouts": ["keplerian"], "mounts": ["fixed_cells"]})[0]
        self.assertEqual([a["name"] for a in p["architectures"]], ["Keplerian, two cells"])
        p = cd.build({**DEMO["values"], "layouts": ["galilean"], "mounts": ["fixed_cells"]})[0]
        self.assertEqual([o["label"] for x in p["architectures"][0]["variables"] if x["name"] == "holder of 2" for o in x["options"]], ["fixed cell"])

    def test_tolerance_of_the_user_is_marked(self):
        s = cd.build({**DEMO["values"], "tolerances": {"cell bore": 0.031}})[1]
        q = next(x for x in s["variation"] if x["id"] == "cell bore")
        self.assertEqual((q["tolerance"], q["basis"]), (0.031, "user_entered"))
        self.assertEqual(sum(x.get("basis") == "user_entered" for x in s["variation"]), 1)

    def test_all_defaults_and_examples_are_usable(self):
        for _, t in cd.EXAMPLES:
            cd.build(cd.read(t)["values"])


class Calculated(unittest.TestCase):
    """One small calculation shared by the tests; the sample sizes are too small for a real decision."""

    @classmethod
    def setUpClass(cls):
        cls.patch = mock.patch.object(cd, "EFFORT", SMALL)
        cls.patch.start()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.desk = cd.Desk(cls.root / "results", Catalog.load())
        cls.log = []
        cls.first = cls.desk.candidates(ONE)
        cls.state = cls.desk.robustness(ONE, lambda d, t, text="": cls.log.append((d, t, text)))
        cls.rows = cls.state["candidates"]["designs"]
        cls.best = cls.state["robustness"]["methods"]["robust"]["key"]

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()
        cls.tmp.cleanup()

    def test_candidates_are_those_of_the_optimizer(self):
        problem = cd.build(ONE["values"])[0]
        r = optimize(problem, Catalog.load())
        self.assertEqual((self.first["candidates"]["summary"], self.first["candidates"]["combinations"]), (r["summary"], r["combinations"]["total"]))
        self.assertEqual(len(self.rows), len(r["feasible"]))
        self.assertEqual({d["number"] for d in self.rows if d["on_front"]}, {d["number"] for d in r["front"]})

    def test_keys_are_unique_and_shared(self):
        keys = [d["key"] for d in self.rows]
        self.assertEqual(len(set(keys)), len(keys))
        for m in self.state["robustness"]["methods"].values():
            self.assertTrue(m["key"] is None or m["key"] in keys)
        self.assertLessEqual(set(self.state["tested"]), set(keys))

    def test_every_candidate_has_an_estimate_and_the_front_uses_it(self):
        self.assertTrue(all(d["estimate"]["samples"] == 20 for d in self.rows))
        on = [d for d in self.rows if d["on_yield_front"]]
        self.assertEqual(len(on), self.state["with_yield"]["front"])
        cost = lambda d: [d["metrics"][m] for m in cd.OBJECTIVES] + [-d["estimate"]["passed"]]                     # noqa: E731
        for a in on:
            self.assertFalse(any(all(x <= y for x, y in zip(cost(b), cost(a))) and cost(b) != cost(a) for b in self.rows))
        self.assertIn(self.state["with_yield"]["preferred"], [d["key"] for d in on])

    def test_progress_was_reported(self):
        self.assertTrue(any("samples each" in t for _, _, t in self.log) and any(n for _, n, _ in self.log))

    def test_drawings_follow_the_evaluation(self):
        d = self.desk.design(ONE, self.best)
        stored = next(x for x in self.desk._stored(cd.build(ONE["values"])[0])["designs"] if cd.key_of(x) == self.best)
        r, g = evaluate(stored["config"]), d["drawings"]
        self.assertEqual([p["profile"] for p in g["parts"]], json.loads(json.dumps([p["profile"] for p in r["layout"]["parts"]])))
        self.assertEqual(g["beam"]["radius"], [p["radius_mm"] for p in r["optics"]["beam"]["profile"]])
        self.assertTrue(g["check"]["pass"])
        self.assertAlmostEqual(g["envelope"]["length_mm"], d["metrics"]["envelope_length_mm"], 9)
        self.assertEqual(len(g["rays"]), 5)
        outer = g["rays"][-1]                                         # leaves the expander parallel, four times higher
        self.assertAlmostEqual(outer["r"][-1] / outer["r"][0], 4, delta=0.06)
        self.assertLess(abs(outer["r"][-1] - outer["r"][-2]), 0.02)

    def test_margin_table(self):
        rows = self.desk.design(ONE, self.best)["margins"]
        self.assertTrue(all(m["ok"] for m in rows) and {"optical", "mechanical"} == {m["kind"] for m in rows})
        names = [m["name"] for m in rows]
        self.assertEqual(len(set(names)), len(names))
        self.assertFalse(cd.TWICE & set(names))
        seen = next(m for m in rows if m["name"] == "output_pointing_mrad max")
        self.assertEqual(seen["samples"], 250)
        other = next(d["key"] for d in self.rows if d["key"] not in self.state["tested"])
        self.assertTrue(all(m["missed"] is None for m in self.desk.design(ONE, other)["margins"]))

    def test_results_are_found_again_and_a_changed_file_is_not_used(self):
        again = cd.Desk(self.root / "results", Catalog.load()).state(ONE)
        self.assertEqual(again, self.state)
        with tempfile.TemporaryDirectory() as t:
            desk = cd.Desk(Path(t), Catalog.load())
            for f in (self.root / "results").glob("candidates_*.json"):
                x = json.loads(f.read_text(encoding="utf-8"))
                x["content"]["designs"][0]["metrics"]["envelope_length_mm"] = 1.0
                (Path(t) / f.name).write_text(json.dumps(x), encoding="utf-8")
            self.assertIsNone(desk.state(ONE)["candidates"])
        with mock.patch.object(cd, "__version__", "0.0.1"):
            self.assertIsNone(self.desk.state(ONE)["candidates"])

    def test_another_request_has_no_result(self):
        s = self.desk.state(block(layouts=["galilean"], mounts=["adjustable_cell"], max_length_mm=199))
        self.assertEqual((s["candidates"], s["robustness"], s["tested"]), (None, None, {}))
        with self.assertRaises(ViewError):
            self.desk.design(block(max_length_mm=199), self.best)
        with self.assertRaises(ViewError):
            self.desk.design(ONE, "0" * 12)

    def test_verify_one_design(self):
        key = next(d["key"] for d in self.rows if d["key"] not in self.state["tested"])
        s = self.desk.verify(ONE, key)
        t = s["tested"][key]
        self.assertTrue(t["alone"])
        self.assertEqual(t["verified"]["conditions"]["adjusted"]["samples"], 250)
        self.assertEqual(t["verified"]["decision"]["confidence_each"], 0.95)
        self.assertEqual({d["key"] for d in s["candidates"]["designs"]}, {d["key"] for d in self.rows})

    def test_one_design_alone_gives_the_numbers_of_the_study(self):
        s = cd.build(ONE["values"])[1]
        r, samples = run_study(s)
        kept = self.desk.store.load("robustness", digest(s))
        self.assertEqual(kept["result"], json.loads(json.dumps(r)))    # the additional estimates of the page change nothing
        n = str(r["methods"]["robust"]["design"])
        d = next(d for d in self.desk._stored(cd.build(ONE["values"])[0])["designs"] if cd.key_of(d) == cd.key_of(json.loads(json.dumps(r["designs"][n]))))
        v, own = verify_design(s, d["architecture"], d["pick"], d["point"])
        self.assertEqual(v["verified"]["pass_sha256"], r["verified"][n]["pass_sha256"])
        self.assertEqual(v["sensitivity"], r["sensitivity"][n])
        self.assertTrue((own[f"design_{v['design']['number']}_adjusted_pass"] == samples[f"design_{n}_adjusted_pass"]).all())
        for bad in (("no such", d["pick"], d["point"]), (d["architecture"], [99] * len(d["pick"]), d["point"])):
            with self.assertRaises(ValueError):
                verify_design(s, *bad)

    def test_cancel_keeps_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(Cancelled):
                cd.Desk(Path(t) / "r", Catalog.load()).candidates(ONE, cancelled=lambda: True)
            self.assertFalse((Path(t) / "r").exists())

    def test_report_needs_a_choice_of_this_request(self):
        for sel in (None, {"design": "0" * 12, "note": ""}):
            with self.assertRaises(ViewError):
                self.desk.report(self.root / "no", "T", {**ONE, "selected": sel})
        self.assertFalse((self.root / "no").exists())

    def test_report(self):
        b = {**ONE, "selected": {"design": self.best, "note": "Highest <yield>"}}
        r = self.desk.report(self.root / "rep", "My <project>", b)
        d = self.root / "rep" / r["folder"]
        self.assertLessEqual({"report.html", "report.pdf", "request.json", "optimization_problem.json", "robust_study.json", "candidates.json", "robustness.json", "chosen_design.json", "chosen_design.svg"}, set(r["files"]))
        html = (d / "report.html").read_text(encoding="utf-8")
        for t in ("My &lt;project&gt;", "Highest &lt;yield&gt;", "invented demonstration parts", "Nothing was measured", "Optical layout", "Gaussian beam envelope", "Mechanical cross-section", "Margins to every limit", "Before and after", "Limits of the model"):
            self.assertIn(t, html)
        self.assertNotEqual("What costs yield" in html, "Removing any single variation changes the yield by less than" in html)
        self.assertNotRegex(html, r"<script|https?://(?!www\.w3\.org)")
        self.assertTrue((d / "report.pdf").read_bytes().startswith(b"%PDF"))
        s = json.loads((d / "robust_study.json").read_text(encoding="utf-8"))
        self.assertEqual(validate(s), [])
        self.assertEqual(self.desk.report(self.root / "rep", "My <project>", b)["digest"], r["digest"])

    def test_statement_follows_the_bound(self):
        t = self.state["tested"][self.best]
        for state, word in (("shown", "is shown in simulation"), ("not reached", "is not reached"), ("open", "does not decide")):
            x = copy.deepcopy(t)
            x["verified"]["decision"]["state"] = state
            self.assertIn(word, cd.statement(x, 0.95))
        self.assertIn("nothing is stated", cd.statement(None, 0.95))


class Impossible(unittest.TestCase):
    def test_too_short(self):
        with tempfile.TemporaryDirectory() as t:
            desk = cd.Desk(Path(t) / "r", Catalog.load())
            b = block(max_length_mm=90)
            s = desk.candidates(b)
            c = s["candidates"]
            self.assertEqual((c["status"], c["designs"]), ("infeasible", []))
            self.assertTrue(all(a["ruled_out"] == a["total"] and any("allowed 90 mm" in w["example"] for w in a["why"]) for a in c["architectures"]))
            r = desk.report(Path(t) / "rep", "Short", b)              # a report of an impossible request is allowed and names no design
            html = (Path(t) / "rep" / r["folder"] / "report.html").read_text(encoding="utf-8")
            self.assertIn("No candidate meets the requirements", html)
            self.assertNotIn("chosen_design.json", r["files"])


class Commercial(unittest.TestCase):
    def test_nothing_real_loaded(self):
        c = cd.commercial(Catalog.load(), DEMO["values"])
        self.assertEqual((c["state"], c["pairs"]), ("not_loaded", []))

    def test_lenses_alone_do_not_satisfy_the_request(self):
        items = []
        for c in copy.deepcopy(catalog.load_file(catalog.SYNTHETIC_FILE))["components"]:
            if c["kind"] == "beam_expander_pair":
                continue
            c.update(record_class="user_entered", manufacturer="Example Works", part_number=c["part_number"].replace("SYN-", "EW-"))
            c["provenance"] = {"confidence": "user_statement", "sources": {"s1": {"url": "https://optics.example/list", "retrieved": "2026-12-22"}}}
            for f in c["fields"].values():
                if f["status"] == "synthetic":
                    f.update(status="user", source="s1")
            items.append(c)
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "own.json"
            catalog.save_file(f, "own parts", "user_entered", items, {"status": "local_only", "basis": "invented for a test"})
            c = cd.commercial(Catalog.load([f]), DEMO["values"])
        self.assertEqual(c["state"], "not_satisfied")
        self.assertTrue(c["pairs"] and c["lacking"])
        self.assertIn("lens cells", c["text"])
        self.assertTrue(c["local_only"])


class Projects(unittest.TestCase):
    def test_template_save_and_reopen(self):
        name = next(iter(COUPLED))
        self.assertIn(name, TEMPLATES)
        with tempfile.TemporaryDirectory() as t:
            ws = Workspace(Path(t))
            pid = ws.create("Demo", name)
            p = ws.load(pid)
            self.assertEqual(p["coupled"], cd.check_block(DEMO))
            p["coupled"]["selected"] = {"design": "a" * 12, "note": "short"}
            ws.save(pid, p)
            q = Workspace(Path(t)).load(pid)
            self.assertEqual(q["coupled"]["selected"], {"design": "a" * 12, "note": "short"})
            self.assertFalse(q["changed_outside"])

    def test_projects_without_the_part_keep_their_digest(self):
        with tempfile.TemporaryDirectory() as t:
            ws = Workspace(Path(t))
            p = ws.load(ws.create("Plain", next(iter(TEMPLATES))))
            self.assertIsNone(p["coupled"])
            self.assertEqual(_digest(p), _digest({k: v for k, v in p.items() if k != "coupled"}))


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = mock.patch.object(cd, "EFFORT", SMALL)
        cls.patch.start()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.httpd, cls.app, _ = serve(0, cls.tmp.name)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.patch.stop()
        cls.tmp.cleanup()

    def call(self, method, path, body=None, raw=False):
        c = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=60)
        try:
            c.request(method, path, None if body is None else json.dumps(body), {"Content-Type": "application/json"} if body is not None else {})
            r = c.getresponse()
            data = r.read()
            return r.status, data if raw else json.loads(data)
        finally:
            c.close()

    def job(self, kind, body):
        code, j = self.call("POST", f"/api/jobs/{kind}", body)
        self.assertEqual(code, 202, j)
        for _ in range(1200):
            j = self.call("GET", f"/api/jobs/{j['id']}")[1]
            if j["status"] != "running":
                return j
            time.sleep(0.05)
        self.fail("the job did not end")

    def test_complete_workflow(self):
        pid = self.call("POST", "/api/projects", {"name": "Flow", "template": next(iter(COUPLED))})[1]["id"]
        p = self.call("GET", f"/api/projects/{pid}")[1]
        p["coupled"]["values"].update(layouts=["galilean"], mounts=["adjustable_cell"])
        b = p["coupled"]
        self.assertIsNone(self.call("POST", "/api/action/coupled_state", {"block": b})[1]["candidates"])
        j = self.job("coupled_candidates", {"block": b})
        self.assertEqual(j["status"], "finished", j["error"])
        key = j["result"]["candidates"]["recommendations"][0]["key"]
        d = self.call("POST", "/api/action/coupled_design", {"block": b, "design": key})[1]
        self.assertEqual(d["key"], key)
        code, svg = self.call("POST", "/api/action/coupled_svg", {"block": b, "design": key}, raw=True)
        self.assertEqual((code, svg[:4]), (200, b"<svg"))
        self.assertEqual(self.job("coupled_verify", {"block": b, "design": key})["status"], "finished")
        b["selected"] = {"design": key, "note": ""}
        self.assertEqual(self.call("POST", f"/api/projects/{pid}/save", p)[0], 200)
        j = self.job("coupled_report", {"project": pid})
        self.assertEqual(j["status"], "finished", j["error"])
        r = self.call("GET", f"/api/projects/{pid}/coupled")[1]
        self.assertEqual(r[0]["folder"], j["result"]["folder"])
        self.assertIn("chosen_design_yield.json", r[0]["files"])
        self.assertEqual(self.call("GET", f"/files/coupled/{pid}/{r[0]['folder']}/report.html", raw=True)[0], 200)
        self.assertEqual(self.call("GET", "/files/coupled/../projects/x.json")[0], 404)
        s = self.call("POST", "/api/action/coupled_state", {"block": self.call("GET", f"/api/projects/{pid}")[1]["coupled"]})[1]
        self.assertIn(key, s["tested"])                               # saved, opened again, results found

    def test_errors(self):
        for path, body in (("action/coupled_read", {}), ("action/coupled_state", {}), ("action/coupled_state", {"block": {"values": {}}}), ("jobs/coupled_candidates", {"block": {"values": {"wavelength_nm": 5}}}),
                           ("action/coupled_design", {"block": block(max_length_mm=123), "design": "0" * 12}), ("action/coupled_design", {"block": block(max_length_mm=123), "design": None})):
            code, r = self.call("POST", "/api/" + path, body)
            self.assertEqual(code, 422, (path, r))
            self.assertTrue(r["error"])
        pid = self.call("POST", "/api/projects", {"name": "Empty", "template": next(iter(TEMPLATES))})[1]["id"]
        self.assertEqual(self.call("POST", "/api/jobs/coupled_report", {"project": pid})[0], 422)

    def test_cancel(self):
        j = self.call("POST", "/api/jobs/coupled_robust", {"block": block(max_length_mm=188)})[1]
        self.call("POST", f"/api/jobs/{j['id']}/cancel", {})
        for _ in range(1200):
            q = self.call("GET", f"/api/jobs/{j['id']}")[1]
            if q["status"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual((q["status"], q["result"]), ("cancelled", None))

    def test_page_is_described_and_served(self):
        b = self.call("GET", "/api/bootstrap")[1]["coupled"]
        self.assertEqual(b["examples"][0]["text"], cd.DEMONSTRATION)
        self.assertLessEqual(set(cd.OBJECTIVES), set(b["titles"]))
        self.assertIn("static/coupled.js", self.call("GET", "/", raw=True)[1].decode())
        js = self.call("GET", "/static/coupled.js", raw=True)[1].decode()
        self.assertIsNone(re.search(r"https?://", js))


class Demonstration(unittest.TestCase):
    def test_study_of_the_page_is_the_packaged_one(self):
        """The page changes the request, not the tolerances, the seed or the scenarios of the packaged study."""
        a, b = study("galilean_4x"), cd.build(DEMO["values"])[1]
        self.assertEqual((a["variation"], a["scenarios"], a["acceptance"], a["max_optical_loss"]), (b["variation"], b["scenarios"], b["acceptance"], b["max_optical_loss"]))


if __name__ == "__main__":
    unittest.main()
