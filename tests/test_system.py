import ast
import json
import math
import os
import sys
import tempfile
import textwrap
import unittest
from importlib import metadata
from pathlib import Path

import numpy as np

import opticalagent
from opticalagent_core import capability as cap
from opticalagent.adapters import codev
from opticalagent.app import cli
from opticalagent.app.project import Item, Project, validate
from opticalagent.app.registry import ENV_VAR, Registry, default_registry
from opticalagent_core.runs import InputError, execute, run_to_folder, verify_folder
from opticalagent.microscope import scanning as sc
from opticalagent.optics.raytrace import Surface
from opticalagent_core.report import render

ROOT = Path(__file__).resolve().parents[1]
PKG = Path(cli.__file__).resolve().parents[1]          # the installed package, not a source folder


class Microscope(unittest.TestCase):
    def test_reference_numbers(self):
        a = sc.analyse(sc.ScanMicroscope())
        self.assertAlmostEqual(a["objective_focal_length_mm"], 8.4)
        self.assertAlmostEqual(a["back_aperture_diameter_mm"], 15.96)
        self.assertAlmostEqual(a["pupil_fill"], 15.0 / 15.96)
        self.assertAlmostEqual(a["fov_full_um"], 2 * 8.4 * math.tan(math.radians(2.5)) / 3 * 1e3)
        self.assertAlmostEqual(a["pupil_walk_mm"], math.sqrt(2) * 3 * 4 * math.tan(math.radians(2.5)))

    def test_reference_against_ray_matrices(self):
        """The same relay as a product of 2 x 2 matrices, and the power behind the pupil summed on a grid."""
        m = sc.ScanMicroscope()
        a, t = sc.analyse(m), math.tan(math.radians(m.scan_half_angle_deg))
        go, lens = (lambda d: np.array([[1, d], [0, 1]])), (lambda f: np.array([[1, 0], [-1 / f, 1]]))
        s, f = m.scan_lens_f_mm, m.tube_lens_f_mm
        relay = go(f) @ lens(f) @ go(s + f) @ lens(s) @ go(s)
        self.assertAlmostEqual(relay[1, 0], 0, places=12)                                  # afocal
        self.assertAlmostEqual(relay[0, 1], 0, places=9)                                   # scanner imaged on the pupil
        self.assertAlmostEqual(abs(relay[0, 0]) * m.beam_diameter_galvo_mm, a["beam_diameter_pupil_mm"], places=9)
        self.assertAlmostEqual(2e3 * m.tube_reference_mm / m.objective_magnification * abs((relay @ [0, t])[1]), a["fov_full_um"], places=6)
        walk = math.sqrt(2) * abs((relay @ [t * m.galvo_separation_mm / 2, t])[0])
        self.assertAlmostEqual(walk, a["pupil_walk_mm"], places=9)
        r, w = a["back_aperture_diameter_mm"] / 2, a["beam_diameter_pupil_mm"] / 2
        x = (np.arange(2000) + 0.5) / 1000 * r - r
        g = np.exp(-2 * ((x[:, None] - walk) ** 2 + x ** 2) / w ** 2) * (x[:, None] ** 2 + x ** 2 <= r * r)
        self.assertAlmostEqual(g.sum() * (r / 1000) ** 2 * 2 / math.pi / w ** 2, a["transmission"]["pupil_worst_corner"], places=4)

    @unittest.skipUnless((ROOT / "docs" / "VALIDITY.md").is_file(), "docs not present next to the tests")
    def test_documented_reference_values(self):
        text, m = (ROOT / "docs" / "VALIDITY.md").read_text(encoding="utf-8"), sc.ScanMicroscope()
        a = sc.analyse(m)
        for part in (f"| {m.scan_lens_f_mm:g} mm, {m.tube_lens_f_mm:g} mm |", f"| {m.beam_diameter_galvo_mm:g} mm (1/e2) | {a['beam_diameter_pupil_mm']:g} mm at",
                     f"| {m.scan_half_angle_deg:g}° per axis | {a['scan_half_angle_pupil_deg']:.2f}°", f"| {m.objective_magnification:g}x, NA {m.objective_NA:g} |",
                     f"= {a['objective_focal_length_mm']:g} mm |", f"index {m.n_medium:g}", f"2 NA f = {a['back_aperture_diameter_mm']:.2f} mm",
                     f"| {m.galvo_separation_mm:g} mm |", f"| {m.scan_lens_ca_mm:g} mm, {m.tube_lens_ca_mm:g} mm |",
                     f"stays {a['lens_margin_mm']['scan_lens']:.1f} mm and {a['lens_margin_mm']['tube_lens']:.1f} mm inside", f"| {a['pupil_fill']:.3f} |",
                     f"passes {100 * a['transmission']['pupil_centred']:.1f} %", f"| {a['fov_full_um']:.1f} µm |", f"| {a['pupil_walk_pct']:.2f} % |",
                     f"| {100 * a['transmission']['total_worst_corner']:.1f} % |", f"= {m.tube_lens_f_mm / a['objective_focal_length_mm']:.1f} times",
                     f"{math.degrees(math.asin(m.objective_NA / m.n_medium)):.1f}° in water"):
            self.assertIn(part, text)

    def test_gaussian_in_disc_closed_forms(self):
        self.assertAlmostEqual(sc.gaussian_in_disc(1.0, 0.0, 1.0), 1 - math.exp(-2), places=10)
        try:
            from scipy.stats import ncx2
        except ImportError:
            self.skipTest("scipy not installed")
        w, r0, a = 2.0, 1.3, 2.5
        s = w / 2
        self.assertAlmostEqual(sc.gaussian_in_disc(w, r0, a), ncx2.cdf(a * a / s / s, 2, r0 * r0 / s / s), places=9)

    def test_inputs_change_results(self):
        a = sc.analyse(sc.ScanMicroscope())
        b = sc.analyse(sc.ScanMicroscope(galvo_separation_mm=12.0))
        self.assertGreater(b["pupil_walk_pct"], a["pupil_walk_pct"])
        c = sc.analyse(sc.ScanMicroscope(beam_diameter_galvo_mm=6.5))
        self.assertLess(c["transmission"]["total_worst_corner"], a["transmission"]["total_worst_corner"])

    def test_relay_search_honest(self):
        r = sc.search_relay(sc.ScanMicroscope(), sc.DEMO_MIN_TRANSMISSION, sc.DEMO_MAX_WALK_PCT, 200.0)
        self.assertEqual(r["status"], "feasible")
        self.assertTrue(all(p["pass"] for p in r["pareto"]))
        r = sc.search_relay(sc.ScanMicroscope(), 0.999, 1.0)
        self.assertEqual(r["status"], "infeasible")
        self.assertEqual(r["feasible"], 0)


