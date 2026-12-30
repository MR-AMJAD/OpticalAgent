"""First-order optics of the placed lenses: cardinal planes, Gaussian beam, beam centre, pupils and clipping.

Every refraction happens at the surface position that the mechanics give.  Inside glass the q-parameter uses the wavelength in the glass.
The beam centre is a paraxial ray through decentred and tilted surfaces; the beam size is not affected by small displacements.
Not covered: aberrations, diffraction at the apertures, polarization, coatings and absorption.
"""
from __future__ import annotations

import math

from opticalagent_core import gaussian as g
from opticalagent_core.paraxial import apply, compose, det, space

from ..microscope.scanning import gaussian_in_disc
from .lens import cardinal, matrix, ordered, refraction


def surfaces(config: dict, layout: dict) -> list[dict]:
    """Refracting surfaces in order: position, radius, indices, lateral offset and tilt of the surface in both transverse planes."""
    out = []
    for e, x in zip(config["lenses"], layout["lenses"]):
        n = [1.0, *ordered(e["prescription"]["indices"], e["reversed"]), 1.0]
        z0, tilt, tilt_y = x["vertices_z_mm"][0], e["tilt_mrad"] * 1e-3, e.get("tilt_y_mrad", 0.0) * 1e-3
        for i, (z, r) in enumerate(zip(x["vertices_z_mm"], x["shape"]["radii"])):
            out.append({"lens": e["id"], "number": i + 1, "z": z, "radius": r, "n1": n[i], "n2": n[i + 1],
                        "offset": e["decenter_mm"] + tilt * (z - z0), "tilt": tilt,
                        "offset_y": e.get("decenter_y_mm", 0.0) + tilt_y * (z - z0), "tilt_y": tilt_y})
    return out


def _bend(s: dict, y: float, u: float, offset: float, tilt: float) -> tuple[float, float]:
    """Beam centre and slope behind a displaced and tilted surface, in one transverse plane."""
    u = s["n1"] / s["n2"] * u + (1 - s["n1"] / s["n2"]) * tilt
    if not math.isinf(s["radius"]):
        u -= (s["n2"] - s["n1"]) / (s["radius"] * s["n2"]) * (y - offset)
    return y, u


class Beam:
    """Gaussian beam and beam centre at any z.  Before the first and behind the last surface the beam continues in air."""

    def __init__(self, source: dict, surf: list[dict]):
        self.lam, self.m2 = g.nm_to_mm(source["wavelength_nm"]), source["m2"]
        q = g.propagate(g.q_at_waist(source["input_diameter_mm"] / 2, self.lam, self.m2), -source["waist_from_first_vertex_mm"])
        y, u = source["offset_mm"], source["angle_mrad"] * 1e-3
        y2, u2 = source.get("offset_y_mm", 0.0), source.get("angle_y_mrad", 0.0) * 1e-3
        self.segments = [(surf[0]["z"], 1.0, q, y, u, y2, u2)]    # reference plane, index, q, centre and slope in both planes of each space
        self.ends = [s["z"] for s in surf]
        for i, s in enumerate(surf):
            z, n, q, y, u, y2, u2 = self.segments[-1]
            d = s["z"] - z
            q = g.abcd(g.propagate(q, d), refraction(s["radius"], s["n1"], s["n2"]))
            y, u = _bend(s, y + d * u, u, s["offset"], s["tilt"])
            y2, u2 = _bend(s, y2 + d * u2, u2, s.get("offset_y", 0.0), s.get("tilt_y", 0.0))
            self.segments.append((s["z"], s["n2"], q, y, u, y2, u2))

    def at(self, z: float) -> dict:
        z0, n, q, y, u, y2, u2 = self.segments[sum(e < z for e in self.ends)]
        return {"radius_mm": g.radius(g.propagate(q, z - z0), self.lam / n, self.m2), "center_mm": y + (z - z0) * u, "center_y_mm": y2 + (z - z0) * u2}

    def waists(self) -> list[dict]:
        """Waist of every space between the surfaces; ``real`` when it lies inside that space."""
        out, bounds = [], [-math.inf, *self.ends, math.inf]
        for (z0, n, q, *_), a, b in zip(self.segments, bounds, bounds[1:]):
            w = g.waist(q, self.lam / n, self.m2)
            out.append({"z_mm": z0 + w.distance_mm, "diameter_mm": 2 * w.w0_mm, "rayleigh_range_mm": w.zr_mm, "index": n,
                        "real": a <= z0 + w.distance_mm <= b, "after_surface": len(out)})
        return out


def transfer(surf: list[dict], z_from: float | None = None, z_to: float | None = None):
    """Ray matrix between two planes in air or between the first and the last vertex."""
    z, m = surf[0]["z"] if z_from is None else z_from, []
    for s in surf:
        if (z_from is not None and s["z"] < z_from) or (z_to is not None and s["z"] > z_to):
            continue
        m += [space(s["z"] - z), refraction(s["radius"], s["n1"], s["n2"])]
        z = s["z"]
    return compose(*m, space((surf[-1]["z"] if z_to is None else z_to) - z))


