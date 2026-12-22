"""Tests of the component selection page: request, figures, labels, projects, exports and the server."""
import contextlib
import copy
import csv
import http.client
import io
import json
import math
import tempfile
import threading
import time
import unittest
from pathlib import Path

from opticalagent import components as oc
from opticalagent import selection as sel
from opticalagent.components import catalog
from opticalagent.gui import selection as cs
from opticalagent.gui.modules import ViewError
from opticalagent.gui.server import main, serve
from opticalagent.gui.workspace import Workspace, _digest
from opticalagent.selection import __main__ as cli

ROOT = Path(__file__).resolve().parents[1]
CAT = oc.synthetic()
TEXT = cs.EXAMPLES[0][1]
VALUES = {"wavelength_nm": 1064, "magnification": 4, "input_diameter_mm": 2}


def block(text=TEXT, **values):
    return {"text": text, "values": {**cs.read(text)["values"], **values}} if text else {"text": "", "values": {**VALUES, **values}}


def user_catalog(edit=lambda c: None, cls="user_entered"):
    """The synthetic lenses renamed as parts of an invented maker, in a file of another class."""
    items = []
    for c in copy.deepcopy(catalog.load_file(catalog.SYNTHETIC_FILE))["components"]:
        if c["kind"] == "beam_expander_pair":
            continue
        c.update(record_class=cls, manufacturer="Example Works", part_number=c["part_number"].replace("SYN-", "EW-"))
        c["provenance"] = {"confidence": "user_statement", "sources": {"s1": {"url": "https://optics.example/list", "retrieved": "2026-12-22"}}}
        for f in c["fields"].values():
            if f["status"] == "synthetic":
                f.update(status="user", source="s1")
        edit(c)
        items.append(c)
    return items


class Request(unittest.TestCase):
    def test_same_digest_as_the_command_line(self):
        for _, text in cs.EXAMPLES:
            with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
                cli.main([text, "--json", str(Path(d) / "r.json")])
                want = json.loads((Path(d) / "r.json").read_text(encoding="utf-8"))["result_sha256"]
            page = json.loads(json.dumps(block(text)))
            self.assertEqual(cs.run(CAT, page)["result_sha256"], want, text)
            page["values"]["classes"] = ["synthetic"]
            self.assertEqual(cs.run(CAT, page)["result_sha256"], want, text)

    def test_number_format_does_not_matter(self):
        self.assertEqual(cs.run(CAT, block(None))["result_sha256"], cs.run(CAT, block(None, wavelength_nm=1064.0, m2=1))["result_sha256"])

    def test_changed_values_apply_and_are_named(self):
        q = cs.prepare(CAT, block(max_length_mm=200))
        self.assertEqual(q["values"]["max_length_mm"], 200)
        self.assertTrue(any("were changed after the sentence" in a for a in q["assumptions"]))
        self.assertFalse(any("were changed" in a for a in cs.prepare(CAT, block())["assumptions"]))

    def test_open_questions_stay_visible(self):
        q = cs.prepare(CAT, block("4x expander at 1064 nm, 2 mm beam, 25 mm optics"))
        self.assertTrue(any(a.startswith("open question, not applied") for a in q["assumptions"]))
        with self.assertRaises(ViewError) as e:
            cs.prepare(CAT, block("4x beam expander at 1064 nm"))
        self.assertEqual(list(e.exception.fields), ["input_diameter_mm"])

    def test_wrong_requests_are_refused(self):
        for v in ({"wavelength_nm": "1064"}, {"wavelength_nm": True}, {"m2": 0.5}, {"zz": 1}, {"classes": ["gold"]}, {"classes": []}, {"require_tube": 1},
                  {"max_clipping": math.inf}, {"objective": "cheap"}, {"magnification": 0.5}, {"classes": ["manufacturer_verified"]}):
            with self.assertRaises(ViewError, msg=v):
                cs.prepare(CAT, block(None, **v))
        for b in (None, [], {"text": 3}, {"text": "", "values": [], "x": 1}):
            with self.assertRaises(ViewError, msg=str(b)):
                cs.prepare(CAT, b)


