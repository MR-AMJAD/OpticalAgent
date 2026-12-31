"""Optimization problem ``opticalagent.optimization_problem/1``: what may be changed, what is required, and what is preferred.

A problem holds one or more architectures.  Each is a complete ``opticalagent.coupled`` configuration with variables:

* ``choice``: a list of options, each setting one or more values; for a lens also a list of catalogue ids or a catalogue query;
* ``range``: a continuous value between two limits (in the configuration, or ``planes/...`` for object and image planes);
* ``solved``: a length between two limits that follows from the optics: the adjuster is then near the middle of its travel.  With ``stock_mm`` the
  nearest stock length is taken when the adjuster can cover the rest.

A choice can also set a design rule: ``fit_housing/...`` or ``solved/use_stock``.

``requirements`` are hard.  ``preferences`` only choose between designs that meet all of them.  Nothing is relaxed.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from ..components import Catalog, value
from ..components.schema import LENSES
from ..coupled import ConfigError, example, resolve
from ..coupled.schema import TOLERANCE_BASES, _copy, _find, _num, _object
from .metrics import METRICS

SCHEMA = "opticalagent.optimization_problem/1"
DATA = Path(__file__).resolve().parent / "data"
BUDGET = {"evaluations": 6000, "robustness_designs": 150, "yield_designs": 6, "yield_samples": 400, "seed": 20261222}
TOP = {"schema", "name", "description", "architectures", "requirements", "objectives", "preferences", "tolerances", "prices", "budget"}
PLANES = {"object_distance_mm", "image_distance_mm", "half_angle_mrad", "field_radius_mm"}
VARIABLES = {"choice": {"options", "lens", "components", "query"}, "range": {"path", "min", "max", "start"}, "solved": {"path", "min", "max", "step_mm", "stock_mm"}}
QUERY = {"kinds", "classes", "manufacturer", "efl_range_mm", "min_clear_aperture_mm", "coated_for_nm", "diameter_mm"}


class ProblemError(ValueError):
    """The problem cannot be used; ``errors`` lists every reason."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def problems() -> list[str]:
    return sorted(p.stem for p in DATA.glob("*.json"))


def problem(name: str) -> dict:
    """A synthetic benchmark problem that is part of the package."""
    if name not in problems():
        raise KeyError(f"no problem {name!r}; available: {', '.join(problems())}")
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def _keys(errs, where, obj, allowed, needed=()) -> bool:
    if not isinstance(obj, dict):
        errs.append(f"{where}: must be an object")
        return False
    n = len(errs)
    errs += [f"{where}/{k}: unknown entry" for k in obj if k not in allowed] + [f"{where}/{k}: missing" for k in needed if k not in obj]
    return len(errs) == n


def _text(x) -> bool:
    return isinstance(x, str) and bool(x.strip())


def _known(x, better=False) -> bool:
    """x is the name of a metric, and one with a better direction when asked."""
    return isinstance(x, str) and x in METRICS and (METRICS[x][1] is not None or not better)


def _query(errs, where, q) -> None:
    if not _keys(errs, where, q, QUERY):
        return
    for k, x in q.items():
        if k in ("kinds", "classes"):
            ok = isinstance(x, list) and x and all(_text(y) for y in x)
        elif k == "efl_range_mm":
            ok = isinstance(x, list) and len(x) == 2 and all(_num(y) for y in x) and x[0] <= x[1]
        else:
            ok = _text(x) if k == "manufacturer" else _num(x) and x > 0
        if not ok:
            errs.append(f"{where}/{k}: " + {"kinds": "must be a list of names", "classes": "must be a list of names", "efl_range_mm": "must be two numbers in rising order",
                                            "manufacturer": "must be a name"}.get(k, "must be a positive number"))


