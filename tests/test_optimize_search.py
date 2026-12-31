"""Search of the optimizer: closed-form optimum, independent enumeration, dense grid, best-so-far record."""
import copy
import itertools
import json
import math
import unittest

import numpy as np

from opticalagent.components import Catalog
from opticalagent.coupled import adjusted, evaluate
from opticalagent.optimize import assembly, bounds, metrics, optimize, pareto, problem, problems
from opticalagent.optimize.model import Architecture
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




class Search(unittest.TestCase):
    def test_every_problem_is_solved_with_checked_designs(self):
        for name in problems():
            if name in IMPOSSIBLE:
                continue
            with self.subTest(name):
                r = quick(name)
                self.assertEqual(r["status"], "solved")
                by = {x["category"]: x for x in r["recommendations"]}
                self.assertLessEqual({"optical", "compact", "robust"}, set(by))
                self.assertTrue(all(x["design"] and x["reasons"] for x in by.values()))
                for d in r["designs"].values():
                    full = assembly(d, CAT)                                   # from the stored configuration alone
                    self.assertEqual(full["status"], "feasible")
                    self.assertAlmostEqual(full["quantities"]["mechanical_envelope_length_mm"]["value"], d["metrics"]["envelope_length_mm"], places=9)
                    self.assertTrue(d["fully_checked"] and all(m["ok"] for m in d["margins"]))
                json.dumps(r, allow_nan=False)

    def test_enumeration_agrees_with_an_independent_loop(self):
        # own loop over all pairs and orientations with the functions of the coupled engine only
        p, r = problem("galilean_expander"), quick("galilean_expander")
        a = p["architectures"][1]
        found = set()
        for l1, l2, r1, r2 in itertools.product((30, 48, 72), ("24-30-NIR", "24-48-NIR", "24-72-NIR", "24-96-NIR", "24-144-NIR", "24-192-NIR", "24-240-NIR", "24-192-L1064"), (False, True), (False, True)):
            c = copy.deepcopy(a["config"])
            c["lenses"][0].update(component=f"syn:Synthetic/SYN-PCV-24-{l1}-NIR", reversed=r1)
            c["lenses"][1].update(component=f"syn:Synthetic/SYN-PCX-{l2}", reversed=r2)
            for s in range(40, 260, 5):                                       # any spacer with the adjuster inside its travel is good
                c["stack"][1]["length_mm"] = float(s)
                try:
                    x = evaluate(adjusted(c, CAT), CAT)
                except ValueError:
                    continue
                ring = next(q for q in x["layout"]["parts"] if q["id"] == "R1")
                c["housing"].update(thread_start_mm=ring["z_front_mm"] - 3, length_mm=ring["z_rear_mm"] + 1)
                x = evaluate(adjusted(c, CAT), CAT)
                m = x["optics"]["system"]["beam_size_ratio"]
                if x["status"] == "feasible" and abs(abs(m) - 4) <= 0.06 and x["layout"]["envelope"]["length_mm"] <= 200:
                    found.add((f"SYN-PCV-24-{l1}-NIR", f"SYN-PCX-{l2}", r1, r2))
                break
        got = {(o["options"]["lens L1"], o["options"]["lens L2"], "reversed" in o["options"]["orientation L1"], "reversed" in o["options"]["orientation L2"])
               for o in r["combinations"]["rows"] if o["outcome"] == "feasible" and o["architecture"] == "two cells"}
        self.assertEqual(got, found)
        self.assertEqual(len(found), 8)

    def test_continuous_search_reaches_the_closed_form_optimum(self):
        """4f relay: object distance d, image distance e, telecentric stop.  With C = 0 the image moves by M^2 per unit of d, so the shortest relay has
        the smallest e and the most negative defocus.  Limits: e >= 5 mm, |defocus| <= 5 mm."""
        r = quick("relay_4f")
        best = min((d for d in r["feasible"]), key=lambda d: d["costs"]["conjugate_length_mm"])["costs"]["conjugate_length_mm"]
        short = math.inf
        for l1, l2 in ((48, 96), (72, 144)):
            f = [48.64 / 96, 72.96 / 144]                                    # stated radius over stated focal length: n - 1 of the catalogue
            self.assertAlmostEqual(f[0], f[1], places=3)
            d = next(x for x in r["designs"].values() if x["options"]["lens L1"] == "SYN-PCX-24-48-NIR")
            q = bounds.pair(d["config"])
            if l1 != 48:
                continue
            (a, b), (_, dd) = q["matrix"]                                      # D = 1 / A
            e, defocus = 5.0, -5.0                                            # e - e0(d) = defocus with e0 = -(B + d A) / D
            dist = -((e - defocus) * dd + b) / a
            short = min(short, dist + q["vertex_length_mm"] + e)
        self.assertGreaterEqual(best, short - 1e-6)
        self.assertLess(best - short, 0.5)

    def test_gaussian_focus_against_a_dense_grid(self):
        r = quick("gaussian_focus")
        p = prepare(problem("gaussian_focus"), CAT)
        a = Architecture(p["architectures"][0], p, CAT)
        grid = math.inf
        for row in r["combinations"]["rows"]:
            if row["outcome"] != "feasible":
                continue
            pick = tuple(next(i for i, o in enumerate(v["options"]) if o["label"] == row["options"][v["name"]]) for v in a.choices)
            for x in np.linspace(3, 10, 71):
                d = a.evaluate(pick, (float(x),))
                if d["state"] == "feasible":
                    grid = min(grid, d["metrics"]["focus_diameter_um"])
        best = min(d["costs"]["focus_diameter_um"] for d in r["feasible"])
        self.assertLessEqual(best, grid * 1.002)

    def test_best_value_never_gets_worse(self):
        for name in ("keplerian_expander", "scan_relay"):
            r, last = quick(name), {}
            for h in r["best_so_far"]:
                c = metrics.cost_of(h["objective"], h["value"])
                self.assertLess(c, last.get(h["objective"], math.inf))
                last[h["objective"]] = c
            for o, c in last.items():
                self.assertEqual(c, min(metrics.cost_of(o, d["costs"][o]) for d in r["feasible"]))

    def test_front_is_not_dominated_and_reproducible(self):
        p = problem("scan_relay")
        p["budget"] = dict(FAST)
        before = copy.deepcopy(p)
        r = optimize(p, CAT)
        self.assertEqual(p, before)
        self.assertEqual(json.dumps(r), json.dumps(quick("scan_relay")))
        names = [o["metric"] for o in r["objectives"]]
        cost = lambda d: [metrics.cost_of(o, d[o]) for o in names]                                # noqa: E731
        pool = [cost(d["costs"]) for d in r["feasible"] if d["compared"]]
        self.assertFalse(any(pareto.dominates(q, cost(d["metrics"])) for d in r["front"] for q in pool))

    def test_preferences_choose_but_do_not_relax(self):
        p = small()
        p["preferences"] = [{"metric": "made_to_measure_parts", "weight": 1.0}]
        a = optimize(p, CAT)
        p["preferences"] = [{"metric": "robustness_sigma", "weight": 1.0}]
        b = optimize(p, CAT)
        self.assertEqual([d["costs"] for d in a["feasible"]], [d["costs"] for d in b["feasible"]])
        pick = lambda r: r["designs"][str(next(x for x in r["recommendations"] if x["category"] == "preferred")["design"])]["metrics"]   # noqa: E731
        self.assertEqual(pick(a)["made_to_measure_parts"], 1)
        self.assertEqual(pick(b)["robustness_sigma"], max(d["costs"]["robustness_sigma"] for d in b["feasible"]))


if __name__ == "__main__":
    unittest.main()
