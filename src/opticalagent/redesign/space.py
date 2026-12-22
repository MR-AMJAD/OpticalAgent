"""The allowed design space of a case, and complete designs built from first-order laws for a given pair of lenses.

``favourable`` sets every other free parameter to the value that makes the requirements easiest to meet: smallest allowed
beam, smallest sufficient scan angle, ideal distances, largest apertures.  If even this design fails, the lens pair is a poor
choice.  The laws only propose; every proposal is recalculated by the engines.
"""
from __future__ import annotations

import math

from opticalagent_core.paraxial import compose, space as gap, thin_lens

from ..diagnosis.systems import BEAM_FACTOR, SEAT_LIP_MM

INSIDE = 0.01            # proposals aim 1 % inside a limit
THIN_WALL_MM = 1.65      # thinnest cell wall that leaves 1 mm of ring width in optomechanicaldesigner.assembly
GRID = 9                 # values tried for a focal length without a catalogue
LENSES = {"expander": ("f1_mm", "f2_mm"), "expander_tube": ("f1_mm", "f2_mm"), "expander_tol": ("f1_mm", "f2_mm"),
          "scan": ("scan_lens_f_mm", "tube_lens_f_mm"), "beam_focus": ("f_mm",)}
DISTANCES = ("spacing_mm", "galvo_to_scan_lens_mm", "relay_spacing_mm", "tube_to_objective_mm", "lens_to_target_mm")


class Space:
    """Bounds, catalogues and fixed parameters.  Everything that is not listed as adjustable is fixed."""

    def __init__(self, case: dict):
        self.kind, self.original, self.adjustable = case["kind"], dict(case["design"]), case.get("adjustable") or {}

    def free(self, name):
        return name in self.adjustable

    def catalogue(self, name):
        a = self.adjustable.get(name)
        return sorted(a["values"]) if a and "values" in a else None

    def low(self, name):
        a = self.adjustable.get(name)
        return self.original[name] if a is None else min(a["values"]) if "values" in a else a["min"]

    def high(self, name):
        a = self.adjustable.get(name)
        return self.original[name] if a is None else max(a["values"]) if "values" in a else a["max"]

    def clamp(self, name, value):
        """Nearest allowed value; a fixed parameter keeps its original value."""
        a = self.adjustable.get(name)
        if a is None:
            return self.original[name]
        if "values" in a:
            return min(a["values"], key=lambda v: (abs(v - value), v))
        return min(max(value, a["min"]), a["max"])

    def at_least(self, name, value):
        """Smallest allowed value that is not below ``value``, or the largest one."""
        c = self.catalogue(name)
        return min((v for v in c if v >= value), default=c[-1]) if c else self.clamp(name, value)

    def options(self, name):
        if not self.free(name):
            return [self.original[name]]
        c = self.catalogue(name)
        if c is None:
            lo, hi = self.low(name), self.high(name)
            step = [i / (GRID - 1) for i in range(GRID)]
            c = [lo * (hi / lo) ** t if lo > 0 else lo + (hi - lo) * t for t in step] + [self.original[name]]
        return sorted({v for v in c if v})

    def errors(self, design):
        """Bounds and fixed parameters that ``design`` violates.  Unchanged parameters outside their range are errors too."""
        out = [f"{k}: parameter added or removed" for k in sorted(set(design) ^ set(self.original))]
        for k, v in design.items():
            a = self.adjustable.get(k)
            if k not in self.original:
                continue
            if a is None:
                if v != self.original[k]:
                    out.append(f"{k} is fixed")
            elif "values" in a:
                if v not in a["values"]:
                    out.append(f"{k} = {v:.6g} is not an available value")
            elif not a["min"] <= v <= a["max"]:
                out.append(f"{k} = {v:.6g} is outside {a['min']:.6g} to {a['max']:.6g}")
        return out

    def changed(self, design):
        return [k for k, v in design.items() if v != self.original[k]]


def _limits(req, metric):
    q = req.get(metric, {})
    return q.get("min"), q.get("max")


def _beam_levels(req, metric, per_mm):
    """Beam diameters that put ``metric`` just inside its lower limit, in the middle and just inside its upper limit."""
    lo, hi = _limits(req, metric)
    if per_mm <= 0 or (lo is None and hi is None):
        return []
    if lo is None or hi is None:
        return [(hi * (1 - INSIDE) if lo is None else lo * (1 + INSIDE)) / per_mm]
    edge = min(INSIDE * hi, 0.25 * (hi - lo))
    return [(lo + edge) / per_mm, 0.5 * (lo + hi) / per_mm, (hi - edge) / per_mm]