class Adapters(unittest.TestCase):
    def test_registration_is_not_verification(self):
        orig = cap.com_registered
        try:
            cap.com_registered = lambda p: True
            s = cap.resolve("CODE V", ("X",), [])
            self.assertEqual(s.state, "registered")
            s = cap.resolve("CODE V", ("X",), [{"tool": "CODE V", "kind": "launch", "passed": True}])
            self.assertEqual(s.state, "available_after_verified_launch")
            s = cap.resolve("CODE V", ("X",), [{"tool": "CODE V", "kind": "analysis", "analysis": "singlet EFL",
                                                "passed": True}])
            self.assertEqual(s.state, "verified_for_analysis")
            self.assertEqual(cap.resolve("CODE V", ("X",), [], blocked=True).state, "blocked")
            cap.com_registered = lambda p: False
            self.assertEqual(cap.resolve("CODE V", ("X",)).state, "not_installed")
            cap.com_registered = lambda p: None
            self.assertEqual(cap.resolve("CODE V", ("X",)).state, "unavailable")
        finally:
            cap.com_registered = orig

    def test_codev_plan_allow_list(self):
        cmds = codev.plan_lens([Surface(50, 1.5, 5), Surface(-50, 1.0, 45)], 587.6, 10.0)
        text = codev.script(cmds)
        self.assertIn("EPD 10.000000", text)
        with self.assertRaises(ValueError):
            codev.Command("RUN", ("anything",)).text()


class Registry_(unittest.TestCase):
    def test_public_engines_only(self):
        os.environ.pop(ENV_VAR, None)
        reg = default_registry()
        names = set(reg.engines)
        self.assertEqual(names, {"beam_expander", "vector_focus", "adaptive_optics", "slm_calibration",
                                 "scan_microscope", "relay_search", "lens_cell", "scan_tolerance"})
        self.assertTrue(all(s["origin"] == "public-core" for s in reg.list()))

    def test_opt_in_extension(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "oa_demo_extension.py").write_text(textwrap.dedent('''
                from opticalagent.app.registry import EngineSpec
                def register(reg):
                    reg.register(EngineSpec("demo_square", "Square a number", lambda x: {"y": x["x"] ** 2},
                                            {"x": {"unit": "", "required": True}}))
            '''))
            sys.path.insert(0, d)
            try:
                reg = default_registry(load_extensions=False)
                self.assertNotIn("demo_square", reg.engines)
                reg.load_extensions(["oa_demo_extension", "missing_extension_xyz"])
                self.assertEqual(reg.get("demo_square").origin, "extension:oa_demo_extension")
                self.assertEqual(execute(reg, "demo_square", {"x": 3})["outputs"], {"y": 9})
                self.assertEqual(reg.extension_errors[0]["extension"], "missing_extension_xyz")
            finally:
                sys.path.remove(d)
                sys.modules.pop("oa_demo_extension", None)

    def test_missing_and_unknown_inputs(self):
        reg = default_registry(load_extensions=False)
        with self.assertRaises(InputError):
            execute(reg, "beam_expander", {"wavelength_nm": 1030})
        with self.assertRaises(InputError):
            execute(reg, "lens_cell", {"lens_diameter_mm": 25.4, "colour": "red"})


