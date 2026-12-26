/* Diagnosis and redesign page.  The server diagnoses, searches and verifies; this file only shows the result and records what
   the user accepts.  The original design is never overwritten. */
"use strict";

const VERDICT = {compliant: ["Meets every requirement", "good"], corrected: ["Correction found and verified", "good"], infeasible: ["No correction can exist", "bad"],
  unresolved: ["No correction found", "warn"], not_evaluable: ["Cannot be judged", "warn"]};
const ROLE = {beam: "--s1", scan: "--s2", lens: "--ink", aperture: "--muted", cell: "--p-cell", ring: "--p-ring", spacer: "--p-spacer", tube: "--p-tube"};
const micro = t => t.replace(/\bum\b/g, "\u00b5m");
const percent = m => m === null ? "" : m > 9.99 ? "> 999 %" : `${(100 * m).toFixed(1).replace("-", "\u2212")} %`;
const first = t => t.charAt(0).toUpperCase() + t.slice(1);
const quantity = (v, u) => typeof v === "boolean" ? (v ? "yes" : "no") : v === null ? "not defined" : `${fmt(v)} ${pretty(u || "")}`.trim();
const limitOf = q => { const u = q.unit ? " " + pretty(q.unit) : ""; return q.min !== null && q.max !== null ? `${fmt(q.min)} to ${fmt(q.max)}${u}` : q.max === null ? `\u2265 ${fmt(q.min)}${u}` : `\u2264 ${fmt(q.max)}${u}`; };

function parseBounds(text) {
  // "5 to 900" is a range, "20, 25, 30" is a list of available parts
  const range = /^\s*(\S+)\s+to\s+(\S+)\s*$/.exec(text), num = t => { const v = Number(t); return t.trim() !== "" && Number.isFinite(v) ? v : NaN; };
  if (range) { const lo = num(range[1]), hi = num(range[2]); return lo <= hi ? {min: lo, max: hi} : null; }
  const v = text.split(/[,;]/).map(num);
  return v.length && v.every(x => !Number.isNaN(x)) ? {values: [...new Set(v)].sort((a, b) => a - b)} : null;
}
const boundsText = b => b.values ? b.values.join(", ") : `${b.min} to ${b.max}`;

