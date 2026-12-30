/* The pages.  Every number comes from a server calculation; the browser only draws, except that 2P and 3P maps are the
   second and third power of the calculated excitation intensity. */
"use strict";

const PAGES = {
  home: ["Home and projects", pageHome], assistant: ["Design assistant", pageAssistant], redesign: ["Diagnosis and redesign", pageRedesign], selection: ["Component selection", pageSelection], coupled: ["Coupled design and optimization", pageCoupled], alignment: ["Practical alignment", pageAlignment], system: ["Optical system editor", pageSystem],
  beam: ["Beam propagation", pageBeam], psf: ["Optical performance", pagePsf], microscope: ["Microscope designer", pageMicroscope],
  ao: ["Adaptive optics", pageAo], cad: ["Mechanical CAD", pageCad], tolerance: ["Tolerance analysis", pageTolerance],
  reports: ["Reports", pageReports], extensions: ["Extensions", pageExtensions]
};
const when = s => s ? new Date(s).toLocaleString([], {dateStyle: "medium", timeStyle: "short"}) : "";

/* ================= home */
async function pageHome(box) {
  const list = await api("projects"), b = S.boot;
  const name = h("input", {id: "newname", class: "sel", placeholder: "Project name", "aria-label": "Name of the new project", style: "width:230px;padding:0 8px"});
  const tpl = h("select", {id: "newtemplate", class: "sel", "aria-label": "Starting point", style: "width:250px"}, b.templates.map(t => h("option", {value: t}, t)));
  const create = async () => {
    try { if (await openProject(async () => (await api("projects", {name: name.value.trim() || tpl.value, template: tpl.value})).id)) { toast("Project created"); go("home"); } } catch (e) { toast(e.message); }
  };
  const file = h("input", {type: "file", accept: ".json", hidden: true, id: "importfile", onchange: async () => {
    try { const data = JSON.parse(await file.files[0].text()); if (await openProject(async () => (await api("projects/import", data)).id)) { toast("Project imported"); go("home"); } } catch (e) { toast("Not imported: " + e.message); }
    file.value = "";                                                     // the same file can be chosen again
  }});
  box.append(pageHead("Home and projects", "A project keeps the inputs of every page with the origin of each value. Results are always recalculated from the inputs."),
    h("div", {class: "panel"}, h("div", {class: "toolbar"}, name, tpl, btn("Create project", create, "main", {id: "create"}), btn("Import project file", () => file.click()), file),
      h("div", {class: "scroll"}, h("table", {id: "projects"}, h("thead", {}, h("tr", {}, ["Project", "Measured inputs", "Last change", ""].map(t => h("th", {}, t)))),
        h("tbody", {}, list.map(p => h("tr", {"data-id": p.id}, h("td", {}, p.id === S.pid ? h("strong", {}, p.name) : p.name, p.id === S.pid ? h("span", {class: "tag", style: "margin-left:8px"}, "open") : null, p.edited ? h("span", {class: "tag warn", style: "margin-left:8px"}, "edited outside") : null),
          h("td", {}, p.measured_inputs || "none"), h("td", {}, when(p.modified)),
          h("td", {}, h("div", {class: "actions"}, p.error ? h("span", {class: "err"}, p.error) : [
            btn("Open", async () => { try { if (await openProject(p.id)) { toast(`Opened ${S.project.name}`); go("home"); } } catch (e) { toast("Not opened: " + e.message); } }, "small", {disabled: p.id === S.pid}),
            btn("Duplicate", async () => { try { if (await openProject(async () => (await api(`projects/${p.id}/duplicate`, {})).id)) go("home"); } catch (e) { toast("Not duplicated: " + e.message); } }, "small"),
            h("a", {class: "btn small", href: `/api/projects/${p.id}/export`, download: "", style: "text-decoration:none", onclick: async e => { if (p.id !== S.pid || !unsaved()) return; const a = e.currentTarget; e.preventDefault(); if (await saveAll()) a.click(); else toast("Not exported: the last changes are not saved"); }}, "Export")])))))))),
    h("div", {class: "two", style: "margin-top:14px"},
      h("div", {class: "panel"}, h("h2", {}, "External tools"), h("p", {class: "muted"}, "Detected on this computer, never started by this application. A registered interface is not a verification."),
        h("table", {id: "tools"}, h("tbody", {}, b.tools.map(t => h("tr", {}, h("td", {}, h("strong", {}, t.tool)), h("td", {}, h("span", {class: "tag " + ({verified_for_analysis: "good", available: "good", blocked: "bad"}[t.state] || "")}, t.label)), h("td", {}, t.detail, t.verified_analyses.length ? `: ${t.verified_analyses.join(", ")}` : ""))))),
        h("details", {class: "foot"}, h("summary", {}, "What the states mean"), h("ul", {}, [
          ["Not installed", "no installation or registration was found"], ["Registered", "an automation interface is registered; nothing was started or checked"],
          ["Available after verified launch", "you recorded a successful start of the program"], ["Verified for a specific analysis", "a recorded session reproduced a named analysis within tolerance"],
          ["Blocked", "disabled by configuration"], ["Unavailable", "cannot be used on this operating system"]].map(([a, t]) => h("li", {}, h("strong", {}, a), `: ${t}`))))),
      h("div", {class: "panel"}, h("h2", {}, "Calculation engines"), h("p", {class: "muted"}, "All engines run locally. No data leave this computer."),
        h("div", {class: "scroll"}, h("table", {}, h("tbody", {}, b.engines.map(e => h("tr", {}, h("td", {}, e.title), h("td", {}, h("span", {class: "tag " + (e.status === "available" ? "good" : "bad")}, e.status)), h("td", {class: "muted"}, e.origin === "public-core" ? "" : e.origin))))))),
    b.extension_errors.length ? h("p", {class: "note bad"}, "Extension not loaded: " + b.extension_errors.map(e => `${e.extension} (${e.error})`).join("; ")) : null),
    h("div", {class: "panel", id: "running", style: "margin:14px 0"}, h("h2", {}, `Running version: OpticalAgent ${b.version}`), h("p", {class: "muted"}, "Reported by the running server: " + Object.entries(b.packages).filter(([k]) => k !== "opticalagent").map(([k, v]) => `${k} ${v}`).join(", ") + `, Python ${b.python}.`)),
    h("div", {class: "panel"}, h("h2", {}, "Project notes"), h("textarea", {id: "notes", "aria-label": "Project notes", style: "width:100%;min-height:70px;border:1px solid var(--axis);border-radius:3px;background:var(--panel);padding:8px", value: S.project.notes, onchange: e => { S.project.notes = e.target.value; changed(); }})));
}

/* ================= design assistant */
const STATE = {refused: ["Refused", "bad"], unsupported: ["Not supported", "warn"], needs_input: ["Needs your input", "warn"], infeasible_request: ["Request cannot be met", "bad"],
  needs_confirmation: ["Check and confirm", ""], confirmed: ["Confirmed, ready to calculate", "good"], completed: ["Calculated", "good"]};
const RESULT = {feasible: ["Every requirement is met and the independent checks passed", "good"], infeasible: ["No candidate meets every requirement. The search was exhaustive and the requirements were not relaxed.", "bad"],
  requirements_not_met: ["The requirements are not met", "bad"], no_feasible_within_budget: ["No feasible candidate within the budget. This does not prove that none exists.", "warn"], verification_failed: ["An independent check failed. Do not use this result.", "bad"]};
const tiny = v => v < 1e-12 ? "below 1e\u221212" : fmt(v);
const val = (v, u) => `${Array.isArray(v) ? v.map(x => fmt(x, 6)).join(", ") : typeof v === "number" ? fmt(v, 6) : v} ${u || ""}`.trim();