def _expander(s: Space, req, f1, f2):
    d = dict(s.original) | {"f1_mm": f1, "f2_mm": f2}
    ratio = abs(f2 / f1)
    if "spacing_mm" in d:
        d["spacing_mm"] = s.clamp("spacing_mm", f1 + f2)
        ratio = abs(1 - d["spacing_mm"] / f1) or ratio
        if d["spacing_mm"] <= 0:
            return []
    elif f1 + f2 <= 0:
        return []
    beams = _beam_levels(req, "output_diameter_mm", ratio) or [s.low("input_diameter_mm"), d["input_diameter_mm"]]
    out = []
    for b in dict.fromkeys(s.clamp("input_diameter_mm", v) for v in (beams[0], beams[-1])):
        x = d | {"input_diameter_mm": b}
        if s.kind == "expander":
            x |= {k: s.high(k) for k in ("ca1_mm", "ca2_mm")}
        elif s.kind == "expander_tol":
            x |= {k: s.low(k) for k in ("focal_tolerance_rel", "spacing_tolerance_mm", "decentre_tolerance_mm")}
            x["focus_adjusted"] = True if s.free("focus_adjusted") else x["focus_adjusted"]
        else:
            x |= _tube_parts(s, req, x, b / 2, b * ratio / 2)
        out.append(x)
    return out


def _tube_parts(s, req, d, w1, w2):
    space_left, loss = _limits(req, "min_beam_clearance_mm")[0] or 0.0, _limits(req, "clip_loss_max")[1]
    x = {"tube_wall_mm": s.low("tube_wall_mm"), "wall_mm": s.clamp("wall_mm", THIN_WALL_MM)}
    for i, w in ((1, w1), (2, w2)):
        clip = w * math.sqrt(math.log(1 / loss) / 2) if loss and loss < 1 else 0.0
        dia = s.at_least(f"lens{i}_diameter_mm", 2 * (max(BEAM_FACTOR * w + space_left * 1.02, clip) + SEAT_LIP_MM))
        f, half, edge = d[f"f{i}_mm"], dia / 2, d[f"edge{i}_mm"]
        # Equi-curved lens of index 1.5: face radius |f|.  A concave lens needs edge thickness, a convex one does not.
        sag = abs(f) - math.sqrt(f * f - half * half) if abs(f) > half else 0.0
        want = max(edge, 1.0 + 2 * sag) if f < 0 else min(edge, 2.0)
        x |= {f"lens{i}_diameter_mm": dia, f"edge{i}_mm": s.clamp(f"edge{i}_mm", want)}
    return x


def _scan(s: Space, req, fs, ft):
    d = dict(s.original) | {"scan_lens_f_mm": fs, "tube_lens_f_mm": ft}
    a, r, b = "galvo_to_scan_lens_mm", "relay_spacing_mm", "tube_to_objective_mm"
    d |= {a: s.clamp(a, fs), r: s.clamp(r, fs + ft)}
    f_obj = d["tube_reference_mm"] / d["objective_magnification"]
    pupil = 2 * d["objective_NA"] * f_obj

    def matrix(x, y):
        return compose(gap(x), thin_lens(fs), gap(d[r]), thin_lens(ft), gap(y))
    (_, b0), (_, d0) = matrix(d[a], 0.0)
    d[b] = s.clamp(b, -b0 / d0) if d0 else s.clamp(b, ft)             # image of the scanner on the back aperture
    places = [d[a]]
    if not s.free(b) and s.free(a):                                   # move the scanner instead; telecentricity limits it
        (a0, b0), _ = matrix(0.0, d[b])
        if a0:
            places = [s.clamp(a, fs + share * (-b0 / a0 - fs)) for share in (1.0, 0.5, 0.0)]
    return [x for v in dict.fromkeys(places) for x in _scan_rest(s, req, d | {a: v}, matrix(v, d[b]), f_obj, pupil)]


