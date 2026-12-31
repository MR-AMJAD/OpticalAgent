"""Practical alignment: separation of procedure and truth, the parts of the bench by hand, and the stored study."""
import ast
import contextlib
import copy
import io
import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

from opticalagent.alignment import AlignmentError, procedure, run_alignment, studies, study, validate
from opticalagent.alignment.__main__ import EXIT, main, summary
from opticalagent.alignment.bench import Bench, Port
from opticalagent.alignment.decision import FAIL, INCONCLUSIVE, PASS, classify_levels, coarsest, decide, sentence, shared
from opticalagent.alignment.engine import SWEEPS, _apply, _locate, crossing, grade, required
from opticalagent.alignment.plot import charts, curves_csv
from opticalagent.alignment.simulate import USE, Line, replayed, simulate
from opticalagent.robust import study as robust_study
from opticalagent.robust.engine import _Study, verdict
from opticalagent.robust.statistics import classify

S = study("galilean_4x_156")
Q = _Study(robust_study("galilean_4x"), None, lambda t: None, map)
D = _locate(Q, S["design"])
A = Q.run.archs[D["arch"]]
VAR = Q.s["variation"]
BASE = {"condition": "practical", "hardware": S["hardware"], "procedure": S["procedure"]}
PERFECT = {"class": "invented_demonstration", "basis": "assumed_demonstration", "axial": dict.fromkeys(S["hardware"]["axial"], 0.0), "lateral": dict.fromkeys(S["hardware"]["lateral"], 0.0),
           "coupling": dict.fromkeys(S["hardware"]["coupling"], 0.0), "observation": dict.fromkeys(S["hardware"]["observation"], 0.0) | {"readings_averaged": 1}}


def line(n=60, **change):
    return Line(A, D, VAR, BASE | change, 11, "alignment_sweep", n)


def bench(hw=None, i=0):
    return line(hardware=hw or PERFECT).bench(i)[0]


class Separation(unittest.TestCase):
    """The procedure must not know the hidden errors."""

    def test_replay_without_an_assembly(self):
        """The recorded observations alone give the same commands and the same result, also with rework and coarse adjusters."""
        for hw in (S["hardware"], grade(S["hardware"], 80)):
            q = line(25, hardware=hw)
            self.assertTrue(all(replayed(q, i) for i in range(25)))

    def test_procedure_imports_nothing_from_the_simulation(self):
        names = [n for x in ast.walk(ast.parse(Path(procedure.__file__).read_text(encoding="utf-8"))) if isinstance(x, (ast.Import, ast.ImportFrom)) for n in ([x.module] if isinstance(x, ast.ImportFrom) else [a.name for a in x.names])]
        self.assertEqual(sorted(names), ["__future__", "math"])

    def test_data_sheet_does_not_depend_on_the_assembly(self):
        a = line(5)
        b = Line(A, D, VAR, BASE, 999, "alignment_verification", 5)
        self.assertEqual(a.known, b.known)

    def test_port_offers_observations_only(self):
        self.assertEqual({n for n in dir(Port) if not n.startswith("_")}, {"move", "curvature", "pointing", "lock"})
        b = bench(S["hardware"])
        for call in (lambda p: p.move("x", 0.05), lambda p: p.curvature(), lambda p: p.pointing(), lambda p: p.lock()):
            call(b.port())
        self.assertEqual([type(r["answer"]) for r in b.log], [list, float, list, type(None)])


