"""Pareto ranking.  Every objective is turned into a cost to be minimised; two designs that differ by less than ``SAME`` count as equal."""
from __future__ import annotations

import math

SAME = 1e-9               # relative; below this a difference is rounding, not an advantage


def dominates(a, b) -> bool:
    """``a`` is at least as good as ``b`` in every cost and clearly better in one."""
    better = False
    for x, y in zip(a, b):
        tol = SAME * max(1e-12, abs(x), abs(y))
        if x > y + tol:
            return False
        better |= x < y - tol
    return better


def equal(a, b) -> bool:
    return all(abs(x - y) <= SAME * max(1e-12, abs(x), abs(y)) for x, y in zip(a, b))


def front(costs: list) -> list[int]:
    """Indices of the designs that no other design dominates.  Of equal designs only the first is kept."""
    keep: list[int] = []
    for i in sorted(range(len(costs)), key=lambda i: (tuple(costs[i]), i)):       # a design can only be dominated by an earlier one, up to rounding
        if any(dominates(costs[k], costs[i]) or equal(costs[k], costs[i]) for k in keep):
            continue
        keep = [k for k in keep if not dominates(costs[i], costs[k])] + [i]
    return sorted(keep)


def spread(costs: list, n: int) -> list[int]:
    """Up to ``n`` indices that cover the front: the best of every objective first, then always the design farthest from those chosen."""
    if len(costs) <= n:
        return list(range(len(costs)))
    dims = range(len(costs[0]))
    lo, hi = [min(c[d] for c in costs) for d in dims], [max(c[d] for c in costs) for d in dims]
    unit = [[(c[d] - lo[d]) / (hi[d] - lo[d]) if hi[d] > lo[d] else 0.0 for d in dims] for c in costs]
    chosen: list[int] = []
    for d in dims:
        i = min(range(len(costs)), key=lambda i: (unit[i][d], sum(unit[i]), i))
        if i not in chosen and len(chosen) < n:
            chosen.append(i)
    near = [min(math.dist(u, unit[k]) for k in chosen) for u in unit]
    while len(chosen) < n:
        i = max((i for i in range(len(costs)) if i not in chosen), key=lambda i: (near[i], -i))
        chosen.append(i)
        near = [min(d, math.dist(u, unit[i])) for d, u in zip(near, unit)]
    return chosen