def _scan_rest(s, req, d, m, f_obj, pupil):
    (A, _), (_, D) = m
    if not A or not D or min(d[k] for k in ("galvo_to_scan_lens_mm", "relay_spacing_mm", "tube_to_objective_mm")) <= 0:
        return []
    beams = _beam_levels(req, "pupil_fill", abs(A) / pupil)
    d["beam_diameter_galvo_mm"] = s.clamp("beam_diameter_galvo_mm", beams[0] if beams else d["beam_diameter_galvo_mm"])
    field = _limits(req, "fov_full_um")[0]
    if field:
        d["scan_half_angle_deg"] = s.clamp("scan_half_angle_deg", math.degrees(math.atan(
            field * (1 + INSIDE) / (2e3 * f_obj * abs(D)))))
    d["galvo_separation_mm"] = s.low("galvo_separation_mm")
    return [d | {k: s.high(k) for k in ("scan_lens_ca_mm", "tube_lens_ca_mm")}]


def _focus(s: Space, req, f):
    d = dict(s.original) | {"f_mm": f, "ca_mm": s.high("ca_mm")}
    lam, out = d["wavelength_nm"] * 1e-6, []
    lo, hi = _limits(req, "spot_diameter_um")
    spots = [v for v in (lo, hi) if v is not None]
    beams = [4 * lam * abs(f) / (math.pi * 1e-3 * sum(spots) / len(spots))] if spots else [d["input_diameter_mm"]]
    for b in dict.fromkeys(s.clamp("input_diameter_mm", v) for v in beams + [d["input_diameter_mm"]]):
        zr, z = math.pi * b * b / 4 / lam, d["waist_to_lens_mm"]
        waist = f + (z - f) * f * f / ((z - f) ** 2 + zr ** 2)
        out.append(d | {"input_diameter_mm": b, "lens_to_target_mm": s.clamp("lens_to_target_mm", waist)})
    return out


def favourable(s: Space, req: dict, lenses: tuple) -> list[dict]:
    build = _scan if s.kind == "scan" else _focus if s.kind == "beam_focus" else _expander
    return [d for d in build(s, req, *lenses) if not s.errors(d)]


def _possible(s: Space, req, lenses) -> bool:
    """Necessary conditions of a lens pair, with 5 % slack for small departures from the ideal distances."""
    if s.kind == "beam_focus":
        return lenses[0] > 0
    first, second = lenses
    if s.kind == "scan":
        if first <= 0 or second <= 0:
            return False
        o, m = s.original, second / first
        f_obj = o["tube_reference_mm"] / o["objective_magnification"]
        pupil = 2 * o["objective_NA"] * f_obj
        (lo, hi), field = _limits(req, "pupil_fill"), _limits(req, "fov_full_um")[0]
        longest = _limits(req, "relay_length_mm")[1]
        return ((lo is None or m * s.high("beam_diameter_galvo_mm") * 1.05 >= lo * pupil)
                and (hi is None or m * s.low("beam_diameter_galvo_mm") <= hi * pupil * 1.05)
                and (field is None or 2e3 * f_obj * math.tan(math.radians(s.high("scan_half_angle_deg"))) * 1.05 >= field * m)
                and (longest is None or 2 * (first + second) <= longest * 1.05))
    lo, hi = _limits(req, "magnification")
    m, total = abs(second / first), first + second
    longest = [v for v in (_limits(req, k)[1] for k in ("length_mm", "tube_length_mm")) if v is not None]
    return (total > 0 and (lo is None or m >= lo) and (hi is None or m <= hi)
            and (not longest or total <= min(longest) * 1.05)
            and ("spacing_mm" not in s.original or s.low("spacing_mm") <= total * 1.05 and total <= s.high("spacing_mm") * 1.05))


def lens_sets(s: Space, req: dict) -> list[tuple[int, tuple]]:
    """(number of changed lenses, focal lengths) that pass the necessary conditions, nearest to the original first."""
    names = LENSES[s.kind]
    base = tuple(s.original[k] for k in names)
    combos = [()]
    for k in names:
        combos = [c + (v,) for c in combos for v in s.options(k)]

    def far(c):
        jump = sum(abs(math.log(abs(v / o))) + (0.5 if v * o < 0 else 0.0) for v, o in zip(c, base))
        fixed = next((k for k in ("spacing_mm", "relay_spacing_mm") if k in s.original and not s.free(k)), None)
        return (abs(sum(c) - s.original[fixed]) if fixed and len(c) == 2 else 0.0, jump, c)
    out = [(sum(v != o for v, o in zip(c, base)), c) for c in combos if c != base and _possible(s, req, c)]
    return [(0, base)] + sorted(out, key=lambda x: (x[0], *far(x[1])))
