"""Runs a problem: search -> robustness of feasible designs -> Pareto front -> full check -> recommendations with reasons.

status
  ``solved``      every combination was examined; the front holds feasible designs
  ``incomplete``  feasible designs were found, but a limit ended the work before everything was examined
  ``infeasible``  every combination is ruled out by a bound or, without continuous variables, by its calculation: a proof inside the model and the problem
  ``unresolved``  no feasible design was found and none of this proves that there is none (limit reached, search without success, or data missing)
"""
from __future__ import annotations

import math
import re

from opticalagent_core.digest import digest

from ..components import Catalog
from ..coupled import evaluate
from . import pareto
from .metrics import METRICS, cost_of, optical_figure
from .model import Architecture
from .problem import ProblemError, limits, prepare
from .robust import expand, first_order, simulate
from .search import Search

RESULT = "opticalagent.optimization_result/1"
OPTICAL_WITHOUT_LIMIT = ("magnification_error_pct", "image_magnification_error_pct", "focus_diameter_um", "aberration_rms_waves", "clipping", "transmission", "divergence_ratio")
LIMITS_OF_MODEL = (
    "first-order optics, Gaussian beams and exact rays on the axis; no field aberrations, no diffraction at apertures",
    "coaxial rigid parts with sharp corners; no stress, temperature or thread standard",
    "tolerances are independent and are those stated in the problem; the yield is an estimate of the model",
    "the coordinate search finds good designs, not provably the best ones, when continuous variables are left",
    "simulation only; nothing here was measured or compared with commercial software")


class _Run:
    def __init__(self, problem: dict, catalog, log):
        self.catalog = catalog or Catalog.load()
        self.p = prepare(problem, self.catalog)
        self.log, self.b = log, self.p["budget"]
        self.archs = [Architecture(a, self.p, self.catalog) for a in self.p["architectures"]]
        unused = [set(expand(self.p.get("tolerances", []), a.a["config"])[1]) for a in self.archs] if self.p.get("tolerances") else []
        nowhere = set.intersection(*unused) if unused else set()
        if any(e.get("component") for a in self.archs for e in a.a["config"]["lenses"]):
            nowhere = {n for n in nowhere if not n.startswith("lenses/")}         # lens data exist only after the catalogue was read
        if nowhere:
            raise ProblemError(f"tolerances: {n} does not exist in any architecture" for n in sorted(nowhere))
        self.late = {q["metric"]: q for q in limits(self.p) if q["metric"] in ("robustness_sigma", "predicted_yield")}
        self.yields = 0

    # robustness -------------------------------------------------------------------------------------------------------------------------
    def robust(self, d: dict) -> None:
        if "robust" in d or not self.p.get("tolerances"):
            return
        d["params"], d["unused"] = expand(self.p["tolerances"], d["config"])
        d["robust"] = first_order(self.archs[d["arch"]], d, d["params"])
        d["metrics"]["robustness_sigma"] = d["robust"]["robustness_sigma"]

    def simulated(self, d: dict) -> bool:
        """Yield of a design; False when the number of simulated designs is used up."""
        if "yield" in d:
            return True
        if self.yields >= self.b["yield_designs"] or not self.p.get("tolerances"):
            return False
        self.yields += 1
        self.robust(d)
        d["yield"] = simulate(self.archs[d["arch"]], d, d["params"], self.b["yield_samples"], self.b["seed"])
        d["metrics"]["predicted_yield"] = d["yield"]["yield"]
        return True

    def acceptable(self, d: dict) -> str:
        """Requirements on robustness and yield: met, failed or open."""
        states = []
        for name, q in self.late.items():
            if name == "predicted_yield" and not self.simulated(d):
                states.append("open")
                continue
            self.robust(d)
            v = d["metrics"][name]
            if v is None:
                states.append("open")
                continue
            low, high = d["yield"]["wilson95"] if name == "predicted_yield" else (v, v)
            lo, hi = -math.inf if q["min"] is None else q["min"], math.inf if q["max"] is None else q["max"]
            states.append("met" if low >= lo and high <= hi else "failed" if high < lo or low > hi else "open")
        return "failed" if "failed" in states else "open" if "open" in states else "met"

    # front ------------------------------------------------------------------------------------------------------------------------------
    def costs(self, d: dict):
        v = [d["metrics"][o] for o in self.p["objectives"]]
        return None if None in v else [cost_of(o, x) for o, x in zip(self.p["objectives"], v)]

    def confirmed(self, d: dict) -> bool:
        """Complete recalculation from the configuration alone, with the comparison of all pairs of parts."""
        if "confirmed" not in d:
            r = self.archs[d["arch"]].judge(d["config"], d["planes"], d["facts"], full=True)
            d["confirmed"], d["result"] = r["state"] == "feasible" and r["result"]["status"] == "feasible", r["result"]
            d["confirm_note"] = "; ".join(r["failed"] + r["unknown"]) or "; ".join(k["check"] for k in r["result"]["checks"] if k["state"] in ("fail", "unknown"))
        return d["confirmed"]

    def front(self, pool: list[dict]) -> tuple[list[dict], list[dict]]:
        """Front of the pool after the full check; designs that fail it leave the pool."""
        refused = []
        while True:
            have = [(d, c) for d in pool if d not in refused and (c := self.costs(d)) is not None]
            f = [have[i][0] for i in pareto.front([c for _, c in have])]
            bad = [d for d in f if not self.confirmed(d)]
            if not bad:
                return f, refused
            refused += bad


