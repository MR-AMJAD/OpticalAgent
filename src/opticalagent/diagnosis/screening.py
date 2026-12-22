"""Necessary conditions of every allowed lens set.

Each allowed set of focal lengths is tested against bounds that hold for every value of the other parameters inside their
ranges.  If every set fails at least one bound, no design exists inside the ranges; this is a proof within the model, not a
search result.  Without a finite list of focal lengths nothing is claimed.  No engine evaluation is used.
"""
from __future__ import annotations

import math

SAFETY = 1e-6            # relative room for rounding: a design exactly on a limit is never excluded
PIECES = 40              # subdivisions of the scanner distance for the length bound


def _miss(metric, reachable, text, *ids):
    return {"metric": metric, "reachable": reachable, "text": text, "ids": [i for i in ids if i]}


def _over(value, limit):
    return limit is not None and value > limit + SAFETY * abs(limit) + 1e-12


def _under(value, limit):
    return limit is not None and value < limit - SAFETY * abs(limit) - 1e-12


class _Case:
    def __init__(self, case, req, choices):
        self.req, self.choices = req, lambda n: choices(case, n)
        self.names = case["design"]

    def low(self, n):
        return min(self.choices(n))

    def high(self, n):
        return max(self.choices(n))

    def lim(self, metric, side):
        return self.req.get(metric, {}).get(side)

    def id(self, metric):
        return self.req.get(metric, {}).get("id")


def _overlap(a, b):
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    return None if lo > hi + SAFETY * (abs(hi) + 1e-9) else (lo, max(lo, hi))


def _expander_miss(c, f1, f2, room, tube, loss_room):
    """The first necessary condition that the pair misses, or None."""
    i, m = c.id, abs(f2 / f1)
    if _over(m, c.lim("magnification", "max")) or _under(m, c.lim("magnification", "min")):
        return _miss("magnification", m, "the magnification is outside its range", i("magnification"))
    if "spacing_mm" not in c.names:                      # the yield model always uses the ideal spacing
        long = _over(f1 + f2, c.lim("length_mm", "max"))
        return _miss("length_mm", f1 + f2, "the pair is too long", i("length_mm")) if long or f1 + f2 <= 0 else None
    spacing, used = (c.low("spacing_mm"), c.high("spacing_mm")), []
    if room:                                             # spacings that the defocus limit permits
        used = [i("defocus_waves"), i("output_diameter_mm")]
        spacing = _overlap(spacing, (f1 + f2 - room[0], f1 + f2 + room[1]))
        if spacing is None:
            return _miss("defocus_waves", None, "no allowed spacing is afocal enough", *used)
    name = "tube_length_mm" if tube else "length_mm"
    if _over(max(spacing[0], 0.0), c.lim(name, "max")):
        return _miss(name, spacing[0], "the pair is too long", i(name), *used)
    lam = 1e-6 * c.high("wavelength_nm")
    ends = [1 - s / f1 for s in spacing]
    ratio = (0.0 if ends[0] * ends[1] < 0 else min(map(abs, ends)), max(map(abs, ends)))
    b0, b1 = c.low("input_diameter_mm"), c.high("input_diameter_mm")
    spread = 4 * lam * max(spacing) / (math.pi * b0) if b0 > 0 else math.inf          # diffraction, at the smallest beam
    out = (b0 * ratio[0], math.hypot(b1 * ratio[1], spread))
    d0, d1 = c.lim("output_diameter_mm", "min"), c.lim("output_diameter_mm", "max")
    if _over(out[0], d1) or _under(out[1], d0):
        return _miss("output_diameter_mm", out[0] if _over(out[0], d1) else out[1], "the input beam range cannot give the output "
                     "diameter", i("output_diameter_mm"), *used)
    loss = c.lim("clip_loss_max", "max")
    if loss and 1e-12 < loss < 1:
        first = max(b0, math.sqrt(max(0.0, (d0 or 0.0) ** 2 - spread ** 2)) / ratio[1]) if ratio[1] else b0
        for beam, k in ((first, 1), (max(out[0], d0 or 0.0), 2)):
            free = c.high(f"lens{k}_diameter_mm") - loss_room if tube else c.high(f"ca{k}_mm")
            if beam > 0 and free > 0 and _over(math.exp(-2 * (free / beam) ** 2), loss):
                return _miss("clip_loss_max", math.exp(-2 * (free / beam) ** 2), f"the largest aperture {k} clips the smallest "
                             "possible beam", i("clip_loss_max"), i("output_diameter_mm"), *used)
    return None


