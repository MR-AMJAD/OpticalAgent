"""The installed packages satisfy the requirements that this package declares; ThreePhotonSim 0.9.0 is refused."""
import re
import unittest
from importlib import metadata

import opticalagent


def numbers(version: str) -> tuple:
    return tuple(int(x) for x in re.match(r"\d+(?:\.\d+)*", version)[0].split("."))


class Requirements(unittest.TestCase):
    def setUp(self):
        try:
            self.dist = metadata.distribution("opticalagent")
        except metadata.PackageNotFoundError:
            self.skipTest("opticalagent runs from its source folder and is not installed")
        if self.dist.version != opticalagent.__version__:
            self.skipTest("another version is installed than the one under test")
        self.needs = {re.match(r"[A-Za-z0-9._-]+", r)[0].lower(): r for r in self.dist.requires if "extra ==" not in r}

    def test_minimum_of_threephotonsim(self):
        bounds = set(re.findall(r"[<>=!~]=?\s*[\d.]+", self.needs["threephotonsim"]))
        self.assertEqual(bounds, {">=0.9.1", "<0.10"})

    def test_installed_versions(self):
        for name, text in self.needs.items():
            have = numbers(metadata.version(name))
            for op, v in re.findall(r"(>=|<)\s*([\d.]+)", text):
                self.assertTrue(have >= numbers(v) if op == ">=" else have < numbers(v), f"{name} {have} does not satisfy {text}")

    def test_imported_threephotonsim_has_the_correction(self):
        """0.9.1 raises the number of quadrature nodes where 0.9.0 returned false fields far from the focus."""
        from threephotonsim import vectorial
        self.assertTrue(hasattr(vectorial, "sampling_for"))


if __name__ == "__main__":
    unittest.main()