def _variable(errs, where, v, config, planes, rules) -> None:
    kind = v.get("kind") if isinstance(v, dict) else None
    if not isinstance(kind, str) or kind not in VARIABLES:
        errs.append(f"{where}/kind: must be one of {', '.join(VARIABLES)}")
        return
    if not _keys(errs, where, v, VARIABLES[kind] | {"kind", "name"}, ("name",) if kind == "choice" else ("name", "path", "min", "max")):
        return
    if not _text(v["name"]):
        errs.append(f"{where}/name: must be a text")

    def path(p, number=True):
        try:
            if isinstance(p, str) and p in rules:                                                   # design rules can be chosen, not varied continuously
                if number:
                    raise ConfigError([f"{p}: can only be set by a choice"])
                return
            if isinstance(p, str) and p.startswith("planes/"):
                if p[7:] not in (planes or {}):
                    raise ConfigError([f"{p}: no such value in planes"])
                return
            box, key = _find(config, p) if isinstance(p, str) else _find({}, "")
            if number and not _num(box[key]):
                raise ConfigError([f"{p}: is not a number"])
        except ConfigError as exc:
            errs.extend(f"{where}: {e}" for e in exc.errors)
    if kind == "choice":
        ways = [k for k in ("options", "components", "query") if k in v]
        if len(ways) != 1 or (ways != ["options"]) != ("lens" in v):
            errs.append(f"{where}: needs either options, or lens with components or query")
        elif ways == ["options"]:
            if not isinstance(v["options"], list) or not v["options"]:
                errs.append(f"{where}/options: must be a list with at least one entry")
                return
            for i, o in enumerate(v["options"], 1):
                if _keys(errs, f"{where}/options/{i}", o, {"label", "set"}, ("label", "set")) and _keys(errs, f"{where}/options/{i}/set", o["set"], o["set"]):
                    if not _text(o["label"]):
                        errs.append(f"{where}/options/{i}/label: must be a text")
                    for p in o["set"]:
                        path(p, False)
        else:
            if v["lens"] not in [e["id"] for e in config["lenses"]]:
                errs.append(f"{where}/lens: no lens {v['lens']!r}")
            if ways == ["query"]:
                _query(errs, f"{where}/query", v["query"])
            elif not isinstance(v["components"], list) or not v["components"] or not all(_text(x) for x in v["components"]):
                errs.append(f"{where}/components: must be a list with at least one component id")
        return
    path(v["path"])
    if not (_num(v["min"]) and _num(v["max"]) and v["min"] < v["max"]):
        errs.append(f"{where}: min must be a number below max")
    elif kind == "range" and "start" in v and not (_num(v["start"]) and v["min"] <= v["start"] <= v["max"]):
        errs.append(f"{where}/start: must lie between min and max")
    if kind == "solved":
        if not config.get("target"):
            errs.append(f"{where}: a solved length needs a target with an adjuster in the configuration")
        if "step_mm" not in v and "stock_mm" not in v:
            errs.append(f"{where}: needs step_mm, stock_mm or both")
        if "step_mm" in v and not (_num(v["step_mm"]) and v["step_mm"] > 0):
            errs.append(f"{where}/step_mm: must be positive")
        if "stock_mm" in v and not (isinstance(v["stock_mm"], list) and v["stock_mm"] and all(_num(x) and x > 0 for x in v["stock_mm"])):
            errs.append(f"{where}/stock_mm: must be a list of positive lengths")


def _rules(errs, p) -> None:
    for i, r in enumerate(p.get("requirements", []), 1):
        w = f"requirements/{i}"
        if _keys(errs, w, r, {"metric", "min", "max", "target", "tolerance"}, ("metric",)):
            if not _known(r["metric"]):
                errs.append(f"{w}/metric: unknown metric {r['metric']!r}")
            if any(k in r and not _num(r[k]) for k in ("min", "max", "target", "tolerance")):
                errs.append(f"{w}: limits must be numbers")
            elif ("target" in r) != ("tolerance" in r) or not ({"min", "max", "target"} & set(r)) or ("target" in r and {"min", "max"} & set(r)):
                errs.append(f"{w}: needs min, max or both, or target with tolerance")
            elif r.get("tolerance", 1) <= 0:
                errs.append(f"{w}/tolerance: must be positive")
    obj = p.get("objectives")
    if not isinstance(obj, list) or not obj or not all(_known(o, better=True) for o in obj):
        errs.append("objectives: must be a list of metrics that have a better direction: " + ", ".join(k for k, m in METRICS.items() if m[1]))
    elif len(set(obj)) != len(obj):
        errs.append("objectives: a metric is listed twice")
    elif "predicted_yield" in obj:
        errs.append("objectives: predicted_yield is estimated for a few designs only; use robustness_sigma as the objective")
    for i, r in enumerate(p.get("preferences", []), 1):
        w = f"preferences/{i}"
        if _keys(errs, w, r, {"metric", "weight", "aim"}, ("metric", "weight")):
            if not _known(r["metric"], better=True):
                errs.append(f"{w}/metric: must be a metric that has a better direction")
            if not _num(r["weight"]) or r["weight"] < 0 or ("aim" in r and not _num(r["aim"])):
                errs.append(f"{w}: weight must be a number of 0 or more, aim a number")


