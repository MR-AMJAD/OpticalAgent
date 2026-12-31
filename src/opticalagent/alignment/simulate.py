"""Many assemblies: hidden parts -> ideal compensation or practical alignment -> judgement by the calculation of ``opticalagent.robust``."""
from __future__ import annotations

import hashlib
import math

import numpy as np
from opticalagent_core.digest import digest

from ..coupled import checks as ck
from ..coupled import optics as op
from ..coupled.engine import required_lateral
from ..coupled.layout import place
from ..coupled.schema import _copy
from ..robust.asbuilt import NOT_AS_BUILT, PURPOSES, AsBuilt, stream
from ..robust.statistics import normal_cdf
from .bench import Bench, Replay, observables
from .procedure import align

BLOCK = 250
CONDITIONS = {"none": "nothing adjusted; preset lengths with the setting error of the robust study", "ideal": "exact compensation from the true errors, no setting error; an upper bound that no bench can reach",
              "stated": "exact compensation plus the setting errors of the robust study", "practical": "procedure with simulated observations"}
CENTRATION = {
    "deviation": "the stated angle is the deviation of a ray through the middle of the lens edge: displacement = f angle (used by the robust study)",
    "total_deviation": "the stated angle is the full opening of the circle that the beam draws while the lens turns: displacement = f angle / 2",
    "surface_tilt": "the stated angle is the tilt of the curved surface, or the wedge: deviation = (n - 1) angle, displacement = f (n - 1) angle",
    "half_deviation": "the stated angle is only half of the deviation: displacement = 2 f angle; a pessimistic assumption",
    "uncertain": "the factor itself is not known: between 1/2 and 2, uniform in its logarithm, the same for both lenses of an assembly"}
USE = ("moves", "rounds", "rework", "accepted", "stop_felt", "smallest_gap_mm", "lateral_error_mm", "axial_change_mm", "lateral_place_mm", "path_ok",
       "pointing_x_mrad", "pointing_y_mrad", "curvature_per_m")


def known(a: AsBuilt, hw: dict, limits: dict, lateral: bool = True) -> dict:
    """The data sheet for the procedure: calculated from the design on paper and the stated properties of the hardware, never from an assembly."""
    c, o = _copy(a.config), hw["observation"]
    part, n = next(p for p in c["stack"] if p.get("id") == a.adjuster["id"]), math.sqrt(o["readings_averaged"])
    at, y = part["length_mm"], []
    for d in (-0.1, 0.1):
        part["length_mm"] = at + d
        y.append(observables(c)[0])
    part["length_mm"] = at
    per = (y[1] - y[0]) / 0.2
    # curvature at which the far-field angle of this beam reaches the allowed ratio r: |C| = sqrt(r^2 - 1) / (zr of a waist with the output size)
    surf = op.surfaces(c, place(c, 1))
    beam = op.Beam(c["source"], surf)
    w = beam.at(surf[-1]["z"])["radius_mm"]
    ratio = limits.get("divergence_ratio") or 1.02
    out = {"axes": {"axial": {"per_mm": per, "backlash_mm": hw["axial"]["backlash_mm"], "ignore_mm": max(hw["axial"]["resolution_mm"] / 2, 2 * hw["axial"]["repeatability_mm"], 2 * o["curvature_noise_per_m"] / n / abs(per))}},
           "curvature_limit_per_m": 1e3 * math.sqrt(ratio ** 2 - 1) * beam.lam * beam.m2 / (math.pi * w * w), "pointing_limit_mrad": limits["pointing_mrad"]}
    if a.lateral and lateral:
        k, h = required_lateral(c)["factor_mrad_per_mm"], hw["lateral"]
        for x in ("x", "y"):
            out["axes"][x] = {"per_mm": k, "backlash_mm": h["backlash_mm"], "ignore_mm": max(h["resolution_mm"] / 2, 2 * h["repeatability_mm"], 2 * o["pointing_noise_mrad"] / n / abs(k))}
    return out


def _factor(a: AsBuilt, definition: str, u: float) -> dict:
    """Displacement for the stated angle, relative to focal length times angle, for each lens."""
    out = {}
    for e in a.config["lenses"]:
        n = e["prescription"]["indices"][0]
        out[e["id"]] = {"deviation": 1.0, "total_deviation": 0.5, "surface_tilt": n - 1, "half_deviation": 2.0, "uncertain": 2.0 ** (2 * u - 1)}[definition]
    return out


_KEPT: dict = {}


def _keep(key, make):
    """The last few sets of random numbers, because the blocks of one curve need the same parts again."""
    if key not in _KEPT:
        if len(_KEPT) >= 6:
            _KEPT.pop(next(iter(_KEPT)))
        _KEPT[key] = make()
    return dict(_KEPT[key])