async function pageAssistant(box) {
  const text = h("textarea", {id: "request", "aria-label": "Engineering request", placeholder: "Describe the optical design you need, with numbers and units.", value: S.design ? S.design.text : ""});
  const out = h("div", {id: "design", style: "margin-top:14px"});
  const start = async () => { try { S.design = await api("assistant/new", {text: text.value}); show(); } catch (e) { toast(e.message); } };
  box.append(pageHead("Design assistant", "Write a request in plain language. The assistant extracts the requirements by fixed rules, asks for what is missing, and calculates only after you confirm. It uses no external language model."),
    h("div", {class: "panel ask"}, text, h("div", {class: "actions", style: "margin-top:8px"}, btn("Read request", start, "main", {id: "read"})),
      h("div", {class: "examples"}, S.boot.examples.map(e => h("button", {type: "button", onclick: () => { text.value = e; start(); }}, e)))), out);

  async function step(act, body = {}) {
    try { S.design = await api(`assistant/${S.design.id}/${act}`, body); show(); return S.design; } catch (e) { toast(e.message); return null; }
  }
  function show() {
    const d = S.design; if (!d) return;
    const s = d.summary, [st, cls] = STATE[s.state], phase = s.state === "completed" ? 3 : s.state === "confirmed" ? 2 : s.state === "needs_confirmation" ? 1 : 0;
    const fields = s.task ? S.boot.design_tasks[s.task].fields : {};
    const editor = it => {
      const f = fields[it.name] || {}, num = f.kind === "number" || f.kind === "fraction" || f.kind === "integer", pct = f.kind === "fraction";
      if (f.kind === "choices") return h("span", {}, val(it.value, it.unit));
      const act = it.status === "assumption" ? "assume" : "provide";
      if (f.kind === "choice") return h("select", {class: "sel", "aria-label": it.title, onchange: e => step(act, {field: it.name, value: e.target.value})}, f.choices.map(c => h("option", {value: c, selected: c === it.value}, c)));
      const unit = pct ? "%" : it.unit, shown = it.value === null ? "" : String(+(pct ? it.value * 100 : it.value).toPrecision(10));
      const i = h("input", {value: shown, "aria-label": it.title, disabled: !num, onchange: () => {
        const q = parseQuantity(i.value, unit); if (q.error) { toast(`${it.title}: ${q.error}`); i.value = shown; return; }
        step(act, {field: it.name, value: q.value, unit: unit || null, measured: it.status === "measured"}); }});
      return h("span", {class: "inp", style: "width:150px"}, i, unit ? h("span", {}, pretty(unit)) : null);
    };
    const itemTable = (title, note, items) => h("div", {class: "panel"}, h("h2", {}, title), h("p", {class: "muted"}, note), items.length ? h("div", {class: "scroll"}, h("table", {}, h("tbody", {}, items.map(i => h("tr", {"data-item": i.name}, h("td", {}, pretty(i.title)), h("td", {}, editor(i)), h("td", {class: "muted"}, i.source, i.note ? `; ${i.note}` : "")))))) : h("p", {}, "None."));
    const req = d.items.filter(i => i.status === "requirement" || i.status === "measured"), asm = d.items.filter(i => !req.includes(i));
    const missing = d.missing.map(m => {
      const f = fields[m.field] || {}, pct = f.kind === "fraction", unit = pct ? "%" : m.unit;
      const ctl = f.kind === "choice" ? h("select", {class: "sel", "aria-label": m.question}, f.choices.map(c => h("option", {value: c}, c))) : h("input", {"aria-label": m.question, placeholder: m.offered_default !== null ? String(pct ? m.offered_default * 100 : m.offered_default) : ""});
      return h("div", {class: "qrow", "data-missing": m.field}, h("span", {}, m.question), f.kind === "choice" ? ctl : h("span", {class: "inp"}, ctl, unit ? h("span", {}, unit) : null), btn("Use this value", () => {
        if (f.kind === "choice") return step("provide", {field: m.field, value: ctl.value});
        const q = parseQuantity(ctl.value, unit); if (q.error) return toast(q.error);
        return step("provide", {field: m.field, value: q.value, unit: unit || null});
      }, "small"));
    });
    fill(out, h("ol", {class: "steps"}, ["Request read", "Requirements checked", "Confirmed", "Calculated"].map((t, i) => h("li", {class: i === phase ? "on" : null}, t))),
      h("div", {class: "panel"}, h("p", {class: "state", id: "state", "data-state": s.state}, h("span", {class: "tag " + cls}, st), " ", s.task_title || ""),
        [...s.refused, ...s.unsupported, ...s.infeasible].map(t => h("p", {class: "note bad"}, t)), d.ambiguities.map(t => h("p", {class: "note warn"}, t)), d.error ? h("p", {class: "note bad"}, d.error) : null,
        s.conversions.map(t => h("p", {class: "note"}, "Converted: " + t)), missing,
        d.missing.some(m => m.offered_default !== null) ? h("p", {style: "margin-top:8px"}, btn("Accept the offered defaults as assumptions", () => step("defaults"), "small", {id: "defaults"})) : null,
        !s.task && s.state === "needs_input" ? h("div", {class: "actions"}, "Choose the task:", (d.task_candidates.length ? d.task_candidates : Object.keys(S.boot.design_tasks)).map(t => btn(S.boot.design_tasks[t].title, () => step("task", {task: t}), "small"))) : null,
        s.state === "needs_confirmation" ? h("div", {class: "actions", style: "margin-top:10px"}, btn("Confirm requirements and calculate", async () => { if (await step("confirm", {spec_digest: s.spec_digest})) await step("run"); }, "main", {id: "confirm"}), h("span", {class: "muted"}, "Nothing has been calculated yet.")) : null,
        s.state === "confirmed" ? btn("Calculate", () => step("run"), "main") : null),
      s.task ? h("div", {class: "two", style: "margin-top:14px"}, itemTable("Requirements", "Stated by you. A change returns the design to the confirmation step.", req), itemTable("Assumptions and references", "Not stated in the request. Edit any value that does not fit your case.", asm)) : null,
      d.result ? resultView(d) : null);
  }
  function resultView(d) {
    const r = d.result, [t, cls] = RESULT[r.status], keys = r.candidates.length ? Object.keys(r.candidates[0]).filter(k => !["reasons", "failed"].includes(k)) : [];
    const nice = k => { const m = /^(.*)_(mm|um|nm|pct|deg)$/.exec(k); const name = (m ? m[1] : k).replace(/_/g, " ").replace(/^(pass|feasible)$/, "requirements").replace("fov full", "field of view").replace("psf ", "").replace("fwhm", "width").replace(/\bf$/, "focal length"); return m ? `${name} (${m[2] === "pct" ? "%" : pretty(m[2])})` : name; };
    return h("div", {id: "result", style: "margin-top:14px"}, h("p", {class: "note " + cls, id: "verdict", "data-status": r.status}, t), r.reasons.map(x => h("p", {class: "note"}, x)),
      h("div", {style: "margin:12px 0"}, readings(Object.entries(r.calculated).map(([k, v]) => [nice(k).replace(/ \(.*\)/, ""), v[0], pretty(v[1] || ""), k]))),
      h("div", {class: "panel"}, h("h2", {}, "Requirement checks"), checksTable(r.checks.map(c => ({...c, name: nice(c.name).replace(/ \(.*\)/, ""), unit: pretty(c.unit || "")})))),
      r.candidates.length ? h("div", {class: "panel"}, h("h2", {}, "Candidates, best first"), h("p", {class: "muted"}, `${r.evaluations} evaluations of a budget of ${r.budget}; ${r.exhaustive ? "exhaustive search" : "search not exhaustive"}.`), h("div", {class: "scroll"}, h("table", {class: "cand"}, h("tr", {}, keys.map(k => h("th", {class: typeof r.candidates[0][k] === "number" ? "num" : null}, nice(k)))), r.candidates.map(c => h("tr", {}, keys.map(k => h("td", {class: typeof c[k] === "number" ? "num" : null}, typeof c[k] === "boolean" ? passTag(c[k]) : typeof c[k] === "number" ? fmt(c[k]) : val(c[k])))))))) : null,
      h("div", {class: "panel"}, h("h2", {}, "Independent checks"), h("table", {}, r.verification.checks.map(c => h("tr", {}, h("td", {}, c.name), h("td", {}, h("span", {class: "tag " + (c.pass ? "good" : "bad")}, c.pass ? "\u2713 passed" : "\u2715 failed"))))),
        h("p", {class: "muted", style: "margin-top:6px"}, "Not verified with commercial software. Limits: " + r.validity.join("; ") + ".")),
      h("div", {class: "actions", style: "margin-top:12px"}, apply(d), btn("Save design with report", async () => { const q = await step("save"); if (q && q.saved) savedLinks(q.saved); }, "", {id: "savedesign"}), h("span", {id: "saveddesign"})));
  }
  function savedLinks(f) {
    fill($("#saveddesign"), h("a", {href: `/files/designs/${f}/report.html`, target: "_blank"}, "Open report"), " ", h("a", {href: `/api/designs/${f}/zip`}, "Download all files"), " ",
      btn("Replay and compare", async () => { const q = await api(`assistant/${S.design.id}/replay`, {folder: f}); toast(q.replay.ok ? "Replay gives the identical result" : "Replay differs from the saved result"); }, "small", {id: "replay"}));
  }
  function apply(d) {
    const v = Object.fromEntries(d.items.map(i => [i.name, i])), c = Object.fromEntries(Object.entries(d.result.calculated).map(([k, q]) => [k, q[0]])), P = S.project.modules;
    const put = (mod, key, value, status) => { P[mod][key] = value; S.project.status[`${mod}.${key}`] = status; };
    const take = (mod, map) => Object.entries(map).forEach(([a, b]) => { if (v[a] && v[a].value !== null) put(mod, b, v[a].value, v[a].status); });
    const send = (label, page, fn) => btn(label, () => { fn(); changed(); go(page); }, "main", {id: "apply"});
    if (d.summary.task === "beam_expander" && c.f1_mm) return send("Open in Beam propagation", "beam", () => {
      take("beam", {wavelength_nm: "wavelength_nm", input_diameter_mm: "input_diameter_mm", output_diameter_mm: "target_diameter_mm"});
      const ca = f => Math.abs(f) < 30 || f === -30 ? 11.4 : Math.abs(f) < 250 ? 22.9 : 45.7;
      P.beam.lenses = [{f_mm: c.f1_mm, clear_aperture_mm: ca(c.f1_mm), gap_after_mm: c.lens_spacing_mm}, {f_mm: c.f2_mm, clear_aperture_mm: ca(c.f2_mm), gap_after_mm: 0}];
    });
    const row = d.result.candidates[0];
    if (["three_photon_microscope", "relay_optimization"].includes(d.summary.task) && row && row.scan_lens_f_mm) return send("Open in Microscope designer", "microscope", () => {
      take("microscope", {wavelength_nm: "wavelength_nm", objective_NA: "objective_NA", objective_magnification: "objective_magnification", tube_reference_mm: "tube_reference_mm", beam_diameter_galvo_mm: "beam_diameter_galvo_mm",
        scan_half_angle_deg: "scan_half_angle_deg", galvo_separation_mm: "galvo_separation_mm", min_fov_um: "min_fov_um", max_walk_pct: "max_walk_pct", fill_min: "fill_min", fill_max: "fill_max"});
      if (v.min_transmission && v.min_transmission.value !== null) put("microscope", "min_transmission_pct", 100 * v.min_transmission.value, v.min_transmission.status);
      for (const k of ["scan_lens", "tube_lens"]) { P.microscope[k + "_f_mm"] = row[k + "_f_mm"]; P.microscope[k + "_ca_mm"] = row[k + "_f_mm"] < 150 ? 22 : 45; }
      if (d.summary.task === "three_photon_microscope") take("psf", {wavelength_nm: "wavelength_nm", objective_NA: "NA", polarization: "polarization"});
    });
    if (d.summary.task === "lens_cell") return send("Open in Mechanical CAD", "cad", () => {
      take("cad", {wall_mm: "wall_mm", seat_lip_mm: "seat_lip_mm", radial_clearance_mm: "radial_clearance_mm"});
      P.cad.lenses = [{label: "Lens", f_mm: 100, diameter_mm: v.lens_diameter_mm.value, edge_mm: v.lens_edge_thickness_mm.value, gap_after_mm: 0}];
    });
    if (d.summary.task === "assembly_yield") return send("Open in Tolerance analysis", "tolerance", () => {
      P.tolerance.classes = [{label: "Request", focal_pct: 100 * v.focal_tolerance_rel.value, beam_mm: v.beam_tolerance_mm.value, separation_mm: v.separation_tolerance_mm.value, angle_pct: 0}];
      take("tolerance", {max_walk_pct: "max_walk_pct", min_fov_um: "min_fov_um"}); put("tolerance", "min_transmission_pct", 100 * v.min_transmission.value, v.min_transmission.status);
    });
    return null;
  }
  show();
}

