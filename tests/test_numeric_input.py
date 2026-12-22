"""Numeric input: strict tokenizer, physical validation, conflicts, provenance and unit round trips (offline).

The two FINDINGS are the reviewer's requests that the previous parser misread: a sign was dropped, and the exponent of
a number in scientific notation was read as the number.
"""
import json
import math
import random
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from opticalagent.app.registry import default_registry
from opticalagent_core.runs import InputError, execute
from opticalagent.assistant import __main__ as cli
from opticalagent.assistant import interpret
from opticalagent.assistant.extract import normalise
from opticalagent.assistant.numerics import LENGTH, SourceText, scale, tokenize
from opticalagent.assistant.provider import StaticProposalProvider
from opticalagent.assistant.spec import TASKS, Field
from opticalagent.assistant.workflow import WorkflowError
from opticalagent_core.units import UnitError, parse_quantity

EXPANDER = "Design a 10x beam expander for a 532 nm laser with a {} input beam."
RELAY = "Optimize a microscope relay for at least {} transmission while limiting pupil walk to {}."
CELL = "Design a lens cell for a {} lens."
SCOPE = "Design a three-photon microscope at {} excitation wavelength with NA {} water immersion and a {} field."
YIELD = ("Estimate assembly yield with focal length tolerance {}, beam diameter tolerance {}, galvo separation tolerance "
         "{} and {} samples.")


def stated(s, name):
    it = s.spec.items.get(name)
    return None if it is None or it.status not in ("requirement", "measured") else it.value


class Findings(unittest.TestCase):
    def test_finding_1_negative_diameter_is_rejected(self):
        s = interpret("Design a 10x beam expander for a 532 nm laser with a -3 mm input beam.")
        self.assertEqual(s.state, "infeasible_request")
        self.assertEqual(stated(s, "input_diameter_mm"), -3.0)
        self.assertNotIn("output_diameter_mm", s.spec.items)
        self.assertTrue(any("greater than zero" in p for p in s.spec.infeasible))
        self.assertIn("-3 mm", s.spec.items["input_diameter_mm"].source)
        with self.assertRaises(WorkflowError):
            s.confirm()

    def test_finding_2_scientific_notation_is_read(self):
        s = interpret("Design a 10x beam expander for a 532 nm laser with a 3e-3 m input beam.")
        self.assertEqual(s.state, "needs_confirmation")
        self.assertEqual((stated(s, "input_diameter_mm"), stated(s, "output_diameter_mm")), (3.0, 30.0))
        self.assertIn("3e-3 m", s.spec.items["input_diameter_mm"].source)
        s.confirm(s.spec.digest())
        same = interpret("Design a 10x beam expander for a 532 nm laser with a 3 mm input beam.").confirm()
        keep = ("status", "calculated", "candidates", "checks", "reasons")
        a, b = s.execute(), same.execute()
        self.assertEqual({k: a[k] for k in keep}, {k: b[k] for k in keep})   # same design as the plain spelling


