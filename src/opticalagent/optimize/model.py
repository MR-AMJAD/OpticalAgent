"""One design of a problem: chosen options and continuous values -> complete configuration -> metrics and margins."""
from __future__ import annotations

import math

from ..components import Catalog
from ..coupled import ConfigError, evaluate, resolve, with_values
from ..coupled.engine import required_setting
from ..coupled.layout import LayoutError, place
from ..coupled.schema import _copy, _find, missing
from . import metrics as mx
from .problem import limits

IGNORED = {"interference", "target_setting"}     # interference is checked for final designs; the adjuster is always at its solution


class Unusable(Exception):
    """The combination cannot be calculated; ``proven`` when that does not depend on continuous values."""

    def __init__(self, text: str, state: str):
        super().__init__(text)
        self.state = state                        # "undetermined": data missing, "infeasible": parts cannot be stacked


def _step(x: float, step: float, up: bool) -> float:
    return round((math.ceil(x / step - 1e-9) if up else math.floor(x / step + 1e-9)) * step, 9)


class Architecture:
    def __init__(self, a: dict, problem: dict, catalog: Catalog):
        self.a, self.name, self.catalog, self.problem = a, a["name"], catalog, problem
        self.choices = [v for v in a["variables"] if v["kind"] == "choice"]
        self.ranges = [v for v in a["variables"] if v["kind"] == "range"]
        self.solved = next((v for v in a["variables"] if v["kind"] == "solved"), None)
        self.limits = limits(problem)
        self.targets = {r["metric"]: r["target"] for r in self.limits if r["target"] is not None}
        self._base: dict = {}

    def base(self, pick: tuple) -> dict:
        """Resolved configuration with the options ``pick`` and everything that does not depend on continuous values."""
        if pick not in self._base:
            c, rules = _copy(self.a["config"]), {f"fit_housing/{k}": x for k, x in (self.a.get("fit_housing") or {}).items()} | {"solved/use_stock": True}
            for v, i in zip(self.choices, pick):
                for path, x in v["options"][i]["set"].items():
                    if path in rules:
                        rules[path] = x
                        continue
                    box, key = _find(c, path)
                    box[key] = x
            try:
                c = resolve(c, self.catalog)
            except ConfigError as exc:
                raise Unusable(str(exc), "infeasible") from None
            gaps = [g["path"] for g in missing(c) if g["stops_layout"] or g["path"].startswith("source/") or g["path"].endswith("/indices")]
            if gaps:
                raise Unusable("not known: " + ", ".join(gaps), "undetermined")
            self._base[pick] = {"config": c, "rules": rules, "surfaces": mx.surface_transmission(c, self.catalog), "cost": self._cost(c)}
            if len(self._base) > 256:
                self._base.pop(next(iter(self._base)))
        return self._base[pick]

    def _cost(self, c: dict):
        prices = self.problem.get("prices") or {}
        parts = [e.get("from_component") or e["id"] for e in c["lenses"]] + [p["id"] for p in c["stack"] if p["type"] != "lens"] + ([c["housing"]["id"]] if c.get("housing") else [])
        lost = [i for i in parts if i not in prices]
        return (None, "no verified price for " + ", ".join(lost)) if lost else (math.fsum(prices[i]["value"] for i in parts), "")

    def _solve(self, c: dict, rules: dict) -> tuple[dict, bool]:
        """Sets the solved length and the adjuster.  A design rule, not a search: the condition has an exact solution."""
        t = c.get("target")
        if not t:
            return c, False
        travel = next(p["travel_mm"] for p in c["stack"] if p.get("id") == t["adjuster"])
        stock = False
        if self.solved and travel:
            v, mid = self.solved, sum(travel) / 2
            for _ in range(3):                    # one round is exact for collimation; a focus in a fixed plane needs more
                now = _find(c, v["path"])[0][_find(c, v["path"])[1]]
                need = required_setting(c)["required_setting_mm"]
                if need is None:
                    return c, False
                want = now + need - mid
                near = min(v["stock_mm"] if v.get("stock_mm") and rules["solved/use_stock"] else [math.inf], key=lambda s: abs(s - want))
                stock = v["min"] <= near <= v["max"] and abs(near - want) <= (travel[1] - travel[0]) / 2
                new = near if stock else min(max(_step(want + v["step_mm"] / 2, v["step_mm"], False), v["min"]), v["max"]) if "step_mm" in v else \
                    min(v["stock_mm"], key=lambda s: abs(min(max(s, v["min"]), v["max"]) - want))
                if new == now:
                    break
                c = with_values(c, {v["path"]: new})
        need = required_setting(c)["required_setting_mm"]
        if need is not None:
            c = with_values(c, {f"stack/{t['adjuster']}/length_mm": min(max(need, travel[0]), travel[1]) if travel else need})
        return c, stock

    def _fit(self, c: dict, rules: dict) -> dict:
        """Housing length and start of its thread follow from the stack."""
        if not self.a.get("fit_housing"):
            return c
        f = {k: rules[f"fit_housing/{k}"] for k in ("thread_before_ring_mm", "behind_ring_mm", "step_mm")}
        z = next(p for p in place(c, 1)["parts"] if p["kind"] == "ring" and p["id"] == c["stack"][-1]["id"])
        return with_values(c, {"housing/thread_start_mm": _step(z["z_front_mm"] - f["thread_before_ring_mm"], f["step_mm"], False),
                               "housing/length_mm": _step(z["z_rear_mm"] + f["behind_ring_mm"], f["step_mm"], True)})

    def build(self, pick: tuple, values: tuple) -> tuple[dict, dict | None, int]:
        """(configuration, planes, number of made-to-measure parts) of a design."""
        c, rules, planes = self.base(pick)["config"], self.base(pick)["rules"], dict(self.a["planes"]) if self.a.get("planes") else None
        changes = {}
        for v, x in zip(self.ranges, values):
            if v["path"].startswith("planes/"):
                planes[v["path"][7:]] = x
            else:
                changes[v["path"]] = x
        if planes and planes.get("half_angle_mrad") is not None:
            # the beam leaves the axis in the object plane, which is the scan mirror
            changes |= {"source/angle_mrad": planes["half_angle_mrad"], "source/offset_mm": planes["object_distance_mm"] * planes["half_angle_mrad"] * 1e-3}
        c = with_values(c, changes)
        c, stock = self._solve(c, rules)
        c = self._fit(c, rules)
        return c, planes, (1 if self.solved and not stock else 0) + (1 if self.a.get("fit_housing") else 0)

    def describe(self, pick: tuple) -> dict:
        return {v["name"]: v["options"][i]["label"] for v, i in zip(self.choices, pick)}

    def judge(self, config: dict, planes: dict | None, facts: dict, full: bool = False) -> dict:
        """Metrics, margins and state of a complete configuration."""
        r = evaluate(config, self.catalog, interference=full, profile=full, resolved=not full)
        if r["layout"] is None:
            raise Unusable(r["checks"][0]["text"], r["status"])
        planes = planes and {**planes, "stop_radius_mm": next((p["aperture_diameter_mm"] / 2 for p in config["stack"] if p["type"] == "stop"), None)}
        v, why = mx.calculate(config, r, planes, facts)
        if config.get("target") and r["optics"]:
            v["spacing_sensitivity_mrad_per_mm"] = self._spacing(config, r)
        margins, unknown = [], []
        for k in r["checks"]:
            if k["check"] in IGNORED and not (full and k["check"] == "interference"):
                continue
            if k["state"] == "unknown":
                unknown.append(f"{k['check']} {k['part']}: {k['text']}")
            elif k["state"] != "not_requested" and (k["margin"] is not None or k["state"] == "fail"):
                scale = max(abs(k["limit"] or 0.0), 1.0 if k["unit"] == "mm" else 1e-12)
                m = k["margin"] if k["margin"] is not None else -1.0
                if k["state"] == "pass":
                    m = max(m, 0.0)
                margins.append({"name": f"{k['check']} {k['part']}", "check": k["check"], "margin": m, "relative": m / scale, "ok": k["state"] == "pass", "unit": k["unit"], "value": k["value"], "limit": k["limit"]})
        for q in self.limits:
            if q["metric"] in mx.LATE:
                continue
            x = v[q["metric"]]
            if x is None:
                text = why.get(q["metric"], "not available for this architecture")
                if "not focused" in text or "not afocal" in text:
                    margins.append({"name": q["metric"], "check": q["metric"], "margin": -1.0, "relative": -1.0, "ok": False, "unit": "", "value": None, "limit": q["max"] if q["min"] is None else q["min"]})
                else:
                    unknown.append(f"{q['metric']}: {text}")
                continue
            for side, m in (("min", None if q["min"] is None else x - q["min"]), ("max", None if q["max"] is None else q["max"] - x)):
                if m is not None:
                    scale = max(abs(q[side]), 1e-12)
                    m = 0.0 if -1e-9 * scale <= m < 0 else m
                    margins.append({"name": f"{q['metric']} {side}", "check": q["metric"], "margin": m, "relative": m / scale, "ok": m >= 0, "unit": mx.METRICS[q["metric"]][0], "value": x, "limit": q[side]})
        bad = [m["name"] for m in margins if not m["ok"]]
        return {"metrics": v, "reasons": why, "margins": margins, "unknown": unknown, "failed": bad, "result": r,
                "state": "infeasible" if bad else "undetermined" if unknown else "feasible"}

    def _spacing(self, c: dict, r: dict) -> float:
        from ..coupled import optics as op                       # slope of the outgoing ray per mm of the adjuster, linear in it
        path = f"stack/{c['target']['adjuster']}/length_mm"
        box, key = _find(c, path)
        s1 = op.transfer(op.surfaces(c2 := with_values(c, {path: box[key] + 1.0}), place(c2, 1)))[1][0]
        s0 = r["optics"]["system"]["matrix"][1][0]
        return 1e3 * abs(s1 - s0) * r["optics"]["beam"]["input_diameter_at_first_vertex_mm"] / 2

    def facts(self, pick: tuple, made: int) -> dict:
        b = self.base(pick)
        return {"surfaces": b["surfaces"], "cost": b["cost"], "targets": self.targets, "made_to_measure": made}

    def evaluate(self, pick: tuple, values: tuple, full: bool = False) -> dict:
        try:
            c, planes, made = self.build(pick, values)
        except LayoutError as exc:
            raise Unusable(str(exc), "infeasible") from None
        return {**self.judge(c, planes, self.facts(pick, made), full), "config": c, "planes": planes}


def violation(margins: list[dict]) -> float:
    """Sum of the relative violations; 0 for a design that meets everything."""
    return math.fsum(-m["relative"] for m in margins if not m["ok"])


__all__ = ["Architecture", "Unusable", "violation"]