/* ================= optical system editor */
async function pageSystem(box) {
  let lay, spots, fan;
  const surfHost = h("div", {class: "panel"}), show = {fan: true, env: true, field: true};
  const read = h("div"), layBox = h("div", {class: "panel"}), spotBox = h("div", {class: "three"}), fanBox = h("div", {class: "panel"}), foot = h("div");
  const live = new Live("system", box, (r, first) => {
    const o = r.outputs, m = o.metrics;
    if (first) fill(live.out, layBox, surfHost, read, spotBox, fanBox, foot);
    fill(read, readings([["Focal length", m.efl_mm, "mm", "efl"], ["f-number", m.f_number, ""], ["Back focal length", m.bfl_mm, "mm"], ["Image plane distance", m.image_distance_mm, "mm"], ["RMS spot, axis", m.rms_axis_um, "\u00b5m", "rms0"], ["RMS spot, full field", m.rms_field_um, "\u00b5m"],
      ["Airy radius", m.airy_radius_um, "\u00b5m"], ["Image height", m.image_height_mm, "mm"], ["Distortion", m.distortion_pct, "%"], ["Beam radius at image", m.beam_radius_at_image_um, "\u00b5m"], ["Blocked rays", m.lost_rays, ""]]));
    drawLayout(o);
    const lim = 1.15e3 * Math.max(...o.spots.flatMap(s => s.points_mm.flat().map(Math.abs)), m.airy_radius_um * 1e-3, 1e-6);
    if (!spots || spots.length !== o.spots.length) { fill(spotBox); spots = o.spots.map(() => { const b = h("div", {class: "panel"}); spotBox.append(b); return new Plot(b, {title: "Spot", series: [], equal: true, height: 220}); }); }
    const circle = [...Array(61).keys()].map(i => i * Math.PI / 30);
    o.spots.forEach((s, i) => { const t = `Spot at ${fmt(s.field_deg, 3)}\u00b0`; spots[i].head.querySelector("h3").textContent = t;
      spots[i].set({title: t, xlabel: "x (\u00b5m)", ylabel: "y (\u00b5m)", xlim: [-lim, lim], ylim: [-lim, lim], legend: [[`rays, RMS ${fmt(s.rms_um, 3)} \u00b5m`, "--s1"], ["Airy radius", "--muted", true]],
        series: [{name: "ray", points: true, x: s.points_mm.map(p => 1e3 * p[0]), y: s.points_mm.map(p => 1e3 * p[1])}, {name: "Airy", dash: true, width: 1, quiet: true, color: "--muted", x: circle.map(a => m.airy_radius_um * Math.cos(a)), y: circle.map(a => m.airy_radius_um * Math.sin(a))}], nearest: true}); });
    const fo = {title: "Transverse ray error", note: "Height on the image plane relative to the chief ray", xlabel: "normalised pupil height", ylabel: "error (\u00b5m)", height: 230, series: o.fans.map(f => ({name: `${fmt(f.field_deg, 3)}\u00b0`, x: f.pupil, y: f.error_um}))};
    if (fan) fan.set(fo); else fan = new Plot(fanBox, fo);
    fill(foot, footer(r));
  }, form => [h("fieldset", {}, h("legend", {}, "Start from"), h("select", {class: "sel", id: "preset", "aria-label": "Example system", onchange: e => { Object.assign(form.data, structuredClone(S.boot.system_presets[e.target.value]), {focus_mode: "as entered"}); form.render(); form.done(); }},
    h("option", {value: "", disabled: true, selected: true}, "Load an example system"), Object.keys(S.boot.system_presets).map(k => h("option", {value: k}, k))))]);
  live.form.tableHost = surfHost; live.form.render();
  function drawLayout(o) {
    const s = [];
    o.surfaces.forEach((f, i) => { const next = o.surfaces[i + 1]; if (f.n_after > 1 && next) s.push({x: [...f.curve.map(p => p[0]), ...next.curve.map(p => p[0]).reverse(), f.curve[0][0]], y: [...f.curve.map(p => p[1]), ...next.curve.map(p => p[1]).reverse(), f.curve[0][1]], color: "--p-lens", fill: true, width: 0.5, quiet: true}); });
    s.push({x: [-o.lead_mm, o.image_z], y: [0, 0], color: "--muted", dash: true, width: 1, quiet: true});
    if (show.env) for (const q of [1, -1]) s.push({x: o.envelope.map(p => p[0]), y: o.envelope.map(p => q * p[1]), color: "--s3", dash: true, width: 1.6, tip: "Gaussian 1/e\u00b2 radius"});
    o.rays.filter(r => (show.fan || r.kind !== "fan") && (show.field || r.field === "axis")).forEach(r => s.push({x: r.points.map(p => p[0]), y: r.points.map(p => p[1]), color: r.field === "axis" ? "--s1" : "--s2", width: r.kind === "fan" ? 0.8 : 1.9, tip: `${r.field === "axis" ? "On-axis" : "Full-field"} ${r.kind} ray${r.lost_at ? `, blocked at surface ${r.lost_at}` : ""}`}));
    o.surfaces.forEach((f, i) => s.push({x: f.curve.map(p => p[0]), y: f.curve.map(p => p[1]), color: "--ink", width: 1.5, tips: f.curve.map(p => [`Surface ${i + 1}${i + 1 === S.project.modules.system.stop_surface ? " (stop)" : ""}`, `vertex z ${fmt(f.z)} mm`, `radius ${f.radius === null ? "plane" : fmt(f.radius) + " mm"}`, `height ${fmt(p[1])} mm, sag ${fmt(p[0] - f.z)} mm`, `index after ${fmt(f.n_after, 5)}`])}));
    const lo = {title: "Optical layout", note: "Meridional section with calculated surfaces and rays, equal scales. Hover a surface or ray for its values.", xlabel: "z (mm)", ylabel: "y (mm)", equal: true, nearest: true, height: 380, series: s, vlines: [[o.image_z, "image plane"]],
      legend: [["on-axis rays", "--s1"], ["full-field rays", "--s2"], ["Gaussian 1/e\u00b2 envelope", "--s3", true], ["chief and marginal rays are drawn thicker", "--axis"]]};
    if (lay) lay.set(lo); else {
      const host = h("div"); fill(layBox, h("div", {class: "toolbar"}, [["fan", "All rays"], ["field", "Full field"], ["env", "Gaussian envelope"]].map(([k, t]) => h("label", {}, h("input", {type: "checkbox", checked: true, onchange: e => { show[k] = e.target.checked; drawLayout(S.results.system.outputs); }}), t))), host);
      lay = new Plot(host, lo);
    }
  }
  await live.run();
}

