import contextlib
import copy
import io
import json
import math
import random
import tempfile
import unittest
from pathlib import Path

from opticalagent import components as oc
from opticalagent import selection as sel
from opticalagent.components import catalog, schema
from opticalagent.selection import __main__ as cli
from opticalagent.selection import engine, verify

ROOT = Path(__file__).resolve().parents[1]
ID = "syn:Synthetic/SYN-"
CAT = oc.synthetic()
TEXT = "Design a 4x beam expander at 1064 nm with a 2 mm input beam, minimum clipping, and a maximum optical length of 300 mm."
BASE = {"wavelength_nm": 1064.0, "magnification": 4.0, "input_diameter_mm": 2.0}
G4, K4 = (ID + "PCV-24-48-NIR", ID + "PCX-24-192-NIR"), (ID + "PCX-24-48-NIR", ID + "PCX-24-192-NIR")


def req(**k):
    return sel.make_request(**{**BASE, **k})


def pair(ids, r=None, cat=CAT, change=()):
    a, b = (copy.deepcopy(cat.get(i)) for i in ids)
    for lens, field, v in change:
        (a, b)[lens]["fields"][field] = {"value": v, "status": "synthetic" if v is not None else "unknown"}
    r = r or req()
    return a, b, sel.evaluate_pair(a, b, r, [c for c in map(cat.get, cat.files[0]["ids"]) if c["kind"] == "mounting_tube"]), r


def states(e):
    return {k["check"]: k["state"] for k in e["checks"]}


def changed_catalog(edit, cls="synthetic", files=1):
    """The synthetic catalogue with edited records, as an in-memory file."""
    data = copy.deepcopy(oc.load_file(catalog.SYNTHETIC_FILE))
    edit(data["components"])
    return oc.Catalog([data])


class Reading(unittest.TestCase):
    def test_request_of_the_brief(self):
        r = sel.read_request(TEXT)
        self.assertEqual(r["questions"], [])
        self.assertEqual(r["values"], {**BASE, "max_length_mm": 300.0, "objective": "clipping"})
        self.assertTrue(any("1/e^2" in a for a in r["assumptions"]))

    def test_other_wordings(self):
        for text, want in (("Expand a 2 mm beam to 8 mm at 1064 nm", BASE), ("Expand the beam from 2 mm to 8 mm at 1064 nm", BASE),
                           ("beam expander, magnification 4, wavelength 1.064 um, input beam radius 1 mm", BASE),
                           ("4 times beam expander at 1064 nm, input beam diameter 0.2 cm, Galilean", {**BASE, "configuration": "galilean"}),
                           ("4x Keplerian or Galilean expander at 1064 nm, 2 mm input beam", {**BASE, "configuration": "any"}),
                           ("4x expander at 1064 nm, 2 mm beam, no internal focus, clipping below 0.5 %", {**BASE, "configuration": "galilean", "max_clipping": 0.005}),
                           ("4x expander at 1064 nm, 2 mm beam, 150fs pulses, 10 nJ, M2 = 1.2", {**BASE, "pulse_duration_fs": 150.0, "pulse_energy_uj": 0.01, "m2": 1.2}),
                           ("4x expander at 1064 nm, 2 mm beam, magnification within 2 %, as compact as possible", {**BASE, "magnification_tolerance": 0.02, "objective": "length"})):
            r = sel.read_request(text)
            self.assertEqual(r["questions"], [], text)
            self.assertEqual({k: round(v, 12) if isinstance(v, float) else v for k, v in r["values"].items()}, want, text)

    def test_nothing_is_guessed(self):
        for text, part in (("4x beam expander at 1064 nm", "input beam diameter"), ("beam expander for a 2 mm beam at 1064 nm", "magnification"),
                           ("4x expander, 2 mm beam", "wavelength"), ("4x expander at 1064 nm or 1030 nm, 2 mm beam", "was not read"),
                           ("4x expander at 1064 nm with a 2-3 mm beam", "was not read"), ("4x expander at 1064 nm, 2 mm input beam, 5 mm output beam", "which one applies"),
                           ("4x or 5x expander at 1064 nm, 2 mm beam", "was not read"), ("4x expander at 1064 nm, 2 mm beam, 7", "unit may be missing"),
                           ("4x expander at 1064 nm, 2 mm FWHM beam", "1/e^2"), ("4x expander at 1064 nm, 2 mm beam, not Keplerian", "should the configuration"),
                           ("4x Keplerian expander at 1064 nm, 2 mm beam, no internal focus", "always has"), ("4x expander at 1064 nm, 2 mm beam, 25 mm optics", "not supported"),
                           ("4x expander at 1064 nm, 2 mm beam, 3 %", "what does '3 %'"), ("4x expander at 1064 nm, 2 mm beam, 12 mm", "what does '12 mm'")):
            q = sel.read_request(text)["questions"]
            self.assertTrue(any(part in x for x in q), (text, q))

    def test_limits_of_the_method_are_named(self):
        n = " ".join(sel.read_request("4x diffraction-limited achromatic expander for a femtosecond laser at 1064 nm, 2 mm beam")["notes"])
        for part in ("short pulses is not assessed", "diffraction-limited performance are not", "colour correction"):
            self.assertIn(part, n)

    def test_checked_values(self):
        for k, v in (("magnification", 0.5), ("magnification", 1), ("wavelength_nm", 50), ("input_diameter_mm", -2), ("input_diameter_mm", "2"), ("m2", 0.9),
                     ("max_clipping", 1.0), ("max_length_mm", 0), ("configuration", "folded"), ("objective", "best"), ("classes", ["commercial"]), ("classes", []),
                     ("classes", ["synthetic", "user_entered"]), ("allow_uncoated", 1), ("wavelength_nm", math.nan), ("wavelength_nm", True), ("colour", "red")):
            with self.assertRaises(sel.RequestError, msg=(k, v)):
                req(**{k: v})
        with self.assertRaises(sel.RequestError) as c:
            sel.make_request()
        self.assertEqual(len(c.exception.problems), 3)
        self.assertEqual(len(req()["assumptions"]), 4)
        self.assertEqual(len(req(m2=1.0, max_clipping=1e-3)["assumptions"]), 2)


