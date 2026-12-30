/* Coupled design and optimization page.  The server searches, evaluates and simulates; this file draws its results.  Every point of the
   Pareto plot is a calculated configuration, and every drawing uses the part profiles, beam radii and traced rays of the shown design. */
"use strict";

const CD_MOUNT = {one_barrel: ["one barrel", "--s4"], fixed_cells: ["two cells, fixed", "--s1"], adjustable_cell: ["two cells, one adjustable", "--s3"]};
const CD_PART = {tube: ["tube", "--p-tube"], cell: ["cells", "--p-cell"], ring: ["rings", "--p-ring"], spacer: ["spacers", "--p-spacer"], adjuster: ["axial adjuster", "--p-adjuster"], stop: ["stop", "--p-stop"], lens: ["lenses", "--p-lens"]};
const CD_GROUP = {optical: "Optical requirements", mechanical: "Mechanical constraints", manufacturing: "Manufacturing target"};
const CD_STEPS = ["Request", "Requirements", "Constraints", "Candidates", "Optics", "Mechanics", "Pareto comparison", "Robustness", "Final design", "Report"];
const pct = (v, n = 2) => (100 * v).toFixed(n) + " %";
const yieldRange = q => `${pct(q.wilson95[0])} to ${pct(q.wilson95[1])}`;

