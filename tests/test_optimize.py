"""Optimization of coupled assemblies: hand calculations, comparison with exhaustive and closed-form solutions, impossible and unresolved requests."""
import contextlib
import io
import itertools
import json
import math
import random
import tempfile
import unittest
from pathlib import Path

import numpy as np

from opticalagent.components import Catalog
from opticalagent.coupled import evaluate, with_values
from opticalagent.coupled.optics import Beam
from opticalagent.optimize import METRICS, ProblemError, bounds, metrics, optimize, pareto, problem, problems, robust, validate
from opticalagent.optimize.__main__ import main
from opticalagent.optimize.model import Architecture, Unusable
from opticalagent.optimize.problem import prepare

CAT = Catalog.load()
FAST = {"yield_designs": 2, "yield_samples": 60, "robustness_designs": 12}
IMPOSSIBLE = ("impossible_focus", "impossible_length", "impossible_magnification")
_DONE = {}


def quick(name, **budget):
    """Result of a stored problem with a small budget for robustness; calculated once."""
    key = (name, tuple(sorted(budget.items())))
    if key not in _DONE:
        p = problem(name)
        p["budget"] = p.get("budget", {}) | FAST | budget
        _DONE[key] = optimize(p, CAT)
    return _DONE[key]


def small(**k):
    """The Galilean problem with one lens pair, one orientation and one architecture."""
    p = problem("galilean_expander")
    p["architectures"] = p["architectures"][1:]
    keep = {"lens L1": ["syn:Synthetic/SYN-PCV-24-48-NIR"], "lens L2": ["syn:Synthetic/SYN-PCX-24-192-NIR"]}
    for v in p["architectures"][0]["variables"]:
        if v["name"] in keep:
            v.pop("query")
            v["components"] = keep[v["name"]]
        elif v["name"].startswith("orientation"):
            v["options"] = v["options"][1:]
    p["budget"] = dict(FAST)
    return p | k


def variable(p, name, a=0): return next(v for v in p["architectures"][a]["variables"] if v["name"] == name)
def limit(p, metric): return next(r for r in p["requirements"] if r["metric"] == metric)


class ParetoRanking(unittest.TestCase):
    def test_front_equals_definition(self):
        rng = random.Random(4)
        for _ in range(60):
            pts = [[rng.randint(0, 6) for _ in range(3)] for _ in range(40)]
            f = pareto.front(pts)
            better = lambda a, b: all(x <= y for x, y in zip(a, b)) and a != b                 # noqa: E731
            want = {tuple(p) for p in pts if not any(better(q, p) for q in pts)}
            self.assertEqual({tuple(pts[i]) for i in f}, want)
            self.assertEqual(len(f), len(want))                                               # equal designs once

    def test_rounding_is_no_advantage(self):
        self.assertFalse(pareto.dominates([1.0, 2.0], [1.0 + 1e-13, 2.0]))
        self.assertTrue(pareto.dominates([1.0, 2.0], [1.001, 2.0]))

    def test_spread_holds_the_extremes(self):
        pts = [[i, 100 - i] for i in range(101)]
        s = pareto.spread(pts, 3)
        self.assertEqual(sorted(s), [0, 50, 100])


