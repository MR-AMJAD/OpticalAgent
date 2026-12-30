"""Runs a robust study: nominal search -> selection by simulated yield -> verification with new random numbers -> sensitivity.

Ways to choose a design, compared on the same offered designs:

``nominal``   the best nominal optical performance; it never sees a tolerance
``baseline``  simple engineering: the lens pair closest to the wanted ratio, the first option of everything else, starting values, nothing optimized
``robust``    the highest simulated yield among designs whose optical figure is at most ``max_optical_loss`` worse than that of ``nominal``
``robust_fixed``  the same without the designs that have a lateral adjustment, when the problem offers both; it separates the effect of the
              selection from the effect of the additional adjustment

The selection narrows the candidates in stages: all of them with few samples, the best quarter with more, and so on, then a coordinate search of the
continuous values with a fixed sample.  It uses its own random numbers.  The chosen designs are then simulated once with new ones, and only these
numbers are reported as yield.  A yield counts as shown when its exact one-sided lower confidence bound reaches the required value.
"""
from __future__ import annotations

import hashlib
import math

import numpy as np

from opticalagent_core.digest import digest

from ..components import Catalog
from ..optimize.engine import _Run
from ..optimize.metrics import METRICS, optical_figure
from ..optimize.model import Unusable
from ..optimize.problem import limits
from ..optimize.search import Exhausted, Search
from . import statistics as st
from .asbuilt import CONDITIONS, AsBuilt, NoTolerance
from .study import DISTRIBUTIONS, SPECIAL, prepare

RESULT = "opticalagent.robust_result/1"
BLOCK = 250
KEPT = ("magnification", "output_diameter_mm", "divergence_ratio", "output_pointing_mrad", "output_pointing_x_mrad", "output_pointing_y_mrad", "focus_diameter_um", "working_distance_mm",
        "aberration_rms_waves", "clipping", "envelope_length_mm", "smallest_clearance_mm", "image_magnification", "image_defocus_mm", "pupil_walk_mm", "telecentricity_mrad")
METHODS = {"nominal": "Nominal-only optimization", "baseline": "Simple engineering baseline", "robust": "Coupled robust optimization", "robust_fixed": "Robust optimization without lateral adjustment"}
LIMITS_OF_MODEL = (
    "a yield is the passing fraction of simulated assemblies for the stated distributions; it is no manufacturing record",
    "confidence bounds cover the finite number of samples only, not wrong tolerances or missing effects",
    "first-order optics with displaced and tilted surfaces; the aberration is that of the centred lenses on the axis",
    "rigid parts; no temperature, stress, wear or drift after the adjustment",
    "the pair comparison of all parts is made for the nominal design, not for every simulated assembly",
    "the selection finds good designs among the candidates, not provably the best one",
    "simulation only; nothing here was measured or compared with commercial software")


# simulation -------------------------------------------------------------------------------------------------------------------------------
def simulate_block(job: dict) -> dict:
    """Samples ``start`` to ``stop`` of one design.  A plain function of plain data, so a caller can send jobs to other processes."""
    a = AsBuilt(job["arch"], job["design"], job["variation"])
    x, _ = a.draw(job["seed"], job["purpose"], job["stop"], job["frozen"], job["common"])
    names, conditions = list(x), job["conditions"]
    out = {c: {"ok": [], "margins": [], "metrics": [], "failed": []} for c in conditions}
    use = []
    for i in range(job["start"], job["stop"]):
        r = a.assembly({k: x[k][i] for k in names}, conditions)
        for c in conditions:
            q, o = r[c], out[c]
            o["ok"].append(q["ok"]), o["margins"].append(q["margins"]), o["failed"].append(q["failed"])
            o["metrics"].append([math.nan if q["metrics"].get(k) is None else q["metrics"][k] for k in KEPT])
        ax, la = r.get("axial_use") or {}, r.get("lateral_use") or {}
        use.append([math.nan if v is None else float(v) for v in (ax.get("required_mm"), ax.get("limited"), la.get("required_mm"), la.get("limited"))])
    return {"conditions": out, "use": use}


