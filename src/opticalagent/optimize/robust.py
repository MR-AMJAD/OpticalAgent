"""Effect of the stated tolerances on one design: first-order standard deviations of all margins, and a simulated yield.

Every simulated assembly is adjusted: the axial adjuster goes to its exact setting, or to the end of its travel.  Parameters are independent.
All designs use the same seed and the same order of parameters, so they see the same random numbers (matched comparison).
"""
from __future__ import annotations

import math

from optomechanicaldesigner.montecarlo import Toleranced, wilson
import numpy as np

from ..coupled import ConfigError, with_values
from ..coupled.engine import required_setting
from ..coupled.layout import LayoutError
from ..coupled.schema import get_value
from .model import Unusable

CAP = 10.0                # more than ten standard deviations are not distinguished


def expand(tolerances: list[dict], config: dict) -> tuple[list[Toleranced], list[str]]:
    """Tolerances for one configuration, and the entries that do not exist in it.  ``lenses/*`` stands for every lens, ``radii_mm/*`` for every
    curved surface; a relative tolerance is a fraction of the nominal value."""
    out, unused = [], []
    for t in tolerances:
        paths = [t["parameter"]]
        if paths[0].startswith("lenses/*/"):
            paths = [f"lenses/{e['id']}/{paths[0][9:]}" for e in config["lenses"]]
        full = []
        for p in paths:
            if p.endswith("/radii_mm/*"):
                try:
                    r = get_value(config, p[:-2])
                except ConfigError:
                    continue
                full += [f"{p[:-1]}{i}" for i, x in enumerate(r) if x != "plane"]
            else:
                full.append(p)
        n = len(out)
        for p in full:
            try:
                v = float(get_value(config, p))
            except ConfigError:
                continue
            out.append(Toleranced(p, v, t["tolerance"] * (abs(v) if t.get("relative") else 1.0), t["distribution"], t.get("sigma_k") or 3.0))
        if len(out) == n:
            unused.append(t["parameter"])
    return out, unused


def sigma(t: Toleranced) -> float:
    return {"normal": t.tolerance / t.sigma_k, "uniform": t.tolerance / math.sqrt(3), "fixed": 0.0}[t.distribution]


def assembled(arch, design: dict, changes: dict) -> dict:
    """Judgement of one assembly with changed values after setting the adjuster."""
    c = with_values(design["config"], changes)
    t = c.get("target")
    if t:
        need = required_setting(c)["required_setting_mm"]
        travel = next(p["travel_mm"] for p in c["stack"] if p.get("id") == t["adjuster"])
        if need is not None:
            c = with_values(c, {f"stack/{t['adjuster']}/length_mm": min(max(need, travel[0]), travel[1])})
    return arch.judge(c, design["planes"], design["facts"])


def first_order(arch, design: dict, params: list[Toleranced]) -> dict:
    """Margins divided by their standard deviations.  The larger of the two one-sided changes is used, so a kink at zero is not missed."""
    base = {m["name"]: m["margin"] for m in design["margins"]}
    var, share, calls = dict.fromkeys(base, 0.0), {k: [] for k in base}, 0
    for p in params:
        s = sigma(p)
        if s == 0:
            continue
        change = dict.fromkeys(base, 0.0)
        for sign in (1, -1):
            calls += 1
            try:
                rows = {m["name"]: m["margin"] for m in assembled(arch, design, {p.name: p.nominal + sign * s})["margins"]}
            except (LayoutError, Unusable):
                rows = {}
            for k in base:
                change[k] = max(change[k], abs(rows[k] - base[k]) if k in rows else math.inf)
        for k, d in change.items():
            var[k] += d * d
            share[k].append((d * d, p.name))
    z = {k: min(CAP, base[k] / math.sqrt(v)) if v > 0 else CAP for k, v in var.items()}
    worst = min(z, key=lambda k: (z[k], k)) if z else None
    drivers = sorted(share[worst], reverse=True)[:3] if worst else []
    return {"robustness_sigma": z[worst] if worst else None, "limiting_margin": worst, "calculations": calls,
            "drivers": [{"parameter": n, "share": d / var[worst]} for d, n in drivers if 0 < var[worst] < math.inf],
            "margins_in_sigma": {k: v for k, v in sorted(z.items(), key=lambda q: (q[1], q[0])) if v < CAP}}


def simulate(arch, design: dict, params: list[Toleranced], samples: int, seed: int) -> dict:
    """Passing fraction with a Wilson 95 % interval, and how often every margin was violated."""
    rng = np.random.default_rng(seed)
    cols = {p.name: p.sample(rng, samples) for p in params}
    passed, fails = 0, {}
    for i in range(samples):
        try:
            r = assembled(arch, design, {k: float(v[i]) for k, v in cols.items()})
            bad = r["failed"] + (["data missing"] if r["unknown"] else [])
        except (LayoutError, Unusable):
            bad = ["layout"]
        passed += not bad
        for b in bad:
            fails[b] = fails.get(b, 0) + 1
    return {"yield": passed / samples, "wilson95": list(wilson(passed, samples)), "passed": passed, "samples": samples, "seed": seed,
            "failures": dict(sorted(fails.items(), key=lambda q: (-q[1], q[0]))),
            "note": "estimate used to choose between designs; the final yield needs new samples that took no part in the choice"}
