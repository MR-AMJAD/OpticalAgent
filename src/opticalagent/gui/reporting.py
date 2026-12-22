"""Project reports (HTML and PDF) generated from one content description, with figures, assumptions and digests.

A report never copies numbers from the screen: it recalculates every chosen section from the saved project inputs.
"""
from __future__ import annotations

import html
import platform
import sys
import time

from .. import __version__
from opticalagent_core.digest import digest, pretty_json
from opticalagent_core.provenance import DESCRIPTIONS
from opticalagent_core import figure as fg
from opticalagent_core.figure import SERIES, Figure, to_svg
from ..report.pdf import Pdf
from .modules import COMPENSATORS, MODULES, compute

ORDER = ("system", "beam", "psf", "microscope", "ao", "cad", "tolerance")
DEFAULT_STATUS = "synthetic_reference"
UNITS = (("_per_mm", "1/mm"), ("_mm3", "mm^3"), ("_mm", "mm"), ("_um", "um"), ("_nm", "nm"), ("_pct", "%"), ("_mrad", "mrad"),
         ("_rad", "rad"), ("_deg", "deg"), ("_waves", "waves"), ("_g", "g"))


NAMES = {"efl": "effective focal length", "bfl": "back focal length", "rms axis": "RMS spot radius, axis",
         "rms field": "RMS spot radius, full field", "rms": "RMS", "fov full": "full field of view", "airy radius": "Airy radius",
         "strehl 1P": "peak intensity relative to the unaberrated focus", "marechal strehl": "Strehl ratio, Marechal estimate",
         "signal ratio 2P": "2P peak signal relative to the unaberrated focus", "afocal C": "matrix element C (0 = afocal)",
         "signal ratio 3P": "3P peak signal relative to the unaberrated focus", "slm calibrated rms": "modulator phase error, calibrated",
         "slm uncalibrated rms": "modulator phase error, uncalibrated", "wavefront rms": "wavefront RMS",
         "uniform scalar fwhm lateral": "uniform-pupil scalar FWHM, lateral", "uniform scalar fwhm axial": "uniform-pupil scalar FWHM, axial",
         "initial metric": "signal before correction / ideal", "best final metric": "best signal after correction / ideal",
         "initial rms": "initial wavefront RMS", "uncorrectable rms": "wavefront RMS outside the corrected modes"}


def label(key: str) -> tuple[str, str]:
    """Readable name and unit of a result key such as ``efl_mm``."""
    name, unit = _split(key)
    return NAMES.get(name, name), unit


def _split(key: str) -> tuple[str, str]:
    for suffix, unit in UNITS:
        if key.endswith(suffix):
            return key[: -len(suffix)].replace("_", " "), unit
    return key.replace("_", " "), ""


def value(v, unit: str = "") -> str:
    if v is None:
        return "not defined"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        v = f"{v:.5g}"
    return f"{v} {unit}".strip()


def _xy(points, i=0, j=1):
    return [p[i] for p in points], [p[j] for p in points]


# ------------------------------------------------------------------ figures per module
def fig_system(o):
    s = []
    for f in o["surfaces"]:
        x, y = _xy(f["curve"])
        s.append({"name": "", "x": x, "y": y, "color": fg.INK, "width": 1.1})
    for r in o["rays"]:
        x, y = _xy(r["points"])
        s.append({"name": "", "x": x, "y": y, "color": SERIES[0] if r["field"] == "axis" else SERIES[1],
                  "width": 1.0 if r["kind"] != "fan" else 0.5})
    ex, ew = _xy(o["envelope"])
    for sign in (1, -1):
        s.append({"name": "", "x": ex, "y": [sign * w for w in ew], "color": SERIES[2], "dash": True, "width": 1.0})
    lay = Figure("Optical layout (meridional section)", "z (mm)", "y (mm)", s, vlines=[(o["image_z"], "image")], equal=True,
                 caption="Blue: axial field. Orange: full field. Dashed green: Gaussian 1/e2 envelope. Calculated.")
    spots = []
    for sp in o["spots"]:
        x, y = _xy(sp["points_mm"]) if sp["points_mm"] else ([], [])
        k = 1e3
        r = max([3 * (sp["rms_um"] or 1)] + [abs(v) * k for v in x + y])
        spots.append(Figure(f"Spot, {sp['field_deg']:.3g} deg (RMS {value(sp['rms_um'], 'um')})", "x (um)", "y (um)",
                            [{"name": "", "x": [v * k for v in x], "y": [v * k for v in y], "points": True}],
                            equal=True, xlim=(-r, r), ylim=(-r, r), width=230, height=230))
    fans = Figure("Transverse ray error", "normalised pupil height", "error (um)",
                  [{"name": f"{f['field_deg']:.3g} deg", "x": f["pupil"], "y": f["error_um"]} for f in o["fans"]])
    return [[lay], spots, [fans]]


