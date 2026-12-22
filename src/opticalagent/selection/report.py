"""Plain-text report of a selection result, and its bill of materials as CSV."""
from __future__ import annotations

import csv
import io

BOM_COLUMNS = ("role", "quantity", "manufacturer", "part_number", "kind", "class", "focal_length_mm", "notes", "source_url", "retrieved",
               "may_be_passed_on", "result_sha256")


def _cell(v):
    """Text that a spreadsheet would run as a formula is marked as text."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def bom_csv(result: dict, rows: list[dict]) -> str:
    """CSV of the rows of ``bill_of_materials``.  Prices, spacers and adapters are not in the catalogue and not listed."""
    ids = f"{rows[0]['id']} + {rows[1]['id']}"
    e = next(x for x in result["accepted"] + result["conditional"] if x["id"] == ids)
    side = "flat or flatter side faces the other lens"
    text = {"input lens": side + (f"; air gap {e['air_gap_mm']:.2f} mm" if e["air_gap_mm"] is not None else "; air gap not known"), "output lens": side}
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(BOM_COLUMNS)
    for i, r in enumerate(rows):
        note = text.get(r["role"]) or ("holds both lenses" if r["id"] in [t["id"] for t in e["mounting"]["compatible"]] else "fit not confirmed: data are missing")
        if e["status"] == "conditional" and i == 0:
            note += "; this pair is not confirmed: data are missing"
        if r["id"].startswith("syn:"):
            note += "; invented for demonstration, cannot be bought"
        f = e["focal_lengths"][i]["efl_mm"] if i < 2 else None
        s = r["sources"]
        w.writerow([_cell(v) for v in (r["role"], r["quantity"], r["manufacturer"], r["part_number"], r["kind"], r["class"], "" if f is None else round(f, 3), note,
                                       " ".join(x["url"] or "" for x in s), " ".join(x["retrieved"] for x in s), "yes" if r["may_redistribute"] else "no", result["result_sha256"])])
    return out.getvalue()


def _pair(e: dict, full: bool) -> list[str]:
    b, c, v = e["beam"], e["clipping"], e["verification"]
    line = f"{e['rank']}. {e['id']}"
    if not b:
        return [line, "   the layout cannot be calculated: " + "; ".join(k["text"] for k in e["checks"] if k["state"] == "unknown")]
    loss = "not known" if c["sum"] is None else f"{'at most ' if c['upper_limit'] else ''}{c['sum']:.1e}"
    out = [line, f"   {e['configuration']}, M = {e['magnification']:+.3f}, air gap {e['air_gap_mm']:.1f} mm, length {e['length_mm']:.1f} mm, "
                 f"output beam {b['output_diameter_mm']:.2f} mm, clipping {loss}, check: {v['verdict']}"]
    cmp_ = e.get("compared_with_best")
    if cmp_:
        out += [f"   {k}: " + "; ".join(cmp_[k]) for k in ("better", "worse", "different") if cmp_[k]]
    if not full:
        return out
    out += [f"   lens {i}: f = {f['efl_mm']:.2f} mm ({f['basis'].replace('_', ' ')}: {f['note']})" for i, f in enumerate(e["focal_lengths"], 1)]
    out += [f"   lens {x['lens']}: beam {x['beam_diameter_mm']:.2f} mm, clear aperture " + (f"{x['clear_aperture_mm']:g} mm ({x['basis']})" if x["clear_aperture_mm"] else "not known")
            for x in c["lenses"]]
    out.append(f"   output half divergence {b['output_half_divergence_mrad']:.3f} mrad, Rayleigh range {b['output_rayleigh_range_mm'] / 1e3:.1f} m")
    t = e["tolerances"]
    out.append(f"   stated focal length tolerances: magnification {t['magnification_range'][0]:.2f} to {t['magnification_range'][1]:.2f}, spacing adjustment +/- {t['spacing_adjustment_mm']:.1f} mm"
               if t["known"] else "   focal length tolerances are not known; their effect is not estimated")
    n = e["mounting"]
    out.append("   tubes: " + ("fits " + ", ".join(x["id"] for x in n["compatible"]) if n["compatible"] else
                               "not confirmed, data missing for " + ", ".join(x["id"] for x in n["unknown"]) if n["unknown"] else "no single tube of the catalogue holds the pair"))
    out += [f"   damage, lens {i}: " + (f"peak fluence {d['peak_fluence_j_cm2']:.2g} J/cm^2; " if d["peak_fluence_j_cm2"] else "") + d["note"] for i, d in enumerate(e["damage"], 1)]
    p = e["pulse"]
    out.append(f"   {p['statement']}" + (f" Note: {p['note']}." if p.get("note") else ""))
    r = v["real_rays"]
    if r and r.get("traced"):
        out.append(f"   exact rays: aberration angle at the 1/e^2 radius {r['ratio']:.2f} of the diffraction angle")
    out += [f"   caution: {x}" for x in e["cautions"]]
    out += [f"   missing, lens {x['lens']}: {x['field']} ({x['status'].replace('_', ' ')}), needed for {', '.join(k.replace('_', ' ') for k in x['needed_for'])}" for x in e["missing"]]
    return out


def _ranking(r: dict, count: int) -> list[str]:
    """The five criteria of the first pairs: weighted penalties that add up to the score."""
    k, group = r["ranking"], r["accepted"] or r["conditional"]
    if not group:
        return []
    names, w, eq = list(k["criteria"]), k["weights"], k["clipping_equivalence"]
    out = ["", f"Ranking: {k['meaning']}.", f"Weights ({k['note']}): " + ", ".join(f"{n} {w[n]:g}" for n in names),
           "Penalty times weight, 0 is best:", "   rank  " + "".join(f"{n:>14}" for n in names) + f"{'sum':>10}"]
    out += [f"   {e['rank']:>4}  " + "".join(f"{e['score']['contributions'][n]:>14.3f}" for n in names) + f"{e['score']['total']:>10.3f}" for e in group[:count]]
    out += [f"   {n}: {c['measures']}; a penalty of 1 means {c['penalty_1_means']}" for n, c in k["criteria"].items()]
    if eq["lowest_calculated"]:
        low = eq["lowest_calculated"]
        out.append(f"Clipping: {eq['pairs_below']} pairs lose less than one part per million and count as equal. The lowest calculated loss is {low['loss']:.1e}, for {low['id']}.")
    return out


def to_text(r: dict, alternatives: int = 6, rejected: int = 10) -> str:
    q, n = r["request"], r["counts"]
    out = ["BEAM EXPANDER SELECTION", "", f"Request: {q['magnification']:g}x at {q['wavelength_nm']:g} nm, input beam {q['input_diameter_mm']:g} mm"
           + (f", at most {q['max_length_mm']:g} mm long" if q["max_length_mm"] else "") + f", configuration {q['configuration']}, ranking {q['objective']}",
           f"Components: {r['class_note']}", *[f"Assumed: {a}" for a in r["assumptions"]], "", f"Outcome: {r['outcome_text']}."]
    if r["recommendation"]:
        out += [f"Recommended: {r['recommendation']['id']}", r["recommendation"]["why"]]
    for key, title in (("accepted", "Meets every checked requirement"), ("conditional", "Nothing fails, but data are missing")):
        if r[key]:
            out += ["", f"{title} ({len(r[key])}):"]
            for i, e in enumerate(r[key][:alternatives]):
                out += _pair(e, i == 0)
            if len(r[key]) > alternatives:
                out.append(f"   and {len(r[key]) - alternatives} more")
    out += _ranking(r, alternatives)
    out += ["", f"Searched: {n['pairs']} pairs of {n['lenses']} lenses; {n['outside_magnification']} outside the magnification tolerance, {n['evaluated']} evaluated, "
                f"{n['rejected']} of these rejected."]
    for title, rows in (("Rejected pairs, closest first", r["rejected"]), ("Nearest other magnifications", r["nearest_other_magnifications"]), ("Rejected lenses", r["rejected_lenses"])):
        if rows:
            out += ["", f"{title}:"] + [f"- {x['id']}: {'; '.join(x['reasons'])}" for x in rows[:rejected]]
            if len(rows) > rejected:
                out.append(f"- and {len(rows) - rejected} more")
    out += ["", "Conventions and limits:"] + [f"- {c}" for c in r["conventions"]]
    if r["contains_local_only_data"]:
        out += ["", "This report contains manufacturer or user data for local use. Do not pass it on."]
    return "\n".join(out) + "\n"