class Physics(unittest.TestCase):
    def test_signs(self):
        for ids, m, conf in ((G4, 4.0, "galilean"), (K4, -4.0, "keplerian")):
            _, _, e, _ = pair(ids)
            self.assertAlmostEqual(e["magnification"], m)
            self.assertEqual((e["configuration"], e["status"]), (conf, "accepted"))
            self.assertEqual(e["beam"]["internal_focus"] is None, conf == "galilean")

    def test_gaussian_beam_against_closed_forms(self):
        _, _, e, _ = pair(K4)
        lam, w0 = 1064e-6, 1.0
        f = e["beam"]["internal_focus"]
        zr, f1 = math.pi * w0 ** 2 / lam, 48.0
        self.assertAlmostEqual(f["diameter_um"], 2e3 * w0 * f1 / math.hypot(f1, zr), places=6)          # waist at the lens
        self.assertAlmostEqual(e["beam"]["output_diameter_mm"], 8.0, delta=0.01)
        self.assertAlmostEqual(e["beam"]["output_half_divergence_mrad"], 1e3 * lam / (math.pi * 4.0), delta=1e-4)
        d = {p["z_mm"]: p["diameter_mm"] for p in e["beam"]["profile"]}
        self.assertAlmostEqual(min(d.values()), f["diameter_um"] / 1e3, places=9)
        self.assertEqual(list(d), sorted(d))

    def test_clipping(self):
        _, _, e, _ = pair(G4)
        w = [x["beam_diameter_mm"] / 2 for x in e["clipping"]["lenses"]]
        self.assertAlmostEqual(w[1], 4.0, delta=0.01)
        self.assertAlmostEqual(e["clipping"]["sum"], sum(math.exp(-2 * (10.8 / x) ** 2) for x in w), places=15)
        _, _, e, _ = pair(G4, change=[(1, "clear_aperture_mm", 10.0)])
        self.assertEqual((states(e)["clipping"], e["status"]), ("fail", "rejected"))
        self.assertAlmostEqual(e["clipping"]["sum"], math.exp(-2 * 1.25 ** 2), delta=1e-4)
        a, b, _, r = pair(G4)
        b["fields"]["clear_aperture_mm"]["bound"] = "at_least"
        self.assertIn("at most", next(k["text"] for k in sel.evaluate_pair(a, b, r)["checks"] if k["check"] == "clipping"))

    def test_unknown_is_never_a_pass(self):
        for field, check in (("clear_aperture_mm", "clipping"), ("bfl_mm", "geometry"), ("center_thickness_mm", "geometry"), ("coating_type", "coating_lens_2")):
            change = [(1, field, None)] + ([(1, "coating_range_nm", None)] if field == "coating_type" else []) + ([(1, "design_wavelengths_nm", None)] if field == "bfl_mm" else [])
            _, _, e, _ = pair(G4, change=change)
            self.assertEqual((states(e)[check], e["status"]), ("unknown", "conditional"), field)
            self.assertIn(field, [m["field"] for m in e["missing"] if m["lens"] == 2])
        _, _, e, _ = pair(G4, change=[(0, "clear_aperture_mm", 1.0), (1, "clear_aperture_mm", None)])
        self.assertEqual(states(e)["clipping"], "fail")                            # one known lens is enough to fail
        self.assertIsNone(e["clipping"]["sum"])

    def test_focal_length_away_from_the_design_wavelength(self):
        a = (ID + "ACH-24-48-NIR", ID + "ACH-24-192-NIR")
        self.assertEqual(states(pair(a)[2])["focal_length_lens_1"], "pass")
        e = pair(a, req(wavelength_nm=960.0))[2]
        self.assertEqual((states(e)["coating_lens_1"], states(e)["focal_length_lens_1"], e["status"]), ("pass", "unknown", "conditional"))
        self.assertEqual(states(pair(G4, req(wavelength_nm=960.0))[2])["focal_length_lens_1"], "pass")       # recalculated from the glass

    def test_coating(self):
        for part, want in (("VIS", "fail"), ("BARE", "fail"), ("L1064", "pass")):
            self.assertEqual(states(pair((G4[0], ID + "PCX-24-192-" + part))[2])["coating_lens_2"], want)
        self.assertEqual(states(pair((G4[0], ID + "PCX-24-192-BARE"), req(allow_uncoated=True))[2])["coating_lens_2"], "pass")
        self.assertEqual(states(pair((G4[0], ID + "PCX-24-192-VIS"), req(allow_uncoated=True))[2])["coating_lens_2"], "fail")

    def test_tolerances_only_when_stated(self):
        t = pair(G4)[2]["tolerances"]
        self.assertAlmostEqual(t["magnification_range"][1], 4 * 1.01 / 0.99)
        self.assertAlmostEqual(t["spacing_adjustment_mm"], 2.4)
        self.assertEqual(pair(G4, change=[(0, "efl_tolerance_rel", None)])[2]["tolerances"], {"known": False, "magnification_range": None, "spacing_adjustment_mm": None})

    def test_short_pulses_are_never_approved(self):
        r = req(pulse_duration_fs=100.0, pulse_energy_uj=1.0)
        e = pair(G4, r)[2]
        self.assertFalse(e["pulse"]["assessed"])
        self.assertIn("missing for", e["pulse"]["note"])
        self.assertIsNone(e["pulse"]["stretched_duration_fs"])
        e = pair(G4, r, change=[(0, "gdd_fs2", 60.0), (1, "gdd_fs2", 90.0)])[2]
        self.assertAlmostEqual(e["pulse"]["stretched_duration_fs"], 100 * math.sqrt(1 + (4 * math.log(2) * 150 / 1e4) ** 2))
        self.assertFalse(e["pulse"]["assessed"])

    def test_damage_is_compared_only_under_similar_conditions(self):
        d = {"fluence_j_cm2": 5.0, "wavelength_nm": 1064.0, "pulse_ns": 10.0, "rate_hz": 10.0}
        ns = {"pulse_duration_fs": 1e7, "pulse_energy_uj": 1e6}
        e = pair(G4, req(**ns), change=[(0, "damage_threshold", d), (1, "damage_threshold", d)])[2]
        self.assertTrue(all(x["comparable"] for x in e["damage"]))
        self.assertAlmostEqual(e["damage"][0]["peak_fluence_j_cm2"], 2 / (math.pi * (e["beam"]["diameter_at_lens_1_mm"] / 20) ** 2))
        self.assertEqual(states(e)["damage"], "fail")                              # 1 J in 2 mm
        for other in ({**ns, "pulse_duration_fs": 100.0}, {**ns, "wavelength_nm": 1100.0}, {"pulse_energy_uj": 1e6}):
            e = pair(G4, req(**other), change=[(0, "damage_threshold", d)])[2]
            self.assertFalse(e["damage"][0]["comparable"])
            self.assertIn("not comparable", e["damage"][0]["note"])
            self.assertNotIn("damage", states(e))

    def test_tubes(self):
        n = pair(G4)[2]["mounting"]
        self.assertEqual([x["id"] for x in n["compatible"]], [ID + "TUBE-24-260"])
        self.assertIn("thread is 60 mm deep", " ".join(next(x for x in n["incompatible"] if x["id"] == ID + "TUBE-24-60")["reasons"]))
        wide = (G4[0], ID + "PCX-36-192-NIR")
        self.assertEqual(states(pair(wide, req(require_tube=True))[2])["mounting"], "fail")
        self.assertNotIn("mounting", states(pair(wide)[2]))

    def test_short_rayleigh_range_is_pointed_out(self):
        e = pair(K4, req(input_diameter_mm=0.1))[2]
        self.assertTrue(any("Rayleigh range" in c for c in e["cautions"]))


