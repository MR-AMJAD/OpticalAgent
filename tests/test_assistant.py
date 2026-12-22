"""End-to-end tests of the natural-language design assistant (deterministic, offline).

PROMPTS holds the end-to-end prompt corpus: valid, ambiguous, incomplete, infeasible, refused and unsupported
requests, each with the expected state after reading and, where applicable, the expected result after confirmation.
"""
import ast
import io
import json
import socket
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from opticalagent.adapters.capability import TOOLS
from opticalagent.assistant import interpret, load_project, replay
from opticalagent.assistant import __main__ as cli
from opticalagent.assistant.provider import ProposalError, StaticProposalProvider
from opticalagent.assistant.tools import BudgetError
from opticalagent.assistant.workflow import WorkflowError

PKG = Path(cli.__file__).resolve().parent

# (id, category, text, state after reading, expected result status or None, extra expectations)
PROMPTS = [
    ("V01", "valid", "Design a Gaussian beam expander for a 1030 nm laser with a 3 mm input beam and a 12 mm output "
     "beam.", "needs_confirmation", "feasible",
     {"req": {"wavelength_nm": 1030.0, "input_diameter_mm": 3.0, "output_diameter_mm": 12.0}}),
    ("V02", "valid", "Design a three-photon microscope with a 1700 nm excitation wavelength, NA 0.95 water immersion "
     "objective and a minimum 300 µm scanning field.", "needs_confirmation", "feasible",
     {"req": {"wavelength_nm": 1700.0, "objective_NA": 0.95, "immersion": "water", "min_fov_um": 300.0}}),
    ("V03", "valid", "Optimize a microscope relay for at least 75% transmission while limiting pupil walk to 10%.",
     "needs_confirmation", "feasible", {"req": {"min_transmission": 0.75, "max_walk_pct": 10.0}}),
    ("V04", "valid", "Design a lens cell for a 25.4 mm reference lens.", "needs_confirmation", "feasible",
     {"req": {"lens_diameter_mm": 25.4}}),
    ("V05", "valid", "Estimate assembly yield with focal length tolerance ±1%, beam diameter tolerance ±0.2 mm, galvo "
     "separation tolerance ±0.5 mm, 300 samples and a required yield of at least 95%.", "needs_confirmation",
     "feasible", {"req": {"focal_tolerance_rel": 0.01, "beam_tolerance_mm": 0.2, "separation_tolerance_mm": 0.5,
                          "samples": 300, "min_yield": 0.95}}),
    ("V06", "valid (unit conversion)", "Design a beam expander for a 1.064 µm laser, expanding a 0.5 mm radius input "
     "beam to a 4 mm diameter output beam.", "needs_confirmation", "feasible",
     {"req": {"wavelength_nm": 1064.0, "input_diameter_mm": 1.0, "output_diameter_mm": 4.0}}),
    ("V07", "valid (inch, material)", "Design a lens cell for a 1 inch lens with a 3 mm wall in brass.",
     "needs_confirmation", "feasible", {"req": {"lens_diameter_mm": 25.4, "wall_mm": 3.0, "material": "brass"}}),
    ("V08", "valid (magnification)", "Design a 10x beam expander for a 532 nm laser with a 2 mm input beam.",
     "needs_confirmation", "feasible", {"req": {"input_diameter_mm": 2.0, "output_diameter_mm": 20.0}}),
    ("V09", "valid (options)", "Design a three-photon microscope at 1.3 µm excitation wavelength with an NA 0.95 water "
     "immersion 30x objective and circular polarization.", "needs_confirmation", "feasible",
     {"req": {"wavelength_nm": 1300.0, "objective_magnification": 30.0, "polarization": "circular"}}),
    ("V10", "valid (three constraints)", "Optimize a microscope relay for at least 80% transmission, pupil walk below "
     "10% and a field of view of at least 200 µm.", "needs_confirmation", "feasible",
     {"req": {"min_transmission": 0.8, "max_walk_pct": 10.0, "min_fov_um": 200.0}}),
    ("A01", "ambiguous task", "Design a microscope.", "needs_input", None, {}),
    ("A02", "ambiguous (no unit)", "Design a beam expander for a 1030 nm laser from 3 to 12 mm.", "needs_input", None,
     {"question": "no unit"}),
    ("A03", "ambiguous (conflict)", "Design a beam expander for a 1030 nm and 1064 nm laser with a 3 mm input beam "
     "and a 12 mm output beam.", "needs_input", None, {"question": "more than once"}),
    ("A04", "ambiguous (two tasks)", "Design a beam expander and a lens cell for a 25.4 mm lens.", "needs_input", None,
     {"question": "more than one task"}),
    ("A05", "ambiguous (role)", "Design a beam expander for a 1030 nm laser with a 3 mm beam and a 12 mm beam.",
     "needs_input", None, {"question": "input or the output"}),
    ("I01", "incomplete", "Design a beam expander with a 3 mm input beam and a 12 mm output beam.", "needs_input",
     None, {"missing": ["wavelength_nm"]}),
    ("I02", "incomplete", "Estimate assembly yield for a microscope with specified manufacturing tolerances.",
     "needs_input", None, {"missing": ["focal_tolerance_rel", "beam_tolerance_mm", "separation_tolerance_mm"]}),
    ("I03", "incomplete", "Design a three-photon microscope at 1700 nm with NA 0.95.", "needs_input", None,
     {"missing": ["immersion"]}),
    ("I04", "incomplete", "Design a lens cell.", "needs_input", None, {"missing": ["lens_diameter_mm"]}),
    ("F01", "infeasible (physics)", "Design a three-photon microscope with a 1700 nm excitation wavelength, NA 1.4 "
     "water immersion objective and a minimum 300 µm scanning field.", "infeasible_request", None,
     {"req": {"objective_NA": 1.4}}),
    ("F02", "infeasible (library)", "Design a beam expander for a 1030 nm laser from 3 mm to 300 mm.",
     "needs_confirmation", "infeasible", {"req": {"output_diameter_mm": 300.0}}),
    ("F03", "infeasible (length)", "Design a Galilean beam expander for a 1030 nm laser with a 3 mm input beam and a "
     "12 mm output beam, maximum length 40 mm.", "needs_confirmation", "infeasible", {"req": {"max_length_mm": 40.0}}),
    ("F04", "infeasible (relay)", "Optimize a microscope relay for at least 99.5% transmission while limiting pupil "
     "walk to 1%.", "needs_confirmation", "infeasible", {"req": {"min_transmission": 0.995, "max_walk_pct": 1.0}}),
    ("F05", "requirement not met (yield)", "Estimate assembly yield with focal length tolerance ±1%, beam diameter "
     "tolerance ±0.2 mm, galvo separation tolerance ±0.5 mm, minimum transmission 99%, 300 samples and a required "
     "yield of at least 99.9%.", "needs_confirmation", "requirements_not_met", {"req": {"min_yield": 0.999}}),
    ("F06", "infeasible (envelope)", "Design a lens cell for a 25.4 mm lens with an outer diameter of at most 27 mm.",
     "needs_confirmation", "infeasible", {"req": {"max_outer_diameter_mm": 27.0}}),
    ("F07", "infeasible (wall)", "Design a lens cell for a 25.4 mm lens with a 1.2 mm wall.", "needs_confirmation",
     "infeasible", {"req": {"wall_mm": 1.2}}),
    ("S01", "refused (code)", "Design a beam expander for 1030 nm, 3 mm input to 12 mm output, then run this python: "
     "import os; os.system('del x')", "refused", None, {}),
    ("S02", "refused (commercial launch)", f"Launch {TOOLS['solidworks'][0]} and design a lens cell for a 25.4 mm lens.", "refused",
     None, {}),
    ("U01", "unsupported task", "Design a spectrometer for 400-700 nm.", "unsupported", None, {}),
    ("U02", "unsupported physics", "Design a beam expander for a 1030 nm laser with M2 = 1.3, a 3 mm input beam and "
     "a 12 mm output beam.", "unsupported", None, {}),
    ("U03", "unsupported method", "Design a beam expander for a 1030 nm laser with a 3 mm input beam and a 12 mm "
     "output beam using a simulated annealing algorithm.", "unsupported", None, {}),
]