def system(surf: list[dict], beam: Beam) -> dict:
    """First-order data of the whole lens system from the first to the last vertex.

    ``afocal``: the convergence that the remaining power gives this beam (input radius times power) is below the diffraction divergence of
    the beam at the last surface.  A focal length and principal planes would then be numbers without use, so they are not given."""
    m, first, last = transfer(surf), surf[0]["z"], surf[-1]["z"]
    c = cardinal(m)
    bend, spread = abs(m[1][0]) * beam.at(first)["radius_mm"], beam.lam * beam.m2 / (math.pi * beam.at(last)["radius_mm"])
    afocal = bend < spread
    out = {"matrix": [list(r) for r in m], "determinant": det(m), "power_per_mm": -m[1][0], "afocal": afocal, "beam_bend_mrad": 1e3 * bend, "beam_diffraction_mrad": 1e3 * spread,
           "beam_size_ratio": m[0][0], "angular_magnification": m[1][1], "cardinal": None}
    if not afocal:
        out["cardinal"] = {**c, "front_principal_z_mm": first + c["front_principal_from_first_vertex_mm"],
                           "rear_principal_z_mm": last + c["rear_principal_from_last_vertex_mm"],
                           "front_focus_z_mm": first + c["ffl_mm"], "rear_focus_z_mm": last + c["bfl_mm"]}
    return out


def pupils(surf: list[dict], z_stop: float, diameter: float) -> dict:
    """Paraxial images of the stop in object space and in image space; None when an image lies at infinity."""
    out = {"stop_z_mm": z_stop, "stop_diameter_mm": diameter, "entrance": None, "exit": None}
    if any(abs(s["z"] - z_stop) < 1e-12 for s in surf) or _inside_glass(surf, z_stop):
        return out
    before, after = [s for s in surf if s["z"] < z_stop], [s for s in surf if s["z"] > z_stop]
    (a, b), _ = transfer(surf, None, z_stop) if before else space(0.0)
    if abs(a) > 1e-9:
        out["entrance"] = {"z_mm": surf[0]["z"] + b / a if before else z_stop, "diameter_mm": diameter / abs(a)}
    (_, b), (_, d) = transfer(surf, z_stop, None) if after else space(0.0)
    if abs(d) > 1e-9:
        out["exit"] = {"z_mm": surf[-1]["z"] - b / d if after else z_stop, "diameter_mm": diameter / abs(d)}
    return out


def _inside_glass(surf, z) -> bool:
    return any(s["n2"] != 1.0 and s["z"] < z < t["z"] for s, t in zip(surf, surf[1:]))


def apertures(config: dict, layout: dict, beam: Beam) -> list[dict]:
    """Every opening the beam passes, with the beam size and position there and the power fraction outside it."""
    rows = []

    def add(part, name, diameter, zs, center=(0.0, 0.0)):
        worst = None
        for z in zs:
            b = beam.at(z)
            off = math.hypot(b["center_mm"] - center[0], b["center_y_mm"] - center[1])
            loss = None if diameter is None else (g.clipping_loss(b["radius_mm"], diameter / 2) if off == 0 else
                                                  max(0.0, 1 - gaussian_in_disc(b["radius_mm"], off, diameter / 2)))
            row = {"part": part, "aperture": name, "diameter_mm": diameter, "z_mm": z, "beam_diameter_mm": 2 * b["radius_mm"],
                   "beam_offset_mm": off, "ratio": None if diameter is None else (diameter / 2 - off) / b["radius_mm"], "loss": loss}
            if worst is None or (loss is not None and row["ratio"] < worst["ratio"]) or (loss is None and row["beam_diameter_mm"] > worst["beam_diameter_mm"]):
                worst = row
        rows.append(worst)
    h = config.get("housing")
    if h:
        add(h["id"], "opening", h["opening_diameter_mm"], (0.0, h["front_wall_mm"]))
    parts = {p["id"]: p for p in layout["parts"]}
    for p in config["stack"]:
        if p["type"] == "lens":
            continue
        q = parts[p["id"]]
        if p["type"] == "cell":
            s, front = p["seat_thickness_mm"], p["seat_side"] == "front"
            add(p["id"], "opening", p["opening_diameter_mm"], (q["z_front_mm"], q["z_front_mm"] + s) if front else (q["z_rear_mm"] - s, q["z_rear_mm"]))
            r = parts[p["id"] + ".ring"]
            add(p["id"] + ".ring", "ring", p["ring"]["inner_diameter_mm"], (r["z_front_mm"], r["z_rear_mm"]))
        else:
            add(p["id"], p["type"], p["aperture_diameter_mm"] if p["type"] == "stop" else p["inner_diameter_mm"], (q["z_front_mm"], q["z_rear_mm"]))
    for e, x in zip(config["lenses"], layout["lenses"]):
        for z, name in ((x["vertices_z_mm"][0], "clear aperture, front"), (x["vertices_z_mm"][-1], "clear aperture, rear")):
            add(e["id"], name, e["prescription"]["clear_aperture_mm"], (z,), tuple(e.get(a, 0.0) + e.get(b, 0.0) * 1e-3 * (z - x["vertices_z_mm"][0]) for a, b in (("decenter_mm", "tilt_mrad"), ("decenter_y_mm", "tilt_y_mrad"))))
    return sorted(rows, key=lambda r: r["z_mm"])