def _bench_numbers(seed: int, purpose: str, n: int) -> dict:
    z = lambda t: stream(seed, purpose, "bench " + t, n)                                                       # noqa: E731
    return {"phase": normal_cdf(np.stack([z(f"phase {i}") for i in range(3)], 1)), "play": normal_cdf(np.stack([z(f"play {i}") for i in range(3)], 1)),
            "mix": np.stack([z(f"mix {i}") for i in range(9)], 1).reshape(n, 3, 3), "bias": np.stack([z(f"bias {i}") for i in range(3)], 1), "gain": np.stack([z(f"gain {i}") for i in range(3)], 1)}


def _rng(seed: int, purpose: str, i: int):
    key = int.from_bytes(hashlib.sha256(b"bench events").digest()[:8], "big")
    return np.random.default_rng(np.random.SeedSequence([seed, PURPOSES[purpose], key, i]))


def change(design: dict, point: dict) -> dict:
    """The design with another travel of an adjuster."""
    if not {"lateral_travel_mm", "axial_half_travel_mm"} & set(point):
        return design
    c = _copy(design["config"])
    for p in c["stack"]:
        if p.get("lateral_travel_mm") and "lateral_travel_mm" in point:
            p["lateral_travel_mm"] = point["lateral_travel_mm"]
        if p.get("id") == c["target"]["adjuster"] and "axial_half_travel_mm" in point:
            mid = sum(p["travel_mm"]) / 2
            p["travel_mm"] = [mid - point["axial_half_travel_mm"], mid + point["axial_half_travel_mm"]]
    return {**design, "config": c}


class Line:
    """Assemblies of one design under one set of assumptions (a ``point``)."""

    def __init__(self, arch, design: dict, variation: list[dict], point: dict, seed: int, purpose: str, n: int):
        self.p, self.seed, self.purpose = point, seed, purpose
        self.a = a = AsBuilt(arch, change(design, point), variation)
        self.side = bool(a.lateral) and point.get("lateral", True)            # False: the lateral adjuster exists but nobody uses it
        self.x = _keep(digest([a.rows, seed, purpose, n, point.get("common")]), lambda: a.draw(seed, purpose, n, (), point.get("common"))[0])
        k = point.get("setting_scale", 1.0)
        for name in ("axial_setting", "lateral_setting"):
            if name in self.x and k != 1.0 and (name == "lateral_setting" or point.get("scale_axial", True)):
                self.x[name] = self.x[name] * k
        self._centration(n)
        self.z = _keep((seed, purpose, n), lambda: _bench_numbers(seed, purpose, n))
        if "bias" in point:                                                     # one bench with one constant error builds the whole batch
            self.z["bias"] = np.tile(np.array(point["bias"], float), (n, 1))
        self.limit = point.get("pointing_limit_mrad") or next((min(abs(q["min"]), abs(q["max"])) for q in arch.limits if q["metric"] == "output_pointing_mrad"), math.inf)
        ratio = next((q["max"] for q in arch.limits if q["metric"] == "divergence_ratio"), None)
        self.known = known(a, point["hardware"], {"divergence_ratio": ratio, "pointing_mrad": self.limit}, self.side) if point["condition"] == "practical" else None

    def _centration(self, n: int) -> None:
        kind, size = self.p.get("centration", "deviation"), self.p.get("centration_size", "as_stated")
        if kind == "deviation" and size == "as_stated":
            return
        u = normal_cdf(stream(self.seed, self.purpose, "centration factor", n))
        for r in self.a.rows:
            if r["parameter"] != "lens_centration":
                continue
            v = self.x[r["name"]]
            if size == "at_limit":                                              # every lens as bad as its record allows, in a random direction
                v = v / np.hypot(v[:, 0], v[:, 1])[:, None] * r["half"]
            self.x[r["name"]] = v * np.array([_factor(self.a, kind, q)[r["part"]] for q in u])[:, None]

    def bench(self, i: int) -> tuple[Bench, dict]:
        """Assembly i on the bench, and its values."""
        a, x = self.a, {k: v[i] for k, v in self.x.items()}
        c, moved = a.build(x)
        return Bench(c, moved, a.lateral["lens"] if self.side else None, a.lateral["id"] if self.side else None, a.adjuster["id"], self.p["hardware"], {k: v[i] for k, v in self.z.items()}, _rng(self.seed, self.purpose, i)), x

    def one(self, i: int) -> dict:
        kind = self.p["condition"]
        use = dict.fromkeys(USE, math.nan)
        if kind == "practical":
            b, _ = self.bench(i)
            r = align(b.port(), self.known, self.p["procedure"])
            c = b.c
            use |= {k: float(r[k]) for k in ("moves", "rounds", "rework", "accepted", "stop_felt")} | {"smallest_gap_mm": b.gap if b.lens else math.nan, "path_ok": 1.0, "axial_change_mm": b.pos[0] - b.start[0]}
            if self.p.get("check_path"):
                use["path_ok"] = float(not self._path(b))
            log = b.log
        else:
            c, moved = self.a.build(x := {k: v[i] for k, v in self.x.items()})
            log = None
            if kind == "none":                                                    # preset length with its setting error, as in the robust study
                next(p for p in c["stack"] if p.get("id") == self.a.adjuster["id"])["length_mm"] += float(x.get("axial_setting", 0.0))
            else:
                x = {k: v for k, v in x.items() if kind == "stated" or k not in ("axial_setting", "lateral_setting")}
                q = self.a.set_axial(c, x)
                use["stop_felt"] = float(q["limited"])
                if self.side:
                    use["stop_felt"] = max(use["stop_felt"], float(self.a.set_lateral(c, moved, x)["limited"]))
        j = self.a._judge(c)
        failed = [f for f in j["failed"] if f != "output_pointing_mrad"]
        use["curvature_per_m"], use["pointing_x_mrad"], use["pointing_y_mrad"] = observables(c)
        size = math.hypot(use["pointing_x_mrad"], use["pointing_y_mrad"])
        if size > self.limit * (1 + 1e-9):
            failed.append("output_pointing_mrad")
        if self.a.lateral:                                                      # distance from the place that this assembly would need
            t, e = required_lateral(c), next(q for q in c["lenses"] if q["id"] == self.a.lateral["lens"])
            use["lateral_error_mm"] = math.dist(t["required_mm"], (e["decenter_mm"], e["decenter_y_mm"]))
        if kind == "practical" and self.side:
            use["lateral_place_mm"] = math.hypot(*b.pos[1:])
        return {"ok": not failed, "failed": failed, "use": [float(use[k]) for k in USE], "magnification": j["metrics"].get("magnification", math.nan), "divergence_ratio": j["metrics"].get("divergence_ratio", math.nan), "log": log, "config": c}

    def _path(self, b: Bench) -> list[str]:
        """Mechanical limits that are broken at the ends of the axial path of the adjustment."""
        bad, now = [], b.part["length_mm"]
        for z in b.reach:
            b.part["length_mm"] = z
            bad += [r["check"] for r in ck.mechanical(b.c, place(b.c, 1), None, None) if r["state"] == "fail" and r["check"] not in NOT_AS_BUILT]
        b.part["length_mm"] = now
        return bad + (["cell touches the bore"] if b.lens and b.gap <= 0 else [])


