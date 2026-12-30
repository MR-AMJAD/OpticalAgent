"""Three-state decision of the alignment study: PASS, FAIL or INCONCLUSIVE.

One family of statements shares the error probability: with m statements, every one-sided Clopper-Pearson bound has the confidence
1 - (1 - confidence) / m, so that all of them hold together.  The verified conditions are one family, the points of the property curves
a second one, and the points of the curves for other direction limits a third one."""
from __future__ import annotations

from ..robust import statistics as st
from ..robust.statistics import FAIL, INCONCLUSIVE, PASS

RULE = ("PASS: the lower confidence bound meets the required yield", "FAIL: the upper confidence bound is below it", "INCONCLUSIVE: the interval contains it; these samples do not decide")
CURVE, VERIFIED = "curve", "verification"


def shared(confidence: float, statements: int) -> float:
    """Confidence of each bound, so that all statements hold together with ``confidence``."""
    return 1 - (1 - confidence) / statements


def decide(passed: int, samples: int, target: float, each: float) -> dict:
    lo, hi = st.lower_bound(passed, samples, each), st.upper_bound(passed, samples, each)
    state = st.classify(lo, hi, target)
    text = {PASS: f"the lower bound {100 * lo:.2f} % meets the required {100 * target:g} %", FAIL: f"the upper bound {100 * hi:.2f} % is below the required {100 * target:g} %",
            INCONCLUSIVE: f"the required {100 * target:g} % lies between the bounds {100 * lo:.2f} % and {100 * hi:.2f} %; these samples do not decide it"}[state]
    return {"state": state, "text": text, "lower_bound": lo, "upper_bound": hi, "confidence_each": each}


def coarsest(levels, states, falling: bool = True) -> dict:
    """Least demanding tested level with PASS, provided that every more demanding one has PASS too, and what follows after it.

    ``falling``: a larger value is worse.  Otherwise the value is a travel; it can also be too large, and such levels are listed apart."""
    order, too_large = list(range(len(levels))), []
    if not falling:
        order = order[::-1]
        if PASS in states:
            while states[order[0]] != PASS:
                too_large.append(levels[order.pop(0)])
    n = next((k for k, i in enumerate(order) if states[i] != PASS), len(order))
    rest = order[n:]
    return {"coarsest_pass": levels[order[n - 1]] if n else None, "inconclusive": [levels[i] for i in rest if states[i] == INCONCLUSIVE],
            "first_fail": next((levels[i] for i in rest if states[i] == FAIL), None), "too_large": too_large}


def classify_levels(levels, rows: list[dict], target: float, each: float, falling: bool = True, verified: dict | None = None) -> dict:
    """Decision for every level of a curve.  ``verified``: {level: decision with new samples}, which replaces the one of the curve."""
    done = [(verified or {}).get(v) or decide(p["passed"], p["samples"], target, each) for v, p in zip(levels, rows)]
    states = [d["state"] for d in done]
    return {"states": states, "source": [VERIFIED if v in (verified or {}) else CURVE for v in levels], "bounds": [[d["lower_bound"], d["upper_bound"]] for d in done], **coarsest(levels, states, falling)}


def sentence(levels, c: dict, unit: str) -> str:
    """'PASS 70 um (verification); INCONCLUSIVE 80 um (verification); FAIL 100 um (curve)'."""
    named = lambda s, v: f"{s} {v:g} {unit} ({c['source'][list(levels).index(v)]})"                          # noqa: E731
    if c["coarsest_pass"] is None:
        out = ["no simulated level has PASS"]
    elif not c["inconclusive"] and c["first_fail"] is None:
        out = [named(PASS, c["coarsest_pass"]) + ", the least demanding simulated level"]
    else:
        out = [named(PASS, c["coarsest_pass"])]
    for source in (VERIFIED, CURVE):
        some = [f"{v:g}" for v in c["inconclusive"] if c["source"][list(levels).index(v)] == source]
        out += [f"{INCONCLUSIVE} {', '.join(some)} {unit} ({source})"] if some else []
    out += ([named(FAIL, c["first_fail"])] if c["first_fail"] is not None else [])
    return "; ".join(out + [f"too large: {named(c['states'][list(levels).index(v)], v)}" for v in c["too_large"]])


__all__ = ["CURVE", "FAIL", "INCONCLUSIVE", "PASS", "RULE", "VERIFIED", "classify_levels", "coarsest", "decide", "sentence", "shared"]