def fig_beam(o):
    x, w = _xy(o["envelope"])
    figs = [Figure("Gaussian beam 1/e2 envelope", "z (mm)", "radius (mm)",
                   [{"name": "", "x": x, "y": w, "color": SERIES[0]}, {"name": "", "x": x, "y": [-v for v in w], "color": SERIES[0]}],
                   vlines=[(r["z_mm"], f"f = {r['f_mm']:g}") for r in o["lenses"]])]
    out = [figs]
    if o["sweep"]:
        s = o["sweep"]
        out.append([Figure("Sensitivity to the first lens spacing", "spacing change (mm)", "half divergence (mrad)",
                           [{"name": "", "x": s["offset_mm"], "y": s["divergence_mrad"]}])])
    return out


def _map(title, z, ext, xl, yl, lo, hi, stops, unit, w=230, h=230):
    return Figure(title, xl, yl, image={"z": z, "x0": ext[0], "x1": ext[1], "y0": ext[2], "y1": ext[3], "lo": lo, "hi": hi,
                                        "stops": stops, "label": unit}, equal=True, width=w, height=h)


def _peak(*maps):
    return max([abs(v) for z in maps for row in z for v in row if v is not None] + [0.1])


def _wave(title, z, m=None):
    m = m or _peak(z)
    return _map(title, z, (-1, 1, -1, 1), "pupil x", "pupil y", -m, m, fg.DIVERGING, "rad")


def fig_psf(o):
    maps = []
    for order in (1, 3):
        for pl in ("xy", "xz"):
            q = o["planes"][pl]
            a, b = q["a"], q["b"]
            maps.append(_map(f"{order}P excitation, {pl.upper()} (linear)", [[v ** order for v in r] for r in q["I"]],
                             (a[0], a[-1], b[0], b[-1]), f"{pl[0]} (um)", f"{pl[1]} (um)", 0, 1, fg.SEQUENTIAL, "rel."))
    lines = []
    for ax, name in (("x", "Lateral profile along x"), ("z", "Axial profile")):
        c, i = o["profiles"][ax]["c"], o["profiles"][ax]["I"]
        lines.append(Figure(name, f"{ax} (um)", "relative signal",
                            [{"name": f"{n}P", "x": c, "y": [v ** n for v in i]} for n in (1, 2, 3)], ylim=(0, 1.05),
                            width=300, height=210))
    pup = _map("Pupil illumination", o["pupil_intensity"], (-1, 1, -1, 1), "pupil x", "pupil y", 0, 1, fg.SEQUENTIAL, "rel.")
    return [maps[:2], maps[2:], lines, [pup, _wave("Pupil wavefront", o["wavefront_rad"])]]


def fig_microscope(o):
    L = o["layout"]
    s = []
    for b in L["beams"]:
        x, y = _xy(b["points"])
        s.append({"name": "", "x": x, "y": y, "color": SERIES[0] if b["angle"] == 0 else SERIES[1],
                  "width": 1.1 if b["kind"] == "chief" else 0.6})
    for k in ("scan_lens", "tube_lens", "pupil"):
        s.append({"name": "", "x": [L["z"][k]] * 2, "y": [-L["semi"][k], L["semi"][k]], "color": fg.INK, "width": 1.6})
    lay = Figure("Scan relay (first order)", "z (mm)", "y (mm)", s, vlines=[(L["z"]["scan_lens"], "scan lens"),
                                                                             (L["z"]["tube_lens"], "tube lens"),
                                                                             (L["z"]["pupil"], "pupil")],
                 caption="Blue: centre of the field. Orange: both scan extremes. Bars: clear apertures. Calculated.")
    a, b = o["sweeps"]["scan_half_angle_deg"], o["sweeps"]["beam_diameter_galvo_mm"]
    return [[lay], [Figure("Transmission versus scan angle", "scan half-angle (deg)", "transmission (%)",
                           [{"name": "", "x": a["x"], "y": a["transmission_pct"]}], width=300, height=210),
                    Figure("Transmission versus beam size", "beam at scanner (mm)", "transmission (%)",
                           [{"name": "", "x": b["x"], "y": b["transmission_pct"]}], width=300, height=210)]]