class ByHand(unittest.TestCase):
    def test_resolution(self):
        h = copy.deepcopy(PERFECT)
        h["lateral"]["resolution_mm"] = 0.02
        b = bench(h)
        got = [b.port().move("x", v)[0] for v in np.linspace(-0.05, 0.05, 41)]
        steps = np.unique(np.round(np.diff(got), 12))
        self.assertLessEqual(set(np.abs(steps)), {0.0, 0.02})
        self.assertLessEqual(max(abs(g - v) for g, v in zip(got, np.linspace(-0.05, 0.05, 41))), 0.01 + 1e-12)

    def test_backlash(self):
        """From below the part stands half the play behind the dial, from above half the play before it."""
        h = copy.deepcopy(PERFECT)
        h["axial"]["backlash_mm"] = 0.1
        b, p = bench(h), None
        p = b.port()
        p.move("axial", 0.5)
        up = b.pos[0]
        p.move("axial", 0.45)
        self.assertEqual(b.pos[0], up)                                         # inside the play nothing moves
        p.move("axial", 1.0)
        p.move("axial", 0.5)
        self.assertAlmostEqual(b.pos[0] - up, 0.1, 12)

    def test_coupling(self):
        h = copy.deepcopy(PERFECT)
        h["coupling"]["axial_to_lateral"] = 0.01
        b = bench(h)
        start = b.pos.copy()
        b.port().move("axial", 1.0)
        self.assertAlmostEqual(b.pos[1] - start[1], 0.01 * line(hardware=h).z["mix"][0][1, 0], 12)
        self.assertAlmostEqual(b.pos[2] - start[2], 0.01 * line(hardware=h).z["mix"][0][2, 0], 12)

    def test_stops_and_clearance(self):
        b = bench()
        self.assertTrue(b.port().move("x", 5.0)[1])
        self.assertAlmostEqual(math.hypot(*b.pos[1:]), 0.35, 12)                 # the stated travel, smaller than the room of about 0.45 mm
        self.assertAlmostEqual(b.gap, b.room - 0.35, 12)
        self.assertTrue(b.port().move("axial", 50.0)[1])
        self.assertEqual(b.pos[0], 20.0)
        wide = line(hardware=PERFECT, lateral_travel_mm=2.0).bench(0)[0]
        self.assertTrue(wide.port().move("y", 5.0)[1])
        self.assertAlmostEqual(math.hypot(*wide.pos[1:]), wide.room, 12)       # the bore stops the cell before its travel ends
        self.assertAlmostEqual(wide.gap, 0.0, 12)

    def test_repeatability_and_lock(self):
        h = copy.deepcopy(PERFECT)
        h["lateral"].update(repeatability_mm=0.004, lock_shift_mm=0.003)
        b, p, x = bench(h), None, []
        p, start = b.port(), b.pos[1]
        for i in range(1500):
            p.move("x", 0.02 * (i % 2))
            x.append(b.pos[1] - start - 0.02 * (i % 2))
        self.assertAlmostEqual(np.std(x[1:]), 0.004, delta=0.0004)
        x = []
        for _ in range(1500):
            at = b.error[1]
            p.lock()
            x.append(b.error[1] - at)
        self.assertAlmostEqual(np.std(x), 0.003, delta=0.0003)

    def test_reading(self):
        """Mean and spread of the reading: scale, constant error and noise of the mean of four."""
        b = bench(S["hardware"])
        o, t = S["hardware"]["observation"], b.truth()[1]
        x = [b.port().pointing()[0] for _ in range(3000)]
        self.assertAlmostEqual(np.mean(x), b.gain[1] * t + b.bias[1], delta=4 * 0.01 / math.sqrt(3000))
        self.assertAlmostEqual(np.std(x), o["pointing_noise_mrad"] / 2, delta=0.0006)

    def test_perfect_bench_finds_the_exact_place(self):
        """Without any error the procedure must arrive where the direct solution is, although it only sees observations."""
        r = simulate([(A, D, BASE | {"hardware": PERFECT})], VAR, 20, 11, "alignment_sweep")[0]
        self.assertLess(np.nanmax(r["use"][:, USE.index("lateral_error_mm")]), 1e-5)
        self.assertLess(np.nanmax(np.abs(r["use"][:, USE.index("curvature_per_m")])), 1e-5)

    def test_setting_error_against_the_rayleigh_distribution(self):
        """Direction limit 0.5 mrad and focal length f allow a displacement of 0.5e-3 f.  With s per axis, exp(-(0.5e-3 f / s)^2 / 2) lie outside."""
        n, s = 1500, 0.05
        r = simulate([(A, D, BASE | {"condition": "stated", "setting_scale": 3 * s / 0.02, "scale_axial": False})], VAR, n, 11, "alignment_sweep")[0]
        out = sum("output_pointing_mrad" in f for f in r["failed"]) / n
        want = math.exp(-0.5 * (0.5e-3 * 192 / s) ** 2)
        self.assertAlmostEqual(out, want, delta=4 * math.sqrt(want * (1 - want) / n))