def validate(p: dict) -> list[str]:
    """Every reason why the problem cannot be used."""
    errs: list[str] = []
    if not _keys(errs, "problem", p, TOP, ("schema", "name", "architectures", "requirements", "objectives")):
        return errs
    if p["schema"] != SCHEMA:
        errs.append(f"schema: must be {SCHEMA}")
    if not _text(p["name"]) or not isinstance(p.get("description", ""), str):
        errs.append("name, description: must be texts")
    for k in ("architectures", "requirements", "preferences", "tolerances"):
        if not isinstance(p.get(k, []), list):
            return [*errs, f"{k}: must be a list"]
    _rules(errs, p)
    if not p["architectures"]:
        errs.append("architectures: must hold at least one entry")
    names = [a.get("name") for a in p["architectures"] if isinstance(a, dict)]
    if len({str(n) for n in names}) != len(p["architectures"]):
        errs.append("architectures: every one needs its own name")
    for a in p["architectures"]:
        w = f"architectures/{a.get('name') if isinstance(a, dict) else a}"
        if not _keys(errs, w, a, {"name", "config", "variables", "planes", "fit_housing"}, ("name", "config", "variables")):
            continue
        if not _text(a["name"]):
            errs.append(f"{w}/name: must be a text")
        try:
            config = example(a["config"]) if isinstance(a["config"], str) else a["config"]
            resolve(config)
        except KeyError as exc:
            errs.append(f"{w}/config: {exc.args[0]}")
            continue
        except ConfigError as exc:
            errs += [f"{w}/config: {e}" for e in exc.errors]
            continue
        planes = a.get("planes")
        if planes is not None and _keys(errs, f"{w}/planes", planes, PLANES, ("object_distance_mm", "image_distance_mm")):
            if any(not _num(x) or x < 0 for x in planes.values()):
                errs.append(f"{w}/planes: values must be numbers of 0 or more")
        fit = a.get("fit_housing")
        if fit is not None and _keys(errs, f"{w}/fit_housing", fit, {"thread_before_ring_mm", "behind_ring_mm", "step_mm"}, ("thread_before_ring_mm", "behind_ring_mm", "step_mm")):
            if not all(_num(x) and x >= 0 for x in fit.values()) or fit["step_mm"] == 0:
                errs.append(f"{w}/fit_housing: values must be 0 or more and step_mm positive")
            if not config.get("housing") or config["stack"][-1]["type"] != "ring":
                errs.append(f"{w}/fit_housing: needs a housing and a closing ring")
        if not isinstance(a["variables"], list):
            errs.append(f"{w}/variables: must be a list")
            continue
        rules = {f"fit_housing/{k}" for k in fit} if isinstance(fit, dict) else set()
        rules |= {"solved/use_stock" for v in a["variables"] if isinstance(v, dict) and v.get("kind") == "solved" and v.get("stock_mm")}
        for i, v in enumerate(a["variables"], 1):
            _variable(errs, f"{w}/variables/{v.get('name', i) if isinstance(v, dict) else i}", v, config, planes if isinstance(planes, dict) else None, rules)
        vn = [str(v.get("name")) for v in a["variables"] if isinstance(v, dict)]
        if len(set(vn)) != len(vn):
            errs.append(f"{w}/variables: a name is used more than once")
        if sum(isinstance(v, dict) and v.get("kind") == "solved" for v in a["variables"]) > 1:
            errs.append(f"{w}/variables: only one solved length is supported")
    for i, t in enumerate(p.get("tolerances", []), 1):
        rest = {k: v for k, v in t.items() if k != "relative"} if isinstance(t, dict) else t
        if _object(errs, f"tolerances/{i}", rest, "tolerance"):
            if not isinstance(t.get("relative", False), bool):
                errs.append(f"tolerances/{i}/relative: must be true or false")
            if t["distribution"] == "normal" and not t.get("sigma_k"):
                errs.append(f"tolerances/{i}/sigma_k: needed for a normal distribution")
            if t["basis"] not in TOLERANCE_BASES:
                errs.append(f"tolerances/{i}/basis: unknown")
    if _keys(errs, "prices", p.get("prices", {}), p.get("prices", {})):
        for cid, r in p.get("prices", {}).items():
            if _keys(errs, f"prices/{cid}", r, {"value", "currency", "source", "date"}, ("value", "currency", "source", "date")):
                if not _num(r["value"]) or r["value"] < 0 or not all(isinstance(r[k], str) and r[k].strip() for k in ("currency", "source", "date")):
                    errs.append(f"prices/{cid}: needs a value, a currency, the source of the price and its date")
        if len({r.get("currency") for r in p.get("prices", {}).values() if isinstance(r, dict)}) > 1:
            errs.append("prices: all prices must have the same currency")
    if _keys(errs, "budget", p.get("budget", {}), BUDGET):
        if any(not isinstance(x, int) or isinstance(x, bool) or x < (1 if k in ("evaluations", "yield_samples") else 0) for k, x in p.get("budget", {}).items()):
            errs.append("budget: values must be whole numbers; evaluations and yield_samples at least 1")
    return errs