def _scan_miss(c, fs, ft):
    i = c.id
    if fs <= 0 or ft <= 0:
        return None
    f_obj = c.low("tube_reference_mm") / c.low("objective_magnification")
    na, lam = c.low("objective_NA"), 1e-6 * c.low("wavelength_nm")
    pupil = 2 * na * f_obj
    a, b = (c.low("galvo_to_scan_lens_mm"), c.high("galvo_to_scan_lens_mm")), (c.low("tube_to_objective_mm"), c.high("tube_to_objective_mm"))
    s = (c.low("relay_spacing_mm"), c.high("relay_spacing_mm"))
    fill, used = c.lim("pupil_fill", "min"), []
    dfc = c.lim("exit_defocus_waves", "max")
    if fill and dfc is not None:
        # sag = w^2 |C / A| / (2 lambda) at the back aperture, with C = e / (fs ft) for a spacing error e
        k = 8 * lam * dfc / (fill * pupil) ** 2
        left = 1 - k * b[1] - k * ft
        if left > 0:
            e = k * ft * ft / left * (1 + SAFETY)
            used = [i("exit_defocus_waves"), i("pupil_fill")]
            s = _overlap(s, (fs + ft - e, fs + ft + e))
            if s is None:
                return _miss("exit_defocus_waves", None, "no allowed relay spacing is afocal enough", *used)
    e = [x - fs - ft for x in s]
    c0 = [x / (fs * ft) for x in e]

    def span(f):                                          # a bilinear function has its extremes at the corners
        v = [f(x, y) for x in (0, 1) for y in (0, 1)]
        return (0.0 if min(v) * max(v) < 0 else min(map(abs, v))), max(map(abs, v))
    A = span(lambda x, y: 1 - s[x] / fs + b[y] * c0[x])
    D = span(lambda x, y: 1 - s[x] / ft + a[y] * c0[x])
    beam = c.low("beam_diameter_galvo_mm"), c.high("beam_diameter_galvo_mm")
    got = beam[0] * A[0] / pupil, beam[1] * A[1] / pupil
    top = c.lim("pupil_fill", "max")
    if _over(got[0], top) or _under(got[1], fill):
        return _miss("pupil_fill", got[0] if _over(got[0], top) else got[1], "the beam range cannot give the pupil fill",
                     i("pupil_fill"), *used)
    t = [math.tan(math.radians(x)) for x in (c.low("scan_half_angle_deg"), c.high("scan_half_angle_deg"))]
    fov = c.lim("fov_full_um", "min")
    if _under(2e3 * f_obj * D[1] * t[1], fov):
        return _miss("fov_full_um", 2e3 * f_obj * D[1] * t[1], "the largest scan angle cannot give the field", i("fov_full_um"), *used)
    need = max(t[0], fov / (2e3 * f_obj * D[1])) if fov and D[1] else t[0]
    angle = [i("fov_full_um")] if fov and need > t[0] else []
    walk = 100 * math.sqrt(2) * need * A[0] * c.low("galvo_separation_mm") / 2 / pupil
    if _over(walk, c.lim("pupil_walk_pct", "max")):
        return _miss("pupil_walk_pct", walk, "even the smallest mirror separation moves the beam too far", i("pupil_walk_pct"), *angle, *used)
    tele = c.lim("telecentricity_mrad", "max")
    if tele is not None and need > 0:
        part = fs * tele / (1e3 * need)
        a = _overlap(a, (fs - part, fs + part))
        if a is None:
            return _miss("telecentricity_mrad", None, "no allowed scanner distance is telecentric enough", i("telecentricity_mrad"), *angle)
        used = used + [i("telecentricity_mrad")] + angle
    shift, near = c.lim("pupil_conjugate_shift_mm", "max"), None
    if shift is not None:
        def image(x, y):                                  # image of the scanner behind the tube lens: monotonic in x and y
            top, low = x * (1 - y / fs) + y, x * (y / (fs * ft) - 1 / fs - 1 / ft) + 1 - y / ft
            return -top / low if low < 0 else None
        cut = [a[0] + (a[1] - a[0]) * n / PIECES for n in range(PIECES + 1)]
        img = [[image(x, y) for y in s] for x in cut]
        if all(v is not None for row in img for v in row):
            near = min(min(r) for r in img) - shift, max(max(r) for r in img) + shift
            if _overlap(b, near) is None:
                return _miss("pupil_conjugate_shift_mm", None, "no allowed distance images the scanner onto the back aperture",
                             i("pupil_conjugate_shift_mm"), *used)
            length = min(cut[n] + s[0] + max(b[0], 0.0, min(*img[n], *img[n + 1]) - shift) for n in range(PIECES))
            if _over(length, c.lim("relay_length_mm", "max")):
                return _miss("relay_length_mm", length, "the relay is too long", i("relay_length_mm"), i("pupil_conjugate_shift_mm"), *used)
    if near is None and _over(a[0] + s[0] + b[0], c.lim("relay_length_mm", "max")):
        return _miss("relay_length_mm", a[0] + s[0] + b[0], "the shortest allowed distances are too long", i("relay_length_mm"), *used)
    tr = c.lim("transmission", "min")
    if tr is not None:
        w = max(beam[0], (fill or 0.0) * pupil / A[1] if A[1] else 0.0) / 2
        tube = span(lambda x, y: 1 - s[x] / fs)[0]
        best = 1.0
        for r, size in ((c.high("scan_lens_ca_mm"), w), (c.high("tube_lens_ca_mm"), w * tube), (pupil, w * A[0])):
            best *= -math.expm1(-0.5 * (r / size) ** 2) if size > 0 else 1.0          # a centred beam loses least
        if _under(best, tr - 1e-6):
            return _miss("transmission", best, "even a centred beam loses too much", i("transmission"), i("pupil_fill") if fill else None, *used)
    return None