class Decision(unittest.TestCase):
    """PASS, FAIL and INCONCLUSIVE."""

    def test_rule_and_its_edges(self):
        for lo, hi, want in ((0.95, 0.99, PASS), (0.9499999, 0.99, INCONCLUSIVE), (0.90, 0.95, INCONCLUSIVE), (0.90, 0.9499999, FAIL), (0.95, 0.95, PASS), (0.0, 1.0, INCONCLUSIVE)):
            self.assertEqual(classify(lo, hi, 0.95), want, (lo, hi))

    def test_reviewed_results(self):
        """16 simultaneous statements: 70 um is demonstrated, 80 um is not decided."""
        each = shared(0.95, 16)
        a, b = decide(9679, 10000, 0.95, each), decide(9520, 10000, 0.95, each)
        self.assertEqual([a["state"], b["state"], decide(9433, 10000, 0.95, each)["state"]], [PASS, INCONCLUSIVE, FAIL])
        self.assertEqual([round(100 * x, 2) for x in (a["lower_bound"], a["upper_bound"], b["lower_bound"], b["upper_bound"])], [96.28, 97.25, 94.59, 95.77])
        self.assertIn("do not decide", b["text"])

    def test_same_rule_as_the_robust_study(self):
        words = {PASS: "shown", FAIL: "not reached", INCONCLUSIVE: "open"}
        for k in range(9300, 9700, 7):
            a, b = decide(k, 10000, 0.95, 0.99), verdict(k, 10000, 0.95, 0.99)
            self.assertEqual((words[a["state"]], a["lower_bound"], a["upper_bound"]), (b["state"], b["lower_bound"], b["upper_bound"]), k)

    def test_levels(self):
        c = coarsest((1, 2, 3, 4, 5), (PASS, PASS, INCONCLUSIVE, FAIL, FAIL))
        self.assertEqual(c, {"coarsest_pass": 2, "inconclusive": [3], "first_fail": 4, "too_large": []})
        self.assertEqual(coarsest((1, 2, 3), (PASS, INCONCLUSIVE, PASS))["coarsest_pass"], 1)            # a gap ends the demonstrated range
        self.assertEqual(coarsest((1, 2), (FAIL, FAIL)), {"coarsest_pass": None, "inconclusive": [], "first_fail": 1, "too_large": []})
        self.assertEqual(coarsest((1, 2, 3, 4), (FAIL, INCONCLUSIVE, PASS, FAIL), False), {"coarsest_pass": 3, "inconclusive": [2], "first_fail": 1, "too_large": [4]})

    def test_verification_replaces_the_curve(self):
        rows = [{"passed": k, "samples": 2000} for k in (1997, 1886)]
        self.assertEqual(classify_levels((1, 2), rows, 0.95, 0.9996)["states"], [PASS, INCONCLUSIVE])
        c = classify_levels((1, 2), rows, 0.95, 0.9996, verified={2: decide(9433, 10000, 0.95, 0.997)})
        self.assertEqual((c["states"], c["source"]), ([PASS, FAIL], ["curve", "verification"]))
        self.assertEqual(sentence((1, 2), c, "um"), "PASS 1 um (curve); FAIL 2 um (verification)")

    def test_exit_codes(self):
        self.assertEqual(EXIT, {PASS: 0, FAIL: 1, INCONCLUSIVE: 2})