def fig_ao(o):
    names = {"modal_parabolic": "modal parabolic", "spsa": "SPSA"}
    conv = Figure("Convergence at equal measurement budget", "measurements", "signal / ideal signal",
                  [{"name": names.get(k, k), "x": [t[0] for t in v["trace"]], "y": [t[1] for t in v["trace"]]}
                   for k, v in o["results"].items()])
    m = _peak(o["wavefront"], *(v["residual"] for v in o["results"].values()))      # one colour scale for all maps
    maps = [_wave("Initial wavefront", o["wavefront"], m)] + [_wave(f"Residual, {names.get(k, k)}", v["residual"], m)
                                                             for k, v in o["results"].items()]
    s = o["slm"]
    return [[conv], maps, [Figure("Synthetic phase modulator response", "grey level", "phase (rad)",
                                  [{"name": "measured (synthetic)", "x": s["gray"], "y": s["measured"]},
                                   {"name": "true", "x": s["gray"], "y": s["true"], "dash": True}])]]


def fig_cad(o):
    col = {"cell": SERIES[0], "lens": SERIES[2], "ring": SERIES[1], "spacer": SERIES[6], "tube": fg.MUTED}
    s = []
    for p in o["parts"]:
        r, z = _xy(p["profile"] + p["profile"][:1])
        for sign in (1, -1):
            s.append({"name": "", "x": z, "y": [sign * v for v in r], "color": col[p["kind"]], "width": 1.0})
    z, w = _xy(o["beam"]["envelope"])
    for sign in (1, -1):
        s.append({"name": "", "x": z, "y": [sign * o["beam"]["factor"] * v for v in w], "color": SERIES[7], "dash": True})
    sec = Figure("Assembly section (calculated CAD profiles)", "z (mm)", "r (mm)", s, equal=True,
                 caption="Blue: cells. Green: lenses. Orange: retaining rings. Violet: spacer. Grey: tube. Dashed red: beam envelope.")
    bars = [{"label": c["name"], "value": max(c["distance_mm"], 0), "text": f"{c['distance_mm']:.3g} mm, {c['state']}"}
            for c in o["clearances"] if c["kind"] == "beam"]
    return [[sec], [Figure("Beam envelope clearances", "clearance (mm)", hbars=bars, height=60 + 17 * len(bars))]]


def fig_tolerance(o):
    out = [[Figure("Yield by tolerance class", "yield (%)", hbars=[
        {"label": f"{r['class']}, {r['compensator']}", "value": r["yield_pct"],
         "color": SERIES[0] if r["compensator"] == "none" else SERIES[2],
         "text": f"{r['yield_pct']:.1f} % [{r['wilson95_pct'][0]:.1f}, {r['wilson95_pct'][1]:.1f}]"}
        for r in o["runs"]], height=60 + 17 * len(o["runs"]))]]
    r = o["runs"][0]
    hs = []
    for k, h in r["histograms"].items():
        lim = [(v, "limit") for v in o["limits"][k] if v is not None and h["edges"][0] <= v <= h["edges"][-1]]
        hs.append(Figure(f"{o['metric_labels'][k]}, {r['class']}", "", "samples",
                         bars=[{"x0": a, "x1": b, "y": n} for a, b, n in zip(h["edges"], h["edges"][1:], h["counts"])],
                         vlines=lim, width=300, height=190))
    out += [hs[:2], hs[2:]]
    names = {"scan_lens_f_mm": "scan lens f", "tube_lens_f_mm": "tube lens f", "beam_diameter_galvo_mm": "beam diameter",
             "galvo_separation_mm": "mirror separation", "scan_half_angle_deg": "scan angle"}
    top = r["sensitivities"][:8]
    out.append([Figure(f"Sensitivity ranking, class {r['class']}", "fraction of the margin used by one tolerance", hbars=[
        {"label": f"{names.get(q['parameter'], q['parameter'])}: {label(q['metric'])[0]}", "value": q["margin_fraction"]}
        for q in top], height=60 + 17 * len(top))])
    return out


FIGS = {"system": fig_system, "beam": fig_beam, "psf": fig_psf, "microscope": fig_microscope, "ao": fig_ao, "cad": fig_cad,
        "tolerance": fig_tolerance}