class ByHand(unittest.TestCase):
    def test_spherical_aberration_of_a_thin_lens(self):
        # n = 1.5, plano-convex, R = 50 mm, f = 100 mm.  Third order: S1 = h^4 / f^3 / 4 * K, W = S1 / 8 * (r/h)^4,
        # K = 9 + 9.3333 (X - 0.71429)^2 - 0.42857: 9.3333 for the curved side first (X = 1), 36.0 for the flat side first (X = -1)
        wl, w = 1064.0, 2.0
        source = {"wavelength_nm": wl, "input_diameter_mm": 2 * w, "m2": 1.0, "waist_from_first_vertex_mm": 0.0, "offset_mm": 0.0, "angle_mrad": 0.0}
        x = (np.arange(40000) + 0.5) / 40000 * metrics.RIM ** 2               # (r / w)^2, uniform in area
        g = np.exp(-2 * x)
        q = np.stack([np.ones_like(x), x], 1)
        rest = x ** 2 - q @ np.linalg.lstsq(q * np.sqrt(g)[:, None], x ** 2 * np.sqrt(g), rcond=None)[0]
        shape = math.sqrt((g * rest ** 2).sum() / g.sum())                    # RMS of r^4 without piston and focus
        # 0.2 mm thick, so the surfaces do not cross inside the beam (sag 0.09 mm at 3 mm)
        for r1, r2, k in ((50.0, math.inf, 9.33333), (math.inf, -50.0, 36.0)):
            s = [{"lens": "L", "number": 1, "z": 0.0, "radius": r1, "n1": 1.0, "n2": 1.5, "offset": 0.0, "tilt": 0.0},
                 {"lens": "L", "number": 2, "z": 0.2, "radius": r2, "n1": 1.5, "n2": 1.0, "offset": 0.0, "tilt": 0.0}]
            want = w ** 4 / 100 ** 3 / 32 * k * shape / (wl * 1e-6)
            self.assertAlmostEqual(metrics.spherical(s, Beam(source, s)) / want, 1.0, delta=0.01)

    def test_transmission_of_coated_and_bare_lenses(self):
        p = small()
        r = optimize(p, CAT)
        d = r["designs"][str(r["recommendations"][0]["design"])]
        self.assertAlmostEqual(d["metrics"]["transmission"], 0.995 ** 4 * (1 - d["metrics"]["clipping"]), places=12)
        variable(p, "lens L2")["components"] = ["syn:Synthetic/SYN-PCX-24-192-BARE"]
        r = optimize(p, CAT)                                                 # N-BK7 reflects ((n-1)/(n+1))^2 = 4.1 % per surface
        self.assertEqual(r["status"], "infeasible")
        self.assertIn("transmit at most 0.9", r["combinations"]["ruled_out_because"][0]["example"])

    def test_pointing_margin_in_standard_deviations(self):
        # decentre d of either lens turns the output by d / 192 mm; uniform +-0.05 mm has a standard deviation of 0.05 / sqrt(3)
        r = optimize(small(), CAT)
        d = next(d for d in r["front"] if d["robustness"]["limiting_margin"].startswith("output_pointing"))
        f2 = 192.0 * 1.0                                                      # stated focal length; the exact one at 1064 nm follows from the radius
        n = with_values(r["designs"][str(r["recommendations"][0]["design"])]["config"], {})["lenses"][1]["prescription"]["indices"][0]
        f2 = 97.27 / (n - 1)
        s = 1e3 * math.sqrt(2) / f2 * 0.05 / math.sqrt(3)
        self.assertAlmostEqual(d["metrics"]["pointing_sensitivity_mrad_per_mm"], 1e3 * math.sqrt(2) / f2, places=6)
        self.assertAlmostEqual(d["robustness"]["robustness_sigma"], 0.5 / s, delta=0.005)

    def test_magnification_and_length_of_a_pair_follow_from_the_lenses(self):
        p = prepare(small(), CAT)
        a = Architecture(p["architectures"][0], p, CAT)
        d = a.evaluate((0,) * len(a.choices), ())
        q = bounds.pair(d["config"])
        self.assertAlmostEqual(q["magnification"], d["metrics"]["magnification"], places=9)
        gap = evaluate(d["config"])["quantities"]["air_gap_L1_L2_mm"]["value"]
        self.assertAlmostEqual(q["air_gap_mm"], gap, places=7)

    def test_simulated_yield_of_two_uniform_errors(self):
        # only the decentres vary: |d1 - d2| < c with c = limit * f2, both uniform in +-t: yield = 1 - ((2 t - c) / (2 t))^2
        p = small()
        p["tolerances"] = [t for t in p["tolerances"] if "decenter" in t["parameter"]]
        limit(p, "output_pointing_mrad").update(min=-0.2, max=0.2)
        q = prepare(p, CAT)
        a = Architecture(q["architectures"][0], q, CAT)
        d = a.evaluate((0,) * len(a.choices), ())
        d["facts"] = a.facts((0,) * len(a.choices), 1)
        y = robust.simulate(a, d, robust.expand(q["tolerances"], d["config"])[0], 1500, 7)
        c = 0.2e-3 * 97.27 / (d["config"]["lenses"][1]["prescription"]["indices"][0] - 1)
        want = 1 - ((0.1 - c) / 0.1) ** 2
        self.assertLess(abs(y["yield"] - want), 4 * math.sqrt(want * (1 - want) / 1500))
        self.assertEqual(set(y["failures"]), {"output_pointing_mrad min", "output_pointing_mrad max"})

    def test_prices_are_never_assumed(self):
        p = small()
        r = optimize(p, CAT)
        d = next(iter(r["designs"].values()))
        self.assertIsNone(d["metrics"]["cost"])
        self.assertIn("no verified price", d["reasons_for_missing"]["cost"])
        ids = ["syn:Synthetic/SYN-PCV-24-48-NIR", "syn:Synthetic/SYN-PCX-24-192-NIR", "C1", "S1", "A1", "C2", "R1", "H1"]
        p["prices"] = {i: {"value": 2.5, "currency": "EUR", "source": "test", "date": "2026-01-01"} for i in ids}
        self.assertEqual(next(iter(optimize(p, CAT)["designs"].values()))["metrics"]["cost"], 20.0)
        p["prices"].pop("H1")
        self.assertIsNone(next(iter(optimize(p, CAT)["designs"].values()))["metrics"]["cost"])