def _fmt(name: str, v) -> str:
    u = METRICS[name][0]
    return "not known" if v is None else f"{v:.4g}" + (f" {u}" if u and u != "power fraction" else "")


def _recommend(run: _Run, front: list[dict], pool: list[dict]) -> list[dict]:
    """Winners of the categories among acceptable, fully checked designs."""
    lims, on = limits(run.p), {d["number"] for d in front}
    has_figure = any(optical_figure(d["metrics"], lims)[1] for d in pool)

    def optical(d):
        f = optical_figure(d["metrics"], lims)[0] if has_figure else math.fsum(abs(cost_of(m, d["metrics"][m])) for m in OPTICAL_WITHOUT_LIMIT if d["metrics"][m] is not None)
        return (round(f, 9), d["number"] not in on, d["metrics"]["envelope_length_mm"], d["number"])      # of equal designs the one on the front
    prefs = run.p.get("preferences", [])
    seen = {r["metric"]: [cost_of(r["metric"], d["metrics"][r["metric"]]) for d in pool if d["metrics"][r["metric"]] is not None] for r in prefs}

    def loss(d):
        """Weighted distance to the best value (or to the stated aim), in units of the range over all feasible designs."""
        s = 0.0
        for r in prefs:
            v, all_ = d["metrics"][r["metric"]], seen[r["metric"]]
            if v is None or not all_:
                s += r["weight"]
                continue
            low = cost_of(r["metric"], r["aim"]) if "aim" in r else min(all_)
            s += r["weight"] * max(0.0, cost_of(r["metric"], v) - low) / ((max(all_) - min(all_)) or 1.0)
        return (s, d["number"])
    open_note = {}

    def choose(key, among):
        for d in sorted(among, key=key):
            if run.confirmed(d):
                s = run.acceptable(d)
                if s == "met":
                    return d
                open_note[d["number"]] = s
        return None
    out = []

    def add(name, title, d, reasons, rule):
        if d is None:
            out.append({"category": name, "title": title, "design": None, "rule": rule, "reasons": reasons})
            return
        same = next((r["category"] for r in out if r["design"] == d["number"]), None)
        out.append({"category": name, "title": title, "design": d["number"], "rule": rule, "reasons": reasons, "same_design_as": same})
    none = ["no feasible design also met the requirements on robustness or yield within the limit of simulated designs"]
    best = choose(optical, pool)
    rule = "smallest mean share of the allowed optical errors" if has_figure else "smallest sum of the optical errors; the problem limits none of them"
    if best:
        rows = sorted(optical_figure(best["metrics"], lims)[1], key=lambda r: -r["share_of_limit"])
        other = [d for d in pool if d["number"] != best["number"]]
        reasons = [f"uses {100 * r['share_of_limit']:.1f} % of the allowed {r['metric']} ({_fmt(r['metric'], best['metrics'][r['metric']])})" for r in rows]
        reasons.append(f"best of {len(pool)} feasible designs" if other else "the only feasible design")
        if best["metrics"]["envelope_length_mm"] > min(d["metrics"]["envelope_length_mm"] for d in pool):
            reasons.append(f"it is not the shortest: {_fmt('envelope_length_mm', best['metrics']['envelope_length_mm'])}")
    add("optical", "Best nominal optical performance", best, reasons if best else none, rule)
    short = choose(lambda d: (round(d["metrics"]["envelope_length_mm"], 6), round(d["metrics"]["envelope_diameter_mm"], 6), d["number"] not in on, optical(d)), pool)
    if short:
        m = short["metrics"]
        reasons = [f"envelope {m['envelope_length_mm']:.2f} mm long and {m['envelope_diameter_mm']:.2f} mm wide, the shortest of {len(pool)} feasible designs",
                   f"{m['lens_count']} lenses, {m['part_count']} parts, smallest clearance {_fmt('smallest_clearance_mm', m['smallest_clearance_mm'])}"]
        if best and best is not short:
            less = best["metrics"]["envelope_length_mm"] - m["envelope_length_mm"]
            reasons.append((f"{less:.2f} mm shorter than" if less > 0.005 else "as long as") + f" the best optical design, which uses {100 * optical(best)[0]:.1f} % "
                           f"of the optical limits on average instead of {100 * optical(short)[0]:.1f} %" if has_figure else f"{less:.2f} mm shorter than the best optical design")
    add("compact", "Most compact mechanically feasible design", short, reasons if short else none, "smallest mechanical envelope length, then diameter")
    rule = "highest simulated yield, then the largest margin in standard deviations, among the designs that were simulated"
    if not run.p.get("tolerances"):
        add("robust", "Most robust design under manufacturing variation", None, ["the problem states no tolerances, so robustness was not calculated"], rule)
    else:
        rated = sorted((d for d in pool if d["metrics"]["robustness_sigma"] is not None and run.confirmed(d)), key=lambda d: (-round(d["metrics"]["robustness_sigma"], 6), d["number"] not in on, optical(d)))
        for d in [x for x in (best, short) if x] + rated[: run.b["yield_designs"]]:
            run.simulated(d)
        sim = [d for d in rated if "yield" in d and run.acceptable(d) == "met"]
        rob = min(sim, key=lambda d: (-d["yield"]["yield"], -round(d["metrics"]["robustness_sigma"], 6), d["number"] not in on, optical(d)), default=None) or (choose(lambda d: (-round(d["metrics"]["robustness_sigma"], 6), d["number"] not in on, optical(d)), rated) if rated else None)
        reasons = none
        if rob:
            q, y = rob["robust"], rob.get("yield")
            reasons = [f"{y['passed']} of {y['samples']} simulated assemblies pass (95 % interval {100 * y['wilson95'][0]:.1f} to {100 * y['wilson95'][1]:.1f} %)"] if y else ["yield not simulated: the limit of simulated designs was used up"]
            reasons.append(f"its tightest margin, {q['limiting_margin']}, is {q['robustness_sigma']:.2f} standard deviations" + (" or more" if q["robustness_sigma"] >= 10 else "")
                           + (", driven by " + " and ".join(x["parameter"] for x in q["drivers"][:2]) if q["drivers"] else ""))
            for name, x in (("best optical", best), ("most compact", short)):
                if x and x is not rob and "yield" in x:
                    reasons.append(f"the {name} design passes {100 * x['yield']['yield']:.1f} % with the same random numbers")
        add("robust", "Most robust design under manufacturing variation", rob, reasons, rule)
    if prefs:
        d = choose(loss, front) or choose(loss, pool)
        words = ", ".join(f"{r['metric']} (weight {r['weight']:g}" + (f", aim {r['aim']:g})" if "aim" in r else ")") for r in prefs)
        reasons = [f"smallest weighted loss {loss(d)[0]:.3f} for {words}"] + [f"{r['metric']}: {_fmt(r['metric'], d['metrics'][r['metric']])}" for r in prefs] if d else none
        add("preferred", "Best match with the stated preferences", d, reasons, "preferences only choose between designs that meet all requirements")
    chosen = {r["design"] for r in out if r["design"]}
    if len(chosen) < 3:                                      # the categories may share a design; then show the next different ones of the front, as such
        left = [d for d in front if d["number"] not in chosen and run.acceptable(d) == "met"]
        costs = [run.costs(d) for d in left]
        for i in pareto.spread(costs, min(3 - len(chosen), len(left))) if left else []:
            add("alternative", "Further design of the Pareto front", left[i], ["not the winner of a category; shown because the categories share designs"], "distance to the other designs of the front")
    run.open_note = open_note
    return out