# ------------------------------------------------------------------ content
def content(project: dict, sections: list, results: dict | None = None, progress=None) -> dict:
    """Report blocks: list of (kind, payload).  ``results`` may carry finished runs whose inputs match the project."""
    chosen = [s for s in ORDER if s in sections]
    done = {}
    for i, name in enumerate(chosen):
        given = (results or {}).get(name)
        x = project["modules"][name]
        if given and all(given["inputs"].get(k) == v for k, v in x.items()) and (
                name != "tolerance" or given["inputs"]["scope"] == {k: float(project["modules"]["microscope"][k])
                                                                    for k in given["inputs"]["scope"]}):
            done[name] = given
        elif name == "tolerance":
            done[name] = compute(name, x, scope=project["modules"]["microscope"])
        else:
            done[name] = compute(name, x)
        if progress:
            progress(i + 1, len(chosen))
    status = project["status"]
    measured = [k for k, v in status.items() if v == "measured" and k.split(".")[0] in chosen]
    b = [("h1", project["name"]),
         ("p", "Optical engineering report. All results are SIMULATIONS calculated by OpticalAgent from the inputs listed "
               "below. " + (f"{len(measured)} input value(s) are marked by the user as measured." if measured
                            else "No measured data were used.")
               + " No commercial software was launched or used for verification.")]
    if project.get("notes"):
        b += [("h3", "Notes"), ("p", project["notes"])]
    rows = []
    for name in chosen:
        m = done[name]["outputs"]
        chk = m.get("checks") or []
        rows.append([MODULES[name].title, f"{sum(c['pass'] for c in chk)} of {len(chk)} met" if chk else "none defined",
                     "passed" if m["verification"] and all(v["pass"] for v in m["verification"]) else
                     ("FAILED" if m["verification"] else "not part of this report")])
    b += [("h2", "Summary"), ("table", (["section", "requirements", "independent numerical check"], rows))]
    for name in chosen:
        mod, r = MODULES[name], done[name]
        o = r["outputs"]
        b.append(("h2", mod.title))
        rows = []
        for f in mod.fields:
            st = status.get(f"{name}.{f.name}", DEFAULT_STATUS)
            if f.name.startswith("z") and f.name[1:].isdigit() and not r["inputs"][f.name]:
                continue
            rows.append([f.title, value(r["inputs"][f.name], f.unit), st.replace("_", " ")])
        b += [("h3", "Inputs and their origin"), ("table", (["input", "value", "origin"], rows))]
        for t in mod.tables:
            b += [("h3", t.title), ("table", (["#"] + [f"{c.title} ({c.unit})" if c.unit else c.title for c in t.columns],
                                              [[str(i + 1)] + [value(q[c.name]) for c in t.columns]
                                               for i, q in enumerate(r["inputs"][t.name])]))]
        b += [("h3", "Calculated results"),
              ("table", (["quantity", "value"], [[label(k)[0], value(v, label(k)[1])] for k, v in o["metrics"].items()]))]
        if name == "psf":
            b.append(("table", (["order", "FWHM x (um)", "FWHM y (um)", "FWHM z (um)"],
                                [[k] + [value(w[f"fwhm_{a}_um"]) for a in "xyz"] for k, w in o["widths"].items()])))
        if name == "tolerance":
            b.append(("table", (["class", "compensator", "yield (95 % interval)", "transmission", "walk", "field", "fill"],
                                [[q["class"], q["compensator"], f"{q['yield_pct']:.2f} % [{q['wilson95_pct'][0]:.2f}, "
                                  f"{q['wilson95_pct'][1]:.2f}]"] + [str(q["failure_counts"][k]) for k in
                                                                     ("transmission_pct", "pupil_walk_pct", "fov_full_um",
                                                                      "pupil_fill")] for q in o["runs"]])))
            b.append(("p", "The last four columns count failing samples per requirement; one sample can fail several. "
                           f"Compensator: {COMPENSATORS[r['inputs']['compensator']]}."))
        if o.get("checks"):
            b += [("h3", "Requirements"), ("table", (["requirement", "value", "limit", "result"], [
                [label(c["name"])[0], value(c["value"], c.get("unit") or label(c["name"])[1]), c["limit"],
                 "PASS" if c["pass"] else "FAIL"] for c in o["checks"]]))]
        for row in FIGS[name](o):
            b.append(("figs", row))
        if o["verification"]:
            b += [("h3", "Independent numerical check"), ("table", (["check", "engine", "independent", "result"], [
                [v["name"], value(v["engine"]), value(v["independent"]), "PASS" if v["pass"] else "FAIL"]
                for v in o["verification"]]))]
        b += [("h3", "Model validity and assumptions"), ("list", list(mod.validity))]
        if mod.references:
            b += [("h3", "References"), ("list", list(mod.references))]
    used = sorted({status.get(f"{n}.{f.name}", DEFAULT_STATUS) for n in chosen for f in MODULES[n].fields})
    b += [("h2", "Origin labels"), ("list", [f"{u.replace('_', ' ')}: {DESCRIPTIONS[u]}" for u in used]),
          ("h2", "Reproducibility"),
          ("table", (["item", "value"], [
              ["package", f"opticalagent {__version__}"], ["Python / platform", f"{sys.version.split()[0]} / {platform.system()}"],
              ["project digest", project["digest"]]] + [[f"{MODULES[n].title}: inputs", done[n]["input_digest"]] for n in chosen]
              + [[f"{MODULES[n].title}: results", done[n]["result_digest"]] for n in chosen])),
          ("p", "Identical inputs give identical digests on the same platform. The project file holds every input and can be "
                "opened again in the application.")]
    return {"title": project["name"], "blocks": b, "results": done,
            "digest": digest({n: done[n]["result_digest"] for n in chosen})}