class Statements(unittest.TestCase):
    def test_required_level(self):
        rows = lambda *v: [{"lower_bound": x, "yield": x} for x in v]                                       # noqa: E731
        self.assertEqual(required("lateral_grade", (1, 2, 3, 4), rows(0.99, 0.96, 0.9, 0.97), 0.95), {"level": 2, "next_level": 3, "crossing": crossing((2, 3), (0.96, 0.9), 0.95)})
        self.assertEqual(required("lateral_travel", (1, 2, 3, 4), rows(0.5, 0.97, 0.99, 0.4), 0.95) | {"crossing": None}, {"level": 2, "next_level": 1, "crossing": None, "too_large": [4]})
        self.assertIsNone(required("lateral_grade", (1, 2), rows(0.9, 0.8), 0.95)["level"])
        self.assertAlmostEqual(crossing((10, 20), (1.0, 0.9), 0.95), 15)

    def test_centration_definitions(self):
        """The same parts with another meaning of the angle: displacement as f a, f a / 2, f (n - 1) a and 2 f a."""
        base = line(8).x["lens_centration/L2"]
        n = D["config"]["lenses"][1]["prescription"]["indices"][0]
        for name, k in (("total_deviation", 0.5), ("surface_tilt", n - 1), ("half_deviation", 2.0)):
            np.testing.assert_allclose(line(8, centration=name).x["lens_centration/L2"], k * base, rtol=1e-12)
        u = line(300, centration="uncertain").x["lens_centration/L2"] / line(300).x["lens_centration/L2"]
        self.assertTrue(0.5 <= u.min() < 0.6 and 1.8 < u.max() <= 2.0)
        lim = line(8, centration_size="at_limit")
        half = next(r["half"] for r in lim.a.rows if r["name"] == "lens_centration/L2")
        np.testing.assert_allclose(np.hypot(*lim.x["lens_centration/L2"].T), half, rtol=1e-12)

    def test_every_sweep_changes_one_thing(self):
        for name, (_, _, levels, _) in SWEEPS.items():
            self.assertNotEqual(_apply(name, levels[-1], BASE), BASE, name)
        self.assertEqual(BASE["hardware"], S["hardware"])                        # the base is not changed by a sweep

    def test_catalogue_hardware_is_refused(self):
        s = study("galilean_4x_156")
        self.assertEqual(validate(s), [])
        for k, v in (("class", "catalog"), ("basis", "manufacturer_specification")):
            t = copy.deepcopy(s)
            t["hardware"][k] = v
            self.assertIn("catalogue hardware is refused", " ".join(validate(t)))
            with self.assertRaises(AlignmentError):
                run_alignment(t)
        t = copy.deepcopy(s)
        t["hardware"]["lateral"]["backlash_mm"] = -1
        t["procedure"]["cycles"] = 0
        self.assertEqual(len(validate(t)), 2)

    def test_command_line(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), tempfile.TemporaryDirectory() as d:
            self.assertEqual(main(["studies"]), 0)
            f = Path(d) / "bad.json"
            f.write_text(json.dumps(study("galilean_4x_156") | {"study": "none"}), encoding="utf-8")
            self.assertEqual(main(["run", str(f)]), 3)
        self.assertEqual(out.getvalue().split(), studies())
        self.assertIn("study: must be one of", err.getvalue())


