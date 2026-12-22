"""Deterministic search for corrective changes.  It only proposes; ``verify`` decides.

1. The sufficient and allowed corrections found by the diagnosis.
2. Enumeration of lens sets, fewest changed lenses first, each completed to its most favourable design.
3. From the designs that came closest, if nothing was found: a step from the sensitivities of all free parameters (the
   smallest change that repairs every requirement to first order), then a bounded coordinate search.
4. Complete enumeration, if the free parameters have only listed values and few combinations: then a failure is a proof.
5. Reduction: every changed parameter goes back to its original value, or as near to it as the requirements permit.

No random numbers and no population-based method are used: the same case gives the same sequence of designs.
"""
from __future__ import annotations

import math
import time

from ..diagnosis import evaluate, margin, violation
from ..diagnosis.engine import EvaluationLimit
from ..diagnosis.margins import PASS_FAIL, room
from ..diagnosis.systems import METRICS, YIELD_SAMPLES
from .space import DISTANCES, LENSES, Space, favourable, lens_sets

PAIRS_PER_LEVEL = 40          # lens sets calculated per number of changed lenses
REDUCED_PER_LEVEL = 3         # feasible lens sets that are reduced and compared
FEW_CHANGES = 3               # a solution with at most this many changes ends the enumeration
BACK_OFF = 0.15               # share of the way from the last passing value towards the safe side
MARGIN_CAP = 0.25             # margins above 25 % of a limit are not worth further changes
ROBUST_CAP, ROBUST_SCALE = 0.5, 0.05          # the robustness ranking ignores margins above 50 %; softness of its minimum
STARTS = 6                    # near misses with different lenses that are followed up
SWEEP = 9                     # values per parameter in the one-parameter sweeps
STEP_LIMIT = 0.35             # largest relative change of a parameter in one sensitivity step
AIM = 0.02                    # sensitivity steps aim this share of the available room inside a limit


class Exhausted(EvaluationLimit):
    """The evaluation limit or the time limit is reached."""


class Engine:
    """Counted, cached engine access with a record of every calculated design."""

    def __init__(self, kind, original, requirements, evaluate_design, limit, time_limit_s):
        self.kind, self.original, self.limit = kind, original, limit
        self.call = evaluate_design or (lambda d: evaluate(kind, d))
        self.reqs, self.cache, self.count, self.trace, self.stage = requirements, {}, 0, [], "diagnosis"
        self.timed_out = False
        self.stop_at = None if time_limit_s is None else time.perf_counter() + time_limit_s

    def calculate(self, design):
        """One engine calculation, never from the cache."""
        if self.count >= self.limit:
            raise Exhausted("evaluation limit")
        if self.stop_at is not None and self.count and time.perf_counter() > self.stop_at:
            self.timed_out = True
            raise Exhausted("time limit")
        self.count += 1
        r = self.call(dict(design))
        r = {"valid": r["valid"], "errors": list(r["errors"]), "metrics": dict(r["metrics"]), "details": r.get("details") or {}}
        self.trace.append({"n": self.count, "stage": self.stage,
                           "changes": {k: v for k, v in design.items() if v != self.original[k]},
                           "failed": list(failed(self.kind, self.reqs, r["metrics"])), "metrics": r["metrics"]})
        return r

    def __call__(self, design):
        key = tuple(sorted(design.items()))
        if key not in self.cache:
            self.cache[key] = self.calculate(design)
        return self.cache[key]


def failed(kind, reqs, metrics):
    """{requirement id: violation} of the requirements that the model can calculate."""
    out = {}
    for q in reqs:
        if q["metric"] in METRICS[kind]:
            v = violation(q, metrics.get(q["metric"]))
            if v:
                out[q["id"]] = v
    return out


def with_noise_margin(reqs):
    """Search limits: a yield estimated from few samples must exceed its limit by three standard errors."""
    out = []
    for q in reqs:
        if q["metric"] == "yield" and q.get("min") is not None and 0 < q["min"] < 1:
            p = q["min"]
            q = q | {"min": min(p + 3 * math.sqrt(p * (1 - p) / YIELD_SAMPLES), 0.5 * (1 + p))}
        out.append(q)
    return out


