"""Normalised remaining margins of the requirements.

The margin is the distance to the nearest limit as a share of the available room: half the range for a two-sided
requirement; for a one-sided one the room between the limit and the ideal value, which is 0 for an upper limit and 1 for a
fraction (transmission, yield), and the limit itself for other lower limits.  0 is on the limit, negative is a violation.
A margin is a nominal distance.  It says nothing about manufacturing, because no tolerance enters it.
"""
from __future__ import annotations

FRACTIONS = ("transmission", "yield")
PASS_FAIL = ("buildable",)


def room(q) -> tuple[float, str]:
    """(room, what it is) of a requirement; 0 when the limit gives no scale."""
    lo, hi = q.get("min"), q.get("max")
    if lo is not None and hi is not None:
        return 0.5 * (hi - lo), "half of the allowed range"
    if hi is not None:
        return abs(hi), "the limit"
    if q.get("metric") in FRACTIONS and 0 <= lo < 1:
        return 1 - lo, "the room between the limit and 1"
    return abs(lo), "the limit"


def margin(q, value) -> float:
    lo, hi = q.get("min"), q.get("max")
    if value is None:
        return -1.0
    gap = min(value - lo if lo is not None else float("inf"), hi - value if hi is not None else float("inf"))
    scale = room(q)[0]
    return gap / scale if scale else gap


def margin_table(reqs, metrics, units) -> list[dict]:
    """One row per requirement the model can calculate, the smallest margin first; pass or fail requirements have none."""
    rows = []
    for q in reqs:
        if q["metric"] not in units:
            continue
        v, binary = metrics.get(q["metric"]), q["metric"] in PASS_FAIL
        near = None
        if v is not None and not binary:
            near = "min" if q.get("max") is None or (q.get("min") is not None and v - q["min"] < q["max"] - v) else "max"
        rows.append({"id": q["id"], "metric": q["metric"], "unit": units[q["metric"]][0], "value": v, "nearest_limit": near,
                     "limit": q[near] if near else None, "absolute_margin": None if near is None else
                     (v - q["min"] if near == "min" else q["max"] - v),
                     "normalized_margin": None if near is None else margin(q, v),
                     "normalized_by": "pass or fail, no margin" if binary else "not calculated" if v is None else
                     room(q)[1] if room(q)[0] else "nothing: the limit gives no scale, the absolute margin is given",
                     "applicable": near is not None})
    return sorted(rows, key=lambda r: (not r["applicable"], r["normalized_margin"] if r["applicable"] else 0.0))