class AcceptedNumbers(unittest.TestCase):
    THREE_MM = ["3 mm", "3mm", "3-mm", "+3 mm", "3.0 mm", "3.000 mm", "3e0 mm", "3E+0 mm", "3e-3 m", "3E-3 m", "0.3e1 mm",
                ".3 cm", "0.3 cm", ".003 m", "3000 um", "3000 µm", "3000 μm", "3000 ㎛", "3e3 µm", "3 x 10^-3 m",
                "3 × 10⁻³ m", "3×10^-3 m", "3·10⁻³ m", "3e\u22123 m", "3000 microns", "3000 micrometres",
                "3000 micro-meter", "3 millimeters", "3 MM", "0.003 metres", "3000000 nm", "3e6 nm", "plus 3 mm"]
    MINUS_THREE_MM = ["-3 mm", "-3mm", "\u22123 mm", "–3 mm", "‐3 mm", "－3 mm", "-3.0 mm", "-3e-3 m", "\u22123e\u22123 m",
                      "-.3 cm", "-3000 µm", "-3 × 10⁻³ m", "minus 3 mm", "negative 3 mm", "-3E0 mm"]

    def test_equivalent_spellings(self):
        for x in self.THREE_MM:
            with self.subTest(x=x):
                s = interpret(EXPANDER.format(x))
                self.assertEqual(s.state, "needs_confirmation", s.summary())
                self.assertEqual(stated(s, "input_diameter_mm"), 3.0)
                self.assertEqual(stated(s, "output_diameter_mm"), 30.0)
                self.assertEqual(s.spec.items["input_diameter_mm"].source, f"stated: '{x}'")

    def test_negative_spellings_keep_the_sign_and_are_rejected(self):
        for x in self.MINUS_THREE_MM:
            with self.subTest(x=x):
                s = interpret(EXPANDER.format(x))
                self.assertEqual(s.state, "infeasible_request", s.summary())
                self.assertEqual(stated(s, "input_diameter_mm"), -3.0)
                self.assertEqual(s.spec.items["input_diameter_mm"].source, f"stated: '{x}'")

    def test_mixed_compatible_units(self):
        s = interpret("Design a beam expander for a 1030 nm (1.03 µm) laser, 3000 µm input and 1.2 cm output.")
        self.assertEqual(s.state, "needs_confirmation", s.summary())
        self.assertEqual([stated(s, k) for k in ("wavelength_nm", "input_diameter_mm", "output_diameter_mm")],
                         [1030.0, 3.0, 12.0])
        for w in ("532 nm", "0.532 µm", "5.32e-4 mm", "5.32e-7 m", "532e-9 m"):
            with self.subTest(w=w):
                s = interpret(f"Design a beam expander for a {w} wavelength with a 3 mm input beam and a 12 mm output beam.")
                self.assertEqual((s.state, stated(s, "wavelength_nm")), ("needs_confirmation", 532.0))

    def test_normalised_text_maps_back_to_the_original(self):
        text = "Take  3 × 10⁻³ m,\n300 µm and Ø 5 mm at 20 °"
        src = SourceText(text)
        toks = [t for t in tokenize(src) if t.kind == "quantity"]
        self.assertEqual([src.original(t.start, t.end) for t in toks], ["3 × 10⁻³ m", "300 µm", "5 mm", "20 °"])
        self.assertEqual(normalise("1/e² radius, M² = 1"), "1/e2 radius, m2 = 1")