class Independent(unittest.TestCase):
    def test_every_pair_agrees(self):
        """All pairs that can be laid out, at several wavelengths and beam sizes."""
        lenses = [c for c in map(CAT.get, CAT.files[0]["ids"]) if c["kind"] in schema.LENSES and oc.value(c, "clear_aperture_mm")]
        n = {"verified": 0, "partial": 0}
        for lam, d, m2 in ((1064.0, 2.0, 1.0), (980.0, 0.6, 1.0), (1200.0, 5.0, 1.3)):
            r = req(wavelength_nm=lam, input_diameter_mm=d, m2=m2)
            for a in lenses:
                for b in lenses:
                    e = sel.evaluate_pair(a, b, r)
                    if e["beam"]:
                        v = sel.verify_pair(a, b, e, r)
                        self.assertIn(v["verdict"], n, (e["id"], lam, d, [x for x in v["comparisons"] if not x["ok"]]))
                        n[v["verdict"]] += 1
        self.assertGreater(n["verified"], 300)
        self.assertGreater(n["partial"], 100)

    def test_errors_are_found(self):
        a, b, e, r = pair(G4)
        self.assertEqual(sel.verify_pair(a, b, e, r)["verdict"], "verified")
        for edit in (lambda x: x.update(magnification=-x["magnification"]), lambda x: x.update(magnification=4.1), lambda x: x.update(air_gap_mm=x["air_gap_mm"] + 5),
                     lambda x: x["beam"].update(output_diameter_mm=8.2), lambda x: x["clipping"].update(sum=1e-3), lambda x: x["clipping"].update(sum=1e-9)):
            bad = copy.deepcopy(e)
            edit(bad)
            self.assertEqual(sel.verify_pair(a, b, bad, r)["verdict"], "failed")
        a["fields"]["radii_mm"]["value"][0] *= 1.05                                 # radius that contradicts the stated focal length
        self.assertEqual(sel.verify_pair(a, b, sel.evaluate_pair(a, b, r), r)["verdict"], "failed")

    def test_rounded_radii_are_not_an_error(self):
        """Catalogues round radii to 0.1 mm; that must not reject a pair."""
        for i in ("PCX-24-30-NIR", "PCX-24-48-NIR", "PCV-24-30-NIR", "PCV-24-48-NIR"):
            for shift in (-0.05, 0.05):
                a, b = copy.deepcopy(CAT.get(ID + i)), copy.deepcopy(CAT.get(ID + "PCX-24-72-NIR"))
                a["fields"]["radii_mm"]["value"][0] += shift
                b["fields"]["radii_mm"]["value"][0] += shift
                self.assertEqual(sel.verify_pair(a, b, sel.evaluate_pair(a, b, req()), req())["verdict"], "verified", (i, shift))

    def test_does_not_use_the_engine(self):
        src = Path(verify.__file__).read_text(encoding="utf-8")
        for name in ("evaluate import", "gaussian", "lens_pair", "focal_length_at"):
            self.assertNotIn(name, src)

    def test_aberration_grows_with_the_third_power(self):
        v = [sel.verify_pair(*(p := pair(K4, req(input_diameter_mm=d)))[:3], p[3])["real_rays"]["aberration_angle_mrad"] for d in (2.0, 4.0)]
        self.assertAlmostEqual(v[1] / v[0], 8.0, delta=0.2)

    def test_monte_carlo_clipping(self):
        """Random rays of a Gaussian beam, stopped at both apertures: the loss lies between half the reported sum and the sum."""
        a, b, e, r = pair(G4, req(max_clipping=0.5), change=[(0, "clear_aperture_mm", 3.4), (1, "clear_aperture_mm", 12.0)])
        rng, lost, n = random.Random(1), 0, 200000
        g = [x["beam_diameter_mm"] / 2.0 for x in e["clipping"]["lenses"]]
        for _ in range(n):
            h = math.sqrt(-math.log(1 - rng.random()) / 2)                          # in units of the 1/e^2 radius
            lost += h * g[0] > 1.7 or h * g[1] > 6.0
        s = 4 * math.sqrt(lost) / n
        self.assertLessEqual(lost / n, e["clipping"]["sum"] + s)
        self.assertGreaterEqual(lost / n, e["clipping"]["sum"] / 2 - s)