class NotFeasible(unittest.TestCase):
    def test_impossible_requests_are_proven(self):
        for name, text in zip(IMPOSSIBLE, ("beam radius of 13.5 mm", "the lenses alone are", "gives a magnification of")):
            r = quick(name)
            self.assertEqual((r["status"], r["calculations"]["search"], r["front"], r["recommendations"]), ("infeasible", 0, [], []))
            self.assertTrue(any(text in g["example"] for g in r["combinations"]["ruled_out_because"]), name)

    def test_diffraction_bound_by_hand(self):
        # w0 = 2.5 um at 100 mm: w = lambda z / (pi w0) = 1.064e-3 mm * 100 mm / (pi * 2.5e-3 mm) = 13.55 mm
        self.assertAlmostEqual(1.064e-3 * 100 / (math.pi * 2.5e-3), 13.55, places=2)
        p = problem("impossible_focus")
        limit(p, "focus_diameter_um")["max"] = 11.0                          # 6.2 mm on the lens is allowed (7.2 mm), so the bound must stay silent
        q = prepare(p, CAT)
        self.assertIsNone(bounds.whole_problem(Architecture(q["architectures"][0], q, CAT)))

    def test_bounds_never_exclude_a_feasible_design(self):
        n = 0
        for name in ("keplerian_expander", "relay_4f", "scan_relay"):
            p = prepare(problem(name), CAT)
            a = Architecture(p["architectures"][0], p, CAT)
            rng = random.Random(1)
            for pick in itertools.product(*(range(len(v["options"])) for v in a.choices)):
                if rng.random() > 0.35 or bounds.combination(a, a.base(pick)) is None:
                    continue
                for s in (0.0, 0.5, 1.0, rng.random()):
                    n += 1
                    try:
                        self.assertNotEqual(a.evaluate(pick, tuple(v["min"] + s * (v["max"] - v["min"]) for v in a.ranges))["state"], "feasible")
                    except Unusable:
                        pass
        self.assertGreater(n, 300)

    def test_output_beam_bound_encloses_calculated_beams(self):
        p = prepare(problem("keplerian_expander"), CAT)
        a = Architecture(p["architectures"][0], p, CAT)
        index = lambda i, f: next(k for k, o in enumerate(a.choices[i]["options"]) if o["label"] == f"SYN-PCX-24-{f}-NIR")       # noqa: E731
        for pick in ((index(0, 30), index(1, 96), 0, 1), (index(0, 48), index(1, 192), 1, 0), (index(0, 72), index(1, 144), 1, 1)):
            c = a.base(pick)["config"]
            lo, hi = bounds.output_range(a, c, bounds.pair(c))
            made = [a.evaluate(pick, (float(x),)) for x in np.linspace(1.6, 2.6, 11)]
            self.assertFalse(any("target_reachable" in q for d in made for q in d["failed"]))       # the output really is parallel
            got = [d["metrics"]["output_diameter_mm"] for d in made]
            self.assertGreaterEqual(min(got), lo - 1e-9)
            self.assertLessEqual(max(got), hi + 1e-9)
            self.assertAlmostEqual(max(got), hi, places=6)

    def test_small_budget_is_unresolved_and_says_so(self):
        p = problem("keplerian_expander")
        p["budget"] = FAST | {"evaluations": 3}
        limit(p, "aberration_rms_waves")["max"] = 0.0001                     # possible in principle, not reached
        r = optimize(p, CAT)
        self.assertEqual(r["status"], "unresolved")
        self.assertIn("limit of calculations", r["summary"])
        self.assertEqual(r["calculations"]["search"], 3)
        self.assertGreater(r["combinations"]["outcomes"]["not examined"], 0)
        self.assertTrue(r["closest"] and r["closest"][0]["failed"])

    def test_limit_after_a_success_is_incomplete(self):
        r = quick("keplerian_expander", evaluations=40)
        self.assertEqual(r["status"], "incomplete")
        self.assertIn("better designs may exist", r["summary"])

    def test_search_without_success_is_no_proof(self):
        p = problem("gaussian_focus")
        limit(p, "focus_diameter_um")["max"] = 9.0
        p["budget"] = dict(FAST)
        r = optimize(p, CAT)
        self.assertEqual(r["status"], "unresolved")
        self.assertIn("no proof", r["summary"])

    def test_missing_data_is_not_impossible(self):
        p = small()
        variable(p, "lens L2")["components"] = ["syn:Synthetic/SYN-ACH-24-192-NIR"]
        r = optimize(p, CAT)
        self.assertEqual(r["status"], "unresolved")
        self.assertIn("data are missing", r["summary"])
        self.assertEqual(set(r["combinations"]["outcomes"]), {"undetermined"})

    def test_contradiction(self):
        p = small()
        p["requirements"] += [{"metric": "envelope_length_mm", "min": 250.0}]
        r = optimize(p, CAT)
        self.assertEqual(r["status"], "infeasible")
        self.assertIn("contradict", r["combinations"]["ruled_out_because"][0]["example"])

    def test_required_yield_uses_the_confidence_bound(self):
        p = small()
        p["requirements"].append({"metric": "predicted_yield", "min": 0.9})
        p["budget"] = {"yield_designs": 6, "yield_samples": 150}
        r = optimize(p, CAT)
        self.assertEqual(r["status"], "solved")
        for d in r["designs"].values():
            self.assertGreaterEqual(d["yield"]["wilson95"][0], 0.9)
        p["requirements"][-1]["min"] = 0.999                                 # 150 samples can never show this
        r = optimize(p, CAT)
        self.assertEqual((r["status"], r["designs"]), ("unresolved", {}))
        self.assertIn("none was shown", r["summary"])