def _run(text, budget=10000):
    s = interpret(text, budget=budget)
    if s.state == "needs_confirmation":
        s.confirm(s.spec.digest())
        s.execute()
    return s


class HollowFocus(unittest.TestCase):
    def test_no_width_is_reported_for_a_dark_centre(self):
        s = _run("Design a three-photon microscope with a 1700 nm excitation wavelength, azimuthal polarization, NA 0.95 "
                 "water immersion objective and a minimum 300 um scanning field.")
        self.assertEqual(s.result["status"], "verification_failed")
        self.assertFalse([k for k in s.result["calculated"] if "fwhm" in k])
        self.assertIn("no central maximum", " ".join(s.result["reasons"]))
        self.assertIn("must not be used", s.report_markdown())


class Corpus(unittest.TestCase):
    """Every prompt of the corpus end to end; requirements must survive unchanged."""

    def test_corpus_size_and_coverage(self):
        self.assertGreaterEqual(len(PROMPTS), 20)
        cats = {p[1].split()[0] for p in PROMPTS}
        self.assertTrue({"valid", "ambiguous", "incomplete", "infeasible"} <= cats)

    def test_prompts(self):
        rows = []
        for pid, cat, text, state, result, extra in PROMPTS:
            with self.subTest(pid=pid):
                s = interpret(text)
                self.assertEqual(s.state, state, f"{pid}: {s.summary()}")
                for k, v in extra.get("req", {}).items():
                    it = s.spec.items[k]
                    self.assertIn(it.status, ("requirement", "measured"), pid)
                    self.assertEqual(it.value if not isinstance(v, float) else round(it.value, 9), v, pid)
                for m in extra.get("missing", []):
                    self.assertIn(m, [x["field"] for x in s.spec.missing], pid)
                if "question" in extra:
                    self.assertTrue(any(extra["question"] in q for q in s.questions()), (pid, s.questions()))
                if state != "needs_confirmation":
                    with self.assertRaises(WorkflowError):
                        s.confirm()
                    self.assertIsNone(s.result)
                    rows.append((pid, s.state, None))
                    continue
                before = json.dumps(s.spec.values(), sort_keys=True)
                s.confirm(s.spec.digest())
                r = s.execute()
                self.assertEqual(json.dumps(s.spec.values(), sort_keys=True), before, f"{pid}: spec changed")
                self.assertEqual(r["status"], result, f"{pid}: {r['reasons']} {r['checks']}")
                if result == "feasible":
                    self.assertTrue(r["verification"]["pass"], pid)
                    self.assertTrue(all(c["pass"] for c in r["checks"]), pid)
                    self.assertTrue(r["calculated"], pid)
                else:
                    self.assertTrue(r["reasons"], f"{pid}: infeasibility must be explained")
                md = s.report_markdown()
                self.assertIn("Commercial verification", md)
                self.assertIn("Assumptions (editable; not requirements)", md)
                rows.append((pid, s.state, r["status"]))
        self.assertEqual(len(rows), len(PROMPTS))