class Selecting(unittest.TestCase):
    def setUp(self):
        self.r = sel.make_request(**sel.read_request(TEXT)["values"])

    def test_brief(self):
        x = sel.select(CAT, self.r)
        self.assertEqual((x["outcome"], x["classes"]), ("recommended", ["synthetic"]))
        self.assertIn("nothing here can be bought", x["class_note"])
        self.assertFalse(x["contains_local_only_data"])
        self.assertTrue(all(v for v in x["best_of_each_configuration"].values()))
        for e in x["accepted"]:
            self.assertLessEqual(e["length_mm"], 300)
            self.assertLessEqual(abs(abs(e["magnification"]) - 4), 0.2)
            self.assertLess(e["clipping"]["sum"], 1e-3)
            self.assertIn(e["verification"]["verdict"], ("verified", "partial"))
        self.assertEqual([e["rank"] for e in x["accepted"]], list(range(1, len(x["accepted"]) + 1)))
        self.assertEqual({e["catalogue_pair"] for e in x["accepted"]} - {None}, {ID + "PAIR-" + n for n in ("K4", "G4", "A4")})
        c = x["counts"]
        self.assertEqual(c["pairs"], c["outside_magnification"] + c["accepted"] + c["conditional"] + c["rejected"])
        self.assertEqual(c["lenses_rejected"], len(x["rejected_lenses"]))
        self.assertTrue(all(t["reasons"] for k in ("rejected", "rejected_lenses", "nearest_other_magnifications") for t in x[k]))

    def test_rejections_are_explained(self):
        x = sel.select(CAT, req(max_length_mm=200.0, require_tube=True))
        self.assertEqual({e["configuration"] for e in x["accepted"]}, {"galilean"})
        why = {y["id"]: " ".join(y["reasons"]) for y in x["rejected"]}
        self.assertIn("at most 200 mm", why[" + ".join(K4)])
        self.assertEqual(x["rejected_by_check"]["length"], sum("at most 200 mm" in w for w in why.values()))
        x = sel.select(CAT, req(max_length_mm=50.0))
        self.assertEqual((x["outcome"], x["recommendation"]), ("none", None))
        self.assertIn("does not show that none exists", x["outcome_text"])
        x = sel.select(CAT, req(max_length_mm=50.0), keep_rejected=2)
        self.assertEqual((len(x["rejected"]), x["rejected_not_listed"]), (2, x["counts"]["rejected"] - 2))

    def test_objectives(self):
        get = lambda o, f: [f(e) for e in sel.select(CAT, req(magnification=3.6, magnification_tolerance=0.2, objective=o))["accepted"]]     # noqa: E731
        for o, f in (("length", lambda e: round(e["length_mm"], 6)), ("magnification", lambda e: round(abs(e["magnification_error"]), 9)), ("balanced", lambda e: e["score"]["total"])):
            v = get(o, f)
            self.assertGreater(len(v), 5)
            self.assertEqual(v, sorted(v), o)
        for e in sel.select(CAT, req())["accepted"]:
            self.assertAlmostEqual(e["score"]["total"], sum(e["score"]["penalties"].values()), places=6)

    def test_missing_data_never_wins(self):
        def drop(cs):
            for c in cs:
                if c["part_number"] == "SYN-PCX-24-192-NIR":
                    c["fields"]["clear_aperture_mm"] = {"value": None, "status": "unknown"}
        x = sel.select(changed_catalog(drop), self.r)
        self.assertTrue(x["conditional"] and x["accepted"])
        self.assertNotIn("PCX-24-192-NIR", x["recommendation"]["id"])
        self.assertIn("not confirmed", " ".join(x["conditional"][0]["compared_with_best"]["worse"]))

        def drop_all(cs):
            for c in cs:
                if c["kind"] in schema.LENSES:
                    c["fields"]["clear_aperture_mm"] = {"value": None, "status": "unknown"}
        x = sel.select(changed_catalog(drop_all), self.r)
        self.assertEqual((x["outcome"], x["recommendation"]), ("conditional_only", None))

    def test_contradictory_record_is_dropped(self):
        def spoil(cs):
            for c in cs:
                if c["part_number"] == "SYN-PCV-24-48-NIR":
                    c["fields"]["radii_mm"]["value"][0] *= 1.05
        x = sel.select(changed_catalog(spoil), self.r)
        self.assertTrue(any("independent calculation disagrees" in " ".join(y["reasons"]) for y in x["rejected"]))
        self.assertTrue(all(G4[0] != e["lens_1"] for e in x["accepted"]))

    def test_order_does_not_matter(self):
        first = sel.select(CAT, self.r)
        for seed in range(3):
            x = sel.select(changed_catalog(random.Random(seed).shuffle), {**self.r, "values": dict(reversed(self.r["values"].items()))})
            self.assertEqual(x["result_sha256"], first["result_sha256"])

    def test_real_and_synthetic_parts_are_not_compared(self):
        def user(c):
            u = copy.deepcopy(c)
            u.update(record_class="user_entered", manufacturer="Example Workshop", part_number=c["part_number"].replace("SYN-", "EW-"),
                     provenance={"confidence": "user_statement", "sources": {}})
            for f in u["fields"].values():
                f["status"] = "user" if f["status"] == "synthetic" else f["status"]
            return u
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "mine.json"
            catalog.save_file(p, "mine", "user_entered", [user(CAT.get(i)) for i in G4], {"status": "unknown", "basis": "test"})
            both = oc.Catalog.load([p])
        x = sel.select(both, self.r)
        self.assertEqual((x["classes"], [e["id"][:4] for e in x["accepted"]]), (["user_entered"], ["usr:"]))
        self.assertIn("not checked", x["class_note"])
        self.assertTrue(x["contains_local_only_data"])
        self.assertIn("Do not pass it on", sel.to_text(x))
        self.assertEqual(sel.select(both, req(classes=["synthetic"]))["classes"], ["synthetic"])
        self.assertFalse(sel.bill_of_materials(x, both)[0]["may_redistribute"])
        self.assertEqual(sel.select(both, req(manufacturer="Nobody"))["outcome"], "none")

    def test_bill_of_materials(self):
        x = sel.select(CAT, self.r)
        rows = sel.bill_of_materials(x, CAT, " + ".join(G4), ID + "TUBE-24-260")
        self.assertEqual([r["role"] for r in rows], ["input lens", "output lens", "tube"])
        self.assertTrue(all(r["class"] == "Synthetic demonstration component" and r["sources"] == [] for r in rows))
        for bad in (("nothing", None), (" + ".join(G4), ID + "TUBE-24-60")):
            with self.assertRaises(ValueError):
                sel.bill_of_materials(x, CAT, *bad)

    def test_wording(self):
        t = sel.to_text(sel.select(CAT, self.r)).lower()
        self.assertIn("suitability for short pulses is not assessed", t)
        for claim in ("suitable for", "femtosecond", "is diffraction-limited", "optimal", "guarantee"):
            self.assertNotIn(claim, t)

    def test_weights(self):
        for bad in ({"lenght": 1}, {"length": -1}, {"length": float("nan")}, {"length": True}, {"length": "2"}, {"length": 101}, dict.fromkeys(sel.CRITERIA, 0), [1, 2], "length"):
            with self.assertRaises(sel.RequestError, msg=bad) as c:
                req(weights=bad)
            self.assertIn("weights", str(c.exception))
        base = sel.select(CAT, req())
        self.assertTrue(base["ranking"]["equal_weights"])
        self.assertEqual(base["result_sha256"], sel.select(CAT, req(weights={"length": 1}))["result_sha256"])       # the default, written out
        ids = lambda x: [e["id"] for e in x["accepted"]]                                                            # noqa: E731
        self.assertEqual(ids(base), ids(sel.select(CAT, req(weights=dict.fromkeys(sel.CRITERIA, 7)))))              # only ratios matter
        x = sel.select(CAT, req(weights={"length": 3, "evidence": 0}))
        self.assertFalse(x["ranking"]["equal_weights"])
        for e in x["accepted"]:
            s = e["score"]
            self.assertEqual(set(s["penalties"]), set(sel.CRITERIA))
            self.assertAlmostEqual(s["total"], 3 * s["penalties"]["length"] + sum(s["penalties"][k] for k in ("magnification", "clipping", "aberration")), places=6)
            self.assertAlmostEqual(s["basis"]["length"]["value"] / s["basis"]["length"]["limit"], s["penalties"]["length"], places=6)
        only = sel.select(CAT, req(weights={**dict.fromkeys(sel.CRITERIA, 0), "length": 1}))["accepted"]
        self.assertEqual([e["length_mm"] for e in only], sorted(e["length_mm"] for e in only))
        self.assertEqual({e["id"] for e in only}, set(ids(base)))                                                    # weights order pairs, they never admit or reject one

    def test_no_claim_of_lowest_clipping_below_the_threshold(self):
        x = sel.select(CAT, self.r)
        eq, best = x["ranking"]["clipping_equivalence"], x["accepted"][0]
        self.assertEqual(eq["threshold"], 1e-6)
        self.assertEqual(eq["pairs_below"], sum(e["clipping"]["sum"] < 1e-6 for e in x["accepted"]))
        self.assertEqual(eq["lowest_calculated"]["loss"], min(e["clipping"]["sum"] for e in x["accepted"]))
        self.assertLess(eq["lowest_calculated"]["loss"], best["clipping"]["sum"])                                    # another pair does clip less
        self.assertIn("not claimed to have the lowest loss", x["recommendation"]["why"])
        self.assertIn(f"for {eq['lowest_calculated']['id']}", sel.to_text(x))
        for e in x["accepted"]:
            if e["clipping"]["sum"] < 1e-6:
                self.assertEqual(e["score"]["penalties"]["clipping"], 0)
        wide = sel.select(CAT, req(input_diameter_mm=4.5, max_clipping=0.1, objective="clipping", classes=["synthetic"]))
        loss = [e["clipping"]["sum"] for e in wide["accepted"]]
        self.assertGreater(min(loss), 1e-6)
        self.assertEqual(loss[0], min(loss))
        self.assertIn("lowest calculated clipping loss", wide["recommendation"]["why"])