/* ================= beam propagation */
async function pageBeam(box) {
  let env, sweep;
  const read = h("div"), envBox = h("div", {class: "panel"}), tab = h("div", {class: "panel"}), sw = h("div", {class: "panel"}), chk = h("div", {class: "panel"}), cand = h("div", {class: "panel", hidden: true}), foot = h("div");
  const lensHost = h("div", {class: "panel"});
  const live = new Live("beam", box, (r, first) => {
    const o = r.outputs, m = o.metrics;
    if (first) fill(live.out, envBox, read, lensHost, cand, h("div", {class: "two"}, chk, sw), tab, foot);
    fill(read, readings([["Output diameter 1/e\u00b2", m.output_diameter_mm, "mm", "out"], ["Magnification", m.magnification, "\u00d7"], ["Difference from target", m.target_error_pct, "%"], ["Diameter at end plane", m.end_plane_diameter_mm, "mm"], ["Output waist diameter", m.output_waist_diameter_mm, "mm"], ["Output waist position", m.output_waist_position_mm, "mm"], ["Half divergence", m.half_divergence_mrad, "mrad"], ["Output Rayleigh range", m.output_rayleigh_range_mm, "mm"], ["Largest clipping loss", m.largest_clip_loss, ""]]));
    const x = o.envelope.map(p => p[0]), w = o.envelope.map(p => p[1]);
    const lens = o.lenses.map((l, i) => ({x: [l.z_mm, l.z_mm], y: [-l.clear_aperture_mm / 2, l.clear_aperture_mm / 2], color: "--ink", width: 3, tips: [0, 1].map(() => [`Lens ${i + 1}, f ${fmt(l.f_mm)} mm`, `z ${fmt(l.z_mm)} mm`, `beam diameter ${fmt(l.beam_diameter_mm)} mm`, `clear aperture ${fmt(l.clear_aperture_mm)} mm`, `clipping loss ${fmt(l.clip_loss)}`])}));
    const eo = {title: "Gaussian beam envelope", note: "1/e\u00b2 radius on both sides of the axis; thick vertical bars are the clear apertures.", xlabel: "z (mm)", ylabel: "radius (mm)", height: 330, nearest: true, legend: [["1/e\u00b2 envelope", "--s1"], ["lens clear aperture", "--ink"]],
      series: [{x: [...x, ...[...x].reverse()], y: [...w, ...[...w].reverse().map(v => -v)], fill: true, width: 0.1, quiet: true, color: "--s1"}, {x, y: w, color: "--s1", tip: "1/e\u00b2 radius"}, {x, y: w.map(v => -v), color: "--s1", tip: "1/e\u00b2 radius"}, ...lens]};
    if (env) env.set(eo); else env = new Plot(envBox, eo);
    fill(chk, h("h2", {}, "Requirements"), checksTable(o.checks));
    sw.hidden = !o.sweep;
    if (o.sweep) { const so = {title: "Sensitivity to the first lens spacing", xlabel: "spacing change (mm)", ylabel: "half divergence (mrad)", height: 210, series: [{x: o.sweep.offset_mm, y: o.sweep.divergence_mrad, color: "--s1"}]}; if (sweep) sweep.set(so); else sweep = new Plot(sw, so); }
    fill(tab, h("h2", {}, "Beam at the lenses"), h("table", {}, h("tr", {}, ["Lens", "z (mm)", "f (mm)", "Beam diameter (mm)", "Clear aperture (mm)", "Clipping loss"].map((t, i) => h("th", {class: i ? "num" : null}, t))), o.lenses.map((l, i) => h("tr", {}, h("td", {}, i + 1), [l.z_mm, l.f_mm, l.beam_diameter_mm, l.clear_aperture_mm, l.clip_loss].map(v => h("td", {class: "num"}, fmt(v)))))));
    fill(foot, footer(r));
  }, form => [h("p", {style: "margin-bottom:12px"}, btn("Find lens pairs for the target", async () => {
    try {
      const r = (await api("action/expander_search", form.data)).outputs; cand.hidden = false;
      fill(cand, h("h2", {}, r.status === "feasible" ? `${r.feasible_count} lens pairs meet the target` : "No lens pair meets the target"), (r.reasons || []).map(t => h("p", {class: "note bad"}, t)), h("p", {class: "muted"}, "Synthetic lens list, not a vendor catalogue."),
        h("div", {class: "scroll"}, h("table", {}, h("tr", {}, ["Type", "f1 (mm)", "f2 (mm)", "Spacing (mm)", "Output (mm)", ""].map((t, i) => h("th", {class: i && i < 5 ? "num" : null}, t))), r.candidates.map(c => h("tr", {}, h("td", {}, c.kind), [c.f1_mm, c.f2_mm, c.spacing_mm, c.output_diameter_mm].map(v => h("td", {class: "num"}, fmt(v))), h("td", {}, c.feasible ? btn("Use", () => {
          const ca = f => Math.abs(f) < 30 || f === -30 ? 11.4 : Math.abs(f) < 250 ? 22.9 : 45.7;
          form.data.lenses = [{f_mm: c.f1_mm, clear_aperture_mm: ca(c.f1_mm), gap_after_mm: c.spacing_mm}, {f_mm: c.f2_mm, clear_aperture_mm: ca(c.f2_mm), gap_after_mm: 0}]; form.render(); form.done();
        }, "small") : h("span", {class: "muted"}, c.reasons.join("; "))))))));
    } catch (e) { toast(e.message); }
  }, "", {id: "search"}))]);
  live.form.tableHost = lensHost; live.form.render();
  await live.run();
}

/* ================= optical performance */
async function pagePsf(box) {
  const v = {order: 3, scale: "linear", decades: 4}, plots = {};
  const read = h("div"), maps = h("div", {class: "three"}), prof = h("div", {class: "two"}), pup = h("div", {class: "two"}), wid = h("div", {class: "panel"}), foot = h("div");
  const bar = h("div", {class: "panel"}, h("div", {class: "toolbar", style: "margin:0"}, h("span", {}, "Excitation ", segmented({1: "1P", 2: "2P", 3: "3P"}, 3, k => { v.order = +k; paint(); }, "Excitation order")), h("span", {}, "Intensity ", segmented({linear: "Linear", log: "Logarithmic"}, "linear", k => { v.scale = k; paint(); }, "Intensity scale")),
    h("label", {}, "decades", h("select", {class: "sel", style: "width:58px", onchange: e => { v.decades = +e.target.value; paint(); }}, [2, 3, 4, 6].map(n => h("option", {value: n, selected: n === 4}, n)))), h("span", {class: "muted"}, "Maps show the signal relative to its maximum.")));
  const mk = (k, parent, o) => { if (plots[k]) plots[k].set(o); else { const b = h("div", {class: "panel"}); parent.append(b); plots[k] = new Plot(b, o); } if (o.title) plots[k].head.querySelector("h3").textContent = o.title; };
  const live = new Live("psf", box, (r, first) => {
    if (first) fill(live.out, bar, maps, read, prof, wid, pup, foot);
    paint();
  });
  function paint() {
    const r = S.results.psf; if (!r) return;
    const o = r.outputs, m = o.metrics, n = v.order, log = v.scale === "log";
    for (const pl of ["xy", "xz", "yz"]) { const q = o.planes[pl], z = q.I.map(row => row.map(x => x ** n));
      mk(pl, maps, {title: `${pl.toUpperCase()} plane, ${n}P`, xlabel: `${pl[0]} (\u00b5m)`, ylabel: `${pl[1]} (\u00b5m)`, equal: true, height: 290, image: {z, a: q.a, b: q.b, lo: 0, hi: 1, kind: "sequential", label: "rel.", log: log ? v.decades : 0}}); }
    const w = o.widths[n + "P"];
    fill(read, readings([[`${n}P width x`, w.fwhm_x_um, "\u00b5m", "wx"], [`${n}P width y`, w.fwhm_y_um, "\u00b5m"], [`${n}P width z`, w.fwhm_z_um, "\u00b5m", "wz"], ["Peak intensity vs unaberrated", m.strehl_1P, "", "strehl"], [`${n}P peak signal vs unaberrated`, m.strehl_1P ** n, ""], ["Wavefront RMS", m.wavefront_rms_waves, "waves"], ["Energy in Ez, focal plane", 100 * m.axial_component_fraction, "%"]]));
    for (const [ax, t] of [["x", "Lateral profile along x"], ["z", "Axial profile"]]) { const q = o.profiles[ax], f = k => q.I.map(x => log ? Math.max(-v.decades, Math.log10(Math.max(x ** k, 1e-30))) : x ** k);
      mk("p" + ax, prof, {title: t, xlabel: `${ax} (\u00b5m)`, ylabel: log ? "log10 relative signal" : "relative signal", height: 230, ylim: log ? [-v.decades, 0.1] : [0, 1.05], series: [1, 2, 3].map(k => ({name: k + "P", x: q.c, y: f(k), color: `--s${k}`, width: k === n ? 3 : 1.5}))}); }
    fill(wid, h("h2", {}, "Full width at half maximum"), h("table", {id: "widths"}, h("tr", {}, ["Order", "x (\u00b5m)", "y (\u00b5m)", "z (\u00b5m)", "Peak signal vs unaberrated"].map((t, i) => h("th", {class: i ? "num" : null}, t))), [1, 2, 3].map(k => h("tr", {}, h("td", {}, k + "P"), ["x", "y", "z"].map(a => h("td", {class: "num"}, fmt(o.widths[k + "P"][`fwhm_${a}_um`]))), h("td", {class: "num"}, fmt(m.strehl_1P ** k))))),
      h("p", {class: "muted", style: "margin-top:6px"}, `Uniform-pupil scalar reference (1P): ${fmt(m.uniform_scalar_fwhm_lateral_um)} \u00b5m lateral, ${fmt(m.uniform_scalar_fwhm_axial_um)} \u00b5m axial. "Not defined" means a hollow focus or a half-maximum outside the calculated range.`));
    const ax = o.pupil_intensity.map((_, i) => -1 + 2 * i / (o.pupil_intensity.length - 1)), top = Math.max(0.1, ...o.wavefront_rad.flat().filter(x => x !== null).map(Math.abs));
    mk("pi", pup, {title: "Pupil illumination", xlabel: "pupil x", ylabel: "pupil y", equal: true, height: 260, image: {z: o.pupil_intensity, a: ax, b: ax, lo: 0, hi: 1, kind: "sequential", label: "rel."}});
    mk("pw", pup, {title: "Pupil wavefront", xlabel: "pupil x", ylabel: "pupil y", equal: true, height: 260, image: {z: o.wavefront_rad, a: ax, b: ax, lo: -top, hi: top, kind: "diverging", label: "rad"}});
    const q = o.sampling;
    fill(foot, footer(r), q ? h("p", {class: "note " + (q.converged ? "good" : "bad"), id: "psfsampling", style: "margin-top:10px"}, `${q.converged ? "\u2713" : "\u2715"} Numerical error of the field in the maps, estimated by ThreePhotonSim: ${q.error < 1e-10 ? "less than 10\u207b\u00b9\u2070" : q.error.toExponential(1)} of the largest possible field, with ${q.nr} \u00d7 ${q.nphi} integration nodes. The model error of the ideal objective is not included.`) : null);
  }
  await live.run();
}