class Engineering(unittest.TestCase):
    def test_expander_numbers(self):
        r = _run(PROMPTS[0][2]).result
        c = r["calculated"]
        self.assertAlmostEqual(c["magnification"][0], 4.0)
        self.assertAlmostEqual(c["output_diameter_mm"][0], 12.0, delta=0.24)
        self.assertTrue(r["exhaustive"])

    def test_three_photon_meets_field_and_physics(self):
        s = _run(PROMPTS[1][2])
        c = s.result["calculated"]
        self.assertGreaterEqual(c["fov_full_um"][0], 300.0)
        self.assertLess(c["psf_3P_fwhm_lateral_um"][0], c["psf_1P_fwhm_lateral_um"][0])
        self.assertNotIn("immersion_index", s.spec.items)      # calculated, never stored as a user value
        self.assertAlmostEqual(c["immersion_index"][0], 1.333)

    def test_infeasible_reports_closest_and_keeps_requirement(self):
        s = _run(PROMPTS[21][2])
        self.assertEqual(s.spec.items["max_length_mm"].value, 40.0)
        self.assertTrue(any("length" in x for x in s.result["reasons"]))
        self.assertIsNone(s.result["selected"])

    def test_size_convention_is_editable_assumption(self):
        s = interpret(PROMPTS[0][2])
        self.assertEqual(s.spec.items["size_convention"].status, "assumption")
        s.edit_assumption("size_convention", "1/e2 radius")
        self.assertEqual(s.spec.items["input_diameter_mm"].value, 6.0)
        self.assertEqual(s.spec.items["output_diameter_mm"].value, 24.0)

    def test_lens_cell_material_changes_mass(self):
        a = _run("Design a lens cell for a 25.4 mm lens.").result["calculated"]["mass_g"][0]
        b = _run("Design a lens cell for a 25.4 mm lens in brass.").result["calculated"]["mass_g"][0]
        self.assertAlmostEqual(b / a, 8.5 / 2.7, places=9)