class Simulator:
    """Counts the simulated assemblies and keeps what was already calculated, so a longer sample only adds the missing part."""

    def __init__(self, archs, variation: list[dict], seed: int, mapper, log):
        self.archs, self.variation, self.seed, self.mapper, self.log = archs, variation, seed, mapper, log
        self.count = {"selection": 0, "verification": 0, "sensitivity": 0}
        self.kept: dict = {}

    def run(self, wanted: list[tuple], n: int, purpose: str, conditions=("adjusted",)) -> list[dict]:
        """``wanted``: (design, frozen variations, changed shared causes) -> collected samples of each."""
        jobs, keys = [], []
        for d, frozen, common in wanted:
            key = (d["number"], purpose, tuple(conditions), tuple(sorted(frozen)), digest(common or {}))
            keys.append(key)
            have = self.kept.setdefault(key, [])
            done = sum(len(b["use"]) for b in have)
            small = {k: d[k] for k in ("config", "planes", "facts")}
            for a in range(done, n, BLOCK):                                  # what is known already is not calculated again
                jobs.append((key, {"arch": self.archs[d["arch"]], "design": small, "variation": self.variation, "seed": self.seed, "purpose": purpose, "start": a, "stop": min(a + BLOCK, n),
                                   "frozen": tuple(frozen), "common": common, "conditions": tuple(conditions)}))
        for (key, job), r in zip(jobs, self.mapper(simulate_block, [j for _, j in jobs])):
            self.kept[key].append(r)
            self.count[purpose] += job["stop"] - job["start"]
        return [self._collect(self.kept[k], conditions, n) for k in keys]

    def known(self, d: dict) -> int:
        """Samples of the selection that are already calculated for a design."""
        return sum(len(b["use"]) for b in self.kept.get((d["number"], "selection", ("adjusted",), (), digest({})), []))

    @staticmethod
    def _collect(blocks: list[dict], conditions, n: int) -> dict:
        out = {}
        for c in conditions:
            m = [q for b in blocks for q in b["conditions"][c]["margins"]][:n]
            names = list(dict.fromkeys(k for q in m for k in q))
            out[c] = {"ok": np.array([q for b in blocks for q in b["conditions"][c]["ok"]][:n], bool), "names": names,
                      "margins": np.array([[q.get(k, math.nan) for k in names] for q in m], float).reshape(len(m), len(names)),
                      "metrics": np.array([q for b in blocks for q in b["conditions"][c]["metrics"]][:n], float),
                      "failed": [q for b in blocks for q in b["conditions"][c]["failed"]][:n]}
        out["use"] = np.array([q for b in blocks for q in b["use"]][:n], float)
        return out


def _shortfall(s: dict) -> float:
    """Mean sum of the relative violations; an assembly that cannot be built counts as 1."""
    m = s["margins"]
    if not m.shape[1]:
        return 1.0
    lost = np.isnan(m).all(1)
    return float(np.where(lost, 1.0, -np.minimum(np.nan_to_num(m), 0).sum(1)).mean())