class CompleteRun(unittest.TestCase):
    def test_too_few_assemblies_are_inconclusive(self):
        """One assembly per point: the run ends with exit code 2 and never with PASS."""
        s = study("galilean_4x_156") | {"budget": {"seed": 1, "sweep_samples": 1, "verify_samples": 1, "selection_samples": 1}}
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), tempfile.TemporaryDirectory() as d:
            f = Path(d) / "study.json"
            f.write_text(json.dumps(s), encoding="utf-8")
            self.assertEqual(main(["run", str(f), "--out", str(Path(d) / "result")]), 2)
            r = json.loads((Path(d) / "result" / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(r["status"], INCONCLUSIVE)
        self.assertNotIn(PASS, {v["decision"]["state"] for v in r["verified"].values()} | {x for s in r["sweeps"].values() for x in s["classification"]["states"]})
        self.assertIn("no simulated level has PASS; INCONCLUSIVE 1 um (verification); INCONCLUSIVE 2, 5, 10", out.getvalue())


class Stored(unittest.TestCase):
    """The stored study: a sample calculated again, and the statements that the documentation makes."""

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(__file__).resolve().parents[1] / "examples" / "alignment"
        cls.r = json.loads((cls.dir / "galilean_4x_156.json").read_text(encoding="utf-8"))

    def test_again(self):
        """The first 60 assemblies of three verified conditions, bit by bit."""
        n = self.r["verified"]["practical alignment"]["samples"]
        for name, point in (("practical alignment", BASE | {"check_path": True}), ("ideal compensation", BASE | {"condition": "ideal"}), ("nothing adjusted", BASE | {"condition": "none"})):
            bits = np.unpackbits(np.frombuffer(bytes.fromhex(self.r["pass_bits"][name]), np.uint8))[:n]
            self.assertEqual(int(bits.sum()), self.r["verified"][name]["passed"])
            got = simulate([(A, D, point)], VAR, 60, self.r["seeds"]["seed"], "alignment_verification")[0]["ok"]
            np.testing.assert_array_equal(got, bits[:60].astype(bool), name)

    def test_statements(self):
        r = self.r
        self.assertEqual(r["hardware_class"], "invented_demonstration")
        self.assertEqual(r["status"], PASS)
        for v in r["verified"].values():
            self.assertEqual(v["decision"]["state"], classify(v["lower_bound"], v["upper_bound"], r["required_yield"]))
        for s in r["sweeps"].values():
            c = s["classification"]
            self.assertEqual(c["states"], [classify(*b, r["required_yield"]) for b in c["bounds"]])
        c = r["sweeps"]["lateral_grade"]["classification"]
        self.assertEqual((c["coarsest_pass"], c["inconclusive"], c["first_fail"]), (70, [80], 100))
        self.assertIn("never given to the procedure", r["trace"]["note"])

    def test_command_line_text(self):
        """80 um was once reported as failing, although its interval contains 95 %."""
        t = summary(self.r)
        self.assertEqual((self.dir / "galilean_4x_156.txt").read_text(encoding="utf-8"), t + "\n")
        line = next(x for x in t.splitlines() if x.strip().startswith("Lateral adjuster grade  ") and "FAIL" in x)
        self.assertTrue(line.endswith("PASS 70 um (verification); INCONCLUSIVE 80 um (verification); FAIL 100 um (curve)"), line)
        self.assertIn("no physical validation", t)
        for word in ("fails at", "not reached", " open", " shown"):
            self.assertNotIn(word, t)

    def test_documentation_states(self):
        """Every state in the tables of ALIGNMENT.md is the one of the stored study."""
        f = self.dir.parents[1] / "docs" / "ALIGNMENT.md"
        rows = [[c.strip(" *") for c in x.strip().strip("|").split("|")] for x in f.read_text(encoding="utf-8").splitlines() if x.startswith("|")]
        text = lambda v: f"{100 * v['lower_bound']:.2f} to {100 * v['upper_bound']:.2f} %"                    # noqa: E731
        want = sorted((text(v), v["decision"]["state"]) for v in self.r["verified"].values())
        self.assertEqual(sorted((q[2], q[3]) for q in rows if len(q) == 4 and " to " in q[2] and q[3] in (PASS, FAIL, INCONCLUSIVE)), want)
        for x in self.r["pointing_limits"]:
            c, q = x["classification"], next(q for q in rows if len(q) == 5 and q[0].startswith(f"{x['pointing_limit_mrad']:g} mrad"))
            name = lambda v: "" if v is None else f"{v:g} um"                                                 # noqa: E731
            self.assertEqual(q[1:4], [name(c["coarsest_pass"]) or "none", ", ".join(map(name, c["inconclusive"])), name(c["first_fail"])])

    def test_charts_and_table(self):
        for name, text in charts(self.r).items():
            self.assertEqual((self.dir / f"galilean_4x_156_{name}").read_text(encoding="utf-8"), text, name)
        self.assertEqual((self.dir / "galilean_4x_156_curves.csv").read_text(encoding="utf-8"), curves_csv(self.r))


class Stage(unittest.TestCase):
    def test_bench_leaves_the_design_alone(self):
        before = json.dumps(D["config"], sort_keys=True)
        q = line(3)
        for i in range(3):
            q.one(i)
        self.assertEqual(json.dumps(D["config"], sort_keys=True), before)
        self.assertIsInstance(q.bench(0)[0], Bench)


if __name__ == "__main__":
    unittest.main()
