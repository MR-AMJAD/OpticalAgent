"""One manufactured assembly: random parts put together, adjusted, and judged with the same calculation as the nominal design.

Random numbers.  Every quantity has its own stream.  The stream depends on the seed, on the purpose (selection, verification or sensitivity) and on the
name of the quantity, not on the design.  Two designs therefore see the same parts as far as they share them (common random numbers), a longer
sample continues a shorter one, and verification samples never took part in a selection.

What follows from what.  The displacement of a lens is not drawn as one number.  It is the sum of its optical axis relative to its edge, its
position in the clearance of its bore, the runout of the cell, and the position of the cell in the housing.  The clearances come from the drawn
diameters, so a small lens in a large bore can move further.  This makes displacement and diameters dependent without an assumed coefficient.
"""
from __future__ import annotations

import hashlib
import math

import numpy as np

from ..components import value
from ..coupled import ConfigError
from ..coupled.engine import required_lateral, required_setting
from ..coupled.layout import LayoutError
from ..coupled.schema import _copy, _find
from ..optimize.model import Architecture, Unusable
from .statistics import normal_cdf
from .study import RECORD, SPECIAL, is_vector

PURPOSES = {"selection": 1, "verification": 2, "sensitivity": 3, "alignment_selection": 4, "alignment_sweep": 5, "alignment_verification": 6}
CONDITIONS = {"as_assembled": "every part at its nominal setting, nothing adjusted", "axial": "axial adjuster set for this assembly", "adjusted": "axial and, where the design has it, lateral adjustment"}
# the position of a lens follows from the clearance here, and the actual diameter is known, so these two checks of a nominal design have no object
NOT_AS_BUILT = {"decenter_possible", "radial_clearance_largest_lens"}
CLASS_BASIS = {"synthetic": "assumed_demonstration", "manufacturer_verified": "manufacturer_specification", "user_entered": "user_entered"}
ARCMIN = math.pi / 10800


class NoTolerance(Exception):
    """A lens record does not state a tolerance that the study takes from it."""


def stream(seed: int, purpose: str, name: str, n: int) -> np.ndarray:
    """n standard normal numbers that depend on nothing but the seed, the purpose and the name."""
    key = int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], "big")
    return np.random.default_rng(np.random.SeedSequence([seed, PURPOSES[purpose], key])).standard_normal(n)