class RunsAndProjects(unittest.TestCase):
    def test_run_folder_verify(self):
        reg = default_registry(load_extensions=False)
        with tempfile.TemporaryDirectory() as d:
            f = run_to_folder(reg, "lens_cell", {"lens_diameter_mm": 25.4}, Path(d))
            self.assertTrue(verify_folder(reg, f)["ok"])
            out = json.loads((f / "outputs.json").read_text())
            out["volume_mm3"] = 0
            (f / "outputs.json").write_text(json.dumps(out))
            self.assertFalse(verify_folder(reg, f)["files_ok"])

    def test_project_roundtrip(self):
        p = Project("demo", "beam_expander", [Item("wavelength_nm", 1030, "nm", "requirement"),
                                              Item("tolerance_rel", 0.02, "", "assumption")])
        with tempfile.TemporaryDirectory() as d:
            path = p.save(Path(d) / "p.json")
            q = Project.load(path)
            self.assertEqual(q.inputs(), p.inputs())
            data = json.loads(path.read_text())
            data["items"][0]["value"] = 1064
            self.assertIn("digest mismatch (file edited after saving)", validate(data))

    def test_report_escapes(self):
        h = render("<b>x</b>", [("r", {"a": "<script>"})])
        self.assertNotIn("<script>", h)
        self.assertIn("&lt;script&gt;", h)


class Examples(unittest.TestCase):
    def test_reference_examples_regenerate(self):
        refs = sorted(cli.REFERENCE_DIR.glob("*.json"))
        self.assertGreaterEqual(len(refs), 8)
        expected = ROOT / "examples" / "results"
        if not expected.is_dir():
            self.skipTest("examples/results not generated")
        with tempfile.TemporaryDirectory() as d:
            for f in refs:
                cfg = json.loads(f.read_text())
                if cfg["engine"] in ("scan_tolerance", "vector_focus"):
                    continue    # covered by their own tests; slow
                folder = run_to_folder(default_registry(load_extensions=False), cfg["engine"], cfg["inputs"], Path(d),
                                       label=f.stem)
                ref = expected / folder.name / "outputs.json"
                self.assertTrue(ref.is_file(), ref)
                a = json.loads((folder / "outputs.json").read_text())
                b = json.loads(ref.read_text())
                self.assertTrue(_close(a, b), f.stem)


def _close(a, b, rtol=1e-6):
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_close(a[k], b[k], rtol) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_close(x, y, rtol) for x, y in zip(a, b))
    if isinstance(a, float) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=rtol, abs_tol=1e-12)
    return a == b


class Isolation(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(metadata.version("opticalagent"), opticalagent.__version__)

    def test_library_engines_are_not_copies(self):
        reg = default_registry(load_extensions=False)
        owner = {n: reg.get(n).run.__module__.split(".")[0] for n in reg.engines}
        self.assertEqual((owner["vector_focus"], owner["adaptive_optics"], owner["slm_calibration"], owner["lens_cell"]),
                         ("threephotonsim", "wavefrontlab", "wavefrontlab", "optomechanicaldesigner"))

    ALLOWED = {"__future__", "argparse", "ast", "base64", "concurrent", "csv", "http", "io", "struct", "threading", "urllib", "webbrowser",
               "zipfile", "zlib", "dataclasses", "enum", "hashlib", "html", "importlib", "inspect",
               "json", "math", "os", "pathlib", "platform", "re", "sys", "time", "typing", "winreg", "numpy",
               "scipy", "cadquery", "opticalagent", "opticalagent_core", "threephotonsim", "wavefrontlab",
               "optomechanicaldesigner"}

    def test_package_imports_only_allowed_roots(self):
        bad = []
        for f in PKG.rglob("*.py"):
            tree = ast.parse(f.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    roots = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    roots = [node.module.split(".")[0]]
                else:
                    continue
                bad += [f"{f.relative_to(PKG)}: {r}" for r in roots if r not in self.ALLOWED]
        self.assertEqual(bad, [])

    def test_no_subprocess_or_eval(self):
        for f in PKG.rglob("*.py"):
            src = f.read_text(encoding="utf-8")
            for token in ("subprocess", "os.system", "eval(", "exec(", "Dispatch("):
                self.assertNotIn(token, src, f"{f.name}: {token}")


if __name__ == "__main__":
    unittest.main()