class Problems(unittest.TestCase):
    def test_stored_problems_are_valid_and_synthetic(self):
        self.assertEqual(len(problems()), 9)
        for name in problems():
            p = problem(name)
            self.assertEqual(validate(p), [])
            self.assertTrue(all(t["basis"] == "assumed_demonstration" for t in p["tolerances"]))
            self.assertNotIn("manufacturer_specification", json.dumps(p))

    def test_errors_are_named(self):
        def broken(f):
            p = small()
            f(p)
            return "; ".join(validate(p))
        cases = [(lambda p: p.update(x=1), "x: unknown entry"), (lambda p: p.update(objectives=["beauty"]), "objectives"), (lambda p: p.update(objectives=["magnification"]), "better direction"),
                 (lambda p: p.update(objectives=["predicted_yield"]), "robustness_sigma"), (lambda p: p["requirements"][0].pop("tolerance"), "target with tolerance"),
                 (lambda p: p["architectures"][0].update(config="nothing"), "no example"), (lambda p: p["architectures"][0]["variables"][-1].update(path="stack/S9/length_mm"), "no such value"),
                 (lambda p: p["architectures"][0]["variables"][-1].update(min=9e9), "min must be"), (lambda p: p["architectures"][0]["variables"][0].update(lens="L7"), "no lens 'L7'"),
                 (lambda p: p["architectures"][0]["config"]["source"].update(m2=0.5), "m2"), (lambda p: p["architectures"][0]["variables"].append({"kind": "guess"}), "kind"),
                 (lambda p: p.update(prices={"H1": {"value": 1.0, "currency": "EUR", "source": "", "date": "2026-01-01"}}), "source of the price"),
                 (lambda p: p.update(budget={"evaluations": 0}), "budget"), (lambda p: p["tolerances"][0].update(basis="guess"), "basis"),
                 (lambda p: p["architectures"][0]["variables"].append({"kind": "range", "name": "r", "path": "fit_housing/step_mm", "min": 0.1, "max": 1.0}), "only be set by a choice"),
                 (lambda p: p["requirements"][0].update(metric={}), "unknown metric"), (lambda p: p.update(name=math.nan), "must be texts"),
                 (lambda p: p["architectures"][0].update(name=math.nan), "name: must be a text"), (lambda p: p["architectures"][0]["variables"][-1].update(path=[1, 2]), "variables/"),
                 (lambda p: p["architectures"][0]["variables"][2]["options"][0].update(label=True), "label: must be a text"),
                 (lambda p: p["architectures"][0]["variables"].append({"kind": "choice", "name": "q", "lens": "L1", "query": {"classes": -1}}), "list of names"),
                 (lambda p: p["architectures"][0]["variables"].append({"kind": "choice", "name": "q", "lens": "L1", "query": {"efl_range_mm": [5, 1]}}), "rising order"),
                 (lambda p: p["architectures"][0]["variables"].append({"kind": "choice", "name": "q", "lens": "L1", "query": {"diameter_mm": math.inf}}), "positive number")]
        for f, text in cases:
            self.assertIn(text, broken(f))
        for bad in (None, [], {"schema": 1}, {**small(), "architectures": 3}, {**small(), "architectures": [None]}, {**small(), "requirements": [5]}, {**small(), "preferences": [{}]}):
            with self.assertRaises(ProblemError):
                optimize(bad, CAT)
        p = small()
        p["tolerances"].append({"parameter": "stack/S9/length_mm", "tolerance": 0.1, "distribution": "uniform", "basis": "assumed_demonstration"})
        with self.assertRaisesRegex(ProblemError, "S9"):
            optimize(p, CAT)

    def test_search_uses_no_random_numbers_and_no_foreign_optimizer(self):
        for f in Path(metrics.__file__).parent.glob("*.py"):
            text = f.read_text(encoding="utf-8")
            if f.name != "robust.py":                                       # the simulation of tolerances is the only place with random numbers
                self.assertNotIn("default_rng", text)
                self.assertNotIn("import random", text)
            self.assertNotIn("scipy", text)                                     # every search step is written out in this package

    def test_every_metric_has_a_meaning(self):
        for k, (unit, direction, optical, text) in METRICS.items():
            self.assertTrue(text and direction in (None, "low", "high", "zero") and isinstance(optical, bool), k)


class CommandLine(unittest.TestCase):
    def call(self, *a):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(a))
        return code, out.getvalue(), err.getvalue()

    def test_run_and_save(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "p.json"
            f.write_text(json.dumps(small()), encoding="utf-8")
            code, out, _ = self.call("run", str(f), "--out", str(Path(d) / "r"))
            self.assertEqual(code, 0)
            self.assertIn("Most robust design", out)
            names = {q.name for q in (Path(d) / "r").iterdir()}
            self.assertLessEqual({"problem.json", "result.json", "pareto.svg"}, names)
            self.assertEqual(self.call("run", str(f), "--out", str(Path(d) / "r"))[0], 3)         # never overwrites
            f.write_text("{}", encoding="utf-8")
            code, _, err = self.call("run", str(f))
            self.assertEqual(code, 3)
            self.assertIn("missing", err)

    def test_impossible_and_lists(self):
        self.assertEqual(self.call("run", "impossible_length")[0], 1)
        self.assertIn("relay_4f", self.call("problems")[1])
        self.assertEqual(json.loads(self.call("show", "lens_cells")[1])["name"], problem("lens_cells")["name"])
        self.assertEqual(self.call("run", "no_such_file.json")[0], 3)


if __name__ == "__main__":
    unittest.main()