# selection --------------------------------------------------------------------------------------------------------------------------------
class _Study:
    def __init__(self, study: dict, catalog, log, mapper):
        self.s = prepare(study)
        self.b, self.log = self.s["budget"], log
        self.catalog = catalog or Catalog.load()
        self.run = _Run(self.s["problem"], self.catalog, log)
        self.run.b["evaluations"] = max(self.run.b["evaluations"], self.b["assemblies"])       # nominal and robust selection get the same budget
        self.search = Search(self.run.p, self.run.archs, self.run.b["evaluations"], log)
        self.sim = Simulator(self.run.archs, self.s["variation"], self.b["seed"], mapper, log)
        self.limits, self.no_tolerance, self.used = limits(self.run.p), {}, 0      # used: simulated assemblies of the selection before

    def figure(self, d: dict) -> float:
        return optical_figure(d["metrics"], self.limits)[0]

    def usable(self, d: dict) -> bool:
        """The full nominal check passes and every tolerance is known."""
        if "usable" not in d:
            try:
                AsBuilt(self.run.archs[d["arch"]], d, self.s["variation"])
                d["usable"] = self.run.confirmed(d)
            except NoTolerance as exc:
                d["usable"] = False
                self.no_tolerance[str(exc)] = self.no_tolerance.get(str(exc), 0) + 1
        return d["usable"]

    def nominal_key(self, d: dict):
        return round(self.figure(d), 9), round(d["metrics"]["envelope_length_mm"], 6), d["number"]

    def baseline(self) -> tuple[dict | None, int]:
        """First design that meets the nominal requirements, in the order in which a catalogue would be tried."""
        from ..optimize import bounds
        aim_m = next((q["target"] for q in self.limits if q["metric"] in ("magnification", "image_magnification") and q["target"]), None)
        aim_d = next((q["target"] for q in self.limits if q["metric"] == "output_diameter_mm" and q["target"]), None)
        order = []
        for ai, arch in enumerate(self.run.archs):
            start = self.search._start(ai)
            for pick in np.ndindex(*(len(v["options"]) for v in arch.choices)):
                try:
                    c = arch.base(pick)["config"]
                except Unusable:
                    continue
                size = next((x for v, x in zip(arch.ranges, start) if v["path"] == "source/input_diameter_mm"), c["source"]["input_diameter_mm"])
                aim, pair = aim_m or (aim_d / size if aim_d else None), bounds.pair(c)
                order.append((round(abs(pair["magnification"] / aim - 1), 6) if pair and aim else 0.0, ai, pick, start))
        for tried, (_, ai, pick, start) in enumerate(sorted(order), 1):
            try:
                d = self.search.at(ai, pick, start)
            except (Unusable, Exhausted):
                continue
            if d["state"] == "feasible" and self.usable(d):
                return d, tried
        return None, len(order)

    def candidates(self, pool: list[dict]) -> list[dict]:
        """Of every combination the first design, the one with the most room to its limits and the one with the best optical figure."""
        groups: dict = {}
        for d in pool:
            groups.setdefault((d["arch"], d["pick"]), []).append(d)
        out = []
        for g in groups.values():
            out += [g[0], max(g, key=lambda d: (min(m["relative"] for m in d["margins"]), -d["number"])), min(g, key=self.nominal_key)]
        return [d for d in {d["number"]: d for d in out}.values() if self.usable(d)]

    def scores(self, designs: list[dict], n: int) -> list[tuple]:
        """Best first: (passes, shortfall, optical figure, length, number), design."""
        res = self.sim.run([(d, (), None) for d in designs], n, "selection")
        rows = []
        for d, r in zip(designs, res):
            k = int(r["adjusted"]["ok"].sum())
            d["selection"] = {"passed": k, "samples": n, "yield": k / n}
            rows.append(((-k, round(_shortfall(r["adjusted"]), 12), *self.nominal_key(d)), d))
        return sorted(rows, key=lambda q: q[0])

    def room(self, more: int) -> bool:
        return self.sim.count["selection"] - self.used + more <= self.b["assemblies"]

    def select(self, pool: list[dict], best: float) -> tuple[dict | None, dict]:
        """The robust choice and a record of the selection."""
        cand = self.candidates(pool)
        allowed = [d for d in cand if self.figure(d) <= best + self.s["max_optical_loss"] + 1e-12]
        rec = {"candidates": len(cand), "excluded_by_optical_loss": len(cand) - len(allowed), "stages": [], "refined": [], "complete": True}
        if not allowed:
            return None, rec
        ranked = [(None, d) for d in sorted(allowed, key=self.nominal_key)]
        done = 0
        for n in self.b["stages"]:
            if not self.room(len(ranked) * (n - done)):
                rec["complete"] = False
                self.log("the limit of simulated assemblies ended the selection")
                break
            ranked, done = self.scores([d for _, d in ranked], n), n
            lead = ranked[0][1]
            rec["stages"].append({"designs": len(ranked), "samples_each": n, "best_design": lead["number"], "best_yield": lead["selection"]["yield"]})
            self.log(f"{len(ranked)} designs with {n} samples each, best {100 * lead['selection']['yield']:.1f} %")
            if n != self.b["stages"][-1]:
                ranked = ranked[:max(4, math.ceil(len(ranked) * self.b["keep"]))]
        if not rec["stages"]:
            return None, rec
        # continuous values of the best design of the two best combinations
        final, seen = [d for _, d in ranked[:4]], []
        for _, d in ranked:
            key = (d["arch"], d["pick"])
            if key in seen or len(seen) == 2 or not self.run.archs[d["arch"]].ranges:
                continue
            seen.append(key)
            r = self._refine(d, best, rec)
            if r["number"] not in [x["number"] for x in final]:
                final.append(r)
        n = self.b["stages"][-1]
        missing = sum(max(0, n - self.sim.known(d)) for d in final)
        if missing and not self.room(missing):
            rec["complete"] = False
            final = [d for d in final if self.sim.known(d) >= done]
        ranked = self.scores(final, min(n, done) if not rec["complete"] else n)
        rec["chosen_from"] = [{"design": d["number"], **d["selection"], "optical_figure": self.figure(d)} for _, d in ranked]
        return ranked[0][1], rec

    def _refine(self, start: dict, best: float, rec: dict) -> dict:
        arch, key, n = self.run.archs[start["arch"]], (start["arch"], start["pick"]), self.b["refine_samples"]
        lo, hi = np.array([v["min"] for v in arch.ranges], float), np.array([v["max"] for v in arch.ranges], float)
        self.search.stage, before = "robust refinement", self.sim.count["selection"]
        cost: dict = {}

        def f(x):
            try:
                return self.search.at(*key, tuple(float(q) for q in np.clip(x, lo, hi)))
            except Unusable:
                return None

        def loss(d):
            """Failures first, then the shortfall: the shortfall also has a slope where no sample changes from fail to pass."""
            if d["number"] not in cost:
                if d["state"] != "feasible" or self.figure(d) > best + self.s["max_optical_loss"] or not self.usable(d):
                    cost[d["number"]] = 1e3 + d["violation"]
                elif not self.room(n):
                    raise Exhausted
                else:
                    r = self.scores([d], n)[0][0]
                    cost[d["number"]] = 1 + r[0] / n + min(r[1], 1.0) * 1e-2
            return cost[d["number"]]
        here = start
        try:
            here = self.search._coordinates(f, start, lo, hi, loss, smallest=0.01)
        except Exhausted:
            rec["complete"] = False
            live = [d for d in self.search.archive if d["number"] in cost and "selection" in d]
            here = min(live, key=lambda d: (cost[d["number"]], d["number"])) if live else start
        rec["refined"].append({"from_design": start["number"], "to_design": here["number"], "values": {v["name"]: [a, b] for v, a, b in zip(arch.ranges, start["values"], here["values"])},
                               "samples_each": n, "assemblies": self.sim.count["selection"] - before})
        self.log(f"refined design {start['number']} to {here['number']}")
        return here


