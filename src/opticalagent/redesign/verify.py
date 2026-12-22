"""Final verification of one proposed design, separate from the search.

It uses the requirements as the user stated them, a new engine calculation that never comes from the search cache, and for a
yield a second Monte Carlo run with another seed and ten times the samples, because a search tends to pick lucky samples.
"""
from __future__ import annotations

from optomechanicaldesigner.engines import run_relay_tolerance

from ..diagnosis import margin, margin_table
from ..diagnosis.systems import METRICS, PARAMETERS, YIELD_SAMPLES
from .search import Engine, Exhausted, failed
from .space import Space

SECOND_SAMPLES, SECOND_SEED = 10 * YIELD_SAMPLES, 20261
COST = {"expander_tol": 1 + SECOND_SAMPLES // YIELD_SAMPLES}          # in evaluations of 2000 samples; 1 for all other kinds


def second_yield(design: dict) -> dict:
    r = run_relay_tolerance({k: design[k] for k in PARAMETERS["expander_tol"]}
                            | {"focus_adjusted": bool(design["focus_adjusted"]), "samples": SECOND_SAMPLES, "seed": SECOND_SEED})
    return {"yield": r["yield"], "wilson95": list(r["wilson95"]), "samples": SECOND_SAMPLES, "seed": SECOND_SEED}


def verify(case: dict, design: dict, engine: Engine) -> dict:
    """``case`` is the original case.  ``ok`` needs every hard requirement, bound and fixed parameter to be respected."""
    kind, reqs = case["kind"], case["requirements"]
    if engine.count + COST.get(kind, 1) > engine.limit:
        raise Exhausted("evaluation limit")
    r = engine.calculate(design)
    left = failed(kind, reqs, r["metrics"])
    unknown = [q["id"] for q in reqs if q["metric"] not in METRICS[kind]]
    out = {"requirements": [{"id": q["id"], "metric": q["metric"], "min": q.get("min"), "max": q.get("max"),
                             "unit": METRICS[kind][q["metric"]][0], "value": r["metrics"].get(q["metric"]),
                             "met": q["id"] not in left, "margin": margin(q, r["metrics"].get(q["metric"]))}
                            for q in reqs if q["metric"] in METRICS[kind]],
           "margins": margin_table(reqs, r["metrics"], METRICS[kind]), "violated": list(left), "not_evaluable": unknown, "bounds_and_fixed": Space(case).errors(design),
           "engine_errors": r["errors"], "metrics": r["metrics"], "second_monte_carlo": None}
    q = next((q for q in reqs if q["metric"] == "yield" and q.get("min") is not None), None)
    if kind == "expander_tol" and q and r["valid"]:
        engine.count += COST[kind] - 1
        out["second_monte_carlo"] = second_yield(design) | {"required": q["min"]}
        out["second_monte_carlo"]["met"] = out["second_monte_carlo"]["yield"] >= q["min"]
    second = out["second_monte_carlo"]
    out["ok"] = not (left or unknown or out["bounds_and_fixed"] or r["errors"]) and (second is None or second["met"])
    return out