def _focus_miss(c, f):
    i, lam = c.id, 1e-6 * c.low("wavelength_nm")
    lo, hi, used = c.low("input_diameter_mm") / 2, c.high("input_diameter_mm") / 2, []
    loss = c.lim("clip_loss_max", "max")
    if loss and 1e-12 < loss < 1:
        cap = c.high("ca_mm") / 2 * math.sqrt(2 / math.log(1 / loss))
        if _over(lo, cap):
            return _miss("clip_loss_max", math.exp(-2 * (c.high("ca_mm") / 2 / lo) ** 2), "the largest aperture clips the smallest beam",
                         i("clip_loss_max"))
        if cap < hi:
            hi, used = max(lo, cap), [i("clip_loss_max")]
    places = [(w, z) for w in (lo, hi) for z in (c.low("waist_to_lens_mm"), c.high("waist_to_lens_mm"))]
    if places[0][1] != places[1][1]:
        return None
    z = places[0][1]

    def after(w):                                         # waist radius and position behind the lens (Self's formula)
        zr = math.pi * w * w / lam
        n = (z - f) ** 2 + zr ** 2
        return abs(f) * w / math.sqrt(n), f + (z - f) * f * f / n
    small, spot = 2e3 * min(after(lo)[0], after(hi)[0]), c.lim("spot_diameter_um", "max")
    if _over(small, spot):
        return _miss("spot_diameter_um", small, "the smallest possible waist is larger than the spot", i("spot_diameter_um"), *used)
    lens = max(math.hypot(w, lam * z / (math.pi * w)) for w in (lo, hi))
    far = 2e3 * lam * max(0.0, c.low("lens_to_target_mm")) / (math.pi * lens)
    if _over(far, spot):
        return _miss("spot_diameter_um", far, "diffraction over the shortest target distance gives a larger spot", i("spot_diameter_um"), *used)
    off = c.lim("waist_offset_mm", "max")
    if off is not None:
        where = sorted(after(w)[1] for w in (lo, hi))
        if _overlap((c.low("lens_to_target_mm"), c.high("lens_to_target_mm")), (where[0] - off, where[1] + off)) is None:
            return _miss("waist_offset_mm", None, "the target cannot reach the waist", i("waist_offset_mm"), *used)
    return None


def screen(case, req, choices, room_of=None, loss_room=0.0) -> dict | None:
    """One finding if every allowed lens set misses a necessary condition, else None."""
    kind, c = case["kind"], _Case(case, req, choices)
    names = {"beam_focus": ("f_mm",), "scan": ("scan_lens_f_mm", "tube_lens_f_mm")}.get(kind, ("f1_mm", "f2_mm"))
    lists = [choices(case, n) for n in names]
    if any(isinstance(v, tuple) for v in lists):
        return None
    if kind == "scan" and any(c.low(k) != c.high(k) for k in ("objective_NA", "objective_magnification", "tube_reference_mm", "wavelength_nm")):
        return None
    sets = [()]
    for v in lists:
        sets = [x + (y,) for x in sets for y in v if y]
    missed = []
    for x in sets:
        m = (_focus_miss(c, *x) if kind == "beam_focus" else _scan_miss(c, *x) if kind == "scan" else
             _expander_miss(c, *x, room_of(*x), kind == "expander_tube", loss_room))
        if m is None:
            return None
        missed.append(m)
    if not missed:
        return None
    ids, count, single = [], {}, {m["metric"] for m in missed}
    for m in missed:
        ids += [i for i in m["ids"] if i not in ids]
        count[m["text"]] = count.get(m["text"], 0) + 1
    if not ids:
        return None
    metric, best = min(single), None
    if len(single) == 1 and all(m["reachable"] is not None for m in missed):
        q = req[metric]
        values = [m["reachable"] for m in missed]
        best = min(values, key=lambda v: max((q.get("min") or -math.inf) - v if q.get("min") is not None else -math.inf,
                                             v - q["max"] if q.get("max") is not None else -math.inf))
    n = len(sets)
    return {"law": "necessary conditions of every allowed lens set", "requirements": ids, "quantity": metric, "best_reachable": best,
            "required": next((v for v in (req[metric].get("max"), req[metric].get("min")) if v is not None), None) if metric in req else None,
            "explanation": ("The only allowed lens set misses a condition" if n == 1 else f"Each of the {n} allowed lens sets misses a condition")
            + " that no value of the other parameters inside their ranges can repair: "
            + "; ".join(f"{t} ({k})" if n > 1 else t for t, k in count.items()) + "."}