# evaluation of samples --------------------------------------------------------------------------------------------------------------------
def _condition(s: dict) -> dict:
    fails: dict = {}
    for f in s["failed"]:
        for k in f:
            fails[k] = fails.get(k, 0) + 1
    alone: dict = {}
    for f in s["failed"]:
        if len(f) == 1:
            alone[f[0]] = alone.get(f[0], 0) + 1
    m, still = s["margins"], []
    for i, k in enumerate(s["names"]):                         # a margin that no variation changes, such as the transmission, would hide the others
        v = m[:, i][np.isfinite(m[:, i])]
        if len(v) and v.min() >= 0 and np.ptp(np.quantile(v, (0.001, 0.999))) < 1e-3:
            still.append(i)
    moving = np.delete(m, still, 1)
    worst = np.array([np.nanmin(q) if len(q) and not np.isnan(q).all() else math.nan for q in moving])
    return {**st.yield_of(s["ok"]), "failure_modes": [{"limit": k, "assemblies": n, "only_reason": alone.get(k, 0)} for k, n in sorted(fails.items(), key=lambda q: (-q[1], q[0]))],
            "margins": {k: {**(st.spread(s["margins"][:, i]) or {}), "violated": int((s["margins"][:, i] < 0).sum())} for i, k in enumerate(s["names"])},
            "smallest_relative_margin": {**(st.spread(worst) or {}), "histogram": st.margin_histogram(worst), "practically_constant": [s["names"][i] for i in still]},
            "metrics": {k: q for i, k in enumerate(KEPT) if (q := st.spread(s["metrics"][:, i]))}}


def _use(u: np.ndarray, a: AsBuilt) -> dict:
    out = {}
    if a.adjuster:
        t = a.adjuster["travel_mm"]
        out["axial"] = {"adjuster": a.adjuster["id"], "travel_mm": t, "required_mm": st.spread(u[:, 0]), "histogram": st.histogram(u[:, 0]), "out_of_travel": int(np.nansum(u[:, 1]))}
    if a.lateral:
        out["lateral"] = {"cell": a.lateral["id"], "travel_mm": a.lateral["lateral_travel_mm"], "required_mm": st.spread(u[:, 2]), "histogram": st.histogram(u[:, 2]), "out_of_travel": int(np.nansum(u[:, 3]))}
    return out


