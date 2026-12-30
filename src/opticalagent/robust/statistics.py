"""Confidence bounds of a yield, and small helpers for samples.  Nothing here knows about optics."""
from __future__ import annotations

import math

import numpy as np

from optomechanicaldesigner.montecarlo import wilson

PHI = np.frompyfunc(lambda x: 0.5 * math.erfc(-x / math.sqrt(2)), 1, 1)
PASS, FAIL, INCONCLUSIVE = "PASS", "FAIL", "INCONCLUSIVE"
QUANTILES = (0.0, 0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99, 1.0)


def normal_cdf(z) -> np.ndarray:
    return np.asarray(PHI(np.asarray(z, float)), float)


def _tail(k: int, n: int, p: float) -> float:
    """P(X <= k) for a binomial number X of n trials."""
    if p <= 0:
        return 1.0
    if p >= 1:
        return 1.0 if k >= n else 0.0
    i = np.arange(0, k + 1)
    lg = np.concatenate([[0.0], np.cumsum(np.log(np.arange(1, n + 1)))])
    t = lg[n] - lg[i] - lg[n - i] + i * math.log(p) + (n - i) * math.log1p(-p)
    top = t.max()
    return min(1.0, math.exp(top) * float(np.exp(t - top).sum()))


def _bisect(f, lo: float = 0.0, hi: float = 1.0) -> float:
    """Zero of a rising function."""
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if f(mid) > 0 else (mid, hi)
    return (lo + hi) / 2


def lower_bound(passed: int, n: int, confidence: float) -> float:
    """Exact one-sided lower bound (Clopper and Pearson): with a smaller yield, this many passes or more would have a probability below 1 - confidence."""
    a = 1 - confidence
    return 0.0 if passed == 0 else _bisect(lambda p: _tail(n - passed, n, 1 - p) - a)


def upper_bound(passed: int, n: int, confidence: float) -> float:
    return 1 - lower_bound(n - passed, n, confidence)


def classify(lower: float, upper: float, target: float) -> str:
    """PASS: the lower bound meets the target.  FAIL: the upper bound is below it.  INCONCLUSIVE: the interval contains the target, so the samples do not decide."""
    return PASS if lower >= target else FAIL if upper < target else INCONCLUSIVE


def yield_of(ok: np.ndarray) -> dict:
    k, n = int(ok.sum()), len(ok)
    return {"yield": k / n, "passed": k, "samples": n, "wilson95": list(wilson(k, n))}


def paired(a: np.ndarray, b: np.ndarray) -> dict:
    """Yield of a minus yield of b for the same random numbers, with a normal 95 % interval from the pairs that disagree."""
    n, only_a, only_b = len(a), int((a & ~b).sum()), int((b & ~a).sum())
    d = (only_a - only_b) / n
    h = 1.959964 * math.sqrt(max(only_a + only_b - (only_a - only_b) ** 2 / n, 1.0)) / n
    return {"difference": d, "interval95": [d - h, d + h], "only_first_passes": only_a, "only_second_passes": only_b, "samples": n}


def spread(v: np.ndarray) -> dict | None:
    """Mean, standard deviation and quantiles of the finite values."""
    v = v[np.isfinite(v)]
    if not len(v):
        return None
    return {"mean": float(v.mean()), "std": float(v.std(ddof=1)) if len(v) > 1 else 0.0, "quantiles": {f"{q:g}": float(x) for q, x in zip(QUANTILES, np.quantile(v, QUANTILES))}, "calculated": len(v)}


def histogram(v: np.ndarray, bins: int = 40) -> dict | None:
    v = v[np.isfinite(v)]
    if not len(v):
        return None
    lo, hi = np.quantile(v, (0.001, 0.999))
    lo, hi = (float(lo), float(hi)) if hi > lo else (float(lo) - 0.5, float(hi) + 0.5)
    c, e = np.histogram(np.clip(v, lo, hi), bins, (lo, hi))
    return {"edges": [float(x) for x in e], "counts": [int(x) for x in c], "note": "the outer bins also hold the 0.1 % beyond each end"}


def margin_histogram(v: np.ndarray) -> dict | None:
    """Histogram of margins with a boundary exactly at 0, so that no bar mixes passing and failing values."""
    v = v[np.isfinite(v)]
    if not len(v):
        return None
    hi = float(v.max()) * (1 + 1e-9)
    if hi > 0:
        step, first, last = hi / 15, -30, 15
    else:
        step, first, last = max(-float(np.quantile(v, 0.001)), 1e-9) / 30, -30, 0
    e = [i * step for i in range(first, last + 1)]
    c = np.histogram(v[v >= e[0]], e)[0]
    return {"edges": e, "counts": [int(x) for x in c], "below": int((v < e[0]).sum()), "note": "below counts the values under the first edge"}


__all__ = ["FAIL", "INCONCLUSIVE", "PASS", "classify", "histogram", "lower_bound", "margin_histogram", "normal_cdf", "paired", "spread", "upper_bound", "wilson", "yield_of"]