# ------------------------------------------------------------------ renderers
CSS = ("body{font:14px/1.5 'Segoe UI',system-ui,Arial,sans-serif;max-width:940px;margin:32px auto;padding:0 20px;color:#191919}"
       "h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;border-bottom:1px solid #c2c2c2;padding-bottom:4px;margin-top:34px}"
       "h3{font-size:14px;margin:18px 0 4px}table{border-collapse:collapse;font-size:12.5px;margin:4px 0 12px}"
       "th{color:#666;text-align:left;border-bottom:1px solid #c2c2c2;padding:3px 14px 3px 0}"
       "td{border-bottom:1px solid #e7e7e7;padding:3px 14px 3px 0;vertical-align:top;font-variant-numeric:tabular-nums;"
       "overflow-wrap:anywhere}td:first-child{overflow-wrap:break-word}.figs{display:flex;gap:14px;flex-wrap:wrap}.figs figure{flex:1 1 220px;margin:8px 0;max-width:640px}"
       "figcaption{font-size:11.5px;color:#666}.sim{display:inline-block;border:1px solid #191919;padding:1px 8px;font-size:11px;"
       "letter-spacing:.06em}@media print{h2{break-after:avoid}figure,tr{break-inside:avoid}}")


def to_html(c: dict) -> str:
    e = html.escape
    p = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{e(c['title'])}</title><style>{CSS}</style>"
         "</head><body><p class='sim'>SIMULATION</p>"]
    for kind, v in c["blocks"]:
        if kind in ("h1", "h2", "h3", "p"):
            p.append(f"<{kind}>{e(v)}</{kind}>")
        elif kind == "list":
            p.append("<ul>" + "".join(f"<li>{e(i)}</li>" for i in v) + "</ul>")
        elif kind == "table":
            p.append("<table><tr>" + "".join(f"<th>{e(h)}</th>" for h in v[0]) + "</tr>" + "".join(
                "<tr>" + "".join(f"<td>{e(str(x))}</td>" for x in r) + "</tr>" for r in v[1]) + "</table>")
        elif kind == "figs":
            p.append("<div class='figs'>" + "".join(
                f"<figure>{to_svg(f)}<figcaption>{e(f.caption)}</figcaption></figure>" for f in v) + "</div>")
    return "".join(p) + "</body></html>\n"


def to_pdf(c: dict) -> bytes:
    d = Pdf(c["title"], f"OpticalAgent {__version__} | simulation | result digest {c['digest'][:16]}")
    for kind, v in c["blocks"]:
        if kind in ("h1", "h2", "h3"):
            d.heading(v, int(kind[1]))
        elif kind == "p":
            d.paragraph(v)
        elif kind == "list":
            d.bullets(v)
        elif kind == "table":
            d.table(*v)
        elif kind == "figs":
            d.figures(v, len(v))
    return d.result()


def write(folder, project: dict, sections: list, results: dict | None = None, progress=None) -> dict:
    """Write report.html, report.pdf and the project inputs; returns the file names."""
    c = content(project, sections, results, progress)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out = folder / f"{stamp}_{c['digest'][:8]}"
    k = 1
    while out.exists():
        k += 1
        out = folder / f"{stamp}_{c['digest'][:8]}_{k}"
    out.mkdir(parents=True)
    (out / "report.html").write_text(to_html(c), encoding="utf-8", newline="\n")
    (out / "report.pdf").write_bytes(to_pdf(c))
    (out / "project.json").write_text(pretty_json(project), encoding="utf-8", newline="\n")
    return {"folder": out.name, "files": ["report.html", "report.pdf", "project.json"], "digest": c["digest"],
            "sections": [s for s in ORDER if s in sections], "created": stamp}