/* ================= microscope */
const SCOPE_CHECK = {transmission: ["Transmission, worst corner", "%", 100, () => `\u2265 ${fmt(S.project.modules.microscope.min_transmission_pct)} %`], pupil_walk_pct: ["Pupil walk", "%", 1, () => `\u2264 ${fmt(S.project.modules.microscope.max_walk_pct)} %`],
  fov_full_um: ["Field of view", "\u00b5m", 1, () => `\u2265 ${fmt(S.project.modules.microscope.min_fov_um)} \u00b5m`], pupil_fill: ["Pupil fill", "", 1, () => `${fmt(S.project.modules.microscope.fill_min)} to ${fmt(S.project.modules.microscope.fill_max)}`]};
async function pageMicroscope(box) {
  let lay; const plots = {};
  const read = h("div"), layBox = h("div", {class: "panel"}), chk = h("div", {class: "panel"}), sw = h("div", {class: "two"}), cmp = h("div", {class: "panel"}), rel = h("div", {class: "panel", hidden: true}), foot = h("div");
  const live = new Live("microscope", box, (r, first) => {
    const o = r.outputs, m = o.metrics, L = o.layout;
    if (first) fill(live.out, layBox, read, h("div", {class: "panel", hidden: true}), chk, rel, sw, cmp, foot);
    fill(read, readings([["Field of view", m.fov_full_um, "\u00b5m", "fov"], ["Pupil fill", m.pupil_fill, "", "fill"], ["Pupil walk", m.pupil_walk_pct, "%", "walk"], ["Transmission, worst corner", m.transmission_pct, "%", "T"], ["Relay magnification", m.relay_magnification, "\u00d7"], ["Back aperture", m.back_aperture_diameter_mm, "mm"], ["Beam at back aperture", m.beam_diameter_pupil_mm, "mm"], ["Scan lens margin", m.scan_lens_margin_mm, "mm"], ["Tube lens margin", m.tube_lens_margin_mm, "mm"]]));
    const nm = {scan_lens: "Scan lens", tube_lens: "Tube lens", pupil: "Objective back aperture"};
    const s = [{x: [0, L.z.pupil], y: [0, 0], color: "--muted", dash: true, width: 1, quiet: true}, ...L.beams.map(b => ({x: b.points.map(p => p[0]), y: b.points.map(p => p[1]), color: b.angle === 0 ? "--s1" : "--s2", width: b.kind === "chief" ? 2 : 0.9, tip: `${b.angle === 0 ? "Centre" : b.angle > 0 ? "Upper scan extreme" : "Lower scan extreme"}, ${b.kind === "chief" ? "beam centre" : "1/e\u00b2 edge"}`})),
      ...Object.keys(nm).map(k => ({x: [L.z[k], L.z[k]], y: [-L.semi[k], L.semi[k]], color: "--ink", width: 3, tips: [0, 1].map(() => [nm[k], `z ${fmt(L.z[k])} mm`, `clear aperture ${fmt(2 * L.semi[k])} mm`])}))];
    const lo = {title: "Scan relay", note: "First-order layout from the scanner midpoint to the objective back aperture. Thick vertical bars are clear apertures.", xlabel: "z (mm)", ylabel: "y (mm)", height: 300, nearest: true, series: s, legend: [["field centre", "--s1"], ["scan extremes", "--s2"]], vlines: [[L.z.scan_lens, "scan lens"], [L.z.tube_lens, "tube lens"], [L.z.pupil, "back aperture"]]};
    if (lay) lay.set(lo); else lay = new Plot(layBox, lo);
    fill(chk, h("h2", {}, "Requirements"), checksTable(o.checks, SCOPE_CHECK));
    const req = S.project.modules.microscope;
    const draw = (k, t, xl, q, y, yl, lim) => { const po = {title: t, xlabel: xl, ylabel: yl, height: 210, series: [{x: q.x, y: q[y], color: "--s1"}], hlines: [[lim, "limit"]], vlines: [[req[k.split(":")[0]], "now"]]}; if (plots[k]) plots[k].set(po); else { const b = h("div", {class: "panel"}); sw.append(b); plots[k] = new Plot(b, po); } };
    const a = o.sweeps.scan_half_angle_deg, b = o.sweeps.beam_diameter_galvo_mm;
    draw("scan_half_angle_deg:T", "Transmission versus scan angle", "scan half-angle (deg)", a, "transmission_pct", "transmission (%)", req.min_transmission_pct);
    draw("scan_half_angle_deg:F", "Field of view versus scan angle", "scan half-angle (deg)", a, "fov_um", "field of view (\u00b5m)", req.min_fov_um);
    draw("beam_diameter_galvo_mm:T", "Transmission versus beam size", "beam at scanner (mm)", b, "transmission_pct", "transmission (%)", req.min_transmission_pct);
    draw("scan_half_angle_deg:W", "Pupil walk versus scan angle", "scan half-angle (deg)", a, "walk_pct", "pupil walk (%)", req.max_walk_pct);
    compare(); fill(foot, footer(r));
  }, form => [h("fieldset", {}, h("legend", {}, "Objective preset"), h("select", {class: "sel", id: "objective", "aria-label": "Objective", onchange: e => { Object.assign(form.data, S.boot.objectives[e.target.value]); form.render(); form.done(); }},
    h("option", {value: "", disabled: true, selected: !match(form.data)}, "Own values"), Object.keys(S.boot.objectives).map(k => h("option", {value: k, selected: match(form.data) === k}, k))), h("p", {class: "muted", style: "font-size:12px;margin-top:4px"}, "Generic objectives with synthetic values, not products.")),
  h("p", {style: "margin-bottom:12px"}, btn("Search relay lenses", search, "", {id: "relay"}))]);
  function match(d) { return Object.entries(S.boot.objectives).filter(([, o]) => Object.entries(o).every(([k, v]) => d[k] === v)).map(([k]) => k)[0]; }
  async function search() {
    try {
      const r = (await api("action/relay_search", live.form.data)).outputs, ok = r.candidates.filter(c => c.pass);
      rel.hidden = false; const pb = h("div");
      fill(rel, h("h2", {}, ok.length ? `${ok.length} of ${r.evaluated} lens pairs meet every requirement` : `None of the ${r.evaluated} lens pairs meets every requirement`), pb,
        h("div", {class: "scroll"}, h("table", {}, h("tr", {}, ["Scan lens (mm)", "Tube lens (mm)", "Transmission (%)", "Walk (%)", "Field (\u00b5m)", "Fill", ""].map(t => h("th", {class: t ? "num" : null}, t))), (r.pareto.length ? r.pareto : r.candidates.slice(0, 6)).slice(0, 8).map(c => h("tr", {}, [c.scan_lens_f_mm, c.tube_lens_f_mm, 100 * c.transmission, c.pupil_walk_pct, c.fov_full_um, c.pupil_fill].map(x => h("td", {class: "num"}, fmt(x))), h("td", {}, c.pass ? btn("Use", () => {
          for (const k of ["scan_lens", "tube_lens"]) { live.form.data[k + "_f_mm"] = c[k + "_f_mm"]; live.form.data[k + "_ca_mm"] = c[k + "_f_mm"] < 150 ? 22 : 45; } live.form.render(); live.form.done(); }, "small") : h("span", {class: "muted"}, "fails " + c.failed.map(f => (SCOPE_CHECK[f] || [f])[0].toLowerCase()).join(", "))))))));
      const tips = l => l.map(c => [`${fmt(c.scan_lens_f_mm)} / ${fmt(c.tube_lens_f_mm)} mm`, `transmission ${fmt(100 * c.transmission)} %`, `field ${fmt(c.fov_full_um)} \u00b5m`, `walk ${fmt(c.pupil_walk_pct)} %, fill ${fmt(c.pupil_fill)}`]), bad = r.candidates.filter(c => !c.pass);
      new Plot(pb, {title: "Trade-off of all lens pairs", note: "Synthetic lens list. The table lists the best compromises.", xlabel: "field of view (\u00b5m)", ylabel: "transmission (%)", height: 240, nearest: true, series: [{name: "meets every requirement", points: 5, color: "--s1", x: ok.map(c => c.fov_full_um), y: ok.map(c => 100 * c.transmission), tips: tips(ok)}, {name: "fails at least one", points: 3, color: "--axis", x: bad.map(c => c.fov_full_um), y: bad.map(c => 100 * c.transmission), tips: tips(bad)}]});
    } catch (e) { toast(e.message); }
  }
  async function compare() {
    const c = S.project.comparison, rs = await Promise.all(c.map(q => api("compute/microscope", q.inputs).catch(e => ({error: e.message}))));
    const cur = S.results.microscope, cols = [["Current", cur], ...c.map((q, i) => [q.name, rs[i]])];
    const rows = [["Field of view (\u00b5m)", "fov_full_um"], ["Transmission (%)", "transmission_pct"], ["Pupil walk (%)", "pupil_walk_pct"], ["Pupil fill", "pupil_fill"], ["Scan lens margin (mm)", "scan_lens_margin_mm"], ["Tube lens margin (mm)", "tube_lens_margin_mm"]];
    const inp = [["NA", "objective_NA"], ["Scan / tube lens (mm)", d => `${fmt(d.scan_lens_f_mm)} / ${fmt(d.tube_lens_f_mm)}`], ["Scan half-angle (deg)", "scan_half_angle_deg"], ["Beam at scanner (mm)", "beam_diameter_galvo_mm"]];
    fill(cmp, h("h2", {}, "Design comparison"), h("div", {class: "toolbar"}, btn("Keep the current design for comparison", () => { if (c.length >= 6) return toast("At most six designs can be compared"); c.push({name: `Design ${c.length + 1}`, inputs: structuredClone(live.form.data)}); changed(); compare(); }, "small", {id: "keep"})),
      h("div", {class: "scroll"}, h("table", {id: "comparison"}, h("tr", {}, h("th", {}, ""), cols.map(([n], i) => h("th", {class: "num"}, i ? h("input", {value: n, class: "sel", style: "width:110px;text-align:right", "aria-label": `Name of design ${i}`, onchange: e => { c[i - 1].name = e.target.value; changed(); }}) : n))),
        inp.map(([t, k]) => h("tr", {}, h("td", {class: "muted"}, t), cols.map(([, r]) => h("td", {class: "num"}, r.error ? "" : typeof k === "function" ? k(r.inputs) : fmt(r.inputs[k]))))),
        rows.map(([t, k]) => h("tr", {}, h("td", {}, t), cols.map(([, r]) => h("td", {class: "num"}, r.error ? "error" : fmt(r.outputs.metrics[k]))))),
        h("tr", {}, h("td", {}, "Own requirements"), cols.map(([, r]) => h("td", {class: "num"}, r.error ? "" : passTag(r.outputs.pass)))),
        c.length ? h("tr", {}, h("td", {}, ""), h("td", {}, ""), c.map((_, i) => h("td", {class: "num"}, btn("Remove", () => { c.splice(i, 1); changed(); compare(); }, "small")))) : null)));
  }
  await live.run();
}