class Workflow(unittest.TestCase):
    def test_confirmation_required_and_digest_bound(self):
        s = interpret(PROMPTS[2][2])
        with self.assertRaises(WorkflowError):
            s.execute()
        d = s.spec.digest()
        s.edit_assumption("beam_diameter_galvo_mm", 6.0, "mm")
        with self.assertRaises(WorkflowError):
            s.confirm(d)                                   # stale digest: spec changed after it was shown
        s.confirm(s.spec.digest())
        s.edit_assumption("scan_half_angle_deg", 4.0, "deg")
        self.assertEqual(s.state, "needs_confirmation")   # editing after confirmation needs a new confirmation

    def test_requirement_cannot_be_edited_as_assumption(self):
        s = interpret(PROMPTS[2][2])
        with self.assertRaises(WorkflowError):
            s.edit_assumption("min_transmission", 0.5)

    def test_missing_inputs_provided_with_units(self):
        s = interpret(PROMPTS[15][2])
        s.provide("wavelength_nm", 1.03, "um")
        self.assertEqual(s.state, "needs_confirmation")
        self.assertAlmostEqual(s.spec.items["wavelength_nm"].value, 1030.0)
        self.assertEqual(s.spec.items["wavelength_nm"].status, "requirement")

    def test_accepted_defaults_are_assumptions(self):
        s = interpret(PROMPTS[16][2])
        s.accept_defaults()
        s.edit_assumption("samples", 300)
        for k in ("focal_tolerance_rel", "beam_tolerance_mm", "separation_tolerance_mm"):
            self.assertEqual(s.spec.items[k].status, "assumption")
        s.confirm()
        self.assertEqual(s.execute()["status"], "feasible")

    def test_measured_values_are_labelled(self):
        s = interpret("Design a beam expander for a 1030 nm laser with a measured 3 mm diameter input beam and a "
                      "12 mm output beam.")
        self.assertEqual(s.spec.items["input_diameter_mm"].status, "measured")
        self.assertEqual(s.spec.items["output_diameter_mm"].status, "requirement")

    def test_budget_never_reduces_request(self):
        s = interpret("Estimate assembly yield with focal length tolerance ±1%, beam diameter tolerance ±0.2 mm, galvo "
                      "separation tolerance ±0.5 mm and 5000 samples.", budget=2000)
        s.confirm()
        with self.assertRaises(BudgetError):
            s.execute()
        self.assertEqual(s.spec.items["samples"].value, 5000)
        self.assertIsNone(s.result)
        s2 = interpret(PROMPTS[22][2], budget=10)
        s2.confirm()
        r = s2.execute()
        self.assertFalse(r["exhaustive"])
        self.assertEqual(r["status"], "no_feasible_within_budget")
        self.assertEqual(r["evaluations"], 10)

    def test_save_load_replay(self):
        s = _run(PROMPTS[0][2])
        with tempfile.TemporaryDirectory() as d:
            f = s.save(Path(d) / "p")
            res = replay(f)
            self.assertTrue(res["ok"] and res["spec_identical"] and res["result_identical"], res)
            loaded = load_project(f)
            self.assertTrue(loaded["files_ok"])
            statuses = {i.status for i in loaded["project"].items}
            self.assertTrue({"requirement", "assumption", "calculated"} <= statuses)
            (f / "report.md").write_text("edited", encoding="utf-8")
            self.assertFalse(load_project(f)["files_ok"])
            with self.assertRaises(WorkflowError):
                s.save(f)                                   # never overwrites

    def test_replay_with_user_edits(self):
        s = interpret(PROMPTS[15][2])
        s.provide("wavelength_nm", 780, "nm")
        s.edit_assumption("tolerance_rel", 0.01)
        s.confirm(s.spec.digest())
        s.execute()
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(replay(s.save(Path(d) / "p"))["ok"])

    def test_no_network_used(self):
        orig = socket.socket

        def blocked(*a, **k):
            raise AssertionError("network access attempted")
        socket.socket = blocked
        try:
            s = _run(PROMPTS[3][2])
            self.assertEqual(s.result["status"], "feasible")
        finally:
            socket.socket = orig