class View(unittest.TestCase):
    def test_examples_cover_every_kind_of_result(self):
        r = [cs.run(CAT, block(t)) for _, t in cs.EXAMPLES]
        self.assertEqual([x["outcome"] for x in r], ["recommended"] * 4 + ["none"])
        self.assertTrue(r[2]["conditional"])
        self.assertTrue(all(e["configuration"] == "galilean" for e in r[1]["accepted"]))
        self.assertTrue(r[3]["accepted"][0]["damage"][0]["peak_fluence_j_cm2"])

    def test_view_keeps_the_result_and_labels_every_part(self):
        r = cs.run(CAT, block())
        before = copy.deepcopy(r)
        v = cs.view(CAT, r)
        self.assertEqual(r, before)
        self.assertEqual({k: v[k] for k in r}, r)
        for e in v["accepted"]:
            self.assertLessEqual({e["lens_1"], e["lens_2"]}, set(v["parts"]))
        for p in v["parts"].values():
            self.assertEqual((p["class"], p["manufacturer"], p["sources"]), ("synthetic", "Synthetic", []))

    def test_figures_agree_with_the_calculation(self):
        for e in cs.run(CAT, block())["accepted"]:
            layout, beam = cs.figures(CAT, e)
            upper, lower = layout["series"][:2]
            self.assertEqual(upper["y"], [-y for y in lower["y"]])
            self.assertEqual([2 * y for y in upper["y"]], beam["series"][0]["y"])
            at = dict(zip(beam["series"][0]["x"], beam["series"][0]["y"]))
            z = e["beam"]["surfaces_z_mm"]
            self.assertAlmostEqual(at[z[3]], e["beam"]["output_diameter_mm"], places=9)
            self.assertAlmostEqual(at[0.0], 2.0, places=9)
            self.assertEqual("focus" in [t for _, t in layout["vlines"]], e["configuration"] == "keplerian")
            doublet = any(CAT.get(e[k])["kind"] == "achromatic_doublet" for k in ("lens_1", "lens_2"))     # recorded without surfaces
            self.assertEqual("drawn flat" in layout["note"], doublet)

    def test_lens_drawing_follows_the_radii(self):
        convex, concave = CAT.get("syn:Synthetic/SYN-PCX-24-192-NIR"), CAT.get("syn:Synthetic/SYN-PCV-24-48-NIR")
        for c, bulge in ((convex, 1), (concave, -1)):
            t, d = oc.value(c, "center_thickness_mm"), oc.value(c, "diameter_mm")
            for reverse in (False, True):
                o, known = cs.lens_outline(c, 5.0, reverse, d / 2)
                self.assertTrue(known)
                x, n = o[0]["x"], 25
                first, last = x[:n], x[n:2 * n][::-1]
                self.assertAlmostEqual(first[12], 5.0)
                self.assertAlmostEqual(last[12], 5.0 + t)
                curved, flat = (last, first) if reverse else (first, last)
                self.assertEqual(max(flat) - min(flat), 0)
                edge = last[0] - first[0]
                self.assertGreater(bulge * (t - edge), 0)
                self.assertAlmostEqual(edge, oc.value(c, "edge_thickness_mm") or edge, delta=0.06)
        c = copy.deepcopy(convex)
        c["fields"]["radii_mm"] = {"value": None, "status": "unknown"}
        self.assertFalse(cs.lens_outline(c, 0.0, False, 12.0)[1])

    def test_missing_data_give_no_figure(self):
        def edit(c):
            for n in {"bfl_mm", "center_thickness_mm", "element_thicknesses_mm"} & set(c["fields"]):
                c["fields"][n] = {"value": None, "status": "unknown"}
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "u.json"
            oc.save_file(f, "Own", "user_entered", user_catalog(edit), {"status": "unknown", "basis": "test"})
            cat = oc.Catalog.load([f])
        v = cs.view(cat, cs.run(cat, block()))
        self.assertEqual(v["outcome"], "conditional_only")
        self.assertTrue(all(x == [] for x in v["figures"].values()))