class CommandLine(unittest.TestCase):
    def run_cli(self, *args):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            code = cli.main(list(args))
        return code, o.getvalue(), e.getvalue()

    def test_stored_example(self):
        f = ROOT / "examples" / "selection" / "beam_expander_4x_report.txt"
        code, out, _ = self.run_cli((f.parent / "beam_expander_4x_request.txt").read_text(encoding="utf-8").strip())
        self.assertEqual((code, out), (0, f.read_text(encoding="utf-8")))

    def test_exit_codes(self):
        self.assertEqual(self.run_cli("4x expander at 1064 nm")[0], 3)
        self.assertIn("question: Which input beam", self.run_cli("4x expander at 1064 nm")[2])
        self.assertEqual(self.run_cli("4x expander at 1064 nm", "--set", "input_diameter_mm=2")[0], 0)
        self.assertEqual(self.run_cli("4x expander at 1064 nm, 2 mm beam", "--set", "max_length_mm=20")[0], 1)
        self.assertEqual(self.run_cli("--set", "wavelength_nm=1064")[0], 2)
        self.assertEqual(self.run_cli(TEXT, "--set", "nonsense")[0], 2)
        self.assertEqual(self.run_cli(TEXT, "--catalog", "missing.json")[0], 2)

    def test_weights(self):
        code, out, _ = self.run_cli(TEXT, "--weights", "length=2", "evidence=0")
        self.assertEqual(code, 0)
        self.assertIn("weights chosen in the request", out)
        self.assertIn("length 2", out)
        for bad in (["length"], ["length=-1"], ["size=1"], ["length=1", "length=2"], ["length=x"]):
            self.assertEqual(self.run_cli(TEXT, "--weights", *bad)[0], 2, bad)

    def test_json(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "r.json"
            self.assertEqual(self.run_cli(TEXT, "--json", str(p))[0], 0)
            self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["schema"], "opticalagent.selection/2")
            self.assertEqual(self.run_cli(TEXT, "--json", str(p))[0], 2)            # never overwrites


if __name__ == "__main__":
    unittest.main()