def _public(d: dict, detail: bool) -> dict:
    out = {k: d[k] for k in ("number", "architecture", "stage", "state", "metrics", "violation", "failed", "unknown")}
    out["options"], out["values"] = d["options"], d["named_values"]
    if "robust" in d:
        out["robustness"] = d["robust"]
    if "yield" in d:
        out["yield"] = d["yield"]
    if "confirmed" in d:
        out["fully_checked"] = d["confirmed"]
    if detail:
        out["margins"] = sorted(({k: m[k] for k in ("name", "margin", "relative", "unit", "value", "limit", "ok")} for m in d["margins"]), key=lambda m: (m["relative"], m["name"]))
        out["reasons_for_missing"], out["config"], out["planes"] = d["reasons"], d["config"], d["planes"]
    return out


def optimize(problem: dict, catalog: Catalog | None = None, log=None, detail: dict | None = None) -> dict:
    """Result of a problem.  Raises ``ProblemError`` when it does not follow the schema; an impossible request is a result, not an error.

    ``detail``: a dictionary that receives every feasible design with its configuration and margins under ``designs``.  It does not change the result."""
    log = log or (lambda text: None)
    run = _Run(problem, catalog, log)
    s = Search(run.p, run.archs, run.b["evaluations"], log)
    complete = s.run()
    log(f"{s.count} calculations")
    pool = [d for d in s.archive if d["state"] == "feasible"]
    notes, left_out = [], 0
    if pool and run.p.get("tolerances"):
        nominal = [o for o in run.p["objectives"] if o not in ("robustness_sigma",)]
        costs = [[math.inf if d["metrics"][o] is None else cost_of(o, d["metrics"][o]) for o in nominal] for d in pool]
        # of every combination the first design and the one with the most room to its limits, then designs spread over the nominal front
        first: dict = {}
        for i, d in enumerate(pool):
            room = min(m["relative"] for m in d["margins"])
            a = first.setdefault((d["arch"], d["pick"]), [i, i, room])
            if room > a[2]:
                a[1:] = [i, room]
        order = [a[0] for a in first.values()] + [a[1] for a in first.values()]
        finite = [i for i, c in enumerate(costs) if math.inf not in c]
        best = [finite[k] for k in pareto.front([costs[i] for i in finite])] if nominal else []
        order += [best[k] for k in pareto.spread([costs[i] for i in best], run.b["robustness_designs"])] if best else []
        order += [finite[k] for k in pareto.spread([costs[i] for i in finite], run.b["robustness_designs"])] if finite else []      # what is left goes to the rest
        for i in list(dict.fromkeys(order))[: run.b["robustness_designs"]]:
            run.robust(pool[i])
        left_out = len(pool) - sum("robust" in d for d in pool)
        log(f"robustness of {len(pool) - left_out} designs")
        if run.b["robustness_designs"]:
            s.refine(run, sorted((d for d in pool if "robust" in d), key=lambda d: (-d["metrics"]["robustness_sigma"], d["number"])))
            pool = [d for d in s.archive if d["state"] == "feasible"]
            left_out = len(pool) - sum("robust" in d for d in pool)
    front, refused, rec, every = [], [], [], pool
    for _ in range(6 if pool else 0):                        # recommendations can rate further designs, which then take part in the front
        rated = sum("robust" in d for d in every)
        front, refused = run.front(every)
        pool = [d for d in every if d not in refused]
        rec = _recommend(run, front, pool) if pool else []
        if sum("robust" in d for d in every) == rated:
            break
    left_out = sum("robust" not in d for d in pool) if left_out else 0
    if left_out and "robustness_sigma" in run.p["objectives"]:
        notes.append(f"{left_out} of {len(pool)} feasible designs were not rated for robustness and therefore not compared for the front")
    for d in refused:
        notes.append(f"design {d['number']} failed the full check: {d['confirm_note']}")
    for d in s.archive:
        d["options"], d["named_values"] = run.archs[d["arch"]].describe(d["pick"]), {v["name"]: x for v, x in zip(run.archs[d["arch"]].ranges, d["values"])}
    found = any(r["design"] for r in rec)
    counts: dict = {}
    for c in s.combos:
        counts[c["outcome"]] = counts.get(c["outcome"], 0) + c["count"]
    if found:
        status, text = ("solved" if complete else "incomplete"), f"{len(pool)} feasible designs, {len(front)} on the Pareto front"
        if not complete:
            text += "; the limit of calculations ended the search, so better designs may exist"
    elif pool:
        status, text = "unresolved", "designs that meet the nominal requirements exist, but none was shown to meet the required robustness or yield"
    elif counts and set(counts) == {"impossible"}:
        status, text = "infeasible", "no design of this problem meets the requirements: every combination is ruled out"
    else:
        why = [t for k, t in (("not examined", "the limit of calculations was reached"), ("undetermined", "data are missing for some combinations"),
                              ("not found", "the search found no feasible values for some combinations, which is no proof"), ("feasible", "designs that passed the quick checks failed the full check")) if counts.get(k)]
        if not complete and why[:1] != ["the limit of calculations was reached"]:
            why.insert(0, "the limit of calculations was reached")
        status, text = "unresolved", "no feasible design was found, but this is not proven impossible: " + "; ".join(why)
    closest = sorted((d for d in s.archive if d["state"] != "feasible"), key=lambda d: (d["violation"], d["number"]))
    near = []
    for d in closest:
        if len(near) == 3:
            break
        if all((d["arch"], d["pick"]) != (x["arch"], x["pick"]) for x in near):
            near.append(d)
    for r in rec:                                            # other options with the same objective values, for example the same lens with another coating
        if r["design"]:
            mine = next(d for d in pool if d["number"] == r["design"])
            c = run.costs(mine)
            r["equivalent"] = [f"{d['architecture']}, " + ", ".join(d["options"].values()) for d in pool if c and d is not mine and (d["arch"], d["pick"]) != (mine["arch"], mine["pick"])
                               and run.costs(d) is not None and pareto.equal(run.costs(d), c)]
    if detail is not None:
        on = {d["number"] for d in front}
        detail["designs"] = [_public(d, True) | {"pick": [int(i) for i in d["pick"]], "point": list(d["values"]), "on_front": d["number"] in on} for d in pool]
    named = {r["design"] for r in rec if r["design"]}
    shown = {d["number"]: d for d in front + pool if d["number"] in named}
    reasons: dict = {}
    for c in s.combos:                                       # same text apart from the numbers; the example is the combination that comes closest
        if c["outcome"] == "impossible":
            g = reasons.setdefault(re.sub(r"[-\d.]*\d", "#", c["reason"]), {"count": 0, "example": c["reason"], "excess": math.inf})
            g["count"] += c["count"]
            if c.get("excess", math.inf) < g["excess"]:
                g.update(example=c["reason"], excess=c["excess"])
    grouped = [{"count": g["count"], "example": g["example"]} for g in sorted(reasons.values(), key=lambda g: (-g["count"], g["example"]))]
    return {"schema": RESULT, "name": run.p["name"], "description": run.p.get("description", ""), "problem_sha256": digest(problem), "status": status, "summary": text, "complete": complete,
            "calculations": {"search": s.count, "limit": run.b["evaluations"], "robustness": sum(d["robust"]["calculations"] for d in s.archive if "robust" in d),
                             "simulated_assemblies": sum(d["yield"]["samples"] for d in s.archive if "yield" in d)},
            "combinations": {"total": sum(c["count"] for c in s.combos), "outcomes": counts, "ruled_out_because": grouped[:12], "rows": s.combos},
            "requirements": run.p["requirements"], "objectives": [{"metric": o, "direction": METRICS[o][1], "unit": METRICS[o][0]} for o in run.p["objectives"]],
            "preferences": run.p.get("preferences", []), "tolerances": run.p.get("tolerances", []), "recommendations": rec,
            "designs": {str(n): _public(d, True) for n, d in sorted(shown.items())}, "front": [_public(d, False) for d in sorted(front, key=lambda d: run.costs(d))],
            "feasible": [{"number": d["number"], "costs": {o: d["metrics"][o] for o in run.p["objectives"]}, "compared": run.costs(d) is not None} for d in pool], "best_so_far": s.history,
            "closest": [] if pool else [_public(d, True) for d in near], "notes": notes, "limits_of_model": list(LIMITS_OF_MODEL),
            "metrics": {k: {"unit": u, "better": d, "meaning": t} for k, (u, d, _, t) in METRICS.items()}}


def assembly(design: dict, catalog: Catalog | None = None) -> dict:
    """Complete coupled result (layout, drawing data, checks) of a design in ``result["designs"]``."""
    return evaluate(design["config"], catalog)