class Search:
    def __init__(self, case, engine: Engine, preferences=()):
        self.space, self.engine, self.preferences = Space(case), engine, list(preferences)
        self.reqs = with_noise_margin(case["requirements"])
        self.req = {q["metric"]: q for q in self.reqs}
        self.original, self.kind = self.space.original, case["kind"]
        self.cause = set()                                      # parameters of the best supported cause
        self.followed = set()                                   # lens sets of the near misses that were followed up
        self.near = []                                          # (violation, order, design) of calculated failures

    # --- tests ---------------------------------------------------------------------------------------------------
    def passes(self, design):
        if self.space.errors(design):
            return False
        left = failed(self.kind, self.reqs, self.engine(design)["metrics"])
        if left:
            self.near.append((sum(v["measure"] for v in left.values()), len(self.near), design))
        return not left

    def unmet(self, design):
        return failed(self.kind, self.preferences, self.engine(design)["metrics"]) if self.preferences else {}

    def key(self, design):
        """Order of solutions: preferences, number of changes, removal of the cause, exchanged parts, size of the changes."""
        s, changed = self.space, self.space.changed(design)
        size = sum(abs(math.log(design[k] / self.original[k])) if design[k] * self.original[k] > 0 else 1.0 for k in changed)
        soft = self.unmet(design)
        return (len(soft), round(sum(v["measure"] for v in soft.values()), 9), len(changed),
                bool(self.cause) and not self.cause.issuperset(changed), sum(s.catalogue(k) is not None for k in changed),
                round(size, 9), [design[k] for k in changed])

    def margins(self, design):
        """Margins of the requirements in ascending order; pass or fail requirements have none."""
        m = self.engine(design)["metrics"]
        return sorted(margin(q, m.get(q["metric"])) for q in self.reqs if q["metric"] in m and q["metric"] not in PASS_FAIL)

    def robust_key(self, design):
        """Largest smallest margin first, then the second smallest and so on, then ``key``."""
        return len(self.unmet(design)), [-round(min(v, ROBUST_CAP), 3) for v in self.margins(design)], self.key(design)

    # --- reduction -----------------------------------------------------------------------------------------------
    def _steps(self, name, design):
        """Values to try instead of the present one, nearest to the original first."""
        o, v, c = self.original[name], design[name], self.space.catalogue(name)
        if name in LENSES[self.kind]:
            return []
        if c is None or isinstance(o, bool):
            middle = []
            if name == {"scan": "beam_diameter_galvo_mm"}.get(self.kind, "input_diameter_mm"):
                metric = "pupil_fill" if self.kind == "scan" else "output_diameter_mm"
                q, now = self.req.get(metric, {}), self.engine(design)["metrics"].get(metric)
                if q.get("min") is not None and q.get("max") is not None and now:
                    middle = [self.space.clamp(name, v * 0.5 * (q["min"] + q["max"]) / now)]
            return [o] + middle
        between = [x for x in c if min(o, v) < x < max(o, v)]
        return [o] + sorted(between, key=lambda x: abs(x - o))

    def _back_off(self, name, design):
        """Bisection towards the original value, then a step back to the safe side."""
        o, good, bad = self.original[name], design[name], self.original[name]
        for _ in range(4):
            mid = 0.5 * (good + bad)
            good, bad = (mid, bad) if self.passes(design | {name: mid}) else (good, mid)
        x = design | {name: good + BACK_OFF * (design[name] - good)}
        return x if o != good and self.passes(x) else design

    def reduce(self, design):
        """Fewest and smallest changes reachable by undoing them one at a time, in two different orders."""
        best, names = design, list(design)
        parts = [k for k in names if self.space.catalogue(k) is not None]
        rest = [k for k in names if k not in parts]
        try:
            for order in (parts + rest[::-1], rest + parts):
                x, exact = design, set()
                for k in order:
                    for v in self._steps(k, x) if x[k] != self.original[k] else ():
                        if v != x[k] and self.passes(x | {k: v}):
                            x = x | {k: v}
                            exact.add(k)
                            break
                if self.key(x) < self.key(best):
                    best, kept = x, exact
                    for k in rest:
                        if x[k] != self.original[k] and k not in kept | set(DISTANCES) and not isinstance(x[k], bool):
                            best = self._back_off(k, best)
        except Exhausted:
            pass
        return best

    # --- stages --------------------------------------------------------------------------------------------------
    def from_diagnosis(self, diagnosis):
        """Allowed sufficient corrections; a continuous change is extended a little if it sits on a limit."""
        out = []
        if diagnosis["root_causes"]:
            self.cause = set(diagnosis["corrective_candidates"][0]["changes"])
        for c in diagnosis["corrective_candidates"]:
            if not (c["allowed"] and c["sufficient"]):
                continue
            to = {k: v["to"] for k, v in c["changes"].items()}
            for extra in (0.0, 0.05, 0.1, 0.2, 0.4):
                x = self.original | {k: v if self.space.catalogue(k) is not None else self.space.clamp(
                    k, v + extra * (v - self.original[k])) for k, v in to.items()}
                if self.passes(x):
                    out.append(self.reduce(x) if len(to) > 1 else x)
                    break
        return out

    def enumerate(self, stop=FEW_CHANGES, found=(), levels=(0, 1, 2)):
        """Solutions by number of changed lenses.  Ends when the best one has at most ``stop`` changes."""
        out, sets = list(found), lens_sets(self.space, self.req)
        for level in levels:
            if out and min(len(self.space.changed(x)) for x in out) <= max(stop, level):
                break
            good = []
            for _, lenses in [s for s in sets if s[0] == level][:PAIRS_PER_LEVEL]:
                good += [x for x in favourable(self.space, self.req, lenses) if self.passes(x)][:1]
                if len(good) >= REDUCED_PER_LEVEL:
                    break
            out += [self.reduce(x) for x in good]
        return out

    def coordinate(self, start, merit, evaluations, names=None):
        """Bounded coordinate search with step halving; lens changes move the distances with them.

        The first round is the sensitivity test: parameters that do not influence ``merit`` are left out afterwards."""
        s, stop = self.space, self.engine.count + evaluations
        names = names or [k for k in self.original if s.free(k)]
        best, value, step, active = start, merit(start), 0.08, set()
        while step > 0.002 and self.engine.count < stop:
            before = value
            for k in names:
                for sign in (1, -1):
                    c = s.catalogue(k)
                    if c:
                        i = min(range(len(c)), key=lambda i: abs(c[i] - best[k])) + sign
                        x = best | ({k: c[i]} if 0 <= i < len(c) else {})
                        if k in LENSES[self.kind] and x[k] != best[k]:
                            x |= self._follow(x)
                    else:
                        x = best | {k: s.clamp(k, best[k] + sign * step * (abs(best[k]) or s.high(k) - s.low(k)))}
                    if x == best or s.errors(x) or self.engine.count >= stop:
                        continue
                    m = merit(x)
                    if m != value:
                        active.add(k)
                    if m < value - 1e-12:
                        best, value = x, m
                        break
            names = [k for k in names if k in active]
            if value <= 0:
                break
            if value >= before - 1e-3 * abs(before):
                step /= 2
        return best, value

    def _follow(self, x):
        s = self.space
        if self.kind == "scan":
            a, b = x["scan_lens_f_mm"], x["tube_lens_f_mm"]
            to = {"galvo_to_scan_lens_mm": a, "relay_spacing_mm": a + b, "tube_to_objective_mm": b}
        elif self.kind == "beam_focus":
            to = {"lens_to_target_mm": x["f_mm"]}
        else:
            to = {"spacing_mm": x["f1_mm"] + x["f2_mm"]} if "spacing_mm" in x else {}
        return {k: s.clamp(k, v) for k, v in to.items()}

    def violation_of(self, design):
        return sum(v["measure"] for v in failed(self.kind, self.reqs, self.engine(design)["metrics"]).values())

    # --- compensation from sensitivities -------------------------------------------------------------------------------
    def _wanted(self, metrics):
        """[(metric, sign, distance to the aimed value, scale, logarithmic)]: sign * change >= distance is needed."""
        rows = []
        for q in self.reqs:
            v = metrics.get(q["metric"])
            if v is None or q["metric"] in PASS_FAIL:
                continue
            scale = room(q)[0] or 1.0
            log = q["metric"] == "clip_loss_max" and v > 1e-300 and (q["max"] or 0) > 0       # exponential in the aperture
            for side, sign in (("min", 1), ("max", -1)):
                if q[side] is not None:
                    goal = q[side] + sign * AIM * scale
                    gap = sign * (math.log(goal / v) if log else (goal - v) / scale)
                    rows.append((q["metric"], sign, gap, scale, log))
        return rows

    def _sensitivities(self, design, names):
        """{parameter: (unit step, metrics after a small step, step)}; one evaluation per parameter."""
        out = {}
        for k in names:
            unit = max(abs(design[k]), 0.05 * (self.space.high(k) - self.space.low(k)))
            h = 1e-3 if self.space.clamp(k, design[k] + 1e-3 * unit) == design[k] + 1e-3 * unit else -1e-3
            r = self.engine(design | {k: design[k] + h * unit})
            if r["valid"]:
                out[k] = unit, r["metrics"], h
        return out

    def _least_step(self, design, metrics, slopes):
        """Smallest relative changes that satisfy all linearised requirements and bounds (cyclic projections)."""
        rows = []
        for m, sign, gap, scale, log in self._wanted(metrics):
            a = {}
            for k, (_, after, h) in slopes.items():
                v = after.get(m)
                if v is None or (log and v <= 0):
                    continue
                a[k] = sign * ((math.log(v / metrics[m]) if log else (v - metrics[m]) / scale) / h)
            norm = sum(x * x for x in a.values())
            if norm > 1e-12:
                rows.append((a, gap, norm))
        u = {k: 0.0 for k in slopes}
        low = {k: max(-STEP_LIMIT, (self.space.low(k) - design[k]) / slopes[k][0]) for k in u}
        high = {k: min(STEP_LIMIT, (self.space.high(k) - design[k]) / slopes[k][0]) for k in u}
        for _ in range(300):
            worst = 0.0
            for a, gap, norm in rows:
                short = gap - sum(a[k] * u[k] for k in a)
                if short > 0:
                    worst = max(worst, short)
                    for k in a:
                        u[k] = min(max(u[k] + a[k] * short / norm, low[k]), high[k])
            if worst < 1e-6:
                break
        return u

    def compensate(self, start, rounds=5):
        """Repairs ``start`` with the free continuous parameters, chosen by their sensitivities; lenses stay."""
        s, x = self.space, start
        names = [k for k in self.original if s.free(k) and s.catalogue(k) is None and not isinstance(x[k], bool) and s.high(k) > s.low(k)]
        value = self.violation_of(x)
        for _ in range(rounds if names else 0):
            now = self.engine(x)
            if value <= 0 or not now["valid"]:
                break
            slopes = self._sensitivities(x, names)
            u = self._least_step(x, now["metrics"], slopes)
            for share in (1.0, 0.5, 0.2):
                y = x | {k: s.clamp(k, x[k] + share * u[k] * slopes[k][0]) for k in u}
                v = self.violation_of(y)
                if v < 0.98 * value:
                    break
            else:
                break
            x, value = y, v
        return x, value

    def from_near_misses(self, evaluations):
        """Sensitivity steps from the closest failures with different lenses, then coordinate searches from the best of them."""
        seen, reached, stop = self.followed, [], self.engine.count + evaluations
        for x in [self.original] + [x for _, _, x in sorted(self.near, key=lambda t: t[:2])]:
            lenses = (x is self.original,) + tuple(x[k] for k in LENSES[self.kind])
            if lenses in seen or self.space.errors(x):
                continue
            seen.add(lenses)
            y, value = self.compensate(x)
            if value <= 0 and self.passes(y):
                return [self.reduce(y)]
            reached.append((value, len(reached), y))
            if len(reached) == STARTS or self.engine.count >= stop:
                break
        reached.sort(key=lambda t: t[:2])
        for i, (_, _, y) in enumerate(reached):
            left = stop - self.engine.count
            if left <= 0:
                break
            y, value = self.coordinate(y, self.violation_of, max(1, left // min(2, len(reached) - i)))
            if value > 0:
                y, value = self.compensate(y, 2)
            if value <= 0 and self.passes(y):
                return [self.reduce(y)]
        return []

    def sweep(self):
        """Every free continuous parameter alone over its whole range: finds starts on the other side of a barrier."""
        s = self.space
        base = self.original if not s.errors(self.original) else min(self.near, key=lambda t: t[:2])[2] if self.near else None
        for k in s.adjustable if base else ():
            if s.catalogue(k) is None and s.high(k) > s.low(k):
                lo, hi = s.low(k), s.high(k)
                for t in (i / (SWEEP - 1) for i in range(SWEEP)):
                    v = s.clamp(k, lo * (hi / lo) ** t if lo > 0 else lo + (hi - lo) * t)
                    if self.passes(base | {k: v}):
                        return [base | {k: v}]
        self.followed = set()
        return []

    def everything(self, most):
        """(solutions, complete): all combinations if every free parameter has listed values and there are at most ``most``."""
        names = [k for k in self.original if self.space.free(k)]
        lists = [self.space.catalogue(k) for k in names]
        if not names or None in lists or math.prod(map(len, lists)) > most:
            return [], False
        designs = [self.original]
        for k, values in zip(names, lists):
            designs = [d | {k: v} for d in designs for v in values]
        good = [d for d in designs if self.passes(d)]
        return [self.reduce(d) for d in sorted(good, key=self.key)[:REDUCED_PER_LEVEL]], True

    def widen(self, design, evaluations=60):
        """More margin: coordinate search on the capped margins, never leaving the allowed and feasible designs."""
        def merit(x):
            m = self.engine(x)["metrics"]
            if failed(self.kind, self.reqs, m):
                return math.inf
            return -sum(min(margin(q, m.get(q["metric"])), MARGIN_CAP) for q in self.reqs if q["metric"] in m)
        names = [k for k in self.original if self.space.free(k) and k not in LENSES[self.kind]]
        # A negative merit never reaches the stop value 0, so the search ends by its step size or its evaluations.
        return self.coordinate(design, merit, evaluations, names)[0]

    def robust(self, design, evaluations):
        """Larger smallest margin: coordinate search on a soft minimum of all margins; constant margins drop out."""
        def merit(x):
            if failed(self.kind, self.reqs, self.engine(x)["metrics"]):
                return math.inf
            return sum(math.exp(-min(v, ROBUST_CAP) / ROBUST_SCALE) for v in self.margins(x))
        return self.coordinate(design, merit, evaluations)[0]