def limits(p: dict) -> list[dict]:
    """Requirements as (metric, lower limit, upper limit)."""
    out = []
    for r in p["requirements"]:
        lo, hi = (r["target"] - r["tolerance"], r["target"] + r["tolerance"]) if "target" in r else (r.get("min"), r.get("max"))
        out.append({"metric": r["metric"], "min": lo, "max": hi, "target": r.get("target")})
    return out


def _options(v: dict, catalog: Catalog) -> list[dict]:
    if "options" in v:
        return v["options"]
    if "components" in v:
        ids = v["components"]
        for i in ids:
            try:
                ok = catalog.get(i)["kind"] in LENSES
            except KeyError:
                ok = False
            if not ok:
                raise ProblemError([f"{v['name']}: no lens {i!r} in the catalogue"])
    else:
        q = dict(v["query"])
        dia = q.pop("diameter_mm", None)
        r = catalog.select(**q)
        ids = sorted(x["id"] for x in r["match"] + r["unknown"])            # incomplete records stay in and end as undetermined, never silently away
        ids = [i for i in ids if dia is None or value(catalog.get(i), "diameter_mm") in (None, dia)]
        if not ids:
            raise ProblemError([f"{v['name']}: the catalogue has no lens for this query"])
    return [{"label": i.split("/")[-1], "set": {f"lenses/{v['lens']}/component": i}} for i in ids]


def prepare(p: dict, catalog: Catalog | None = None) -> dict:
    """Validated copy with full configurations and explicit option lists.  Raises ``ProblemError``."""
    errs = validate(p)
    if errs:
        raise ProblemError(errs)
    out, catalog = _copy(p), catalog or Catalog.load()
    out["budget"] = BUDGET | out.get("budget", {})
    for a in out["architectures"]:
        if isinstance(a["config"], str):
            a["config"] = example(a["config"])
        a["config"]["tolerances"] = []                                      # tolerances belong to the problem, so all designs get the same rules
        for v in a["variables"]:
            if v["kind"] == "choice":
                v["options"] = _options(v, catalog)
        a["combinations"] = math.prod(len(v["options"]) for v in a["variables"] if v["kind"] == "choice")
    return out