class RejectedExpressions(unittest.TestCase):
    """Nothing may be read from a malformed or ambiguous expression, and it must be reported whole."""

    BAD = ["3e mm", "3e- mm", "3e-3.5 m", "3e5e2 mm", "3e -3 m", "3 e-3 m", "3.0.5 mm", "3..5 mm", "3.mm", "--3 mm", "+-3 mm",
           "-+3 mm", "± -3 mm", "3,000 um", "3,5 mm", "1 030 um", "03 mm", "1_000 um", "0x10 mm", "1/2 inch", "½ inch",
           "2½ mm", "3+1 mm", "3 + 1 mm", "3*2 mm", "3 mm minus 1 mm", "3 times 2 mm", "3² mm", "3^2 mm", "3 mm²", "3 mm^2",
           "3 mm2", "3 mm/s", "3 m m", "3 mm mm", "3mmm", "3 x 4 mm", "3x4 mm", "3 mm x 4 mm", "3:1 mm", "- 3 mm", "– 3 mm",
           "3 ± 0.1 mm", "3±0.1 mm", "3 mm ± 0.1 mm", "± 3 mm", "3-5 mm", "3–5 mm", "3 - 5 mm", "3 mm - 5 mm", "3mm-5mm",
           "3 to 5 mm", "3 mm to 5 mm", "3 or 5 mm", "3 mm or 5 mm", "between 3 and 5 mm", "between 3 mm and 5 mm",
           "3 mm 500 um", "1e400 mm", "-1e400 mm", "1e308 m", "1e-400 mm", "nan mm", "NaN mm", "inf mm", "-inf mm", "∞ mm",
           "infinite mm", "$3 mm", "#3 mm", "beam-3 mm", "٣ mm", "3\u200b0 mm", "3 Mm", "3 M", "3 10^-3 m", "3 x 10^-3.5 m",
           "3 x 10^ m", "10**-3 m", "1" * 400 + " mm"]

    def test_no_partial_interpretation(self):
        for x in self.BAD:
            with self.subTest(x=x[:40]):
                s = interpret(EXPANDER.format(x))
                self.assertEqual(s.state, "needs_input", s.summary())
                self.assertNotIn("input_diameter_mm", s.spec.items)
                self.assertNotIn("output_diameter_mm", s.spec.items)
                self.assertEqual(stated(s, "wavelength_nm"), 532.0)
                self.assertTrue(s.spec.ambiguities)
                with self.assertRaises(WorkflowError):
                    s.confirm()

    def test_complete_original_expression_is_reported(self):
        for x in ("3e -3 m", "3–5 mm", "3 mm²", "3,000 um", "1/2 inch", "3 mm ± 0.1 mm", "1e400 mm", "3.0.5 mm", "- 3 mm"):
            with self.subTest(x=x):
                self.assertTrue(any(f"'{x}'" in a for a in interpret(EXPANDER.format(x)).spec.ambiguities))

    def test_optional_value_is_not_dropped_silently(self):
        for wall in ("3mmm", "2 to 3 mm", "3e mm", "3 mm²"):
            with self.subTest(wall=wall):
                s = interpret(f"Design a lens cell for a 25.4 mm lens with a wall of {wall}.")
                self.assertEqual(s.state, "needs_input")

    def test_ambiguous_ranges_in_every_task(self):
        for text in (RELAY.format("75-80%", "10%"), RELAY.format("75% to 80%", "10%"), RELAY.format("75%", "8 or 10%"),
                     CELL.format("25 to 26 mm"), CELL.format("25 mm to 26 mm"), CELL.format("25.4 mm - 30 mm"),
                     SCOPE.format("1650-1700 nm", "0.95", "300 um"), SCOPE.format("1700 nm", "0.9-1.0", "300 um"),
                     SCOPE.format("1700 nm", "0.95", "200 to 300 um"),
                     YIELD.format("±1-2%", "±0.2 mm", "±0.5 mm", "300"), YIELD.format("±1%", "±0.2 mm", "±0.5 mm", "100-300"),
                     "Design a beam expander for a 800 nm to 900 nm laser with a 3 mm input beam and a 12 mm output beam."):
            with self.subTest(text=text):
                self.assertEqual(interpret(text).state, "needs_input")

    def test_from_to_remains_an_input_output_statement(self):
        s = interpret("Design a beam expander for a 1030 nm laser from 3 mm to 12 mm.")
        self.assertEqual((stated(s, "input_diameter_mm"), stated(s, "output_diameter_mm")), (3.0, 12.0))

    def test_random_typing_errors_never_yield_a_different_number(self):
        """Insert one stray character into '3.25 mm'; accept only if the text still is a valid spelling of a number."""
        rng = random.Random(20261221)
        base = "3.25 mm"
        for _ in range(600):
            i, c = rng.randrange(0, 5), rng.choice("+-*/^.,:_eExX#$ 0123456789\u2212–±²")
            x = base[:i] + c + base[i:]
            with self.subTest(x=x):
                v = stated(interpret(EXPANDER.format(x)), "input_diameter_mm")
                if v is None:
                    continue
                try:
                    written = x[:-3].lstrip(",:")            # punctuation before the number belongs to the sentence
                    self.assertEqual(v, float(written.replace("\u2212", "-").replace("–", "-")))
                except ValueError:
                    self.fail(f"{x!r} was read as {v}")