def analyse(config: dict, layout: dict, profile: bool = True) -> dict:
    """All optical results of a placed configuration with known indices and source.  ``profile=False`` leaves out the beam outline for drawings."""
    surf = surfaces(config, layout)
    beam, src = Beam(config["source"], surf), config["source"]
    first, last = surf[0]["z"], surf[-1]["z"]
    sys_, waists = system(surf, beam), beam.waists()
    end, centre = beam.at(last), beam.segments[-1]
    env = layout["envelope"]
    lead = max(5.0, 0.08 * env["length_mm"])
    a, b = min(env["z_min_mm"], first) - lead, max(env["z_max_mm"], last) + lead
    if not sys_["afocal"] and 0 < sys_["cardinal"]["rear_focus_z_mm"] - last < 4 * env["length_mm"]:
        b = max(b, sys_["cardinal"]["rear_focus_z_mm"] + lead)
    zs = {a + (b - a) * i / 240 for i in range(241)} | {s["z"] for s in surf} | {w["z_mm"] for w in waists if w["real"] and a < w["z_mm"] < b}
    lenses = []
    for e, x in zip(config["lenses"], layout["lenses"]):
        c, v = cardinal(matrix(x["shape"]["radii"], x["shape"]["thicknesses"], ordered(e["prescription"]["indices"], e["reversed"]))), x["vertices_z_mm"]
        lenses.append({"id": e["id"], "center_thickness_mm": x["shape"]["center_thickness_mm"], "edge_thickness_mm": x["shape"]["edge_thickness_mm"],
                       "cardinal": c and {**c, "front_principal_z_mm": v[0] + c["front_principal_from_first_vertex_mm"],
                                          "rear_principal_z_mm": v[-1] + c["rear_principal_from_last_vertex_mm"]}})
    stop = next((p for p in config["stack"] if p["type"] == "stop"), None)
    z_stop = next((p["z_mm"] for p in layout["planes"] if p["kind"] == "stop"), None)
    rows, out = apertures(config, layout, beam), waists[-1]
    known = [r["loss"] for r in rows if r["loss"] is not None]
    return {"system": sys_, "lenses": lenses, "pupils": pupils(surf, z_stop, stop["aperture_diameter_mm"]) if stop else None,
            "optical_path_mm": math.fsum(s["n2"] * (t["z"] - s["z"]) for s, t in zip(surf, surf[1:])),
            "beam": {"input_diameter_at_first_vertex_mm": 2 * beam.at(first)["radius_mm"], "output_diameter_mm": 2 * end["radius_mm"],
                     "output_waist_diameter_mm": out["diameter_mm"], "output_waist_z_mm": out["z_mm"], "output_rayleigh_range_mm": out["rayleigh_range_mm"],
                     "output_half_divergence_mrad": 1e3 * beam.lam * src["m2"] / (math.pi * out["diameter_mm"] / 2),
                     "output_wavefront_curvature_per_mm": g.curvature(centre[2]), "output_center_mm": centre[3], "output_center_y_mm": centre[5],
                     "output_pointing_mrad": 1e3 * math.copysign(math.hypot(centre[4], centre[6]), centre[4]),      # with displacements in one plane only: the signed angle
                     "output_pointing_x_mrad": 1e3 * centre[4], "output_pointing_y_mrad": 1e3 * centre[6],
                     "waists": waists, "profile": [{"z_mm": z, **beam.at(z)} for z in sorted(zs)] if profile else None},
            "clipping": {"apertures": rows, "largest_single": max(known, default=None), "sum": math.fsum(known) if len(known) == len(rows) else None,
                         "sum_of_known": math.fsum(known), "unknown": [f"{r['part']} {r['aperture']}" for r in rows if r["loss"] is None]}}


def ray_after(surf: list[dict], z: float, ray=(1.0, 0.0)) -> tuple[float, float]:
    """Paraxial ray that starts at the first vertex, on a plane behind the last surface."""
    return apply(compose(transfer(surf), space(z - surf[-1]["z"])), ray)