async function pageCoupled(box) {
  const D = S.boot.coupled, pid = S.pid, starter = h("div", {class: "panel"}), steps = h("ol", {class: "steps", id: "cdsteps", "aria-label": "Steps of this page"}), form = h("div", {class: "inputs"});
  const msg = h("p", {class: "note bad", id: "cderror", role: "alert", hidden: true}), stale = h("p", {class: "note warn", id: "cdstale", hidden: true}, "The request changed. The results below belong to the earlier request; generate the candidates again."), prog = h("div", {class: "panel", id: "cdprogress", hidden: true});
  const top = h("div", {class: "results", id: "cdtop"}), pareto = h("section", {class: "panel", id: "cdpareto"}), detail = h("div", {class: "results", id: "cddetail"}), robust = h("div", {class: "results", id: "cdrobust"}), last = h("div", {class: "results", id: "cdfinal"});
  const out = h("div", {class: "results", id: "cdout"}, top, pareto, detail, robust, last), work = h("div", {class: "work"}, form, h("div", {class: "results"}, msg, stale, prog, out));
  let state = null, sent = null, shown = null, view = null, questions = [], errors = {}, busy = false, old = false, seq = 0, limits = {}, axes = ["envelope_length_mm", "envelope_diameter_mm"], plot = null, reports = [];
  box.append(starter, h("div", {style: "height:14px"}), steps, work);
  const block = () => S.project.coupled, here = () => S.pid === pid && S.page === "coupled" && box.isConnected, copy = x => JSON.parse(JSON.stringify(x));
  const T = m => D.titles[m] || m, U = m => ({"power fraction": "%"}[D.units[m]] || D.units[m] || ""), val = (m, v) => v === null || v === undefined ? null : D.units[m] === "power fraction" ? 100 * v : v;
  const axisName = m => m === "yield" ? "estimated yield (%)" : T(m) + (U(m) ? ` (${pretty(U(m))})` : "");
  const row = k => state.candidates.designs.find(d => d.key === k), rows = () => state && state.candidates ? state.candidates.designs : [];
  const panel = (id, title, ...kids) => h("section", {class: "panel", id}, h("h2", {}, title), kids);
  const table = (id, heads, list) => h("div", {class: "scroll"}, h("table", {id}, h("thead", {}, h("tr", {}, heads.map(([t, c]) => h("th", {class: c || null}, t)))), h("tbody", {}, list)));
  const cells = (heads, list) => list.map((x, i) => h("td", {class: heads[i][1] || null}, x));
  const nameOf = d => `Design ${d.number}`, describe = d => `${first(d.layout)}, ${CD_MOUNT[d.mount][0]}`;

  /* ---------- 1. request ---------- */
  const text = h("textarea", {id: "cdrequest", "aria-label": "Engineering request", placeholder: "For example: " + D.examples[0].text});
  async function read(t) {
    if (busy) return toast("A calculation is running. Cancel it first.");
    text.value = t;
    try {
      const r = await api("action/coupled_read", {text: t});
      S.project.coupled = {text: t, values: r.values, selected: null};
      questions = [...r.questions, ...r.notes]; errors = {}; changed(); drawForm(); await load();
      if (!questions.length && !state.candidates) await run("coupled_candidates");
    } catch (e) { fault(e); }
    return null;
  }
  fill(starter, h("div", {class: "ask"}, h("label", {for: "cdrequest", class: "vh"}, "Engineering request"), text), h("div", {class: "actions", style: "margin-top:8px"}, btn("Read and generate candidates", () => read(text.value), "main", {id: "cdread"}),
    D.examples.map((e, i) => btn(e.title, () => read(e.text), "small", {"data-example": i}))), h("p", {class: "note warn", style: "margin-top:12px"}, D.notice));
  if (block()) text.value = block().text;

  /* ---------- 2. and 3. requirements and constraints ---------- */
  function edited() {
    if (block().selected) block().selected = null;                      // a choice belongs to the request it was made for
    changed(); if (state && state.candidates) { old = true; stale.hidden = false; out.classList.add("stale"); } drawSteps(); drawFinal();
  }
  function drawForm() {
    work.hidden = steps.hidden = !block();
    if (!block()) return;
    const v = block().values;
    const line = (key, label, control, unit) => h("div", {class: "cq", "data-field": key}, h("label", {for: "cd_" + key}, label), control, h("span", {class: "muted"}, unit || ""), errors[key] ? h("p", {class: "err"}, errors[key]) : null);
    const number = (key, label, unit, now, base, scale, set) => {
      const show = x => x === null || x === undefined ? "" : String(+(x * scale).toPrecision(10)), i = h("input", {id: "cd_" + key, class: "sel num", inputmode: "decimal", autocomplete: "off", value: show(now ?? base), placeholder: base === null ? "required" : show(base), "aria-invalid": errors[key] ? "true" : null, "data-default": now === undefined ? "yes" : null});
      i.addEventListener("change", () => {
        const t = i.value.trim().replace(/\u2212/g, "-"), x = Number(t);
        if (t !== "" && !Number.isFinite(x)) { i.setAttribute("aria-invalid", "true"); toast(`${label}: enter one number. The last valid value is still used.`); return; }
        i.removeAttribute("aria-invalid"); set(t === "" ? undefined : +(x / scale).toPrecision(12)); if (t === "") i.value = show(base); i.toggleAttribute("data-default", t === ""); edited();
      });
      return line(key, label, i, pretty(unit));
    };
    const put = k => x => { if (x === undefined) delete v[k]; else v[k] = x; };
    const inside = (k, n) => x => { const m = {...(v[k] || {})}; if (x === undefined) delete m[n]; else m[n] = x; if (Object.keys(m).length) v[k] = m; else delete v[k]; };
    const checks = (k, names) => h("div", {"data-field": k}, Object.entries(names).map(([n, t]) => h("p", {}, h("label", {}, h("input", {type: "checkbox", "data-choice": `${k}.${n}`, checked: (v[k] || Object.keys(names)).includes(n), onchange: e => {
      const now = v[k] || Object.keys(names), next = Object.keys(names).filter(m => m === n ? e.target.checked : now.includes(m));
      if (!next.length) { e.target.checked = true; toast("Choose at least one."); return; }
      if (next.length === Object.keys(names).length) delete v[k]; else v[k] = next;
      edited(); }}), " " + t))));
    fill(form, h("div", {class: "panel"}, h("div", {class: "actions", style: "margin-bottom:12px"}, btn("Generate candidates", () => run("coupled_candidates"), "main", {id: "cdrun"})),
      Object.entries(CD_GROUP).map(([g, t]) => h("fieldset", {"data-group": g}, h("legend", {}, t), D.fields.filter(f => f.group === g).map(f => number(f.name, pretty(f.title), f.unit, v[f.name], f.default, f.scale, put(f.name))),
        g === "manufacturing" ? line("effort", "Sample size", h("select", {id: "cd_effort", class: "sel", onchange: e => { v.effort = e.target.value; edited(); }}, Object.entries(D.effort).map(([k, n]) => h("option", {value: k, selected: k === (v.effort || "quick")}, n)))) : null)),
      h("fieldset", {}, h("legend", {}, "Optical layouts"), checks("layouts", D.layouts)), h("fieldset", {}, h("legend", {}, "Mounting options"), checks("mounts", D.mounts)),
      h("details", {class: "foot", id: "cdtolerances", open: !!v.tolerances}, h("summary", {}, "Assumed manufacturing tolerances"), h("p", {style: "margin:6px 0"}, "Largest deviations of the invented mounts. Enter your own values when you have them."),
        D.tolerances.map(t => number("t_" + t.id.replace(/\W/g, "_"), first(t.id), t.unit, (v.tolerances || {})[t.id], t.default, 1, inside("tolerances", t.id)))),
      h("details", {class: "foot", id: "cdweights", open: !!v.weights, style: "margin-top:8px"}, h("summary", {}, "Preference weights"), h("p", {style: "margin:6px 0"}, "They only choose between designs that meet every requirement. 0 leaves a criterion out."),
        Object.entries(D.weights).map(([k, w]) => number("w_" + k, first(D.weight_titles[k]), "", (v.weights || {})[k], w, 1, inside("weights", k)))),
      h("p", {class: "key", style: "margin-top:10px"}, "Grey values are first values of this page, not part of your request. Empty a field to return to them.")));
  }

  /* ---------- calculations ---------- */
  const tiny = x => Math.abs(x) < 1e-9 ? "below 1e-9" : fmt(x, 2);
  function fault(e) { errors = e.fields || {}; msg.textContent = first(e.message); msg.hidden = false; if (Object.keys(errors).length) drawForm(); }
  async function load() {
    const n = ++seq; msg.hidden = true;
    if (!block()) return;
    const gone = D.fields.filter(f => f.default === null && block().values[f.name] == null);
    if (gone.length) { state = null; draw(); fault({message: "missing: " + gone.map(f => f.title.toLowerCase()).join(", "), fields: Object.fromEntries(gone.map(f => [f.name, "required"]))}); return; }
    try {
      const b = copy(block()), s = await api("action/coupled_state", {block: b});
      if (n !== seq || !here()) return;
      state = s; sent = b; old = false; draw();
    } catch (e) { if (n === seq && here()) { state = null; draw(); fault(e); } }
  }
  async function run(kind, more = {}) {
    if (busy) return null;
    const n = ++seq, b = old && kind !== "coupled_candidates" ? sent : copy(block()), t = h("span", {id: "cdprogtext"}, "Starting"), bar = h("progress", {"aria-label": "Progress"}); let id = null;
    busy = true; msg.hidden = true; prog.hidden = false; lock(true);
    fill(prog, h("div", {class: "toolbar"}, t, btn("Cancel", () => id && api(`jobs/${id}/cancel`, {}), "small", {id: "cdcancel"})), bar);
    try {
      const j = await runJob(kind, {block: b, ...more}, q => { id = q.id; t.textContent = `${first(q.note || "Calculating")}${q.total ? `, ${q.done} of ${q.total}` : ""} (${Math.round(q.elapsed_s)} s)`; if (q.total) { bar.max = q.total; bar.value = q.done; } else bar.removeAttribute("value"); });
      if (!here()) return null;
      if (j.status === "cancelled") toast("Cancelled; no result was kept");
      else if (j.status !== "finished") throw new Error(j.error);
      else if (n === seq) { if (kind === "coupled_robust") shown = null; state = j.result; sent = b; errors = {}; old = JSON.stringify({...b, selected: null}) !== JSON.stringify({...copy(block()), selected: null}); drawForm(); draw(); }
    } catch (e) { if (here()) fault(e); } finally { busy = false; prog.hidden = true; lock(false); }
    return null;
  }
  const lock = on => box.querySelectorAll("#cdrun,#cdread,#cdrobustrun,#cdverify,#cdreport,[data-example]").forEach(b => { b.disabled = on; });

  /* ---------- results ---------- */
  function draw() {
    stale.hidden = !old; out.classList.toggle("stale", old); plot = null;
    drawTop(); drawPareto();
    const names = rows().map(d => d.key), rec = state && state.candidates ? state.candidates.recommendations.map(r => r.key) : [], best = state && state.robustness && state.robustness.methods.robust.key;
    if (!names.includes(shown)) shown = [block() && block().selected && block().selected.design, best, ...rec, names[0]].find(k => names.includes(k)) || null;
    drawRobust(); drawFinal(); drawSteps();
    if (shown) show(shown); else { fill(detail); view = null; }
  }
  function drawSteps() {
    const c = !old && state && state.candidates, some = c && c.designs.length, r = !old && state && state.robustness, done = [block() && block().text, block(), block(), c, some, some, some, r, block() && block().selected, reports.length];
    fill(steps, CD_STEPS.map((t, i) => h("li", {class: done[i] ? "on" : null, "data-step": i + 1, "data-done": String(!!done[i])}, `${i + 1}. ${t}${done[i] ? " \u2713" : ""}`)));
  }
  function drawTop() {
    const c = state && state.candidates, q = questions.length ? h("section", {class: "panel", id: "cdquestions"}, h("h2", {}, "The request leaves questions open"), h("ul", {class: "plain"}, questions.map(t => h("li", {}, first(t)))), h("p", {class: "muted", style: "margin-top:8px"}, "Nothing is guessed. Check the values on the left, then generate the candidates.")) : null;
    if (!state) return fill(top, q);
    const m = state.commercial, assume = panel("cdassumptions", "Assumptions", h("ul", {class: "plain"}, state.assumptions.map(t => h("li", {}, first(t) + "."))));
    const shop = panel("cdcommercial", "Commercial components", h("p", {class: "note " + (m.state === "not_satisfied" ? "bad" : "warn"), "data-state": m.state}, m.text), m.local_only ? h("p", {class: "foot", style: "margin-top:6px"}, "Made with manufacturer or user data for local use only. Do not pass it on.") : null,
      m.pairs.length ? h("details", {class: "foot"}, h("summary", {}, "Lens pairs that meet the optical limits"), h("ul", {}, m.pairs.map(p => h("li", {}, `${p.id}: ${fmt(p.magnification)}x, ${fmt(p.length_mm)} mm`)))) : null);
    if (!c) return fill(top, q, shop, assume);
    const H = [["Layout and mount"], ["Combinations", "num"], ["Feasible", "num"], ["Ruled out", "num"], ["Data missing", "num"], ["Why combinations are ruled out"]], ok = c.designs.length > 0;
    return fill(top, q, h("section", {class: "panel", id: "cdverdict", "data-status": c.status}, h("p", {class: "state"}, h("span", {class: "tag " + (ok ? "good" : "bad")}, ok ? "Feasible designs found" : c.status === "infeasible" ? "No design possible" : "No design found")), h("p", {}, first(c.summary) + "."),
      h("p", {class: "muted"}, `${c.combinations} combinations of lenses, orientations and mounts, ${c.calculations.search} calculated in detail.`),
      h("h3", {style: "margin-top:12px"}, "Configurations"), table("cdarchitectures", H, c.architectures.map(a => h("tr", {"data-arch": a.architecture}, cells(H, [h("b", {}, a.architecture), a.total, a.feasible, a.ruled_out, a.undetermined, a.why.slice(0, 3).map(w => h("div", {}, `${w.count}: ${first(w.example.replace(/_/g, " "))}`))]))))), shop, assume);
  }

  /* ---------- 7. Pareto comparison ---------- */
  const value = (d, m) => m === "yield" ? (d.estimate ? 100 * d.estimate.passed / d.estimate.samples : null) : val(m, d.metrics[m]);
  function drawPareto() {
    pareto.hidden = !rows().length;
    if (pareto.hidden) return;
    const w = state.with_yield, onFront = d => w ? d.on_yield_front : d.on_front, names = [...D.objectives, "magnification", "transmission", "smallest_clearance_mm", ...(w ? ["yield"] : [])];
    axes = axes.map((a, i) => names.includes(a) ? a : ["envelope_length_mm", "envelope_diameter_mm"][i]); if (w && !pareto.dataset.yield) { axes[1] = "yield"; pareto.dataset.yield = "1"; } if (!w) delete pareto.dataset.yield;
    const host = h("div"), pick = i => h("label", {}, i ? "Vertical" : "Horizontal", h("select", {class: "sel", style: "width:200px", id: i ? "cdy" : "cdx", onchange: e => { axes[i] = e.target.value; points(); }}, names.map(m => h("option", {value: m, selected: m === axes[i]}, first(axisName(m))))));
    const labels = {optical: "best nominal optics", compact: "most compact", preferred: "best nominal match"}, H = [["Design"], ["Why listed"], ["Configuration"], ["Length (mm)", "num"], ["Diameter (mm)", "num"], ["Direction change (mrad/mm)", "num"], ["Made to measure", "num"], [w ? `Yield, ${w.samples} samples` : "Yield", "num"]];
    const why = {}, add = (k, t) => { if (k && row(k)) (why[k] = why[k] || []).push(t); };
    if (w) add(w.preferred, "best match with yield");
    if (state.robustness) Object.values(state.robustness.methods).forEach(m => add(m.key, m.title.toLowerCase()));
    state.candidates.recommendations.forEach(r => add(r.key, labels[r.category] || r.title)); rows().filter(onFront).forEach(d => add(d.key, "on the front"));
    fill(pareto, h("h2", {}, "Pareto comparison"), h("div", {class: "toolbar"}, pick(0), pick(1)), host,
      h("p", {class: "muted", style: "margin:4px 0 12px"}, `${rows().length} feasible designs. The front uses ${w ? "all five objectives and the estimated yield" : "all five objectives"}: length, diameter, spherical aberration, pointing sensitivity and parts made to measure. Designs with equal values lie on top of each other. Click a point or a row to see the design.`),
      table("cddesigns", H, Object.entries(why).slice(0, 14).map(([k, t]) => { const d = row(k); return h("tr", {"data-design": k, class: k === shown ? "focus" : null}, cells(H, [h("button", {type: "button", class: "btn small", onclick: () => show(k, true)}, nameOf(d)), t.join(", "), describe(d), fmt(d.metrics.envelope_length_mm), fmt(d.metrics.envelope_diameter_mm), fmt(d.metrics.pointing_sensitivity_mrad_per_mm), d.metrics.made_to_measure_parts, d.estimate ? pct(d.estimate.passed / d.estimate.samples, 1) : "not simulated"])); })));
    const goal = sent.values.min_yield ?? D.fields.find(f => f.name === "min_yield").default;
    function points() {
      const ok = d => value(d, axes[0]) !== null && value(d, axes[1]) !== null, tips = l => l.map(d => [`${nameOf(d)}, ${CD_MOUNT[d.mount][0]}`, `${T(axes[0]) || axes[0]} ${fmt(value(d, axes[0]))}`, `${axes[1] === "yield" ? "estimated yield" : T(axes[1])} ${fmt(value(d, axes[1]))}`, onFront(d) ? "on the front" : "not on the front"]);
      const s = Object.entries(CD_MOUNT).flatMap(([m, [t, col]]) => [[false, 3], [true, 5.5]].map(([f, size]) => { const l = rows().filter(d => d.mount === m && onFront(d) === f && ok(d)); return {x: l.map(d => value(d, axes[0])), y: l.map(d => value(d, axes[1])), keys: l.map(d => d.key), tips: tips(l), points: size, color: col, name: t}; })).filter(q => q.x.length);
      const now = row(shown); if (now && ok(now)) s.push({x: [value(now, axes[0])], y: [value(now, axes[1])], points: 9, ring: true, color: "--ink", quiet: true});
      const o = {title: `${first(axes[0] === "yield" ? "estimated yield" : T(axes[0]))} and ${axes[1] === "yield" ? "estimated yield" : T(axes[1])}`, xlabel: axisName(axes[0]), ylabel: axisName(axes[1]), height: 330, nearest: true, series: s, onpick: k => show(k, true), hlines: axes[1] === "yield" ? [[100 * goal, "required"]] : [], vlines: axes[0] === "yield" ? [[100 * goal, "required"]] : [],
        legend: [...Object.entries(CD_MOUNT).filter(([m]) => rows().some(d => d.mount === m)).map(([, q]) => q), ["large points: on the front, circle: shown design", "--ink"]]};
      if (plot) { plot.view = null; plot.set(o); plot.head.querySelector("h3").textContent = o.title; } else plot = new Plot(host, o);
      window.oaCoupledPlot = plot;
    }
    pareto.redraw = points; points();
  }

  /* ---------- 5. and 6. one design ---------- */
  async function show(k, move) {
    shown = k; pareto.querySelectorAll("tr[data-design]").forEach(r => r.classList.toggle("focus", r.dataset.design === k));
    if (pareto.redraw) pareto.redraw();
    try {
      const d = await api("action/coupled_design", {block: sent, design: k});
      if (k !== shown || !here()) return;
      limits = Object.fromEntries(d.margins.map(m => [m.name, m.title])); drawDetail(d); drawYield(); drawFinal();
      if (move) $("#cdhead").scrollIntoView({behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start"});
    } catch (e) { if (here()) fault(e); }
  }
  const mirrored = p => [1, -1].map(s => ({x: [...p.profile, p.profile[0]].map(v => v[1]), y: [...p.profile, p.profile[0]].map(v => s * v[0])}));
  function sectionPlot(host, g, title, hidden, mark, height) {
    const s = g.parts.filter(p => !hidden.has(p.id)).flatMap(p => mirrored(p).map(q => ({...q, color: CD_PART[p.kind][1], fill: true, width: 1.4, tip: p.label})));
    if (!hidden.has("beam")) [1, -1].forEach(q => s.push({x: g.beam_solid.profile.slice(1, -1).map(v => v[1]), y: g.beam_solid.profile.slice(1, -1).map(v => q * v[0]), color: "--s8", width: 1.2, tip: "1/e\u00b2 radius"}));
    if (mark) s.push({x: mark.points.map(v => v[1]), y: mark.points.map(v => v[0]), color: "--ink", width: 3, tip: mark.name}, {x: mark.points.map(v => v[1]), y: mark.points.map(v => v[0]), points: 4, color: "--ink", quiet: true});
    const kinds = new Set(g.parts.map(p => p.kind));
    return {title, note: mark ? `Marked: ${mark.name}, ${fmt(mark.distance_mm, 3)} mm` : "Calculated part profiles, both axes to the same scale", xlabel: "z (mm)", ylabel: "r (mm)", equal: true, nearest: true, height, series: s, legend: [...Object.entries(CD_PART).filter(([n]) => kinds.has(n)).map(([, q]) => q), ["beam, 1/e\u00b2 radius", "--s8"]]};
  }
  function marginTable(d) {
    const H = [["Limit"], ["Value", "num"], ["Allowed", "num"], ["Margin", "num"], ["Assemblies that miss it", "num"], [""]], unit = m => m.unit === "power fraction" ? ["%", 100] : [m.unit, 1];
    const line = m => { const [u, k] = unit(m), n = v => typeof v === "number" ? fmt(v * k) : "";
      return h("tr", {"data-margin": m.name}, cells(H, [first(m.title), n(m.value), `${n(m.limit)} ${pretty(u)}`.trim(), n(m.margin), m.missed === null ? "not simulated" : `${m.missed} of ${m.samples}`, passTag(m.ok)])); };
    const by = (a, b) => (a.relative ?? Infinity) - (b.relative ?? Infinity), of = k => d.margins.filter(m => m.kind === k).sort(by);
    return panel("cdmargins", "Constraint margins", h("p", {class: "muted"}, "Smallest relative margin first. The last numbers count simulated assemblies with all adjustments."), h("h3", {style: "margin-top:8px"}, "Optical limits"), table("cdopticalmargins", H, of("optical").map(line)),
      h("details", {style: "margin-top:10px", id: "cdmechanicalmargins", open: true}, h("summary", {}, h("b", {}, `Mechanical limits (${of("mechanical").length})`)), table(null, H, of("mechanical").map(line))));
  }
  function drawDetail(d) {
    const g = d.drawings, m = d.metrics, hidden = new Set(["H1"]), cut = new Set(), R = state.candidates.recommendations.find(r => r.key === d.key), cq = S.boot.tools.find(t => t.tool === "CadQuery").state === "available";
    const optics = h("section", {class: "panel", id: "cdoptics"}, h("h2", {}, "Optical layout and beam")), v3 = h("section", {class: "panel", id: "cd3d"}), mech = h("section", {class: "panel", id: "cdmechanics"}), a = h("div"), b = h("div", {style: "margin-top:14px"}), sec = h("div");
    const get = (what, name) => async () => { try { await download("/api/action/" + what, {block: sent, design: d.key}, name); } catch (e) { toast(e.message); } };
    fill(detail, h("h2", {id: "cdhead", style: "margin:6px 0 0", "data-design": d.key}, `${nameOf(d)}: ${describe(d)}`), h("p", {class: "muted", style: "margin-top:-8px"}, Object.values(d.options).join(", ")), R ? h("p", {class: "note"}, `${R.title}: ${R.rule}.`) : null,
      readings([["Mechanical length", m.envelope_length_mm, "mm", "length"], ["Outer diameter", m.envelope_diameter_mm, "mm"], ["Magnification", m.magnification, "x", "magnification"], ["Output beam", m.output_diameter_mm, "mm"], ["Divergence ratio", m.divergence_ratio, ""], ["Spherical aberration", m.aberration_rms_waves, "waves"], ["Clipping loss", 100 * m.clipping, "%"], ["Transmission", 100 * m.transmission, "%"], ["Smallest clearance", m.smallest_clearance_mm, "mm"]]),
      optics, v3, mech, marginTable(d));
    optics.append(a, b, h("p", {class: "note " + (g.check.pass ? "good" : "bad"), id: "cdraycheck", style: "margin-top:8px"}, `${g.check.pass ? "\u2713" : "\u2715"} Independent check, ${g.check.name}: ${fmt(g.check.engine, 6)} and ${fmt(g.check.independent, 6)}`), g.warnings.map(t => h("p", {class: "note warn", style: "margin-top:6px"}, first(t) + ".")));
    const lens = g.parts.filter(p => p.kind === "lens").flatMap(p => mirrored(p).map(q => ({...q, color: "--p-lens", fill: true, width: 1.6, tip: p.label})));
    new Plot(a, {title: "Optical layout", note: "Exactly traced rays that enter parallel to the axis, and the calculated beam. Heights are enlarged.", xlabel: "z (mm)", ylabel: "height (mm)", nearest: true, height: 300, legend: [["lenses", "--p-lens"], ["traced rays", "--s2"], ["beam, 1/e\u00b2 radius", "--s8"]],
      series: [...lens, ...[1, -1].map(q => ({x: g.beam.z, y: g.beam.radius.map(r => q * r), color: "--s8", width: 1.6, tip: "1/e\u00b2 radius"})), ...g.rays.map(q => ({x: q.z, y: q.r, color: "--s2", width: 1.2, tip: `ray at ${fmt(q.height_mm)} mm`}))]});
    const near = g.apertures.filter(q => q.diameter_mm < 6 * Math.max(...g.beam.radius) * 2);
    new Plot(b, {title: "Gaussian beam envelope", note: "1/e\u00b2 diameter through all surfaces, and the free diameter of every opening.", xlabel: "z (mm)", ylabel: "diameter (mm)", nearest: true, height: 240, ylim: [0, 1.1 * Math.max(...near.map(q => q.diameter_mm), ...g.beam.radius.map(r => 2 * r))],
      series: [{name: "beam diameter", x: g.beam.z, y: g.beam.radius.map(r => 2 * r), color: "--s8"}, {name: "free openings", x: near.map(q => q.z_mm), y: near.map(q => q.diameter_mm), points: 4, color: "--ink", tips: near.map(q => [`${q.part}, ${q.aperture}`, `opening ${fmt(q.diameter_mm)} mm`, `beam ${fmt(q.beam_diameter_mm)} mm`])}], vlines: Object.entries(g.vertices).map(([k, z]) => [z[0], k])});

    /* three-dimensional assembly and section share the visible parts */
    const ex = h("input", {type: "range", min: 0, max: 100, value: 0, id: "cdexplode", "aria-label": "Exploded view", oninput: () => { view.explode = ex.value / 100; view.draw(); }});
    fill(v3, h("div", {class: "toolbar"}, h("h2", {style: "margin:0"}, "Three-dimensional assembly"), h("label", {}, "Exploded view", ex), segmented({360: "Closed", 270: "Quarter cut", 180: "Half cut"}, 270, k => { view.sweep = +k; view.build(); }, "Cut"), btn("Reset view", () => { view.reset(false); view.dist = 1.4; view.draw(); }, "small"), btn("+", () => view.zoom(0.85), "small", {"aria-label": "Zoom in"}), btn("\u2212", () => view.zoom(1.18), "small", {"aria-label": "Zoom out"})));
    view = new View3D(v3); view.hidden = hidden; view.dist = 1.4; view.load(g.parts, g.beam_solid); window.oaCoupledView = view;
    let mark = null, section = null;
    const drawSection = () => { const o = sectionPlot(sec, g, "Mechanical cross-section", cut, mark, 320); if (section) { section.set(o); section.head.querySelector("p").textContent = o.note; } else section = new Plot(sec, o); };
    v3.append(h("div", {class: "toolbar", style: "margin:8px 0 0"}, [...g.parts.map(p => [p.id, p.label]), ["beam", "Beam"]].map(([id, t]) => h("label", {}, h("input", {type: "checkbox", "data-part": id, checked: !hidden.has(id), onchange: e => { if (e.target.checked) { hidden.delete(id); cut.delete(id); } else { hidden.add(id); cut.add(id); } view.draw(); drawSection(); }}), t))),
      h("p", {class: "muted", style: "font-size:12px;margin-top:6px"}, "Drag to rotate, Shift-drag to pan. The solids are revolved from the calculated part profiles; the CAD file is made from the same profiles."));
    const gaps = g.separations.filter(q => q.state !== "contact"), cad = h("div", {id: "cdcad"});
    fill(mech, h("h2", {}, "Mechanical evaluation"), sec, h("h3", {style: "margin-top:10px"}, "Distances between parts"), h("p", {class: "muted"}, `${g.separations.length - gaps.length} pairs touch as intended. Select a row to mark a gap in the section.`),
      h("div", {class: "scroll", style: "max-height:260px;overflow-y:auto"}, h("table", {id: "cdgaps"}, h("tbody", {}, gaps.map(q => { const on = () => { mark = q; drawSection(); }; return h("tr", {tabindex: "0", style: "cursor:pointer", onclick: on, onkeydown: e => { if (e.key === "Enter") on(); }}, h("td", {}, q.name), h("td", {class: "num"}, fmt(q.distance_mm, 3) + " mm"), h("td", {}, h("span", {class: "tag " + (q.state === "clear" ? "good" : "bad")}, q.state))); })))),
      h("div", {class: "actions", style: "margin-top:12px"}, btn("Drawing, SVG", get("coupled_svg", "coupled_design.svg"), "small", {id: "cdsvg"}), cq ? [btn("Assembly, STEP", get("coupled_step", "coupled_design.step"), "small", {id: "cdstep"}), btn("Check with CAD kernel", async () => {
        fill(cad, h("p", {class: "muted"}, "Building solids..."));
        const j = await runJob("coupled_cad", {block: sent, design: d.key}).catch(e => ({status: "failed", error: e.message})), q = j.result;
        fill(cad, j.status !== "finished" ? h("p", {class: "note bad"}, j.error) : h("p", {class: "note " + (q.pass ? "good" : "bad"), id: "cdcadresult", style: "margin-top:8px"}, `${q.pass ? "\u2713" : "\u2715"} ${q.volumes} volumes and ${q.distances} distances compared with CAD solids. Largest differences: ${tiny(q.largest_volume_difference)} relative and ${tiny(q.largest_distance_difference_mm)} mm.`)); }, "small", {id: "cdcadrun"})] : h("span", {class: "muted"}, "CadQuery is not installed, so STEP files and the CAD check are not available.")), cad);
    drawSection();
  }

  /* ---------- 8. robustness ---------- */
  const decisionTag = v => { const [t, c] = {shown: ["\u2713 yield shown", "good"], "not reached": ["\u2715 yield not reached", "bad"], open: ["? not decided", "warn"]}[v.state]; return h("span", {class: "tag " + c, "data-decision": v.state}, t); };
  const each = h("div", {class: "results", id: "cdyield"});
  function drawRobust() {
    const c = state && state.candidates, r = state && state.robustness;
    if (!c || !c.designs.length) return fill(robust);
    const start = btn(r ? "Repeat the robustness analysis" : "Run the robustness analysis", () => run("coupled_robust"), r ? "small" : "main", {id: "cdrobustrun"});
    if (!r) return fill(robust, panel("cdrobustness", "Robustness analysis", h("p", {class: "muted", style: "margin-bottom:10px"}, "Simulates assemblies with manufacturing errors, adjusts each one as in a workshop, and counts those that meet every limit. It compares the best nominal design, a simple engineering choice and the most robust designs. This takes about one minute with the quick sample size and several minutes with the full one."), start), each);
    const bars = h("div", {id: "cdyieldbars"}), M = Object.entries(r.methods), target = r.acceptance.min_yield, H = [["Method"], ["Design"], ["Decision"], ["Evidence"]];
    hbars(bars, {title: "Predicted yield", note: `Share of new simulated assemblies that meet every limit. Narrow bar: 95 % interval. Required: ${pct(target, 1)}.`, max: 100, rows: M.filter(([, m]) => m.key).flatMap(([k, m]) => Object.entries(D.conditions).filter(([n]) => n !== "axial").map(([n, t]) => { const q = state.tested[m.key].verified.conditions[n];
      return {label: `${m.title}, ${t}`, value: 100 * q.yield, range: q.wilson95.map(x => 100 * x), text: pct(q.yield), color: n === "adjusted" ? "--s3" : "--s1", tip: `${q.passed} of ${q.samples} pass, 95 % interval ${yieldRange(q)}`, method: k}; }))});
    return fill(robust, h("section", {class: "panel", id: "cdrobustness", "data-status": r.status}, h("h2", {}, "Robustness analysis"), h("p", {class: "state"}, h("span", {class: "tag " + ({reached: "good", "not reached": "bad"}[r.status] || "warn")}, {reached: "Required yield shown in simulation", "not reached": "Required yield not reached"}[r.status] || "Not decided")), h("p", {}, first(r.summary) + "."), h("div", {style: "height:12px"}), bars,
      table("cdmethods", H, M.map(([k, m]) => { const v = m.key && state.tested[m.key].verified; return h("tr", {"data-method": k}, cells(H, [h("b", {}, m.title), m.key ? btn(nameOf(row(m.key)), () => show(m.key, true), "small") : "none", v ? decisionTag(v.decision) : "", v ? first(v.decision.text) : m.reason])); })),
      h("p", {class: "foot", style: "margin-top:8px"}, `${first(r.simultaneous_confidence)}. Seed ${r.seed}. The mounting tolerances are assumed for a demonstration, so the yields are predictions of this model and not of a real production.`),
      h("details", {class: "foot"}, h("summary", {}, "Limits of the model"), h("ul", {}, r.limits_of_model.map(t => h("li", {}, first(t))))), h("div", {class: "actions", style: "margin-top:10px"}, start)), each);
  }
  function drawYield() {
    const d = row(shown), t = d && state.tested[shown];
    if (!d) return fill(each);
    if (!t) return fill(each, panel("cdnotverified", `Yield of ${nameOf(d).toLowerCase()}`, h("p", {class: "muted", style: "margin-bottom:10px"}, d.estimate ? `Estimated from ${d.estimate.samples} samples: ${pct(d.estimate.passed / d.estimate.samples, 1)}. An estimate is not a verified yield.` : "Not simulated yet."), btn("Verify the yield of this design", () => run("coupled_verify", {design: shown}), "main", {id: "cdverify", disabled: busy})));
    const v = t.verified, q = v.conditions.adjusted, smallest = h("div", {class: "panel", id: "cdsmallest"}), dist = h("div", {class: "panel", id: "cddistribution"}), sens = h("div", {class: "panel", id: "cdsensitivity"}), fails = h("div", {class: "panel", id: "cdfailures"}), g = q.smallest_relative_margin.histogram;
    const before = state.robustness && state.robustness.methods.nominal.key, cmp = h("section", {class: "panel", id: "cdcompare"});
    fill(each, h("section", {class: "panel", id: "cdverified", "data-design": shown}, h("h2", {}, `Manufacturing yield of ${nameOf(d).toLowerCase()}`), h("p", {class: "state"}, decisionTag(v.decision)), h("p", {}, first(v.decision.text) + "."),
      readings(Object.entries(D.conditions).map(([k, n]) => [`Yield, ${n}`, h("span", {title: yieldRange(v.conditions[k])}, `${(100 * v.conditions[k].yield).toFixed(2)} %`)])), h("p", {class: "foot", style: "margin-top:8px"}, `${q.passed} of ${q.samples} new simulated assemblies pass with all adjustments. ` + (t.alone ? "Verified on its own; the bound holds for this design alone." : "The bound holds for all verified designs of the analysis together."))),
      h("div", {class: "two"}, smallest, dist), h("div", {class: "two"}, sens, fails), cmp);
    if (g) new Plot(smallest, {title: "Yield distribution: smallest margin", note: "Every assembly by its tightest limit. Left of 0 it fails." + (g.below ? ` ${g.below} lie further left.` : ""), xlabel: "margin divided by its limit", ylabel: "assemblies", height: 250, bars: g.counts.map((n, i) => ({x0: g.edges[i], x1: g.edges[i + 1], y: n, color: g.edges[i + 1] <= 1e-12 ? "--s8" : "--s6"})), vlines: [[0, "limit"]]});
    const names = Object.fromEntries(D.histograms.filter(k => t.distributions[k] && t.distributions[k].adjusted).map(k => [k, first(T(k))])), host = h("div"); let kind = "adjusted", metric = Object.keys(names)[0], hist = null;
    const drawHist = () => { const x = t.distributions[metric], c = x[kind], o = {title: "Distribution of simulated assemblies", note: `${first(T(metric))}, ${D.conditions[kind]}`, xlabel: axisName(metric), ylabel: "assemblies", height: 250, bars: c.counts.map((n, i) => ({x0: c.edges[i], x1: c.edges[i + 1], y: n})), vlines: [...(x.min !== null && x.min !== undefined ? [[x.min, "minimum"]] : []), ...(x.max !== null && x.max !== undefined ? [[x.max, "maximum"]] : [])]};
      if (hist) { hist.view = null; hist.set(o); hist.head.querySelector("p").textContent = o.note; } else hist = new Plot(host, o); };
    if (metric) { fill(dist, h("div", {class: "toolbar"}, h("select", {class: "sel", style: "width:auto", id: "cdmetric", "aria-label": "Quantity", onchange: e => { metric = e.target.value; drawHist(); }}, Object.entries(names).map(([k, n]) => h("option", {value: k}, n))), segmented({as_assembled: "Not adjusted", adjusted: "Adjusted"}, kind, k => { kind = k; drawHist(); }, "Condition")), host); drawHist(); }
    const w = t.sensitivity.without_one_variation.filter(x => Math.abs(x.difference) > 1e-9).slice(0, 9), clear = w.length && w[0].interval95[0] > 0, top1 = Math.max(0.01, ...w.map(x => x.difference));
    hbars(sens, {title: "Sensitivity: what costs yield", note: `Yield gained when one variation is removed, in percentage points. ${t.sensitivity.samples} samples each.`, max: 100 * top1, rows: w.map(x => ({label: first(x.variation), value: Math.max(0, 100 * x.difference), text: (x.difference >= 0 ? "+" : "\u2212") + Math.abs(100 * x.difference).toFixed(1), color: "--s7", tip: `95 % interval ${x.interval95.map(y => (100 * y).toFixed(1)).join(" to ")} points`}))});
    if (!clear) sens.append(h("p", {class: "foot", style: "margin-top:6px"}, "No single variation changes the yield by more than the statistical uncertainty."));
    const parts = h("div", {style: "margin-top:14px", id: "cdshares"}), share = t.sensitivity.variance_shares, known = D.histograms.filter(k => share[k] && share[k].shares.length);
    const drawShares = k => hbars(parts, {title: `What varies: ${T(k)}`, note: `Share of the variance after all adjustments. Standard deviation ${`${fmt(share[k].std, 3)} ${U(k)}`.trim()}, not explained by single variations ${pct(Math.max(0, share[k].not_explained), 0)}.`, max: 1, rows: share[k].shares.slice(0, 7).map(x => ({label: first(x.variation), value: x.share, text: pct(x.share, 0), color: "--s1"}))});
    if (known.length) { sens.append(h("div", {class: "toolbar", style: "margin:14px 0 0"}, segmented(Object.fromEntries(known.map(k => [k, first(T(k))])), known[0], drawShares, "Quantity")), parts); drawShares(known[0]); }
    hbars(fails, {title: "Limits that are missed", note: `Assemblies of ${q.samples}, with all adjustments. One assembly can miss several limits.`, rows: q.failure_modes.slice(0, 9).map(f => ({label: first(limits[f.limit] || T(f.limit).replace(/_mm/g, "").replace(/_/g, " ")), value: f.assemblies, text: String(f.assemblies), color: "--s8"}))});
    if (!q.failure_modes.length) fails.append(h("p", {class: "muted"}, "None."));
    if (before && before !== shown) compare(cmp, row(before), d); else cmp.remove();
  }
  async function compare(host, a, b) {
    const A = state.tested[a.key], B = state.tested[b.key], left = h("div"), right = h("div"), H = [["Quantity"], ["Before", "num"], ["After", "num"]];
    const m = [...D.objectives, "magnification", "divergence_ratio", "clipping", "transmission", "smallest_clearance_mm"];
    fill(host, h("h2", {}, "Before and after"), h("p", {class: "muted"}, `Before: ${nameOf(a).toLowerCase()}, the best nominal optics, chosen without looking at tolerances. After: ${nameOf(b).toLowerCase()}, shown above. Both were simulated with the same random numbers.`), h("div", {class: "two", style: "margin:12px 0"}, left, right),
      table("cdcomparetable", H, [["Mounting", CD_MOUNT[a.mount][0], CD_MOUNT[b.mount][0]], ...m.map(k => [axisName(k), fmt(val(k, a.metrics[k])), fmt(val(k, b.metrics[k]))]), ...Object.entries(D.conditions).map(([k, n]) => [`yield, ${n}`, ...[A, B].map(x => `${pct(x.verified.conditions[k].yield)} (${yieldRange(x.verified.conditions[k])})`)])].map(x => h("tr", {}, cells(H, [first(x[0]), x[1], x[2]])))));
    try {
      const [p, q] = await Promise.all([a, b].map(x => api("action/coupled_design", {block: sent, design: x.key})));
      if (!host.isConnected) return;
      [[left, p, "Before"], [right, q, "After"]].forEach(([e, x, t]) => new Plot(e, {...sectionPlot(e, x.drawings, `${t}: ${CD_MOUNT[x.mount][0]}`, new Set(), null, 190), legend: []}));
    } catch (e) { toast(e.message); }
  }

  /* ---------- 9. and 10. choice and report ---------- */
  async function refresh() { reports = await api(`projects/${pid}/coupled`); if (here()) { drawFinal(); drawSteps(); } }
  function drawFinal() {
    const c = state && state.candidates;
    if (!c) return fill(last);
    const sel = block() && block().selected, chosen = sel && row(sel.design), now = row(shown), t = chosen && state.tested[sel.design], note = h("input", {id: "cdnote", class: "sel", style: "max-width:460px;padding:0 8px", placeholder: "Reason for this choice", "aria-label": "Reason for this choice", value: sel ? sel.note : "", onchange: e => { if (block().selected) { block().selected.note = e.target.value; changed(); } }});
    const take = now && !old ? btn(chosen && chosen.key === shown ? `${nameOf(now)} is the final design` : `Choose ${nameOf(now).toLowerCase()} as the final design`, () => { block().selected = {design: shown, note: note.value.trim()}; changed(); drawFinal(); drawSteps(); }, chosen && chosen.key === shown ? "" : "main", {id: "cdchoose", disabled: !!chosen && chosen.key === shown}) : null;
    const make = async () => {
      busy = true; lock(true); const p = $("#cdreportstate"); p.textContent = "Writing the report...";
      try { if (!await saveAll()) throw new Error("the last changes are not saved"); const j = await runJob("coupled_report", {project: pid}); if (j.status !== "finished") throw new Error(j.error); await refresh(); if (here()) $("#cdreportstate").textContent = "Report created."; } catch (e) { if (here()) $("#cdreportstate").textContent = "Not created: " + e.message; }
      busy = false; lock(false);
    };
    const link = r => { const x = r.folder, d = `${x.slice(0, 4)}-${x.slice(4, 6)}-${x.slice(6, 8)}T${x.slice(9, 11)}:${x.slice(11, 13)}:${x.slice(13, 15)}Z`, u = f => `/files/coupled/${pid}/${x}/${f}`, named = {"report.pdf": "PDF", "chosen_design.step": "STEP", "chosen_design.svg": "Drawing", "request.json": "Request", "robust_study.json": "Study input", "robustness.json": "Study result"};
      return h("tr", {"data-report": x}, h("td", {}, when(d)), h("td", {}, h("div", {class: "actions"}, h("a", {href: u("report.html"), target: "_blank"}, "Open report"), Object.entries(named).filter(([f]) => r.files.includes(f)).map(([f, n]) => h("a", {href: u(f) + "?download"}, n))))); };
    return fill(last, c.designs.length ? h("section", {class: "panel", id: "cdselection", "data-chosen": chosen ? chosen.key : ""}, h("h2", {}, "Final selection"), chosen ? [h("p", {style: "font-size:16px"}, h("b", {}, `${nameOf(chosen)}: ${describe(chosen)}`)), h("p", {}, `${fmt(chosen.metrics.envelope_length_mm)} mm long, ${fmt(chosen.metrics.magnification)}x. `, t ? [decisionTag(t.verified.decision), " " + first(t.verified.decision.text) + "."] : "Its yield is not verified.")] : h("p", {class: "muted"}, "No design is chosen yet. The choice is yours; the program does not make it."),
      h("div", {class: "actions", style: "margin-top:10px"}, take, note)) : null,
    h("section", {class: "panel", id: "cdreports"}, h("h2", {}, "Engineering report"), h("p", {class: "muted", style: "margin-bottom:10px"}, "Requirements, assumptions, candidates, optical and mechanical evaluation, robustness, comparison and all input and result files."),
      h("div", {class: "actions"}, btn("Create report", make, "main", {id: "cdreport", disabled: busy || old || (c.designs.length > 0 && !chosen)}), h("span", {class: "muted", id: "cdreportstate", role: "status"}, c.designs.length && !chosen ? "Choose the final design first." : "")), reports.length ? h("table", {id: "cdreportlist", style: "margin-top:10px"}, h("tbody", {}, reports.map(link))) : null));
  }

  drawForm(); drawSteps();
  await refresh();
  if (block()) await load();
}