class PhysicalValidation(unittest.TestCase):
    def test_negative_positive_only_quantities_in_every_task(self):
        ok = ("±1%", "±0.2 mm", "±0.5 mm", "300")
        cases = [
            ("wavelength_nm", "Design a beam expander for a -532 nm laser with a 3 mm input beam and a 12 mm output beam."),
            ("output_diameter_mm", "Design a beam expander for a 532 nm laser with a 3 mm input beam and a -12 mm output beam."),
            ("max_length_mm", "Design a beam expander for a 532 nm laser with a 3 mm input beam and a 12 mm output beam, "
                              "maximum length -200 mm."),
            ("magnification", "Design a -10x beam expander for a 532 nm laser with a 3 mm input beam."),
            ("min_transmission", RELAY.format("-75%", "10%")), ("max_walk_pct", RELAY.format("75%", "-10%")),
            ("lens_diameter_mm", CELL.format("-25.4 mm")),
            ("wall_mm", "Design a lens cell for a 25.4 mm lens with a -3 mm wall."),
            ("min_clear_aperture_mm", "Design a lens cell for a 25.4 mm lens with a clear aperture of -20 mm."),
            ("max_outer_diameter_mm", "Design a lens cell for a 25.4 mm lens with an outer diameter of -30 mm."),
            ("wavelength_nm", SCOPE.format("-1700 nm", "0.95", "300 um")),
            ("objective_NA", SCOPE.format("1700 nm", "-0.95", "300 um")),
            ("min_fov_um", SCOPE.format("1700 nm", "0.95", "-300 µm")),
            ("focal_tolerance_rel", YIELD.format("-1%", *ok[1:])), ("beam_tolerance_mm", YIELD.format(ok[0], "-0.2 mm", *ok[2:])),
            ("separation_tolerance_mm", YIELD.format(*ok[:2], "-0.5 mm", ok[3])), ("samples", YIELD.format(*ok[:3], "-300")),
        ]
        for name, text in cases:
            with self.subTest(text=text):
                s = interpret(text)
                self.assertEqual(s.state, "infeasible_request", s.summary())
                self.assertLess(stated(s, name), 0)
                self.assertTrue(any("physically invalid" in p for p in s.spec.infeasible))

    def test_every_numeric_field_rejects_wrong_sign_and_nonfinite_values(self):
        for task in TASKS.values():
            for f in task.fields:
                if f.kind not in ("number", "fraction", "integer"):
                    continue
                with self.subTest(task=task.name, field=f.name):
                    for bad in (-1, -1e-9, float("nan"), float("inf"), float("-inf"), 10 ** 400, True, "3"):
                        self.assertIsNotNone(f.check(bad), bad)
                    self.assertEqual(f.check(0) is None, f.lo == 0)
                    self.assertIsNone(f.check(f.lo))
                    self.assertIsNone(f.check(f.hi))
                    self.assertIsNotNone(f.check(math.nextafter(f.hi, math.inf) if f.kind != "integer" else f.hi + 1))

    def test_signed_quantities_are_kept_where_the_model_permits(self):
        self.assertIsNone(Field("f_mm", "mm", "number", "focal length", lo=-500, hi=500).check(-20.0))
        self.assertIsNone(Field("defocus_um", "um", "number", "defocus").check(-0.5))
        self.assertEqual(parse_quantity("-20 mm"), (-20.0, "mm"))
        self.assertEqual(parse_quantity("\u22123e-3 m"), (-0.003, "m"))
        s = interpret("Design a Galilean beam expander for a 1030 nm laser with a 3 mm input beam and a 12 mm output beam.")
        s.confirm()
        self.assertLess(s.execute()["calculated"]["f1_mm"][0], 0)       # negative first lens

    def test_core_quantity_parser_is_strict(self):
        for bad in ("3 mmm", "3e mm", "3 mm mm", "1e400 mm", "1e-400 mm", "nan mm", "3,5 mm", "٣ mm", "3 mm\n4", ""):
            with self.subTest(bad=bad), self.assertRaises(UnitError):
                parse_quantity(bad)

    def test_direct_engine_runs_reject_impossible_inputs(self):
        reg = default_registry(load_extensions=False)
        good = {"wavelength_nm": 1030, "input_diameter_mm": 3.0, "output_diameter_mm": 12.0}
        for k in good:
            for v in (-good[k], 0, float("nan"), float("inf")):
                with self.subTest(k=k, v=v), self.assertRaises(InputError):
                    execute(reg, "beam_expander", {**good, k: v})