class Classes(unittest.TestCase):
    def test_loaded_components_are_never_mixed_with_synthetic_ones(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "u.json"
            oc.save_file(f, "Own", "user_entered", user_catalog(), {"status": "local_only", "basis": "test"})
            cat = oc.Catalog.load([f])
            info = cs.description(cat)
            self.assertEqual(info["default_classes"], ["user_entered"])
            self.assertEqual([c["classes"] for c in info["choices"]], [["synthetic"], ["user_entered"]])
            for cls in ("synthetic", "user_entered"):
                v = cs.view(cat, cs.run(cat, block(classes=[cls])))
                self.assertEqual({p["class"] for p in v["parts"].values()}, {cls})
                self.assertEqual(v["contains_local_only_data"], cls == "user_entered")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--catalog", str(f.with_name("none.json"))]), 2)
            f.write_text(f.read_text(encoding="utf-8").replace("Example Works", "Other Works"), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as o:
                self.assertEqual(main(["--catalog", str(f)]), 2)
            self.assertIn("digest", o.getvalue())


class Export(unittest.TestCase):
    def test_bill_of_materials(self):
        r = cs.run(CAT, block())
        e = r["accepted"][3]
        tube = e["mounting"]["compatible"][0]["id"]
        data, name, _ = cs.export(CAT, r, "bom", e["id"], tube)
        rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
        self.assertEqual([x["role"] for x in rows], ["input lens", "output lens", "tube"])
        self.assertEqual([x["part_number"] for x in rows], [i.split("/")[1] for i in (e["lens_1"], e["lens_2"], tube)])
        self.assertIn(f"air gap {e['air_gap_mm']:.2f} mm", rows[0]["notes"])
        for x in rows:
            self.assertEqual((x["class"], x["source_url"], x["result_sha256"]), ("Synthetic demonstration component", "", r["result_sha256"]))
            self.assertIn("cannot be bought", x["notes"])
        for bad in (("bom", "x", None), ("bom", None, "x"), ("zip", None, None)):
            with self.assertRaises(ViewError):
                cs.export(CAT, r, *bad)

    def test_unconfirmed_pair_is_marked(self):
        r = cs.run(CAT, block(cs.EXAMPLES[2][1]))
        self.assertIn("not confirmed", cs.export(CAT, r, "bom", r["conditional"][0]["id"])[0].decode())
        self.assertNotIn("not confirmed", cs.export(CAT, r, "bom")[0].decode())

    def test_spreadsheet_formulas_are_text(self):
        r = cs.run(CAT, block())
        rows = sel.bill_of_materials(r, CAT)
        rows[0]["part_number"] = "=1+1"
        self.assertIn(",'=1+1,", sel.bom_csv(r, rows))

    def test_report_and_result(self):
        r = cs.run(CAT, block())
        self.assertEqual(cs.export(CAT, r, "report")[0].decode(), sel.to_text(r))
        self.assertEqual(json.loads(cs.export(CAT, r, "result")[0]), r)

    @unittest.skipUnless((ROOT / "examples" / "selection").is_dir(), "examples not present next to the tests")
    def test_published_example(self):
        d = ROOT / "examples" / "selection"
        r = cs.run(CAT, block((d / "beam_expander_4x_request.txt").read_text(encoding="utf-8").strip()))
        self.assertEqual((d / "beam_expander_4x_bill_of_materials.csv").read_text(encoding="utf-8"), sel.bom_csv(r, sel.bill_of_materials(r, CAT)))
        self.assertEqual((d / "beam_expander_4x_report.txt").read_text(encoding="utf-8"), sel.to_text(r))

    def test_command_line_file(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            f = Path(d) / "b.csv"
            self.assertEqual(cli.main([TEXT, "--bom", str(f)]), 0)
            self.assertEqual(len(f.read_text(encoding="utf-8").splitlines()), 3)
            self.assertEqual(cli.main([TEXT, "--bom", str(f)]), 2)                  # never overwrites
            self.assertEqual(cli.main([cs.EXAMPLES[4][1], "--bom", str(Path(d) / "c.csv")]), 1)
            self.assertIn("no bill of materials", err.getvalue())
            self.assertFalse((Path(d) / "c.csv").exists())


class Projects(unittest.TestCase):
    def test_request_is_stored_and_old_projects_keep_their_digest(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Workspace(Path(d))
            pid = ws.create("Study")
            p = ws.load(pid)
            self.assertIsNone(p["selection"])
            self.assertEqual(_digest(p), _digest({k: v for k, v in p.items() if k != "selection"}))
            ws.save(pid, p | {"selection": block()})
            q = ws.load(pid)
            self.assertFalse(q["changed_outside"])
            self.assertEqual(cs.run(CAT, q["selection"])["result_sha256"], cs.run(CAT, block())["result_sha256"])
            ws.save(pid, p | {"selection": {"text": "", "values": {"wavelength_nm": 1064}}})           # incomplete is allowed
            for bad in ({"values": {"x": 1}}, {"text": "", "values": {}, "result": {}}):
                with self.assertRaises(ViewError):
                    ws.save(pid, p | {"selection": bad})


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

    def test_request_to_download(self):
        info = self.call("/api/bootstrap")[1]["selection"]
        self.assertEqual([f["class"] for f in info["files"]], ["synthetic"])
        r = self.call("/api/action/selection_read", {"text": info["examples"][0]["text"]})[1]
        self.assertEqual(r["questions"], [])
        st, j = self.call("/api/jobs/selection", {"request": {"text": info["examples"][0]["text"], "values": r["values"]}})
        self.assertEqual(st, 202, j)
        for _ in range(400):
            q = self.call(f"/api/jobs/{j['id']}")[1]
            if q["status"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(q["status"], "finished", q["error"])
        ask = {"result_sha256": q["result"]["result_sha256"], "what": "bom"}
        st, data = self.call("/api/action/selection_export", ask, raw=True)
        self.assertEqual((st, data.count(b"\n")), (200, 3))
        for bad in ({"result_sha256": "0"}, {"pair": "x"}, {"what": "../x"}):
            self.assertEqual(self.call("/api/action/selection_export", ask | bad)[0], 422, bad)

    def test_bad_requests(self):
        for b in ({}, {"request": {"text": "", "values": {}}}, {"request": block(None, wavelength_nm="x")}):
            self.assertEqual(self.call("/api/jobs/selection", b)[0], 422, b)
        self.assertEqual(self.call("/api/action/selection_read", {"text": " "})[0], 422)
        self.assertIn("wavelength_nm", self.call("/api/jobs/selection", {"request": block(None, wavelength_nm=5)})[1]["fields"])


if __name__ == "__main__":
    unittest.main()