def _lateral(d: dict) -> bool:
    return any(p.get("lateral_travel_mm") for p in d["config"]["stack"])


def verdict(passed: int, n: int, target: float, confidence: float) -> dict:
    lo, hi = st.lower_bound(passed, n, confidence), st.upper_bound(passed, n, confidence)
    state = {st.PASS: "shown", st.FAIL: "not reached", st.INCONCLUSIVE: "open"}[st.classify(lo, hi, target)]
    text = {"shown": f"the lower bound {100 * lo:.2f} % reaches the required {100 * target:g} %", "not reached": f"the upper bound {100 * hi:.2f} % is below the required {100 * target:g} %",
            "open": f"the required {100 * target:g} % lies between the bounds {100 * lo:.2f} % and {100 * hi:.2f} %; these samples do not decide it"}[state]
    return {"state": state, "text": text, "lower_bound": lo, "upper_bound": hi, "confidence_each": confidence}


def _shares(factors: dict, samples: dict, use: np.ndarray, metrics: list[str]) -> dict:
    """Squared correlation of a result with every independent factor, summed over the factors of a variation.  The factors are independent, so for
    a linear result the shares add up to 1; the rest is curvature, interaction and sampling noise of about (number of factors) / n."""
    out, n = {}, len(use)
    rows = {m: samples["metrics"][:, KEPT.index("output_pointing_x_mrad" if m == "output_pointing_mrad" else m)] for m in metrics if m in KEPT}
    rows |= {"axial_setting_mm": use[:, 0]}
    for m, y in rows.items():
        ok = np.isfinite(y)
        if ok.sum() < 100 or (y[ok] == np.median(y[ok])).mean() > 0.5 or y[ok].std() <= 1e-9 * max(1e-12, abs(y[ok]).max()):
            continue
        share: dict = {}
        for (vid, _), f in factors.items():
            f = f[:n][ok]
            if f.std() > 0:
                share[vid] = share.get(vid, 0.0) + max(0.0, float(np.corrcoef(f, y[ok])[0, 1] ** 2) - 1.0 / ok.sum())       # less its mean for unrelated numbers
        noise = 6.0 / ok.sum()
        ranked = sorted(((k, v) for k, v in share.items() if v > noise), key=lambda q: -q[1])
        out[m] = {"shares": [{"variation": k, "share": v} for k, v in ranked], "not_explained": 1 - sum(v for _, v in ranked), "std": float(y[ok].std(ddof=1))}
    return out


def _design(study: _Study, d: dict) -> dict:
    a = study.run.archs[d["arch"]]
    return {"number": d["number"], "architecture": d["architecture"], "options": a.describe(d["pick"]), "values": {v["name"]: x for v, x in zip(a.ranges, d["values"])}, "config": d["config"], "planes": d["planes"],
            "metrics": d["metrics"], "optical_figure": study.figure(d), "optical_shares": optical_figure(d["metrics"], study.limits)[1],
            "margins": sorted(({k: m[k] for k in ("name", "margin", "relative", "unit", "value", "limit", "ok")} for m in d["margins"]), key=lambda m: (m["relative"], m["name"]))}


def _verified(q: _Study, d: dict, r: dict, each: float) -> tuple[dict, dict]:
    """Record of the verification of one design, and its samples."""
    n, conditions = d["number"], tuple(CONDITIONS)
    a, samples = AsBuilt(q.run.archs[d["arch"]], d, q.s["variation"]), {}
    out = {"conditions": {c: _condition(r[c]) for c in conditions}, "adjustment": _use(r["use"], a),
           "decision": verdict(int(r["adjusted"]["ok"].sum()), q.b["verify_samples"], q.s["acceptance"]["min_yield"], each),
           "yield_seen_in_selection": d.get("selection"), "not_in_this_design": a.unused,
           "pass_sha256": {c: hashlib.sha256(np.packbits(r[c]["ok"]).tobytes()).hexdigest() for c in conditions}}
    for c in conditions:
        samples |= {f"design_{n}_{c}_pass": r[c]["ok"], f"design_{n}_{c}_metrics": r[c]["metrics"].astype(np.float32), f"design_{n}_{c}_margins": r[c]["margins"].astype(np.float32),
                    f"design_{n}_{c}_margin_names": np.array(r[c]["names"])}
    samples[f"design_{n}_adjustment"] = r["use"].astype(np.float32)
    return out, samples