class Magnification(unittest.TestCase):
    BOTH = "Design a {} beam expander for a 532 nm laser with a 3 mm input beam and a {} output beam."

    def test_conflict_is_reported_with_all_three_values(self):
        s = interpret(self.BOTH.format("10x", "12 mm"))
        self.assertEqual(s.state, "needs_input")
        self.assertTrue(any("10x" in q and "3 mm" in q and "12 mm" in q and "4x" in q for q in s.questions()))
        s.provide("magnification", 4)
        self.assertEqual(s.state, "needs_confirmation", s.summary())

    def test_consistent_statement_is_accepted(self):
        self.assertEqual(interpret(self.BOTH.format("10x", "30 mm")).state, "needs_confirmation")
        self.assertEqual(interpret(self.BOTH.format("10x", "3 cm")).state, "needs_confirmation")

    def test_two_magnifications_conflict(self):
        s = interpret("Design a 10x beam expander, 5x, for a 532 nm laser with a 3 mm input beam.")
        self.assertEqual(s.state, "needs_input")

    def test_output_alone_determines_the_input(self):
        s = interpret("Design a 10x beam expander for a 532 nm laser with a 30 mm output beam.")
        self.assertEqual((s.state, stated(s, "input_diameter_mm")), ("needs_confirmation", 3.0))

    def test_magnification_is_not_forgotten_when_sizes_are_provided_later(self):
        s = interpret("Design a 10x beam expander for a 532 nm laser.")
        self.assertEqual(s.state, "needs_input")
        s.provide("input_diameter_mm", "3e-3 m")
        self.assertEqual((s.state, stated(s, "output_diameter_mm")), ("needs_confirmation", 30.0))
        s.provide("input_diameter_mm", 2, "mm")
        self.assertEqual(stated(s, "output_diameter_mm"), 20.0)          # follows the corrected input
        s.provide("output_diameter_mm", 12, "mm")
        self.assertEqual(s.state, "infeasible_request")                  # 2 mm -> 12 mm is not 10x
        s.provide("magnification", 6)
        self.assertEqual(s.state, "needs_confirmation")

    def test_size_convention_applies_to_both_sizes(self):
        s = interpret(EXPANDER.format("3 mm"))
        s.edit_assumption("size_convention", "1/e2 radius")
        self.assertEqual((stated(s, "input_diameter_mm"), stated(s, "output_diameter_mm")), (6.0, 60.0))