/* ================= adaptive optics */
const AO = {modal_parabolic: "Modal parabolic", spsa: "SPSA"};
async function pageAo(box) {
  const plots = {};
  const read = h("div"), conv = h("div", {class: "panel"}), maps = h("div", {class: "three"}), tab = h("div", {class: "panel"}), modes = h("div", {class: "panel"}), s1 = h("div", {class: "two"}), foot = h("div");
  const mk = (k, parent, o) => { if (plots[k]) plots[k].set(o); else { const b = parent === conv ? conv : h("div", {class: "panel"}); if (b !== conv) parent.append(b); plots[k] = new Plot(b, o); } };
  const live = new Live("ao", box, (r, first) => {
    const o = r.outputs, m = o.metrics, s = o.slm;
    if (first) fill(live.out, conv, read, maps, h("div", {class: "two"}, tab, modes), s1, foot);
    fill(read, readings([["Signal before correction", m.initial_metric, "of ideal"], ["Best signal after correction", m.best_final_metric, "of ideal", "best"], ["Better algorithm here", AO[o.best], ""], ["Initial wavefront RMS", m.initial_rms_rad, "rad"], ["RMS outside the corrected modes", m.uncorrectable_rms_rad, "rad"], ["Modulator phase error, calibrated", m.slm_calibrated_rms_rad, "rad"]]));
    mk("c", conv, {title: "Convergence at an equal measurement budget", note: "True signal of the current correction relative to an unaberrated focus.", xlabel: "measurements", ylabel: "signal / ideal", height: 270, ylim: [0, 1.05], series: Object.entries(o.results).map(([k, v]) => ({name: AO[k], x: v.trace.map(t => t[0]), y: v.trace.map(t => t[1])}))});
    const ax = o.wavefront.map((_, i) => -1 + 2 * i / (o.wavefront.length - 1)), top = Math.max(0.1, ...o.wavefront.flat().filter(x => x !== null).map(Math.abs));
    const map = (k, t, z) => mk(k, maps, {title: t, xlabel: "pupil x", ylabel: "pupil y", equal: true, height: 240, image: {z, a: ax, b: ax, lo: -top, hi: top, kind: "diverging", label: "rad"}});
    map("w0", "Wavefront before", o.wavefront); Object.entries(o.results).forEach(([k, v]) => map("w" + k, `Residual, ${AO[k]}`, v.residual));
    fill(tab, h("h2", {}, "Result per algorithm"), h("table", {}, h("tr", {}, ["", "Signal", "Residual RMS (rad)", "Measurements"].map((t, i) => h("th", {class: i ? "num" : null}, t))), Object.entries(o.results).map(([k, v]) => h("tr", {}, h("td", {}, AO[k]), [v.final_metric, v.residual_rms_rad, v.evaluations].map(x => h("td", {class: "num"}, fmt(x)))))));
    const js = Object.keys(o.aberration).map(Number).sort((a, b) => a - b), best = o.results[o.best].residual_coefficients;
    fill(modes, h("h2", {}, "Coefficients (rad RMS)"), h("table", {}, h("tr", {}, ["Mode", "Before", `After, ${AO[o.best]}`].map((t, i) => h("th", {class: i ? "num" : null}, t))), js.map(j => h("tr", {}, h("td", {}, `Z${j}`, j > 11 ? h("span", {class: "muted"}, " not corrected") : null), h("td", {class: "num"}, fmt(o.aberration[j], 3)), h("td", {class: "num"}, fmt(best[j], 3))))));
    mk("s", s1, {title: "Phase modulator response", note: "Synthetic device and synthetic interferometer", xlabel: "grey level", ylabel: "phase (rad)", height: 220, series: [{name: "measured in simulation", x: s.gray, y: s.measured}, {name: "true response", x: s.gray, y: s.true, dash: true}]});
    mk("e", s1, {title: "Phase error after calibration", note: `RMS ${fmt(s.calibrated_rms_rad, 3)} rad; ${fmt(s.uncalibrated_rms_rad, 3)} rad with a linear assumption`, xlabel: "target phase (rad)", ylabel: "error (rad)", height: 220, series: [{x: s.target, y: s.error, color: "--s1", width: 1.3}]});
    fill(foot, footer(r));
  });
  await live.run();
}