def _drivers(q: _Study, d: dict, active: list, ref: dict, without: list) -> dict:
    """What costs yield: the change without one variation, and the shares of the variance."""
    a, rows, m = AsBuilt(q.run.archs[d["arch"]], d, q.s["variation"]), [], q.b["sensitivity_samples"]
    for v, r in zip(active, without):
        if v not in a.unused:
            rows.append({"variation": v, "yield_without_it": float(r["adjusted"]["ok"].mean()), **{k: x for k, x in st.paired(r["adjusted"]["ok"], ref["adjusted"]["ok"]).items() if k in ("difference", "interval95")}})
    _, factors = a.draw(q.b["seed"], "sensitivity", m)
    return {"samples": m, "yield": float(ref["adjusted"]["ok"].mean()), "without_one_variation": sorted(rows, key=lambda x: (-x["difference"], x["variation"])),
            "variance_shares": _shares(factors, ref["adjusted"], ref["use"], list(dict.fromkeys(r["metric"] for r in q.limits)))}


def verify_design(study: dict, architecture: str, pick, values, catalog: Catalog | None = None, log=None, mapper=map) -> tuple[dict, dict]:
    """(result, samples) for one given design, for example a point of the Pareto front that the user prefers to the choice of the study.

    The random numbers are those of ``run_study``, so the numbers of both can be compared.  The bounds hold for this design alone."""
    q = _Study(study, catalog, log or (lambda text: None), mapper)
    ai = next((i for i, a in enumerate(q.run.archs) if a.name == architecture), None)
    if ai is None:
        raise ValueError(f"no architecture {architecture!r}")
    try:
        d = q.search.at(ai, tuple(pick), tuple(float(v) for v in values))
    except (Unusable, IndexError) as exc:
        raise ValueError(f"the design cannot be calculated: {exc}") from exc
    if d["state"] != "feasible" or not q.usable(d):
        raise ValueError("the design does not meet the nominal requirements, or a tolerance is not known")
    active = [v["id"] for v in q.s["variation"] if v["distribution"] != "fixed"]
    r = q.sim.run([(d, (), None)], q.b["verify_samples"], "verification", tuple(CONDITIONS))[0]
    ver, samples = _verified(q, d, r, q.s["acceptance"]["confidence"])
    ref, *without = q.sim.run([(d, (), None)] + [(d, (v,), None) for v in active], q.b["sensitivity_samples"], "sensitivity")
    samples["metric_names"] = np.array(KEPT)
    return {"schema": RESULT, "study_sha256": digest(study), "design": _design(q, d), "verified": ver, "sensitivity": _drivers(q, d, active, ref, without), "seed": q.b["seed"]}, samples


