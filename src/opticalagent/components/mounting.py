"""Does a lens, or a lens pair, fit a mounting tube?  Each check passes, fails or stays unknown; unknown is never a pass."""
from __future__ import annotations

from .schema import LENSES, component_id, value

MATCH_MM = 0.05       # nominal diameters closer than this count as the same size
LOOSE_MM = 0.5        # a smaller optic within this difference goes in, but nothing says that it is held centred


def _verdict(checks: list[dict]) -> str:
    states = {c["state"] for c in checks}
    return "incompatible" if "fail" in states else "unknown" if "unknown" in states else "compatible"


def _check(name, state, reason):
    return {"check": name, "state": state, "reason": reason}


def check_lens(lens: dict, tube: dict) -> dict:
    if lens["kind"] not in LENSES or tube["kind"] != "mounting_tube":
        raise ValueError("a lens and a mounting tube are needed")
    dia, edge, centre = (value(lens, n) for n in ("diameter_mm", "edge_thickness_mm", "center_thickness_mm"))
    bore, depth, thick, free = (value(tube, n) for n in ("accepts_diameter_mm", "thread_depth_mm", "max_optic_thickness_mm",
                                                        "clear_aperture_mm"))
    out = []
    if dia is None or bore is None:
        out.append(_check("diameter", "unknown", "diameter of the lens or of the accepted optic is not known"))
    elif abs(dia - bore) <= MATCH_MM:
        out.append(_check("diameter", "pass", f"{dia:g} mm lens, tube made for {bore:g} mm"))
    elif dia > bore:
        out.append(_check("diameter", "fail", f"{dia:g} mm lens is larger than {bore:g} mm"))
    elif bore - dia <= LOOSE_MM:
        out.append(_check("diameter", "unknown", f"{dia:g} mm lens is loose in a tube for {bore:g} mm; centring is not known"))
    else:
        out.append(_check("diameter", "fail", f"{dia:g} mm lens needs an adapter in a tube for {bore:g} mm"))
    if thick is not None and centre is not None:
        size = max(centre, edge or 0.0)
        out.append(_check("thickness", "pass" if size <= thick else "fail", f"{size:g} mm lens, at most {thick:g} mm can be held"))
    elif depth is not None and edge is not None:
        if edge >= depth:
            out.append(_check("thickness", "fail", f"edge {edge:g} mm fills the thread depth {depth:g} mm; no room for a retaining ring"))
        else:
            out.append(_check("thickness", "pass", f"edge {edge:g} mm leaves {depth - edge:.1f} mm of thread for the retaining ring"))
    else:
        out.append(_check("thickness", "unknown", "thickness of the lens or depth of the thread is not known"))
    if free is None:
        out.append(_check("free_aperture", "unknown", "free aperture of the tube is not known; it can be smaller than that of the lens"))
    else:
        out.append(_check("free_aperture", "pass", f"tube leaves {free:g} mm free"))
    ca = value(lens, "clear_aperture_mm")
    return {"lens": component_id(lens), "tube": component_id(tube), "verdict": _verdict(out), "checks": out,
            "limiting_aperture_mm": min(ca, free) if ca is not None and free is not None else None}


def check_pair(c1: dict, c2: dict, pair: dict, tube: dict) -> dict:
    """Both lenses inside one tube at the calculated spacing (``pair`` from ``pairs.lens_pair``)."""
    single = [check_lens(c, tube) for c in (c1, c2)]
    out = [{**k, "check": f"lens_{i}_{k['check']}"} for i, s in enumerate(single, 1) for k in s["checks"]]
    need, depth = pair["vertex_length_mm"], value(tube, "thread_depth_mm")
    if need is None or depth is None:
        out.append(_check("length", "unknown", "length of the pair or depth of the thread is not known"))
    elif need > depth:
        out.append(_check("length", "fail", f"the pair needs {need:.1f} mm, the thread is {depth:g} mm deep; several tubes are not evaluated"))
    else:
        out.append(_check("length", "pass", f"the pair needs {need:.1f} mm of {depth:g} mm; the retaining rings must fit in the rest"))
    apertures = [s["limiting_aperture_mm"] for s in single]
    return {"tube": component_id(tube), "verdict": _verdict(out), "checks": out,
            "limiting_aperture_mm": min(apertures) if None not in apertures else None}
