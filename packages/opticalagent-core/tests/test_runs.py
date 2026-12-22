import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from opticalagent_core import capability
from opticalagent_core.cli import run_cli
from opticalagent_core.figure import Figure, to_svg
from opticalagent_core.registry import EngineSpec, Registry, optional, required
from opticalagent_core.report import Svg, render
from opticalagent_core.runs import InputError, execute, regenerate_examples, run_to_folder, verify_folder


def registry() -> Registry:
    reg = Registry("demo-package", "1.2.3")
    reg.register(EngineSpec("square", "Square", lambda x: {"y": x["x"] ** 2 + x["offset"]},
                            {"x": required("mm"), "offset": optional("", 0.0)}, validity=("exact",)))
    return reg


class Runs(unittest.TestCase):
    def test_run_folder_and_tamper_detection(self):
        reg = registry()
        with tempfile.TemporaryDirectory() as d:
            f = run_to_folder(reg, "square", {"x": 3.0}, Path(d))
            man = json.loads((f / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual((man["package"], man["package_version"]), ("demo-package", "1.2.3"))
            self.assertTrue(verify_folder(reg, f)["ok"])
            (f / "outputs.json").write_text('{"y": 1}', encoding="utf-8")
            self.assertFalse(verify_folder(reg, f)["ok"])

    def test_inputs_are_validated(self):
        reg = registry()
        for bad in ({}, {"x": 1.0, "z": 2}, {"x": float("nan")}):
            with self.assertRaises(InputError):
                execute(reg, "square", bad)
        with self.assertRaises(ValueError):
            reg.register(reg.get("square"))

    def test_examples_report(self):
        with tempfile.TemporaryDirectory() as d:
            ref = Path(d, "reference")
            ref.mkdir()
            (ref / "a.json").write_text(json.dumps({"engine": "square", "inputs": {"x": 2}, "description": "<two>"}),
                                        encoding="utf-8")
            out = regenerate_examples(registry(), ref, Path(d, "out"), "Title", "command")
            text = Path(d, "out", "REPORT.html").read_text(encoding="utf-8")
        self.assertEqual(len(out), 1)
        self.assertIn("&lt;two&gt;", text)
        self.assertIn("1.2.3", text)

    def test_missing_extension_is_reported(self):
        reg = registry()
        reg.load_extensions(["no_such_extension_module"])
        self.assertEqual(reg.extension_errors[0]["extension"], "no_such_extension_module")


class CommandLine(unittest.TestCase):
    def test_wrong_names_give_a_message_and_exit_code_2(self):
        with tempfile.TemporaryDirectory() as d:
            broken = Path(d, "broken.json")
            broken.write_text("{", encoding="utf-8")
            none = str(Path(d, "none"))
            for args, said in ((["run", "cube"], "unknown engine 'cube'; available: square"), (["run", "square", "--json", none], "input error"),
                               (["run", "square", "--json", str(broken)], "input error"), (["run", "square", "--set", "z=1"], "input error"),
                               (["verify", none], "not a saved run")):
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(run_cli(args, "demo", registry, list), 2, args)
                self.assertTrue(err.getvalue().startswith(said), err.getvalue())


class Presentation(unittest.TestCase):
    def test_only_figures_are_unescaped(self):
        svg = Svg(to_svg(Figure("<b>", series=[{"x": [0, 1], "y": [0, 1]}])))
        text = render("t", [("figure", svg), ("text", "<svg>")])
        self.assertEqual(text.count("<svg"), 1)
        self.assertNotIn("<b>", text)

    def test_registration_is_never_verification(self):
        old = capability.com_registered
        capability.com_registered = lambda progid: True
        try:
            rows = capability.all_tools({"t": ("Tool", ("Some.Class",))})
        finally:
            capability.com_registered = old
        self.assertEqual(rows[0]["state"], "registered")


if __name__ == "__main__":
    unittest.main()
