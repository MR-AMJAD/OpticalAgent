"""Deterministic search.  The same problem gives the same designs; no random numbers and no population-based method take part.

1. Bounds that rule out an architecture or a combination of options for every continuous value (branch and bound).
2. Enumeration of the remaining combinations, most promising first.  Lengths that follow from the optics are solved, not searched.
3. For combinations with continuous variables: a coarse grid, bounded Gauss-Newton steps on the violated margins, then a coordinate search for
   every objective and for compromises between them, always inside the hard limits.
4. The archive keeps every calculated design.  The Pareto front is taken from the archive, so a later step can never lose a better design.
"""
from __future__ import annotations

import math

import numpy as np

from . import bounds
from .metrics import LATE, cost_of, optical_figure
from .model import Architecture, Unusable, violation

GN_STEPS, SHRINK, SMALLEST = 12, 0.5, 2e-3        # Gauss-Newton iterations; step factor and final step (share of the range) of the coordinate search
AIM = 2e-4                                        # relative; the least-squares steps aim slightly inside a limit
PENALTY = 1e6                                     # cost of leaving the feasible region, larger than any scaled objective


class Exhausted(Exception):
    pass


class Search:
    def __init__(self, problem: dict, archs: list[Architecture], limit: int, log=None):
        self.p, self.archs, self.limit, self.log = problem, archs, limit, log or (lambda text: None)
        self.count, self.archive, self.cache, self.stage = 0, [], {}, "enumeration"
        self.objectives = [o for o in problem["objectives"] if o not in LATE]
        self.best: dict = {}
        self.history: list[dict] = []                # every improvement of the best feasible value of an objective
        self.combos: list[dict] = []

    # one calculation ------------------------------------------------------------------------------------------------------------------
    def at(self, ai: int, pick: tuple, values: tuple) -> dict:
        key = (ai, pick, values)
        if key in self.cache:
            return self.cache[key]
        if self.count >= self.limit:
            raise Exhausted
        self.count += 1
        arch = self.archs[ai]
        d = arch.evaluate(pick, values)
        d.pop("result")
        d.update(number=self.count, architecture=arch.name, arch=ai, pick=pick, values=values, stage=self.stage, violation=violation(d["margins"]))
        d["facts"] = arch.facts(pick, d["metrics"]["made_to_measure_parts"])
        self.cache[key] = d
        self.archive.append(d)
        if d["state"] == "feasible":
            for o in self.objectives:
                v = d["metrics"][o]
                if v is not None and (o not in self.best or cost_of(o, v) < cost_of(o, self.best[o]["metrics"][o])):
                    self.best[o] = d
                    self.history.append({"calculation": self.count, "objective": o, "value": v, "design": d["number"]})
        return d

    # combinations ----------------------------------------------------------------------------------------------------------------------
    def plan(self) -> list[tuple]:
        """Every combination, those that are ruled out with their reason, and the others in the order of calculation."""
        todo = []
        for ai, arch in enumerate(self.archs):
            why = bounds.whole_problem(arch)
            if why:
                self.combos.append({"architecture": arch.name, "options": "all", "count": arch.a["combinations"], "outcome": "impossible", "how": "bound", "reason": why})
                continue
            aim = arch.targets.get("magnification") or arch.targets.get("image_magnification")
            for pick in np.ndindex(*(len(v["options"]) for v in arch.choices)):
                row = {"architecture": arch.name, "options": arch.describe(pick), "count": 1, "outcome": "not examined", "how": "", "reason": ""}
                self.combos.append(row)
                try:
                    base = arch.base(pick)
                except Unusable as exc:
                    row.update(outcome="impossible" if exc.state == "infeasible" else "undetermined", how="data", reason=str(exc))
                    continue
                why = bounds.combination(arch, base)
                if why:
                    row.update(outcome="impossible", how="bound", reason=why[0], excess=why[1])
                    continue
                pair = bounds.pair(base["config"])
                order = (abs(pair["magnification"] / aim - 1), pair["vertex_length_mm"]) if pair and aim else (0.0, 0.0)
                todo.append((order, ai, pick, row))
        return sorted(todo, key=lambda t: t[:3])

    def run(self) -> bool:
        """Works through the plan; False when the limit of calculations ended it."""
        todo = self.plan()
        self.log(f"{sum(c['count'] for c in self.combos)} combinations, {len(todo)} left after the bounds")
        # one calculation for every combination first, so a small budget still sees all of them
        seen = []
        try:
            for _, ai, pick, row in todo:
                if self._first(ai, pick, row):
                    seen.append((ai, pick, row))
            for ai, pick, row in sorted(seen, key=lambda s: (self.cache[(s[0], s[1], self._start(s[0]))]["violation"], s[0], s[1])):
                row["how"] = "search ended by the limit"
                self._continuous(ai, pick, row)
                row["how"] = "search"
        except Exhausted:
            return False
        return True

    def _start(self, ai: int) -> tuple:
        return tuple(float(v.get("start", (v["min"] + v["max"]) / 2)) for v in self.archs[ai].ranges)

    def _note(self, d: dict, row: dict) -> None:
        row.update(outcome=d["state"] if d["state"] != "infeasible" else "not found", reason="; ".join(d["failed"][:4] or d["unknown"][:2]), closest=d["number"])

    def _first(self, ai: int, pick: tuple, row: dict) -> bool:
        """First calculation of a combination; True when continuous variables remain to be searched."""
        arch = self.archs[ai]
        try:
            d = self.at(ai, pick, self._start(ai))
        except Unusable as exc:
            row.update(outcome="undetermined" if exc.state == "undetermined" else "impossible" if not arch.ranges else "not found", how="calculated", reason=str(exc))
            return False
        self._note(d, row)
        row["how"] = "calculated"
        hard = [m["name"] for m in d["margins"] if not m["ok"] and m["check"] in bounds.fixed_checks(arch)]
        if d["state"] == "infeasible" and (not arch.ranges or hard):
            row.update(outcome="impossible", reason="; ".join((hard or d["failed"])[:4]))
            return False
        return bool(arch.ranges)

    # continuous variables ---------------------------------------------------------------------------------------------------------------
    def _continuous(self, ai: int, pick: tuple, row: dict) -> None:
        arch, x0 = self.archs[ai], self._start(ai)
        lo, hi = np.array([v["min"] for v in arch.ranges], float), np.array([v["max"] for v in arch.ranges], float)
        span = hi - lo
        first = self.at(ai, pick, x0)

        def f(x):
            try:
                return self.at(ai, pick, tuple(float(q) for q in np.clip(x, lo, hi)))
            except Unusable:
                return None
        n = len(span)
        self.stage = "grid"
        if n <= 3:
            grid = [lo + span * (0.15 + 0.35 * np.array(s)) for s in np.ndindex(*[3] * n)]
        else:
            grid = [np.array(x0) + span * k * np.eye(n)[i] for i in range(n) for k in (-0.35, 0.35)]
        pts = [d for d in [first, *map(f, grid)] if d]
        pts.sort(key=lambda d: (d["violation"], d["number"]))
        if pts[0]["violation"] > 0:
            for s in pts[:3]:
                self.stage = "least squares"
                d = self._least_squares(f, s, lo, hi)
                if d["violation"] > 0:
                    self.stage = "coordinate search"
                    d = self._coordinates(f, d, lo, hi, lambda q: q["violation"], done=lambda q: q["violation"] == 0)
                pts.append(d)
                if d["violation"] == 0:
                    break
        mine = [d for (a, q, _), d in self.cache.items() if a == ai and q == pick]
        ok = [d for d in mine if d["state"] == "feasible"]
        self._note(min(mine, key=lambda d: (d["violation"], d["state"] != "feasible", d["number"])), row)
        if not ok:
            return
        self.stage = "coordinate search"
        cost = {o: (lambda d, o=o: math.inf if d["metrics"][o] is None else cost_of(o, d["metrics"][o])) for o in self.objectives}
        moving = [o for o in self.objectives if len({round(cost[o](d), 12) for d in mine if cost[o](d) < math.inf}) > 1]
        for o in moving:
            values = [cost[o](d) for d in mine if cost[o](d) < math.inf]
            size = max(values) - min(values)
            self._coordinates(f, min(ok, key=lambda d: (cost[o](d), d["number"])), lo, hi, lambda d: PENALTY + d["violation"] if d["state"] != "feasible" else cost[o](d) / size)
        # two goals of the recommendations that need not be objectives: small optical errors, and room to every limit
        for g in (lambda d: optical_figure(d["metrics"], arch.limits)[0], lambda d: -min(m["relative"] for m in d["margins"])):
            self._coordinates(f, min(ok, key=lambda d: (g(d), d["number"])), lo, hi, lambda d: PENALTY + d["violation"] if d["state"] != "feasible" else g(d))
        ok = [d for (a, q, _), d in self.cache.items() if a == ai and q == pick and d["state"] == "feasible"]
        weights = [dict.fromkeys(moving, 1.0)]
        wish = {r["metric"]: r["weight"] for r in self.p.get("preferences", []) if r["metric"] in moving and r["weight"] > 0}
        if wish and len(moving) > 1:
            weights.append({o: wish.get(o, 0.1 * max(wish.values())) for o in moving})
        if len(moving) > 1:
            self.stage = "compromise"
            low = {o: min(cost[o](d) for d in ok) for o in moving}
            size = {o: max(cost[o](d) for d in ok) - low[o] or 1.0 for o in moving}
            for w in weights:                        # smallest largest weighted loss against the best value of every objective
                g = lambda d: PENALTY + d["violation"] if d["state"] != "feasible" else (                                   # noqa: E731
                    max(w[o] * (cost[o](d) - low[o]) / size[o] for o in moving) + 1e-3 * sum((cost[o](d) - low[o]) / size[o] for o in moving))
                self._coordinates(f, min(ok, key=lambda d: (g(d), d["number"])), lo, hi, g)

    def refine(self, run, rated: list[dict]) -> None:
        """Coordinate search for a larger robustness, from the best rated design of the two best combinations."""
        self.stage, done = "robust refinement", []
        for d in rated:
            key = (d["arch"], d["pick"])
            if key in done or len(done) == 2 or not self.archs[d["arch"]].ranges:
                continue
            done.append(key)
            r = self.archs[d["arch"]].ranges
            lo, hi = np.array([v["min"] for v in r], float), np.array([v["max"] for v in r], float)

            def f(x, key=key, lo=lo, hi=hi):
                try:
                    return self.at(*key, tuple(float(q) for q in np.clip(x, lo, hi)))
                except Unusable:
                    return None

            def cost(q):
                if q["state"] != "feasible":
                    return PENALTY + q["violation"]
                run.robust(q)
                return -q["metrics"]["robustness_sigma"]
            try:
                self._coordinates(f, d, lo, hi, cost, smallest=0.01)
            except Exhausted:
                return

    def _least_squares(self, f, start: dict, lo, hi, free=None, steps=GN_STEPS) -> dict:
        """Damped, bounded Gauss-Newton steps on the violated margins, in all or in the ``free`` variables.  Returns the best design it met, which
        can be the start."""
        names = [m["name"] for m in start["margins"]]

        def res(d):
            r = {m["name"]: m["relative"] for m in d["margins"]}
            return np.array([max(0.0, AIM - r.get(k, 0.0)) for k in names])
        best, x, span, damp = start, np.array(start["values"]), hi - lo, 1e-6
        free = range(len(x)) if free is None else free
        for _ in range(steps):
            if best["violation"] == 0:
                break
            r, cols = res(best), []
            for i in range(len(x)):
                if i not in free:
                    cols.append(np.zeros(len(r)))
                    continue
                h = 1e-4 * span[i] * (1 if x[i] + 1e-4 * span[i] <= hi[i] else -1)
                d = f(x + h * np.eye(len(x))[i])
                cols.append(np.zeros(len(r)) if d is None else (res(d) - r) / h * span[i])
            j, better = np.stack(cols, 1), False
            for _ in range(5):
                step = np.linalg.solve(j.T @ j + max(1e-30, damp * float(np.trace(j.T @ j))) * np.eye(len(x)), -j.T @ r)
                d = f(np.clip(x + step * span, lo, hi))
                if d is not None and float((res(d) ** 2).sum()) < float((r ** 2).sum()) * (1 - 1e-6):
                    best, x, damp, better = d, np.array(d["values"]), max(damp / 10, 1e-9), True
                    break
                damp = max(damp * 30, 1e-6)
            if not better:
                break
        return min((best, start), key=lambda d: (d["violation"], d["number"]))

    def _coordinates(self, f, start: dict, lo, hi, cost, done=lambda d: False, smallest=SMALLEST) -> dict:
        """Coordinate search with shrinking steps; a step is only taken when it is better, so the best design is always kept.

        A step that violates a limit is repaired with the other variables by least squares.  Without that the search stops where two
        variables have to move together, such as object and image distance."""
        best, step, span = start, 0.25, hi - lo
        while step >= smallest and not done(best):
            better = False
            for i in range(len(span)):
                for sign in (1, -1):
                    d = f(np.array(best["values"]) + sign * step * span[i] * np.eye(len(span))[i])
                    if d is not None and d["violation"] > 0 and best["violation"] == 0 and len(span) > 1:
                        d = self._least_squares(f, d, lo, hi, [k for k in range(len(span)) if k != i], 4)
                    if d is not None and cost(d) < cost(best) - 1e-12:
                        move = np.array(d["values"]) - np.array(best["values"])
                        best, better = d, True
                        d = f(np.array(best["values"]) + move)       # one more step in a direction that helped
                        if d is not None and cost(d) < cost(best) - 1e-12:
                            best = d
                        break
            if not better:
                step *= SHRINK
        return best
