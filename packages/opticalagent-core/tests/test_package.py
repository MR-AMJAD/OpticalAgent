"""Package boundary of the installed package (run with the package installed)."""
import ast
import unittest
from importlib.metadata import requires, version
from pathlib import Path

import opticalagent_core

PKG = Path(opticalagent_core.__file__).resolve().parent
ALLOWED = {"__future__", "dataclasses", "json", "math", "pathlib", "sys", "typing", "numpy",
           "argparse", "base64", "enum", "hashlib", "html", "importlib", "inspect", "platform", "re", "struct",
           "time", "winreg", "zlib"}
FAMILY = {"opticalagent", "opticalagent_core", "threephotonsim", "wavefrontlab", "optomechanicaldesigner"}


class Boundary(unittest.TestCase):
    def test_imports(self):
        bad = []
        for f in PKG.rglob("*.py"):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    roots = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    roots = [node.module.split(".")[0]]
                else:
                    continue
                bad += [f"{f.name}: {r}" for r in roots if r not in ALLOWED | {"opticalagent_core"}]
        self.assertEqual(bad, [])

    def test_version(self):
        self.assertEqual(version("opticalagent-core"), opticalagent_core.__version__)

    def test_declared_requirements(self):
        names = {r.split(";")[0].split(">")[0].split("<")[0].split("=")[0].strip().replace("-", "_")
                 for r in requires("opticalagent-core") or [] if "extra ==" not in r}
        self.assertEqual(names, {"numpy"})
        self.assertLessEqual(names & FAMILY, ALLOWED)

    def test_no_process_or_evaluation(self):
        for f in PKG.rglob("*.py"):
            src = f.read_text(encoding="utf-8")
            for token in ("subprocess", "os.system", "eval(", "exec(", "Dispatch("):
                self.assertNotIn(token, src, f.name)


if __name__ == "__main__":
    unittest.main()