class UserEntry(unittest.TestCase):
    """provide(), the command line and provider proposals follow the same rules as the request text."""

    def base(self):
        return interpret("Design a beam expander for a 532 nm laser with a 12 mm output beam.")

    def test_provide_accepts_strict_text(self):
        for v, u in (("3e-3 m", None), ("3e-3", "m"), (".3", "cm"), (3, "mm"), (3000, "um"), ("3000 µm", None), ("3", None)):
            with self.subTest(v=v, u=u):
                s = self.base().provide("input_diameter_mm", v, u)
                self.assertEqual((s.state, s.spec.items["input_diameter_mm"].value), ("needs_confirmation", 3.0))

    def test_provide_rejects_malformed_text(self):
        for v, u in (("3e", "mm"), ("3 mm 4", None), ("3,5", "mm"), ("abc", "mm"), ("3 mm", "um"), (3, "deg"), (True, "mm"),
                     (None, "mm"), (1e308, "m"), ("1e400", "mm")):
            with self.subTest(v=v, u=u), self.assertRaises(WorkflowError):
                self.base().provide("input_diameter_mm", v, u)

    def test_provide_negative_or_nonfinite_blocks(self):
        for v in (-3, "-3 mm", 0, float("nan"), float("inf")):
            with self.subTest(v=v):
                self.assertEqual(self.base().provide("input_diameter_mm", v, "mm").state, "infeasible_request")

    def test_command_line(self):
        text = "Design a beam expander for a 532 nm laser with a 12 mm output beam."
        for arg, rc in (("input_diameter_mm=.3cm", 0), ("input_diameter_mm=3e-3m", 0), ("input_diameter_mm=-3mm", 3),
                        ("input_diameter_mm=3e", 2), ("input_diameter_mm=3mmm", 2)):
            with self.subTest(arg=arg), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(cli.main(["design", text, "--provide", arg]), rc)

    def test_provider_cannot_replace_an_unreadable_number(self):
        p = {"task": "lens_cell", "values": {"lens_diameter_mm": {"value": 25.4, "unit": "mm", "status": "requirement"}}}
        s = interpret(CELL.format("25.4e mm"), StaticProposalProvider(p))
        self.assertEqual((s.state, s.spec.items["lens_diameter_mm"].status), ("needs_input", "assumption"))
        s = interpret(CELL.format("-25.4 mm"), StaticProposalProvider(p))
        self.assertEqual(s.spec.items["lens_diameter_mm"].status, "assumption")

    def test_chosen_task_keeps_numeric_problems(self):
        s = interpret("Design a microscope with 3e mm beam.").choose_task("relay_optimization")
        self.assertTrue(any("3e mm" in a for a in s.spec.ambiguities))
        s = interpret("Design a beam expander and a lens cell for a 25.4 mm lens, 1030 nm.").choose_task("lens_cell")
        self.assertEqual(s.state, "needs_confirmation", s.summary())
        self.assertTrue(any("1030 nm" in c for c in s.spec.conversions))


class RoundTrip(unittest.TestCase):
    def test_metric_round_trip_is_exact(self):
        rng = random.Random(7)
        metric = ["nm", "um", "mm", "cm", "m"]
        for _ in range(2000):
            v = float(f"{rng.uniform(-1000, 1000):.{rng.randrange(0, 12)}f}")
            a, b = rng.choice(metric), rng.choice(metric)
            self.assertEqual(scale(scale(v, a, b), b, a), v, (v, a, b))

    def test_inch_round_trip(self):
        self.assertEqual(scale(1, "inch", "mm"), 25.4)
        rng = random.Random(8)
        for _ in range(500):
            v, u = rng.uniform(1e-3, 1e3), rng.choice([x for x in LENGTH])
            self.assertTrue(math.isclose(scale(scale(v, "in", u), u, "in"), v, rel_tol=1e-15 * 4))

    def test_text_round_trip_in_every_length_unit(self):
        rng = random.Random(9)
        for u in LENGTH:
            for _ in range(8):
                mm = round(rng.uniform(0.02, 50), 4)
                for text in (f"{scale(mm, 'mm', u)!r} {u}", f"{scale(mm, 'mm', u):.17e} {u}"):
                    with self.subTest(text=text):
                        got = stated(interpret(EXPANDER.format(text)), "input_diameter_mm")
                        self.assertTrue(got is not None and math.isclose(got, mm, rel_tol=1e-15), (got, mm))

    def test_angle_round_trip(self):
        for deg in (0.5, 3.0, 5.0):
            text = f"Optimize a microscope relay for 75% transmission, pupil walk 10% and a scan half-angle of {{}}."
            a = stated(interpret(text.format(f"{deg} deg")), "scan_half_angle_deg")
            b = stated(interpret(text.format(f"{math.radians(deg) * 1e3!r} mrad")), "scan_half_angle_deg")
            self.assertTrue(math.isclose(a, deg) and math.isclose(b, deg, rel_tol=1e-14))

    def test_specification_json_round_trip(self):
        from opticalagent.assistant.spec import DesignSpec
        s = interpret(EXPANDER.format("3 × 10⁻³ m")).spec
        self.assertEqual(DesignSpec.from_dict(json.loads(json.dumps(s.to_dict()))).digest(), s.digest())


if __name__ == "__main__":
    unittest.main()