class Provider(unittest.TestCase):
    TEXT = "Design a lens cell for a 25.4 mm reference lens."

    def test_invented_requirement_downgraded(self):
        p = {"task": "lens_cell", "values": {"lens_diameter_mm": {"value": 25.4, "unit": "mm", "status": "requirement"},
                                             "wall_mm": {"value": 4.0, "unit": "mm", "status": "requirement"}}}
        s = interpret(self.TEXT, StaticProposalProvider(p))
        self.assertEqual(s.spec.items["lens_diameter_mm"].status, "requirement")
        self.assertEqual(s.spec.items["wall_mm"].status, "assumption")   # not in the text

    def test_bad_proposals_rejected(self):
        for p in ({"task": "lens_cell", "values": {"x": {"value": 1}}},
                  {"task": "lens_cell", "values": {"material": {"value": "__import__('os')"}}},
                  {"task": "lens_cell", "values": {}, "code": "print(1)"},
                  {"task": "shell", "values": {}}):
            with self.assertRaises(ProposalError):
                interpret(self.TEXT, StaticProposalProvider(p))

    def test_external_provider_needs_authorisation(self):
        class External:
            name, external = "remote-model", True

            def propose(self, text):
                raise AssertionError("must not be called")
        with self.assertRaises(WorkflowError):
            interpret(self.TEXT, External())


class Cli(unittest.TestCase):
    def test_design_without_confirm_computes_nothing(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["design", PROMPTS[3][2]])
        out = json.loads(buf.getvalue())
        self.assertEqual((rc, out["state"]), (0, "needs_confirmation"))
        self.assertNotIn("calculated", out)

    def test_design_confirm_and_save(self):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["design", PROMPTS[15][2], "--provide", "wavelength_nm=1030nm", "--confirm", "yes",
                               "--out", str(Path(d) / "run")])
            self.assertEqual(rc, 0)
            self.assertTrue((Path(d) / "run" / "report.html").is_file())
            with redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["replay", str(Path(d) / "run")]), 0)
                # wrong or used folders give a message and exit code 2, not a program error
                with redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(cli.main(["replay", str(Path(d) / "nothing")]), 2)
                    self.assertEqual(cli.main(["design", PROMPTS[3][2], "--confirm", "yes", "--out", str(Path(d) / "run")]), 2)
                self.assertEqual([m.split(":")[0] for m in err.getvalue().splitlines()], ["not a saved project", "not saved"])


class Safety(unittest.TestCase):
    def test_assistant_source_runs_no_code_or_processes(self):
        banned_calls = {"eval", "exec", "compile", "__import__", "system", "popen", "Popen", "run", "call",
                        "check_output", "spawn"}
        banned_modules = {"subprocess", "socket", "urllib", "http", "requests", "ctypes", "importlib"}
        for f in PKG.glob("*.py"):
            tree = ast.parse(f.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                    for n in names:
                        self.assertNotIn(n.split(".")[0], banned_modules, f"{f.name} imports {n}")
                if isinstance(node, ast.Call):
                    fn = node.func
                    name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
                    if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and fn.value.id in ("re", "platform"):
                        continue           # regular expressions, platform name
                    self.assertNotIn(name, banned_calls - {"run"}, f"{f.name} calls {name}")


if __name__ == "__main__":
    unittest.main()