/* ================= mechanical CAD */
async function pageCad(box) {
  let view, section, r0;
  const lensHost = h("div", {class: "panel"}), read = h("div"), v3 = h("div", {class: "panel"}), clr = h("div", {class: "panel"}), sec = h("div", {class: "panel"}), chk = h("div", {class: "panel"}), bom = h("div", {class: "panel"}), brep = h("div", {class: "panel"}), foot = h("div"), vis = h("div", {class: "toolbar", style: "margin:8px 0 0"});
  const cq = S.boot.tools.find(t => t.tool === "CadQuery").state === "available", hidden = new Set(["tube"]);
  const live = new Live("cad", box, (r, first) => {
    const o = r.outputs, m = o.metrics; r0 = r;
    if (first) {
      fill(live.out, v3, read, lensHost, h("div", {class: "two"}, clr, h("div", {}, chk, brep)), sec, bom, foot);
      const ex = h("input", {type: "range", min: 0, max: 100, value: 0, id: "explode", "aria-label": "Exploded view", oninput: () => { view.explode = ex.value / 100; view.draw(); }});
      fill(v3, h("div", {class: "toolbar"}, h("h2", {style: "margin:0"}, "Assembly"), h("label", {}, "Exploded view", ex), segmented({360: "Closed", 270: "Quarter cut", 180: "Half cut"}, 270, k => { view.sweep = +k; view.build(); }, "Cut"), btn("Reset view", () => view.reset(), "small"), btn("+", () => view.zoom(0.85), "small", {"aria-label": "Zoom in"}), btn("\u2212", () => view.zoom(1.18), "small", {"aria-label": "Zoom out"})));
      view = new View3D(v3); view.hidden = hidden; v3.append(vis, h("p", {class: "muted", style: "font-size:12px;margin-top:6px"}, "Drag to rotate, Shift-drag to pan, click then scroll to zoom. The solids are revolved from the calculated part profiles."));
      window.oaView = view;
    }
    fill(vis, ...[...o.parts.map(p => [p.id, p.label]), ["beam", "Beam envelope"]].map(([id, t]) => h("label", {}, h("input", {type: "checkbox", "data-part": id, checked: !hidden.has(id), onchange: e => { e.target.checked ? hidden.delete(id) : hidden.add(id); view.draw(); drawSection(); }}), t)));
    view.load(o.parts, o.beam);
    fill(read, readings([["Length", m.length_mm, "mm", "len"], ["Outer diameter", m.outer_diameter_mm, "mm", "od"], ["Metal mass", m.mass_metal_g, "g"], ["Total mass", m.mass_total_g, "g"], ["Smallest beam clearance", m.min_beam_clearance_mm, "mm", "clear"], ["Interfering pairs", m.interferences, ""]]));
    fill(chk, h("h2", {}, "Requirements"), checksTable(o.checks));
    const cls = {clear: "good", contact: "", tight: "warn", clipping: "bad", interference: "bad"};
    fill(clr, h("h2", {}, "Clearances"), h("p", {class: "muted"}, `Shortest distances between calculated profiles. The beam envelope is ${fmt(o.beam.factor)} times the 1/e\u00b2 radius. Select a row to mark it in the section.`),
      h("div", {class: "scroll", style: "max-height:420px;overflow-y:auto"}, h("table", {id: "clearances"}, o.clearances.map(c => h("tr", {tabindex: "0", style: "cursor:pointer", onclick: () => drawSection(c), onkeydown: e => { if (e.key === "Enter") drawSection(c); }}, h("td", {}, c.name), h("td", {class: "num"}, fmt(c.distance_mm, 3) + " mm"), h("td", {}, h("span", {class: "tag " + cls[c.state]}, c.state)))))));
    drawSection(o.clearances[0]);
    fill(bom, h("h2", {}, "Parts"), h("table", {}, h("tr", {}, ["Part", "Type", "Volume (mm\u00b3)", "Mass (g)"].map((t, i) => h("th", {class: i > 1 ? "num" : null}, t))), o.parts.map(p => h("tr", {}, h("td", {}, p.label), h("td", {}, p.kind), h("td", {class: "num"}, fmt(p.volume_mm3)), h("td", {class: "num"}, fmt(p.mass_g))))));
    fill(brep, h("h2", {}, "CAD solids"), cq ? h("div", {class: "actions"}, btn("Check with CAD kernel", check, "small", {id: "brep"}), btn("Download STEP", async () => { try { await download("/api/action/step", live.form.data, "lens_tube.step"); toast("STEP file created"); } catch (e) { toast(e.message); } }, "small", {id: "step"})) : h("p", {class: "note"}, "CadQuery is not installed. STEP export and the CAD-kernel check are unavailable; the calculated profiles above do not need it."), h("div", {id: "brepout"}));
    fill(foot, footer(r));
  }, form => [h("p", {style: "margin-bottom:12px"}, btn("Take lenses from Beam propagation", () => {
    const b = S.project.modules.beam, stock = d => [12.7, 25.4, 50.8, 76.2].find(x => x >= d * 1.05) || Math.ceil(d * 1.1);
    Object.assign(form.data, {wavelength_nm: b.wavelength_nm, input_diameter_mm: b.input_diameter_mm, lenses: b.lenses.slice(0, 6).map((l, i) => ({label: `L${i + 1}`, f_mm: l.f_mm, diameter_mm: stock(l.clear_aperture_mm), edge_mm: 4, gap_after_mm: l.gap_after_mm}))});
    form.render(); form.done();
  }, "", {id: "frombeam"}))]);
  live.form.tableHost = lensHost; live.form.render();
  function drawSection(c) {
    const o = r0.outputs, col = {cell: "--p-cell", ring: "--p-ring", spacer: "--p-spacer", tube: "--p-tube", lens: "--p-lens"}, s = [];
    o.parts.filter(p => !hidden.has(p.id)).forEach(p => [1, -1].forEach(q => s.push({x: [...p.profile, p.profile[0]].map(v => v[1]), y: [...p.profile, p.profile[0]].map(v => q * v[0]), color: col[p.kind], fill: true, width: 1.4, tip: p.label})));
    if (!hidden.has("beam")) [1, -1].forEach(q => s.push({x: o.beam.profile.map(v => v[1]), y: o.beam.profile.map(v => q * v[0]), color: "--s8", fill: true, width: 1.2, tip: "Beam envelope"}));
    if (c) s.push({x: c.points.map(v => v[1]), y: c.points.map(v => v[0]), color: "--ink", width: 3, tip: `${c.name}: ${fmt(c.distance_mm, 3)} mm`}, {x: c.points.map(v => v[1]), y: c.points.map(v => v[0]), points: 4, color: "--ink", quiet: true});
    const so = {title: "Section with clearance", note: c ? `Marked: ${c.name}, ${fmt(c.distance_mm, 3)} mm (${c.state})` : "", xlabel: "z (mm)", ylabel: "r (mm)", equal: true, nearest: true, height: 330, series: s, legend: [["cells", "--p-cell"], ["lenses", "--p-lens"], ["retaining rings", "--p-ring"], ["spacer", "--p-spacer"], ["tube", "--p-tube"], ["beam envelope", "--s8"]]};
    if (section) { section.set(so); section.head.querySelector("p").textContent = so.note; } else section = new Plot(sec, so);
  }
  async function check() {
    const out = $("#brepout"); fill(out, h("p", {class: "muted"}, "Building solids..."));
    const j = await runJob("cad_check", {inputs: live.form.data}).catch(e => ({status: "failed", error: e.message}));
    if (j.status !== "finished") return fill(out, h("p", {class: "note bad"}, j.error));
    const q = j.result;
    return fill(out, h("p", {class: "note " + (q.pass ? "good" : "bad"), id: "brepresult", style: "margin-top:8px"}, `${q.pass ? "\u2713" : "\u2715"} ${q.volumes.length} volumes and ${q.distances.length} distances compared with CadQuery solids. Largest volume difference ${tiny(q.max_volume_rel_diff)} relative, largest distance difference ${tiny(q.max_distance_diff_mm)} mm.`));
  }
  await live.run();
}

/* ================= tolerance analysis */
async function pageTolerance(box) {
  const host = h("div", {class: "panel"}), prog = h("div", {class: "panel", hidden: true}), out = h("div", {class: "results"}), msg = h("p", {class: "note", id: "tolmsg"});
  const metrics = {fov_full_um: "Field of view", transmission_pct: "Transmission", pupil_walk_pct: "Pupil walk", pupil_fill: "Pupil fill"}, sel = {run: 0, metric: "transmission_pct"};
  const form = new Form("tolerance", () => mark(), () => [h("p", {class: "muted", style: "font-size:12.5px;margin-bottom:10px"}, "Nominal design: the current Microscope designer inputs. The tolerance values are assumptions until you enter supplier data.")]);
  const run = btn("Run Monte Carlo", start, "main", {id: "runmc"});
  form.tableHost = host; form.render();
  box.append(h("div", {class: "work"}, form.el, h("div", {class: "results"}, h("div", {class: "panel"}, h("div", {class: "actions"}, run, msg)), prog, host, out)));
  const same = r => r && JSON.stringify(Object.fromEntries(Object.keys(form.data).sort().map(k => [k, form.data[k]]))) === JSON.stringify(Object.fromEntries(Object.keys(form.data).sort().map(k => [k, r.inputs[k]]))) && Object.entries(r.inputs.scope).every(([k, v]) => S.project.modules.microscope[k] === v);
  function mark() { const r = S.results.tolerance, ok = same(r); out.classList.toggle("stale", !!r && !ok); msg.textContent = !r ? "No result yet for this project." : ok ? "The result matches the current inputs." : "Inputs changed. The result below belongs to earlier inputs; run again."; }
  async function start() {
    run.disabled = true; prog.hidden = false;
    const bar = h("progress", {max: 1, value: 0, "aria-label": "Monte Carlo progress"}), t = h("span", {class: "num", id: "mcprog"}), cancel = btn("Cancel", async () => { await api(`jobs/${id}/cancel`, {}); }, "small"); let id;
    fill(prog, h("div", {class: "toolbar"}, "Simulating assemblies", t, cancel), bar);
    try {
      const j = await runJob("tolerance", {inputs: form.data, scope: S.project.modules.microscope}, q => { id = q.id; bar.max = q.total || 1; bar.value = q.done; t.textContent = `${q.done} / ${q.total || "..."}`; });
      if (j.status === "finished") { S.results.tolerance = j.result; S.jobs.tolerance = j.id; sel.run = 0; draw(); } else toast(j.status === "cancelled" ? "Cancelled; no result was kept" : j.error);
    } catch (e) { toast(e.message); form.serverErrors(e.fields); }
    prog.hidden = true; run.disabled = false; mark();
  }
  function draw() {
    const r = S.results.tolerance; if (!r) return mark();
    const o = r.outputs, y = h("div", {class: "panel", id: "yields"}), hist = h("div", {class: "panel"}), fail = h("div", {class: "panel"}), sens = h("div", {class: "panel"}), tab = h("div", {class: "panel"});
    hbars(y, {title: "Yield", note: "Share of simulated assemblies that meet every requirement. Narrow bar: 95 % confidence interval.", max: 100, rows: o.runs.map(q => ({label: `${q.class}, ${q.compensator === "none" ? "not adjusted" : "adjusted"}`, value: q.yield_pct, range: q.wilson95_pct, text: `${q.yield_pct.toFixed(1)} %`, color: q.compensator === "none" ? "--s1" : "--s3", tip: `${q.passed} of ${q.samples} pass; 95 % interval ${q.wilson95_pct.map(v => v.toFixed(2)).join(" to ")} %`}))});
    y.append(h("p", {class: "foot", style: "margin-top:8px"}, "Adjusted: " + S.boot.compensators[r.inputs.compensator] + `, within ${fmt(r.inputs.compensator_range_pct)} %, no measurement error.`));
    const pick = h("div", {class: "toolbar"}, h("select", {class: "sel", style: "width:260px", "aria-label": "Tolerance class", onchange: e => { sel.run = +e.target.value; detail(); }}, o.runs.map((q, i) => h("option", {value: i, selected: i === sel.run}, `${q.class}, ${q.compensator === "none" ? "not adjusted" : q.compensator}`))), segmented(metrics, sel.metric, k => { sel.metric = k; detail(); }, "Quantity"));
    const hb = h("div"); hist.append(pick, hb); let plot;
    const unit = {fov_full_um: "field of view (\u00b5m)", transmission_pct: "transmission (%)", pupil_walk_pct: "pupil walk (%)", pupil_fill: "pupil fill"}, par = {scan_lens_f_mm: "scan lens f", tube_lens_f_mm: "tube lens f", beam_diameter_galvo_mm: "beam diameter", galvo_separation_mm: "mirror separation", scan_half_angle_deg: "scan angle"};
    function detail() {
      const q = o.runs[sel.run], hh = q.histograms[sel.metric], [lo, hi] = o.limits[sel.metric];
      const po = {title: "Distribution of simulated assemblies", note: `Mean ${fmt(hh.mean)}, standard deviation ${fmt(hh.sd, 3)}, 5 to 95 % range ${fmt(hh.p05)} to ${fmt(hh.p95)}`, xlabel: unit[sel.metric], ylabel: "assemblies", height: 260, bars: hh.counts.map((n, i) => ({x0: hh.edges[i], x1: hh.edges[i + 1], y: n})), vlines: [...(lo !== null ? [[lo, "minimum"]] : []), ...(hi !== null ? [[hi, "maximum"]] : [])]};
      if (plot) { plot.view = null; plot.set(po); plot.head.querySelector("p").textContent = po.note; } else plot = new Plot(hb, po);
      hbars(fail, {title: "Failure modes", note: `Assemblies that miss each requirement, of ${q.samples}. One assembly can miss several.`, max: q.samples, rows: Object.entries(q.failure_counts).map(([k, n]) => ({label: metrics[k], value: n, text: String(n), color: "--s2"}))});
      hbars(sens, {title: "Sensitivity ranking", note: "Share of the nominal margin used by one full tolerance. Above 1 a single error can cause a failure.", rows: q.sensitivities.slice(0, 8).map(t => ({label: `${par[t.parameter]}: ${metrics[t.metric].toLowerCase()}`, value: t.margin_fraction, text: fmt(t.margin_fraction, 3), color: "--s7"}))});
    }
    tab.append(h("h2", {}, "All runs"), h("div", {class: "scroll"}, h("table", {}, h("tr", {}, ["Class", "Adjustment", "Pass", "Yield (%)", "95 % interval (%)", "Recomputed"].map((t, i) => h("th", {class: i > 1 && i < 5 ? "num" : null}, t))), o.runs.map(q => h("tr", {}, h("td", {}, q.class), h("td", {}, q.compensator), h("td", {class: "num"}, `${q.passed} / ${q.samples}`), h("td", {class: "num"}, q.yield_pct.toFixed(2)), h("td", {class: "num"}, q.wilson95_pct.map(v => v.toFixed(2)).join(" to ")), h("td", {}, h("span", {class: "tag " + (q.recomputed.matches_stored ? "good" : "bad")}, q.recomputed.matches_stored ? "\u2713 same" : "\u2715 differs")))))));
    fill(out, y, hist, h("div", {class: "two"}, fail, sens), tab, footer(r)); detail(); mark();
  }
  mark(); draw();
}