async function pageRedesign(box) {
  const R = S.boot.redesign, copy = x => JSON.parse(JSON.stringify(x));
  const starter = h("div", {class: "panel"}), form = h("div", {class: "inputs"}), out = h("div", {class: "results", id: "rdout"}), work = h("div", {class: "work"}, form, out);
  let view = null, chosen = "0", seq = 0;
  box.append(starter, h("div", {style: "height:14px"}), work);
  const block = () => S.project.redesign, kind = () => R.kinds[block().case.kind];

  /* ---------- where the case comes from ---------- */
  function load(b) {
    if (block() && block().accepted && !window.confirm("This project has an accepted design. Replace the case and the accepted design? Saved reports stay.")) return;
    S.project.redesign = b; view = null; chosen = "0"; changed(); drawStarter(); drawForm(); calculate();
  }
  function drawStarter() {
    const pick = e => h("button", {type: "button", "data-example": e.id, onclick: () => load({title: e.title, case: copy(e.case), accepted: null})}, h("strong", {}, e.title), h("span", {}, e.story));
    const from = page => async () => { try { load(await api("action/redesign_case", {page, inputs: S.project.modules[page]})); } catch (e) { toast(e.message); } };
    const body = [h("div", {class: "cases"}, R.examples.filter(e => e.headline).map(pick)), h("div", {class: "cases"}, R.examples.filter(e => !e.headline).map(pick)),
      h("div", {class: "actions", style: "margin-top:12px"}, h("span", {class: "muted"}, "Or check a design of this project:"), btn("From Microscope designer", from("microscope"), "small", {id: "frommicroscope"}), btn("From Beam propagation", from("beam"), "small", {id: "frombeampage"}))];
    fill(starter, block() ? h("details", {}, h("summary", {}, h("strong", {}, block().title || "Own case"), h("span", {class: "muted"}, `, ${kind().title}. Choose another design`)), h("div", {style: "margin-top:12px"}, body))
      : [h("h2", {}, "Choose a design to examine"), h("p", {class: "muted", style: "margin-bottom:10px"}, "All examples use synthetic data."), body]);
    work.hidden = !block();
  }

  /* ---------- the case: design values, what may change, requirements ---------- */
  function edited() { changed(); seq++; if (view) { out.classList.add("stale"); $("#rdstale").hidden = false; } }
  function numberInput(value, label, set, optional) {
    const i = h("input", {class: "sel num", inputmode: "decimal", autocomplete: "off", value: value === null ? "" : String(+Number(value).toPrecision(10)), "aria-label": label});
    i.addEventListener("change", () => {
      const t = i.value.trim(), v = t === "" && optional ? null : Number(t.replace(/\u2212/g, "-"));
      const bad = v !== null && (t === "" || !Number.isFinite(v));
      i.setAttribute("aria-invalid", String(bad));
      if (bad) { toast(`${label}: enter one number. The last valid value is still used.`); return; }
      set(v); edited();
    });
    return i;
  }
  function drawForm() {
    if (!block()) return fill(form);
    const c = block().case, k = kind();
    const rows = Object.entries(k.parameters).map(([p, d]) => {
      const free = p in c.adjustable, name = first(d.title);
      const value = typeof c.design[p] === "boolean" ? h("select", {class: "sel", "aria-label": name, onchange: e => { c.design[p] = e.target.value === "yes"; edited(); }}, ["yes", "no"].map(t => h("option", {selected: (t === "yes") === c.design[p]}, t)))
        : numberInput(c.design[p], name, v => { c.design[p] = v; });
      const may = h("input", {type: "checkbox", checked: free, "aria-label": `${name} may change`, onchange: e => {
        if (e.target.checked) c.adjustable[p] = copy((R.bounds[c.kind] || {})[p] || {min: c.design[p], max: c.design[p]}); else delete c.adjustable[p];
        edited(); drawForm();
      }});
      const lim = free && !(typeof c.design[p] === "boolean") ? h("input", {class: "sel num bounds", value: boundsText(c.adjustable[p]), title: "A range such as 5 to 900, or a list of available parts such as 20, 25, 30", "aria-label": `Allowed values of ${d.title}`, onchange: e => {
        const b = parseBounds(e.target.value); e.target.setAttribute("aria-invalid", String(!b));
        if (!b) { toast("Write a range such as 5 to 900, or a list such as 20, 25, 30"); return; }
        c.adjustable[p] = b; edited();
      }}) : null;
      return h("div", {class: "dv", "data-param": p}, h("label", {}, name), value, h("span", {class: "muted"}, pretty(d.unit)), may, lim);
    });
    const reqs = c.requirements.map(q => { const m = k.metrics[q.metric];
      return h("div", {class: "rq", "data-req": q.id}, h("span", {title: m.meaning}, h("b", {}, q.id), " " + first(m.title) + (m.unit ? ` (${pretty(m.unit)})` : "")), numberInput(q.min, `${q.id} minimum`, v => { q.min = v; }, true), numberInput(q.max, `${q.id} maximum`, v => { q.max = v; }, true),
        h("select", {class: "sel", "aria-label": `${q.id} is mandatory or a preference`, onchange: e => { q.hard = e.target.value === "must"; edited(); }}, h("option", {value: "must", selected: q.hard !== false}, "must"), h("option", {value: "wish", selected: q.hard === false}, "wish"))); });
    fill(form, h("div", {class: "panel"}, h("div", {class: "actions", style: "margin-bottom:10px"}, btn("Diagnose and redesign", calculate, "main", {id: "rdrun"})), h("p", {class: "note warn", id: "rdstale", hidden: true, style: "margin-bottom:10px"}, "The inputs changed. The result belongs to the earlier inputs."),
      h("h2", {}, "Original design"), h("div", {class: "dv dvhead"}, h("span", {}, "Parameter"), h("span", {}, "Value"), h("span", {}), h("span", {}, "May change")), rows,
      h("h2", {style: "margin-top:16px"}, "Requirements"), h("div", {class: "rq dvhead"}, h("span", {}, "Quantity"), h("span", {}, "Min"), h("span", {}, "Max"), h("span", {})), reqs,
      h("p", {class: "key", style: "margin-top:10px"}, "A must is never relaxed. A wish only ranks the solutions. Parameters that may not change stay exactly as they are.")));
  }

  async function calculate() {
    const n = ++seq, sent = copy(block().case), pid = S.pid;
    out.classList.add("stale"); out.setAttribute("aria-busy", "true");
    if (!view) fill(out, h("p", {class: "muted"}, "Diagnosing the design and searching for corrections..."));
    try {
      const j = await runJob("redesign", {case: sent});
      if (n !== seq || pid !== S.pid || S.page !== "redesign") return;
      if (j.status !== "finished") throw new Error(j.error);
      view = j.result;
      const a = block().accepted;
      chosen = a && a.result_sha256 === view.result_sha256 ? a.proposal : view.proposals.length ? view.proposals[0].key : "0";
      $("#rdstale").hidden = true; out.classList.remove("stale"); draw();
    } catch (e) { if (n === seq) { view = null; out.classList.remove("stale"); fill(out, h("p", {class: "note bad", id: "rderror", role: "alert"}, e.message)); } }
    out.removeAttribute("aria-busy");
  }

  /* ---------- the result ---------- */
  const panel = (id, title, ...kids) => h("section", {class: "panel", id}, h("h2", {}, title), kids);
  const reqTable = (rows, cols) => h("div", {class: "scroll"}, h("table", {}, h("thead", {}, h("tr", {}, cols.map(([t, , c]) => h("th", {class: c || null}, t)))), h("tbody", {}, rows.map((q, i) => h("tr", {"data-req": q.id}, cols.map(([, f, c]) => h("td", {class: c || null}, f(q, i))))))));
  const nameOf = q => [h("b", {}, q.id), " " + first(q.title), q.hard ? null : h("span", {class: "tag", style: "margin-left:6px"}, "wish")];
  function plot(host, f, title, height, lens = "--ink") {
    host.append(h("div")); const s = f.series.map(q => ({x: q.x, y: q.y, color: q.role === "lens" ? lens : ROLE[q.role], width: q.width || 1.6, fill: !!q.fill, tip: q.name || null}));
    return new Plot(host.lastChild, {title, note: f.note, xlabel: pretty(f.xlabel), ylabel: pretty(f.ylabel), series: s, vlines: f.vlines, equal: f.equal, xlim: f.xlim, ylim: f.ylim, height, legend: []});
  }

  function draw() {
    const v = view, o = v.original, [word, cls] = VERDICT[v.status], miss = o.requirements.filter(q => !q.met);
    const verdict = h("section", {class: "panel", id: "rdverdict", "data-status": v.status}, h("p", {class: "state"}, h("span", {class: "tag " + cls}, word)), h("p", {}, v.statement),
      v.stopped_by ? h("p", {class: "note warn"}, `The search was stopped by the ${v.stopped_by}.`) : null, v.original_outside_bounds.length ? h("p", {class: "note warn"}, "The original design is outside its own bounds: " + v.original_outside_bounds.join("; ")) : null);
    const orig = panel("rdoriginal", "Original design", h("p", {class: "muted", style: "margin-bottom:6px"}, miss.length ? `${miss.length} of ${o.requirements.length} requirements are not met.` : "All requirements are met."),
      reqTable(o.requirements, [["Requirement", nameOf], ["Calculated", q => quantity(q.value, q.unit), "num"], ["Limit", limitOf], ["", q => passTag(q.met)]]), o.errors.length ? h("p", {class: "note bad"}, o.errors.join("; ")) : null);
    const cause = panel("rdcause", "Physical cause",
      v.conflicts.map(c => h("div", {class: "cause conflict"}, h("h3", {}, `${c.requirements.join(" and ")} cannot be met${c.requirements.length > 1 ? " together" : ""}`), h("p", {}, c.explanation), h("p", {class: "muted"}, `Law: ${c.law}. Best reachable ${c.title}: ${quantity(c.best_reachable, c.unit)}. Required: ${quantity(c.required, c.unit)}.`))),
      v.causes_note ? h("p", {class: "note warn", id: "rdcausesnote"}, v.causes_note) : null,
      v.causes.map(c => h("div", {class: "cause"}, h("h3", {}, c.title), h("p", {}, micro(c.explanation)), c.explains.length ? h("p", {class: "muted"}, "Explains " + c.explains.join(", ")) : null)),
      !v.causes.length && !v.conflicts.length ? h("p", {}, v.status === "compliant" ? "The design meets its requirements, so there is no cause to find." : "No tested change is sufficient, so no cause is named.") : null,
      v.diagnosis_status === "ambiguous" ? h("p", {class: "note"}, "The requirements cannot separate this cause from other sufficient ones listed below.") : null,
      v.other_explanations.length ? h("details", {class: "foot"}, h("summary", {}, `Other sufficient changes (${v.other_explanations.length})`), h("ul", {}, v.other_explanations.map(x => h("li", {}, x.titles.join(" and ") + (x.allowed ? "" : ". Needs a fixed parameter or a value outside its bounds.")))))  : null,
      v.symptoms.length ? h("details", {class: "foot"}, h("summary", {}, "Evidence for each failed requirement"), h("ul", {}, v.symptoms.map(s => h("li", {}, h("b", {}, s.id), " " + micro(s.explanation))))) : null);
    const detail = h("div", {class: "results", id: "rddetail"});
    fill(out, verdict, orig, cause, detail, h("div", {class: "panel foot"}, h("details", {}, h("summary", {}, "Model assumptions"), h("ul", {}, v.assumptions.map(t => h("li", {}, t)), h("li", {}, "The final verification uses the same first-order models as the search. It finds search errors, not model errors."))),
      h("p", {}, `Simulated. ${v.evaluations} designs calculated (${Object.entries(v.stages).map(([k, n]) => `${k} ${n}`).join(", ")}). Result `, h("span", {class: "num", id: "rdresult", title: v.result_sha256}, v.result_sha256.slice(0, 12)), ".")));
    drawProposal(detail);
  }

  function drawProposal(host) {
    const v = view, p = v.proposals.find(q => q.key === chosen);
    if (!p) {
      const pics = h("div", {class: "two"}); fill(host, v.original.optics.length ? h("section", {class: "panel", id: "rdoptics"}, h("h2", {}, "Optical diagram"), pics) : null, savedPanel());
      v.original.optics.forEach(f => plot(pics, f, f.title, 240)); return;
    }
    const tabs = segmented(Object.fromEntries(v.proposals.map(q => [q.key, q.name])), chosen, k => { chosen = k; drawProposal(host); host.querySelector(`[data-v="${k}"]`).focus(); }, "Proposal");
    tabs.id = "rdproposals";
    const change = panel("rdchanges", v.status === "corrected" ? "Proposed changes" : "What a relaxed requirement would allow", h("div", {class: "toolbar"}, tabs),
      p.relaxed ? h("p", {class: "note warn", id: "rdrelaxed", style: "margin-bottom:8px"}, micro(p.label) + ".") : null,
      h("div", {class: "scroll"}, h("table", {id: "rdchangetable"}, h("thead", {}, h("tr", {}, ["Parameter", "Original", "Proposed", "Kind"].map((t, i) => h("th", {class: i === 1 || i === 2 ? "num" : null}, t)))), h("tbody", {}, p.changes.map(c => h("tr", {"data-param": c.name}, h("td", {}, first(c.title)), h("td", {class: "num"}, quantity(c.from, c.unit)), h("td", {class: "num"}, h("b", {}, quantity(c.to, c.unit))), h("td", {}, c.kind)))))),
      p.notes.map(n => h("p", {class: "note", style: "margin-top:8px"}, first(n))), acceptance(p, host));
    const pics = h("div", {class: "two"}), perf = panel("rdperformance", "Performance", reqTable(p.after.requirements, [["Requirement", nameOf], ["Limit", limitOf], ["Before", (q, i) => h("span", {class: p.before.requirements[i].met ? null : "miss"}, quantity(p.before.requirements[i].value, q.unit)), "num"],
      ["After", q => quantity(q.value, q.unit), "num"], ["Margin", q => percent(q.margin), "num"], ["", q => passTag(q.met)]]));
    const mb = p.before.mechanics, ma = p.after.mechanics, mech = panel("rdmechanics", "Mechanical compatibility"), yb = p.before.manufacturing, ya = p.after.manufacturing, yields = panel("rdyield", "Manufacturing yield");
    fill(host, change, h("section", {class: "panel", id: "rdoptics"}, h("h2", {}, "Optical diagrams"), h("p", {class: "muted", style: "margin-bottom:8px"}, "Both states share the same axes."), pics), perf, mech, yields);
    p.before.optics.forEach((f, i) => { plot(pics, f, f.title + ", before", 240); plot(pics, p.after.optics[i], f.title + ", after", 240); });
    if (!ma.supported) mech.append(h("p", {class: "muted"}, ma.reason));
    else {
      const names = [["length_mm", "Tube length", "mm"], ["outer_diameter_mm", "Tube outer diameter", "mm"], ["min_beam_clearance_mm", "Smallest beam clearance", "mm"], ["interferences", "Interfering part pairs", ""], ["mass_total_g", "Mass with lenses", "g"]], get = (m, k) => k in m.metrics ? m.metrics[k] : null;
      mech.append(h("table", {}, h("thead", {}, h("tr", {}, ["Quantity", "Before", "After"].map((t, i) => h("th", {class: i ? "num" : null}, t)))), h("tbody", {}, names.map(([k, t, u]) => h("tr", {}, h("td", {}, t), h("td", {class: "num"}, quantity(get(mb, k), u)), h("td", {class: "num"}, quantity(get(ma, k), u)))))));
      [[mb, "before"], [ma, "after"]].forEach(([m, t]) => { if (m.section) { const d = h("div", {style: "margin-top:12px"}); mech.append(d); plot(d, m.section, `${m.section.title}, ${t}`, 210, "--p-lens"); } else mech.append(h("p", {class: "note bad"}, `The parts cannot be built ${t} the change: ${m.reason}`)); });
      mech.append(h("details", {class: "foot"}, h("summary", {}, "Clearances after the change"), h("table", {}, ma.rows.map(c => h("tr", {}, h("td", {}, c.name), h("td", {class: "num"}, quantity(c.distance_mm, "mm")), h("td", {}, c.state))))));
    }
    if (!ya.supported) yields.append(h("p", {class: "muted"}, ya.reason));
    else {
      const bar = (label, m, color) => ({label, value: 100 * m.yield, range: m.wilson95.map(x => 100 * x), text: `${(100 * m.yield).toFixed(1)} %`, color, tip: `${m.samples} simulated assemblies`}), rows = [];
      if (yb.yield !== null) rows.push(bar("Before", yb, "--s2")); if (ya.yield !== null) rows.push(bar("After", ya, "--s1")); if (ya.second) rows.push(bar("After, second run", ya.second, "--s3"));
      const d = h("div"); yields.append(d); hbars(d, {title: "Share of simulated assemblies inside the limits", note: "Narrow bar: 95 % confidence interval. The second run uses another seed and ten times the samples.", max: 100, rows});
      yields.append(h("p", {class: "foot", style: "margin-top:8px"}, "The tolerances are assumptions, not supplier data."));
    }
    host.append(panel("rdtrade", "Trade-offs", h("div", {class: "scroll"}, h("table", {}, h("thead", {}, h("tr", {}, ["Proposal", "Changes", "New parts", "Smallest margin", "Compared with the recommendation"].map((t, i) => h("th", {class: i === 1 || i === 2 ? "num" : null}, t)))), h("tbody", {}, v.proposals.map(q => h("tr", {class: q.key === chosen ? "focus" : null}, h("td", {}, q.name), h("td", {class: "num"}, q.changed_parameters), h("td", {class: "num"}, q.exchanged_parts),
      h("td", {}, q.smallest_margin ? `${percent(q.smallest_margin.margin)}, ${q.smallest_margin.title}` : ""), h("td", {}, q.relaxed ? micro(q.label) : q.trade_offs.length ? h("ul", {class: "plain"}, q.trade_offs.map(t => h("li", {}, micro(t)))) : q.key === "0" ? "Reference" : "No notable difference"))))))), savedPanel());
  }

  /* ---------- acceptance, report and replay ---------- */
  function acceptance(p, host) {
    const a = block().accepted, current = a && a.result_sha256 === view.result_sha256, mine = current && a.proposal === p.key;
    const put = x => { block().accepted = x; changed(); drawProposal(host); };
    const box2 = h("div", {class: "accept", id: "rdaccept"});
    if (a && !current) box2.append(h("p", {class: "note warn"}, "The accepted design belongs to earlier inputs. Accept a proposal again, or withdraw it."));
    if (mine) box2.append(h("p", {class: "note good", id: "rdaccepted"}, `\u2713 You accepted this design${a.relaxed_requirement ? `, which does not meet ${a.relaxed_requirement.id}` : ""}. The original design is kept unchanged.`));
    else {
      const ack = p.relaxed ? h("input", {type: "checkbox", id: "rdack", onchange: () => { go2.disabled = !ack.checked; }}) : null;
      const go2 = btn(p.relaxed ? "Accept with the relaxed requirement" : `Accept ${p.name.toLowerCase() === "recommended" ? "the recommended design" : p.name.toLowerCase()}`, async () => {
        try { put(await api("action/redesign_accept", {result_sha256: view.result_sha256, proposal: p.key, acknowledged: ack && ack.checked ? p.relaxed_requirement.id : ""})); toast("Accepted. The original design is kept unchanged."); } catch (e) { toast(e.message); }
      }, "main", {id: "rdacceptbtn", disabled: p.relaxed});
      if (ack) box2.append(h("p", {}, h("label", {}, ack, ` I accept that ${p.relaxed_requirement.id} is not met: ${quantity(p.relaxed_requirement.needed, p.relaxed_requirement.unit)} instead of ${quantity(p.relaxed_requirement.required, p.relaxed_requirement.unit)}.`)));
      box2.append(go2);
      if (current) box2.append(h("p", {class: "muted"}, `Accepted now: ${a.proposal === "0" ? "Recommended" : view.proposals.find(q => q.key === a.proposal).name}.`));
    }
    if (a) box2.append(btn("Withdraw acceptance", () => put(null), "small", {id: "rdwithdraw"}));
    return box2;
  }
  function savedPanel() {
    const list = h("div"), msg = h("p", {class: "muted", role: "status", id: "rdsaved"});
    const make = btn("Create engineering report", async () => {
      make.disabled = true; msg.textContent = "Recalculating and writing the report...";
      try { if (!await saveAll()) throw new Error("the last changes are not saved"); const j = await runJob("redesign_report", {project: S.pid}); msg.textContent = j.status === "finished" ? "Report created." : "Not created: " + j.error; await refresh(); } catch (e) { msg.textContent = "Not created: " + e.message; }
      make.disabled = false;
    }, "main", {id: "rdreport"});
    async function refresh() {
      const r = await api(`projects/${S.pid}/redesigns`);
      fill(list, r.length ? h("table", {id: "rdreports"}, r.map(x => { const t = x.folder, d = `${t.slice(0, 4)}-${t.slice(4, 6)}-${t.slice(6, 8)}T${t.slice(9, 11)}:${t.slice(11, 13)}:${t.slice(13, 15)}Z`, u = f => `/files/redesigns/${S.pid}/${x.folder}/${f}`, res = h("span", {class: "replay"});
        return h("tr", {}, h("td", {}, when(d)), h("td", {class: "num"}, t.slice(17)), h("td", {}, h("div", {class: "actions"}, h("a", {href: u("report.html"), target: "_blank"}, "Open HTML"), h("a", {href: u("report.pdf") + "?download"}, "Download PDF"), h("a", {href: u("result.json") + "?download"}, "Result data"),
          btn("Replay", async () => { res.textContent = "Recalculating..."; const j = await runJob("redesign_replay", {project: S.pid, folder: x.folder}).catch(e => ({status: "failed", error: e.message})), q = j.result;
            fill(res, j.status !== "finished" ? h("span", {class: "tag bad"}, j.error) : q.identical ? h("span", {class: "tag good"}, `\u2713 identical, ${q.evaluations} designs`) : q["equal_within_1e-9"] && q.file_intact ? h("span", {class: "tag good"}, "\u2713 equal within 1e\u22129") : h("span", {class: "tag bad"}, q.file_intact ? "\u2715 differs" : "\u2715 file was changed")); }, "small", {class: "btn small replaybtn"}), res))); })) : null);
    }
    refresh().catch(e => { msg.textContent = e.message; });
    return panel("rdreportpanel", "Report and replay", h("p", {class: "muted", style: "margin-bottom:8px"}, "The report recalculates the saved case and covers everything on this page. It shows the accepted design, or the first proposal if none is accepted."), h("div", {class: "actions"}, make, msg), list);
  }

  drawStarter(); drawForm();
  if (block()) await calculate();
}