def run_study(study: dict, catalog: Catalog | None = None, log=None, mapper=map, detail: dict | None = None) -> tuple[dict, dict]:
    """(result, samples).  The result is plain JSON data; ``samples`` holds the arrays of the verification: pass or fail, margins and metrics of every assembly.

    ``mapper`` has the form of ``map``.  With the ``map`` of a process pool the simulation uses several processors; the numbers do not depend on it.
    ``detail``: a dictionary that receives every feasible design under ``designs``.  With ``detail["rate"] = n`` each usable one is brought to n samples of the
    selection after everything else, so their estimated yields can be compared.  Neither changes the result."""
    log = log or (lambda text: None)
    q = _Study(study, catalog, log, mapper)
    s, b, accept = q.s, q.b, q.s["acceptance"]
    complete = q.search.run()
    pool = [d for d in q.search.archive if d["state"] == "feasible"]
    nominal_calculations = q.search.count
    log(f"{nominal_calculations} calculations, {len(pool)} feasible designs")
    chosen: dict = {}
    base, tried = q.baseline()
    if base:
        chosen["baseline"] = base
    nominal = next((d for d in sorted(pool, key=q.nominal_key) if q.usable(d)), None)
    selection = {"candidates": 0, "stages": [], "refined": [], "complete": complete}
    if nominal:
        chosen["nominal"] = nominal
        robust, selection = q.select(pool, q.figure(nominal))
        robust_count, robust_calculations = q.sim.count["selection"], q.search.count
        if robust:
            chosen["robust"] = robust
        without = [d for d in pool if not _lateral(d)]
        if robust and _lateral(robust) and without:
            q.used = robust_count
            fixed, selection["without_lateral"] = q.select(without, q.figure(nominal))
            if fixed:
                chosen["robust_fixed"] = fixed
    head = {"schema": RESULT, "name": s["name"], "description": s.get("description", ""), "study_sha256": digest(study), "acceptance": accept, "max_optical_loss": s["max_optical_loss"],
            "requirements": q.run.p["requirements"], "conditions": CONDITIONS, "seed": b["seed"], "limits_of_model": list(LIMITS_OF_MODEL), "selection": selection,
            "tolerances_missing": q.no_tolerance, "metric_units": {k: v[0] for k, v in METRICS.items()}}
    if detail is not None:
        detail["designs"] = []
    if not chosen:
        why = "no design meets the nominal requirements" if not pool else "a tolerance is not known for any feasible design" if q.no_tolerance else "no feasible design passed the full check"
        return {**head, "status": "unresolved", "summary": why + ", so there is nothing to manufacture", "methods": {}, "designs": {}, "comparison": [], "verified": {}, "sensitivity": {}, "scenarios": [],
                "variation": [], "effort": {"nominal_calculations": q.search.count, "simulated_assemblies": q.sim.count}}, {}
    designs = {d["number"]: d for d in chosen.values()}
    conditions = tuple(CONDITIONS)
    log(f"verification of {len(designs)} designs with {b['verify_samples']} new samples each")
    ver = dict(zip(designs, q.sim.run([(d, (), None) for d in designs.values()], b["verify_samples"], "verification", conditions)))
    each = 1 - (1 - accept["confidence"]) / len(designs)                    # all statements together hold with the stated confidence
    verified, samples = {}, {}
    for n, r in ver.items():
        verified[str(n)], more = _verified(q, designs[n], r, each)
        samples |= more
    samples["metric_names"] = np.array(KEPT)
    # what drives the losses, for every chosen design, with a third set of random numbers
    m, sens, active = b["sensitivity_samples"], {}, [v["id"] for v in s["variation"] if v["distribution"] != "fixed"]
    log("sensitivity")
    asked = [(d, f, c) for d in designs.values() for f, c in [((), None)] + [((v,), None) for v in active] + [((), x["common"]) for x in s.get("scenarios", [])]]
    res = iter(q.sim.run(asked, m, "sensitivity"))
    scen = []
    for d in designs.values():
        ref = next(res)
        sens[str(d["number"])] = _drivers(q, d, active, ref, [next(res) for _ in active])
        for x in s.get("scenarios", []):
            r = next(res)
            scen.append({"scenario": x["name"], "design": d["number"], "yield": float(r["adjusted"]["ok"].mean()), "as_stated": float(ref["adjusted"]["ok"].mean()), "samples": m,
                         "axial_std_mm": float(np.nanstd(r["use"][:, 0])) if np.isfinite(r["use"][:, 0]).any() else None, **{k: y for k, y in st.paired(r["adjusted"]["ok"], ref["adjusted"]["ok"]).items() if k in ("difference", "interval95")}})
    pairs = []
    for x, y in (("robust", "nominal"), ("robust", "baseline"), ("nominal", "baseline"), ("robust_fixed", "nominal"), ("robust", "robust_fixed")):
        if x in chosen and y in chosen:
            i, j = chosen[x], chosen[y]
            pairs.append({"first": x, "second": y, "same_design": i is j, **st.paired(ver[i["number"]]["adjusted"]["ok"], ver[j["number"]]["adjusted"]["ok"]), "optical_figure_change": q.figure(i) - q.figure(j),
                          "length_change_mm": i["metrics"]["envelope_length_mm"] - j["metrics"]["envelope_length_mm"]})
    methods = {k: {"title": t, "design": chosen[k]["number"] if k in chosen else None} for k, t in METHODS.items()}
    methods["nominal"]["effort"] = {"nominal_calculations": nominal_calculations, "simulated_assemblies": 0, "allowed": q.run.b["evaluations"], "stopped_by_itself": complete}
    methods["baseline"]["effort"] = {"nominal_calculations": tried, "simulated_assemblies": 0}
    if nominal:
        methods["robust"]["effort"] = {"nominal_calculations": robust_calculations, "simulated_assemblies": robust_count, "allowed": b["assemblies"], "stopped_by_itself": selection["complete"]}
    if "robust_fixed" in chosen:
        methods["robust_fixed"]["effort"] = {"nominal_calculations": q.search.count, "simulated_assemblies": q.sim.count["selection"] - robust_count, "allowed": b["assemblies"],
                                             "stopped_by_itself": selection["without_lateral"]["complete"], "note": "additional to the robust selection, whose samples were used again"}
    reason = {"nominal": "no feasible design", "baseline": "no combination meets the nominal requirements with the starting values, so nothing simple can be built",
              "robust": "no candidate could be simulated within the limits", "robust_fixed": "not separate: the robust design has no lateral adjustment, or every design has one"}
    for k in methods:
        if k not in chosen:
            methods[k]["reason"] = reason[k]
    for k, d in chosen.items():
        methods[k]["adjustments"] = [n for n, on in (("axial", d["config"].get("target")), ("lateral", _lateral(d))) if on]
    lead = "robust" if "robust" in chosen else "nominal" if "nominal" in chosen else "baseline"
    dec = verified[str(chosen[lead]["number"])]["decision"]
    status = {"shown": "reached", "not reached": "not reached", "open": "open"}[dec["state"]]
    y = verified[str(chosen[lead]["number"])]["conditions"]["adjusted"]
    text = f"{METHODS[lead]}: {y['passed']} of {y['samples']} new simulated assemblies pass ({100 * y['yield']:.2f} %); " + dec["text"]
    if not (complete and selection["complete"]):
        text += "; a limit ended the search, so better designs may exist"
    count = dict(q.sim.count)
    if detail is not None:
        rate, usable = detail.get("rate"), [d for d in pool if q.usable(d)]
        if rate:
            log(f"estimated yield of {len(usable)} feasible designs with {rate} samples each")
        rated = q.sim.run([(d, (), None) for d in usable], rate, "selection") if rate else [None] * len(usable)
        detail["designs"] = [_design(q, d) | {"pick": [int(i) for i in d["pick"]], "point": list(d["values"]), "estimate": r and {"passed": int(r["adjusted"]["ok"].sum()), "samples": rate}} for d, r in zip(usable, rated)]
    return {**head, "status": status, "summary": text, "complete": complete and selection["complete"], "methods": methods, "designs": {str(n): _design(q, d) for n, d in designs.items()}, "verified": verified,
            "simultaneous_confidence": f"{len(designs)} designs were verified; each bound has the confidence {each:.4f}, so all of them hold together with {accept['confidence']:g}",
            "comparison": pairs, "sensitivity": sens, "scenarios": scen, "variation": _table(q, designs), "effort": {"nominal_calculations": q.search.count, "simulated_assemblies": count}}, samples


def _table(q: _Study, designs: dict) -> list[dict]:
    """Every variation with its distribution, the size it had in each design, and the origin of the tolerance."""
    built = {n: AsBuilt(q.run.archs[d["arch"]], d, q.s["variation"]) for n, d in designs.items()}
    out = []
    for v in q.s["variation"]:
        rows = {str(n): [{k: r[k] for k in ("name", "nominal", "offset", "half", "basis")} for r in a.rows if r["id"] == v["id"]] for n, a in built.items()}
        basis = sorted({r["basis"] for x in rows.values() for r in x})
        unit, meaning = SPECIAL[v["parameter"]][2:] if v["parameter"] in SPECIAL else ("unit of the value", "value of the configuration")
        out.append({**{k: v.get(k) for k in ("id", "parameter", "distribution", "sigma_k", "common", "record_field", "source")}, "distribution_means": DISTRIBUTIONS[v["distribution"]], "unit": unit, "meaning": meaning,
                    "basis": basis, "from_lens_record": "record_field" in v, "in_designs": rows})
    return out


__all__ = ["METHODS", "RESULT", "run_study", "simulate_block", "verdict", "verify_design"]