/* ================= reports */
async function pageReports(box) {
  const names = ["system", "beam", "psf", "microscope", "ao", "cad", "tolerance"], list = h("div"), prog = h("p", {class: "muted", role: "status"});
  const make = btn("Create report", async () => {
    const sections = [...box.querySelectorAll("input[data-sec]:checked")].map(i => i.dataset.sec);
    if (!sections.length) return toast("Choose at least one section");
    make.disabled = true;
    try {
      if (!await saveAll()) throw new Error("the last changes are not saved");
      const j = await runJob("report", {project: S.pid, sections, tolerance_job: S.jobs.tolerance || null}, q => { prog.textContent = `Calculating sections: ${q.done} of ${q.total || sections.length}`; });
      prog.textContent = j.status === "finished" ? "Report created." : "Not created: " + j.error; await refresh();
    } catch (e) { prog.textContent = "Not created: " + e.message; }
    make.disabled = false; return null;
  }, "main", {id: "make"});
  box.append(pageHead("Reports", "A report recalculates the chosen sections from the saved inputs. It lists the origin of every input, the plots, independent checks, model limits and digests."),
    h("div", {class: "work"}, h("div", {class: "inputs"}, h("div", {class: "panel"}, h("h2", {}, "Sections"), names.map(n => h("p", {}, h("label", {}, h("input", {type: "checkbox", "data-sec": n, checked: true}), " " + PAGES[n][0]))), h("div", {class: "actions", style: "margin:12px 0 6px"}, make), prog)), h("div", {class: "panel"}, h("h2", {}, "Reports of this project"), list)));
  async function refresh() {
    const r = await api(`projects/${S.pid}/reports`);
    fill(list, r.length ? h("table", {id: "reports"}, r.map(x => { const t = x.folder.slice(0, 16), d = `${t.slice(0, 4)}-${t.slice(4, 6)}-${t.slice(6, 8)}T${t.slice(9, 11)}:${t.slice(11, 13)}:${t.slice(13, 15)}Z`, u = f => `/files/reports/${S.pid}/${x.folder}/${f}`;
      return h("tr", {}, h("td", {}, when(d)), h("td", {class: "num"}, x.folder.slice(17)), h("td", {}, h("div", {class: "actions"}, h("a", {href: u("report.html"), target: "_blank"}, "Open HTML"), h("a", {href: u("report.pdf") + "?download"}, "Download PDF"), h("a", {href: u("project.json") + "?download"}, "Project inputs")))); })) : h("p", {class: "muted"}, "No report yet. Choose the sections and create the first one."));
  }
  await refresh();
}

/* ================= extensions (only when the user enabled some) */
async function pageExtensions(box) {
  box.append(pageHead("Extensions", "Engines from separately installed packages that you enabled. They are not part of the public package."), ...S.boot.extensions.map(e => {
    const vals = Object.fromEntries(Object.entries(e.inputs).map(([k, m]) => [k, m.default ?? null])), out = h("div");
    return h("div", {class: "panel", "data-engine": e.name}, h("h2", {}, e.title), h("p", {class: "muted"}, `${e.origin}. ${e.validity.join("; ")}`), h("div", {class: "toolbar", style: "margin-top:8px"}, Object.entries(e.inputs).map(([k, m]) => h("label", {}, `${k}${m.unit ? ` (${m.unit})` : ""}`, h("input", {class: "sel", style: "width:90px", value: vals[k] ?? "", onchange: ev => { const q = parseQuantity(ev.target.value, m.unit); vals[k] = ev.target.value.trim() === "" ? null : q.error ? ev.target.value : q.value; }}))),
      btn("Run", async () => { try { const r = await api("action/extension", {engine: e.name, inputs: vals}); fill(out, h("pre", {class: "num scroll"}, JSON.stringify(r.outputs, null, 1))); } catch (err) { fill(out, h("p", {class: "note bad"}, err.message)); } }, "small")), out);
  }));
}

/* ================= navigation */
const LEAD = {redesign: "Find out why a design misses its requirements, compare verified corrections, and accept one. The original design is never changed.",
  selection: "Find two catalogue lenses for a beam expander, compare the candidates and export the parts. Synthetic and real components are never mixed.",
  coupled: "From one engineering request to a chosen beam expander: optics, mechanics and manufacturing yield are calculated together, and the reasons are shown.",
  alignment: "A design that is perfect on paper is built with errors, loses its performance, and is aligned with imperfect screws and readings. How often does that succeed, and how precise must it be?",
  system: "Edit surfaces and see rays, beam envelope and image quality change at once.", beam: "Follow a Gaussian beam through thin lenses, or search a lens pair for a target diameter.",
  psf: "Vectorial focus of an ideal objective with polarization, pupil fill and aberrations.", microscope: "Scan relay, field, pupil fill and transmission of a laser-scanning microscope.", ao: "Correct a synthetic aberration with two public algorithms and calibrate a synthetic phase modulator.",
  cad: "Lens cells, rings and spacers in a tube, with clearances to the beam and between parts.", tolerance: "Simulate assemblies with manufacturing errors and find what limits the yield."};
async function go(page) {
  if (!PAGES[page] || (page === "extensions" && !S.boot.extensions.length)) page = "home";
  if (location.hash.slice(1) !== page) { location.hash = page; return; }
  S.page = page; document.body.classList.remove("nav");
  document.querySelectorAll("#nav a").forEach(a => a.hash.slice(1) === page ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  document.title = `${PAGES[page][0]} | OpticalAgent ${S.boot.version}`;
  const main = $("#page"), box = h("div", {id: "content", "data-page": page});
  fill(main, box); window.scrollTo(0, 0); drawSpectrum();
  if (LEAD[page]) box.append(pageHead(PAGES[page][0], LEAD[page]));
  try { await PAGES[page][1](box); } catch (e) { box.append(h("p", {class: "note bad"}, "This page could not be shown: " + e.message)); throw e; }
}
function theme(t) { document.documentElement.dataset.theme = t; $("#theme").textContent = t === "dark" ? "Light theme" : "Dark theme"; try { localStorage.setItem("oa.theme", t); } catch (e) { /* optional */ } }

(async function start() {
  let saved = null, last = null;
  try { saved = localStorage.getItem("oa.theme"); last = localStorage.getItem("oa.project"); } catch (e) { /* optional */ }
  theme(saved || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  try {
    S.boot = await api("bootstrap");
    $("#version").textContent = "Version " + S.boot.version;
    $("#appversion").textContent = "OpticalAgent " + S.boot.version;
    $("#nav").append(...Object.entries(PAGES).filter(([k]) => k !== "extensions" || S.boot.extensions.length).map(([k, [t]]) => h("a", {href: "#" + k}, t)));
    const list = await api("projects");
    if (!list.length) list.push({id: (await api("projects", {name: "First project", template: S.boot.templates[0]})).id});
    await openProject(list.some(p => p.id === last) ? last : list[0].id);
  } catch (e) { fill($("#page"), h("p", {class: "note bad"}, "The application server does not answer: " + e.message)); return; }
  $("#saveretry").onclick = saveNow; $("#savediscard").onclick = discardChanges;
  $("#theme").onclick = () => { theme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"); go(S.page); };
  $("#menu").onclick = () => document.body.classList.toggle("nav");
  $("#shell").addEventListener("click", e => { if (e.target.id !== "menu") document.body.classList.remove("nav"); });
  $("#pname").addEventListener("change", e => { const v = e.target.value.trim(); if (!v) { e.target.value = S.project.name; return; } S.project.name = v; changed(); });
  window.addEventListener("hashchange", () => go(location.hash.slice(1)));
  go(location.hash.slice(1) || "home");
}());