class AsBuilt:
    def __init__(self, arch: Architecture, design: dict, variation: list[dict]):
        self.arch, self.design = arch, design
        c = self.config = _copy(design["config"])
        for e in c["lenses"]:
            e.setdefault("decenter_y_mm", 0.0), e.setdefault("tilt_y_mrad", 0.0)
            e["prescription"]["diameter_tolerance_mm"] = [0.0, 0.0]              # the drawn diameter is the actual one
        c["source"].setdefault("offset_y_mm", 0.0), c["source"].setdefault("angle_y_mrad", 0.0)
        self.cells = {p["lens"]: p for p in c["stack"] if p["type"] == "cell"}
        self.lateral = next((p for p in c["stack"] if p.get("lateral_travel_mm")), None)
        self.adjuster = next((p for p in c["stack"] if c.get("target") and p.get("id") == c["target"]["adjuster"]), None)
        self.rows, self.unused = [], []
        for v in variation:
            n = len(self.rows)
            self._expand(v)
            if len(self.rows) == n:
                self.unused.append(v["id"])

    # which quantities exist in this design ----------------------------------------------------------------------------------------------
    def _expand(self, v: dict) -> None:
        p, c = v["parameter"], self.config
        if p in SPECIAL:
            kind = SPECIAL[p][0]
            where = {"lens": [e["id"] for e in c["lenses"]], "cell": [q["id"] for q in self.cells.values()], "beam": [""],
                     "adjuster": [""] if (self.adjuster if p == "axial_setting" else self.lateral) else []}[kind]
            for w in where:
                self._add(v, f"{p}/{w}" if w else p, w, None)
            return
        paths = [p]
        for prefix, ids in (("lenses/*/", [e["id"] for e in c["lenses"]]), ("cells/*/", [q["id"] for q in self.cells.values()]),
                            ("spacers/*/", [q["id"] for q in c["stack"] if q["type"] == "spacer"])):
            if p.startswith(prefix):
                paths = [("lenses/" if prefix[0] == "l" else "stack/") + f"{i}/{p[len(prefix):]}" for i in ids]
        for path in paths:
            try:
                box, key = _find(c, path)
                self._add(v, path, path.split("/")[1], float(box[key]))
            except (ConfigError, TypeError, ValueError):
                continue

    def _add(self, v: dict, name: str, part: str, nominal: float | None) -> None:
        off, basis = v.get("offset", 0.0), v.get("basis")
        if "record_field" in v:
            e = next(e for e in self.config["lenses"] if e["id"] == part)
            r = self.arch.catalog.get(e["from_component"]) if e.get("from_component") else None
            t = value(r, v["record_field"]) if r else None
            if t is None:
                raise NoTolerance(f"{part}: the record does not state {v['record_field']}")
            basis = CLASS_BASIS[r["record_class"]]
            if isinstance(t, list):                                                 # lower and upper deviation
                off, t = (t[0] + t[1]) / 2, (t[1] - t[0]) / 2
        else:
            t = v["tolerance"] * (abs(nominal) if v.get("relative") else 1.0)
        self.rows.append({"id": v["id"], "name": name, "part": part, "parameter": v["parameter"], "vector": is_vector(v), "nominal": nominal, "offset": off, "half": t,
                          "distribution": v["distribution"], "sigma_k": v.get("sigma_k"), "common": v.get("common"), "basis": basis})

    # random numbers -----------------------------------------------------------------------------------------------------------------------
    def draw(self, seed: int, purpose: str, n: int, frozen=(), common: dict | None = None) -> tuple[dict, dict]:
        """(values, independent factors).  ``common`` replaces the shared cause of some variations; ``frozen`` variations stay at their nominal value."""
        out, factors = {}, {}
        for r in self.rows:
            parts = ("x", "y") if r["vector"] else ("",)
            link = common[r["id"]] if common and r["id"] in common else r["common"]
            z = []
            for k in parts:
                own = stream(seed, purpose, f"{r['name']}|{k}", n)
                a = link["loading"] if link else 0.0
                shared = stream(seed, purpose, f"cause {link['cause']}|{k}", n) if a else 0.0
                z.append(a * shared + math.sqrt(1 - a * a) * own)
                if r["distribution"] != "disc" and r["id"] not in frozen and r["distribution"] != "fixed":
                    if a:
                        factors[(f"shared: {link['cause']}", k)] = shared
                    if abs(a) < 1:
                        factors[(r["id"], f"{r['name']}|{k}")] = own
            d = r["distribution"]
            if r["id"] in frozen or d == "fixed":
                v = [np.zeros(n)] * len(parts)
            elif d == "normal":
                v = [q * r["half"] / r["sigma_k"] for q in z]
            elif d == "uniform":
                v = [r["half"] * (2 * normal_cdf(z[0]) - 1)]
            else:
                rad, phi = r["half"] * np.sqrt(normal_cdf(z[0])), 2 * math.pi * normal_cdf(z[1])
                v = [rad * np.cos(phi), rad * np.sin(phi)]
                factors |= {(r["id"], f"{r['name']}|{k}"): q for k, q in zip(parts, v)}
            base = 0.0 if r["nominal"] is None else r["nominal"] + (0.0 if r["id"] in frozen and r["offset"] == 0 else r["offset"])
            out[r["name"]] = np.stack(v, 1) if r["vector"] else base + v[0]
        return out, factors

    # one assembly -------------------------------------------------------------------------------------------------------------------------
    def build(self, x: dict) -> tuple[dict, tuple]:
        """(configuration before any adjustment, displacement of the lateral cell in the housing) for the values of one sample."""
        c = _copy(self.config)
        for name, v in x.items():
            if name.split("/")[0] not in SPECIAL:
                box, key = _find(c, name)
                box[key] = float(v)
        zero = (0.0, 0.0)
        s = c["source"]
        for name, a, b in (("beam_offset", "offset_mm", "offset_y_mm"), ("beam_angle", "angle_mrad", "angle_y_mrad")):
            v = x.get(name, zero)
            s[a], s[b] = s[a] + float(v[0]), s[b] + float(v[1])
        h, moved = c.get("housing"), zero
        cells = {p["lens"]: p for p in c["stack"] if p["type"] == "cell"}
        for e in c["lenses"]:
            i, p, cell = e["id"], e["prescription"], cells.get(e["id"])
            p["radii_mm"] = [r if r == "plane" else r * (1 + float(x.get(f"lens_focal_length/{i}", 0.0))) for r in p["radii_mm"]]
            bore = cell["bore_diameter_mm"] if cell else h["bore_diameter_mm"] if h else p["diameter_mm"]
            play = max(0.0, (bore - p["diameter_mm"]) / 2)
            parts = [(play, x.get(f"lens_in_bore/{i}", zero)), (self._focal(i) * ARCMIN, x.get(f"lens_centration/{i}", zero))]
            if cell:
                room = max(0.0, (h["bore_diameter_mm"] - cell["outer_diameter_mm"]) / 2) if h else 0.0
                here = tuple(room * float(q) for q in x.get(f"cell_in_housing/{cell['id']}", zero))
                parts += [(1.0, x.get(f"cell_runout/{cell['id']}", zero)), (1.0, here)]
                if self.lateral and cell["id"] == self.lateral["id"]:
                    moved = here
            t = x.get(f"lens_tilt/{i}", zero)
            e["decenter_mm"] += math.fsum(f * float(q[0]) for f, q in parts)
            e["decenter_y_mm"] += math.fsum(f * float(q[1]) for f, q in parts)
            e["tilt_mrad"], e["tilt_y_mrad"] = e["tilt_mrad"] + float(t[0]), e["tilt_y_mrad"] + float(t[1])
        return c, moved

    def _focal(self, lens: str) -> float:
        if not hasattr(self, "_f"):
            from ..coupled.lens import cardinal, matrix, ordered, radii
            self._f = {}
            for e in self.config["lenses"]:
                p = e["prescription"]
                k = cardinal(matrix(radii(p, False), ordered(p["thicknesses_mm"], False), ordered(p["indices"], False)))
                self._f[e["id"]] = abs(k["efl_mm"]) if k else 0.0
        return self._f[lens]

    def set_axial(self, c: dict, x: dict) -> dict:
        """Adjuster at the setting this assembly needs plus the setting error, or at the end of its travel."""
        a = next(p for p in c["stack"] if p.get("id") == self.adjuster["id"])
        need = required_setting(c)["required_setting_mm"]
        use = {"required_mm": need, "limited": need is None}
        if need is not None:
            lo, hi = a["travel_mm"]
            use["limited"] = not lo <= need <= hi
            a["length_mm"] = min(max(need + float(x.get("axial_setting", 0.0)), lo), hi)
        return use

    def set_lateral(self, c: dict, moved: tuple, x: dict) -> dict:
        """The cell moves to the place where the beam leaves parallel to the axis, as far as its travel and the actual clearance allow."""
        r = required_lateral(c)
        if r["required_mm"] is None:
            return {"required_mm": None, "limited": True}
        e = next(q for q in c["lenses"] if q["id"] == r["lens"])
        cell = next(p for p in c["stack"] if p.get("id") == r["cell"])
        limit = min(cell["lateral_travel_mm"], max(0.0, (c["housing"]["bore_diameter_mm"] - cell["outer_diameter_mm"]) / 2)) if c.get("housing") else cell["lateral_travel_mm"]
        now = (e["decenter_mm"], e["decenter_y_mm"])
        want = [m + n - d for m, n, d in zip(moved, r["required_mm"], now)]                   # place of the cell relative to the housing axis
        size = math.hypot(*want)
        err = x.get("lateral_setting", (0.0, 0.0))
        got = [w * min(1.0, limit / size) if size else w for w in want]
        got = [g + float(q) for g, q in zip(got, err)]
        over = math.hypot(*got)
        got = [g * min(1.0, limit / over) if over else g for g in got]
        e["decenter_mm"], e["decenter_y_mm"] = (d + g - m for d, g, m in zip(now, got, moved))
        return {"required_mm": size, "limited": size > limit}

    def _judge(self, c: dict, skip=()) -> dict:
        try:
            r = self.arch.judge(c, self.design["planes"], self.design["facts"])
        except (LayoutError, Unusable) as exc:
            return {"ok": False, "failed": ["cannot be assembled"], "margins": {}, "metrics": {}, "text": str(exc)}
        m: dict = {}
        for q in r["margins"]:
            if q["check"] not in NOT_AS_BUILT and q["check"] not in skip:
                k = q["check"] if q["check"] in ("aperture_ratio", "output_pointing_mrad") else q["name"]      # the narrowest aperture can change; a direction has no sides
                if k not in m or q["relative"] < m[k]["relative"]:
                    m[k] = q
        bad = [k for k, q in m.items() if not q["ok"]] + (["not decidable"] if r["unknown"] else [])
        o = r["result"]["optics"]
        return {"ok": not bad, "failed": bad, "margins": {k: q["relative"] for k, q in m.items()}, "text": "; ".join(r["unknown"]),
                "metrics": r["metrics"] | {"output_pointing_x_mrad": o["beam"]["output_pointing_x_mrad"], "output_pointing_y_mrad": o["beam"]["output_pointing_y_mrad"]}}

    def assembly(self, x: dict, conditions=("adjusted",)) -> dict:
        """Judgement of one sample in the asked conditions.  The configuration of the last one is under ``config``."""
        c, moved = self.build(x)
        out = {"axial": None, "lateral": None}
        try:
            if self.adjuster and "as_assembled" in conditions:
                a = next(p for p in c["stack"] if p.get("id") == self.adjuster["id"])
                before, a["length_mm"] = a["length_mm"], a["length_mm"] + float(x.get("axial_setting", 0.0))
                out["as_assembled"] = self._judge(c, ("target_reachable",))
                a["length_mm"] = before
            elif "as_assembled" in conditions:
                out["as_assembled"] = self._judge(c)
            if set(conditions) & {"axial", "adjusted"}:
                if self.adjuster:
                    out["axial_use"] = self.set_axial(c, x)
                if "axial" in conditions or ("adjusted" in conditions and not self.lateral):
                    out["axial"] = self._judge(c)
                if "adjusted" in conditions:
                    if self.lateral:
                        out["lateral_use"] = self.set_lateral(c, moved, x)
                        out["adjusted"] = self._judge(c)
                    else:
                        out["adjusted"] = out["axial"]
        except LayoutError as exc:
            out |= {k: {"ok": False, "failed": ["cannot be assembled"], "margins": {}, "metrics": {}, "text": str(exc)} for k in conditions if not out.get(k)}
        out["config"] = c
        return out


__all__ = ["CONDITIONS", "PURPOSES", "AsBuilt", "NoTolerance", "RECORD", "stream"]