def block(job: dict) -> dict:
    line = Line(job["arch"], job["design"], job["variation"], job["point"], job["seed"], job["purpose"], job["samples"])
    rows = [line.one(i) for i in range(job["start"], job["stop"])]
    return {"ok": [r["ok"] for r in rows], "failed": [r["failed"] for r in rows], "use": [r["use"] for r in rows], "metrics": [[r["magnification"], r["divergence_ratio"]] for r in rows]}


def simulate(asked: list[tuple], variation: list[dict], n: int, seed: int, purpose: str, mapper=map) -> list[dict]:
    """``asked``: (architecture, design, point).  Returns pass or fail, the reasons and the use of the adjusters for each."""
    jobs, owner = [], []
    for k, (arch, d, point) in enumerate(asked):
        small = {q: d[q] for q in ("config", "planes", "facts")}
        for s in range(0, n, BLOCK):
            jobs.append({"arch": arch, "design": small, "variation": variation, "point": point, "seed": seed, "purpose": purpose, "start": s, "stop": min(s + BLOCK, n), "samples": n})
            owner.append(k)
    parts: list[list] = [[] for _ in asked]
    for k, r in zip(owner, mapper(block, jobs)):
        parts[k].append(r)
    return [{"ok": np.array([v for b in q for v in b["ok"]], bool), "failed": [v for b in q for v in b["failed"]], "use": np.array([v for b in q for v in b["use"]], float),
             "metrics": np.array([v for b in q for v in b["metrics"]], float)} for q in parts]


def replayed(line: Line, i: int) -> bool:
    """Runs the procedure on assembly i, then once more against the transcript alone.  True when both give the same commands and result."""
    b, _ = line.bench(i)
    first = align(b.port(), line.known, line.p["procedure"])
    r = Replay(b.log)
    return align(r.port(), line.known, line.p["procedure"]) == first and r.at == len(b.log)


__all__ = ["CENTRATION", "CONDITIONS", "USE", "Line", "block", "change", "known", "replayed", "simulate"]
