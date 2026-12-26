/* Application shell: state, requests, input forms with units and origin labels, navigation. */
"use strict";

const S = {boot: null, pid: null, project: null, results: {}, jobs: {}, design: null, page: null};
const $ = q => document.querySelector(q);

async function api(path, body) {
  const r = await fetch("/api/" + path, body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const d = await r.json();
  if (!r.ok) { const e = new Error(d.error || `request failed (${r.status})`); e.fields = d.fields || {}; throw e; }
  return d;
}

let toastTimer;
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 5000); }

/* ---------- numbers with units: the whole text must be a number and an optional compatible unit ---------- */
const UNIT = {
  length: {nm: 1e-6, um: 1e-3, "\u00b5m": 1e-3, "\u03bcm": 1e-3, mm: 1, cm: 10, m: 1000, in: 25.4},
  angle: {deg: 1, "\u00b0": 1, rad: 180 / Math.PI, mrad: 0.18 / Math.PI}
};
function parseQuantity(text, unit) {
  const t = text.trim().replace(/\u2212/g, "-"), m = /^([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*([^\d\s.+-]*)$/.exec(t);
  if (!m) return {error: "enter one number, optionally with a unit"};
  const v = Number(m[1]);
  if (!Number.isFinite(v)) return {error: "the number is too large"};
  if (!m[2] || m[2] === unit) return {value: v};
  for (const tab of Object.values(UNIT)) if (unit in tab && m[2] in tab) return {value: +(v * tab[m[2]] / tab[unit]).toPrecision(12), converted: `${t} = ${fmt(v * tab[m[2]] / tab[unit], 7)} ${unit}`};
  return {error: `unit ${m[2]} does not fit ${unit || "a number without unit"}`};
}

const pretty = t => t.replace("1/e2", "1/e\u00b2").replace("M2", "M\u00b2").replace(/\bum\b/, "\u00b5m").replace("cm3", "cm\u00b3").replace("<=", "\u2264").replace(">=", "\u2265").replace("+/-", "\u00b1");
const ORIGIN = {synthetic_reference: "S", assumption: "A", requirement: "R", catalog_reference: "C", measured: "M"};
const originName = s => ({synthetic_reference: "Synthetic reference", assumption: "Assumption", requirement: "Requirement", catalog_reference: "Catalogue value", measured: "Measured"})[s];

/* ---------- project: "edits" counts the changes on the screen, "stored" is the last of them known to be in the file ---------- */
let saveTimer, saving = Promise.resolve(true), edits = 0, stored = 0, saveError = "", openedNote = "", opening = false;
const unsaved = () => edits !== stored;
function drawSaved() {
  $("#saved").textContent = saveError ? "Not saved: " + saveError : unsaved() ? "Saving..." : openedNote || "Saved";
  $("#saved").className = saveError ? "bad" : "";
  $("#saveactions").hidden = !saveError;
}
function changed() {
  if (!S.pid) return;
  edits++; saveError = ""; drawSaved();
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveNow, 600);
  drawSpectrum(); drawDataKind();
}
/* One request at a time, always with the newest state. Gives false when the changes are not in the file. */
function saveNow() {
  clearTimeout(saveTimer);
  saving = saving.then(async () => {
    if (!unsaved()) return true;
    const project = S.project, state = edits;
    saveError = ""; drawSaved();
    try {
      const q = await api(`projects/${S.pid}/save`, project);
      if (S.project === project) { project.digest = q.digest; stored = state; openedNote = ""; drawSaved(); }   // a newer change stays unsaved
      return true;
    } catch (e) {
      if (S.project === project) { saveError = e instanceof TypeError ? "the application server does not answer" : e.message; drawSaved(); }
      return false;
    }
  });
  return saving;
}
async function saveAll() { while (unsaved()) if (!await saveNow()) return false; return true; }
function showProject(pid, p) {
  clearTimeout(saveTimer);
  S.pid = pid; S.project = p; S.results = {}; S.jobs = {};
  stored = edits; saveError = ""; openedNote = p.changed_outside ? "Opened; the file was edited outside the application" : "";
  $("#pname").value = p.name;
  drawSaved(); drawSpectrum(); drawDataKind();
}
/* The changes cannot be saved and another project is wanted: "retry", "discard" or "stay". */
function askUnsaved() {
  return new Promise(done => {
    const d = h("dialog", {id: "unsaved", "aria-labelledby": "unsavedtitle", onclose: () => { d.remove(); done(d.returnValue || "stay"); }},
      h("h2", {id: "unsavedtitle"}, "Changes are not saved"),
      h("p", {}, `The last changes of "${S.project.name}" could not be saved: ${saveError}.`),
      h("p", {}, "If you discard them, the project keeps its last saved state."),
      h("div", {class: "actions"}, btn("Retry", () => d.close("retry"), "main", {id: "unsavedretry"}), btn("Keep editing", () => d.close("stay"), "", {id: "unsavedstay"}), btn("Discard changes", () => d.close("discard"), "", {id: "unsaveddiscard"})));
    document.body.append(d); d.showModal();
  });
}
/* Opens a project, given by its id or by a function that first creates it and gives the id. Unsaved changes are saved before; if that
   fails, only the user can give them up. Gives false when the present project stays open. */
async function openProject(target) {
  if (opening) { toast("Another project is being opened"); return false; }
  let givenUp = -1;                                                      // the state that the user agreed to lose
  const free = async () => {
    while (S.pid && edits !== givenUp && !await saveAll()) {
      const a = await askUnsaved();
      if (a === "stay") return false;
      if (a === "discard") givenUp = edits;
    }
    return true;
  };
  opening = true;
  try {
    if (S.pid && unsaved()) toast("Saving the changes first");
    if (!await free()) return false;
    const pid = typeof target === "function" ? await target() : target, p = await api("projects/" + pid);
    if (!await free()) { if (pid !== target) toast("The new project is in the list, but it was not opened"); return false; }
    showProject(pid, p);
    try { localStorage.setItem("oa.project", pid); } catch (e) { /* storage may be blocked */ }
    return true;
  } finally { opening = false; }
}
/* Back to the last saved state of the open project, only on request. */
async function discardChanges() {
  if (opening || !window.confirm(`Discard the unsaved changes of "${S.project.name}" and go back to its last saved state?`)) return;
  clearTimeout(saveTimer);
  const project = S.project, state = edits;
  try {
    await saving;
    const p = await api("projects/" + S.pid);
    if (S.project !== project || edits !== state || !unsaved()) return;
    showProject(S.pid, p); toast("Changes discarded"); go(S.page);
  } catch (e) { toast("Not discarded: " + e.message); }
}
/* Reload, closing or leaving the page: the browser asks first while a change is not in the file, and saving starts at once. */
window.addEventListener("beforeunload", e => {
  const a = document.activeElement;
  if (a && a.matches("input, textarea")) a.blur();                       // takes over a value that is still being typed
  if (!unsaved()) return;
  saveNow(); e.preventDefault(); e.returnValue = "unsaved";
});

const PAGE_WAVE = {system: "system", beam: "beam", psf: "psf", microscope: "microscope", cad: "cad"};
function drawSpectrum() {
  // position of this page's wavelength on a logarithmic 350 to 3000 nm axis
  const mod = PAGE_WAVE[S.page], nm = S.project && mod ? S.project.modules[mod].wavelength_nm : null;
  if (!nm) { fill($("#spectrum")); return; }
  const X = v => 6 + (Math.log(v / 350) / Math.log(3000 / 350)) * 218, inside = nm >= 350 && nm <= 3000;
  const vis = [[380, "#6a3fb5"], [450, "#2f6fdd"], [500, "#1b9e77"], [560, "#9bbf30"], [600, "#f2a600"], [660, "#d9402f"], [740, "#7d1d16"]];
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.setAttribute("viewBox", "0 0 230 36"); svg.setAttribute("width", "100%"); svg.setAttribute("height", "36");
  const add = (t, a, txt) => { const e = document.createElementNS("http://www.w3.org/2000/svg", t); for (const k in a) e.setAttribute(k, a[k]); if (txt) e.textContent = txt; svg.append(e); };
  add("line", {x1: 6, x2: 224, y1: 20, y2: 20, stroke: css("--axis")});
  vis.slice(0, -1).forEach(([w, c], i) => add("rect", {x: X(w), y: 17, width: X(vis[i + 1][0]) - X(w) + 0.4, height: 6, fill: c}));
  [400, 700, 1000, 1700, 2500].forEach(w => { add("line", {x1: X(w), x2: X(w), y1: 20, y2: 25, stroke: css("--axis")}); add("text", {x: X(w), y: 34, "font-size": 8.5, "text-anchor": "middle", fill: css("--muted")}, w); });
  if (inside) add("path", {d: `M${X(nm)} 23V12M${X(nm) - 4} 12h8`, stroke: css("--ink"), "stroke-width": 2, fill: "none"});
  add("text", {x: Math.min(196, Math.max(28, inside ? X(nm) : nm < 350 ? 6 : 224)), y: 9, "font-size": 10.5, "font-weight": 600, "text-anchor": "middle", fill: css("--ink")}, fmt(nm, 6) + " nm");
  fill($("#spectrum"), svg);
}
function drawDataKind() {
  const n = S.project ? Object.values(S.project.status).filter(v => v === "measured").length : 0;
  fill($("#datakind"), h("span", {class: "tag sim", title: "Every result in this application is calculated"}, n ? `Simulation with ${n} measured input${n > 1 ? "s" : ""}` : "Simulation, no measured data"));
}

/* ---------- forms ---------- */
class Form {
  /* Inputs of one module. Calls onchange after a valid edit; server messages are placed next to the field. */
  constructor(mod, onchange, extra) {
    this.mod = mod; this.def = S.boot.modules[mod]; this.onchange = onchange; this.nodes = {}; this.invalid = new Set();
    this.el = h("div", {class: "inputs"});
    this.extra = extra || (() => []);
    this.render();
  }
  get data() { return S.project.modules[this.mod]; }

  render() {
    const groups = {};
    this.nodes = {}; this.invalid.clear();
    this.def.fields.forEach(f => (groups[f.group] = groups[f.group] || []).push(f));
    const tables = this.def.tables.map(t => h("div", {}, this.table(t)));
    const sets = Object.entries(groups).map(([g, fs]) => h("fieldset", {}, h("legend", {}, g), fs.map(f => this.field(f, this.data, f.name))));
    fill(this.el, h("div", {class: "panel"}, this.extra(this), sets,
      h("p", {class: "key"}, "Circle: origin of the value. S synthetic reference, A assumption, R requirement, C catalogue, M measured. Units can be typed, for example 1.03 um.")),
    this.def.tables.length ? h("div", {class: "panel tables"}, tables) : null);
    if (this.def.tables.length && this.tableHost) { fill(this.tableHost, ...tables); this.el.querySelector(".tables").remove(); }
  }

  field(f, target, key) {
    const id = `f_${this.mod}_${key}`.replace(/\W/g, "_"), err = h("div", {class: "err", id: id + "_e", hidden: true});
    const st = `${this.mod}.${f.name}`;
    const row = h("div", {class: "f", "data-field": key}, h("label", {for: id, title: f.note || null}, pretty(f.title)));
    row.append(this.control(f, target, id, err, () => {
      if ((S.project.status[st] || "synthetic_reference") === "synthetic_reference") { S.project.status[st] = "assumption"; if (sel) this.paintOrigin(sel, "assumption"); }
    }));
    let sel = null;
    if (f.kind !== "choice") {
      sel = h("select", {class: "origin", "aria-label": `Origin of ${f.title}`, onchange: () => { S.project.status[st] = sel.value; this.paintOrigin(sel, sel.value); changed(); }},
        Object.keys(S.boot.statuses).map(s => h("option", {value: s}, originName(s))));
      this.paintOrigin(sel, S.project.status[st] || "synthetic_reference");
      row.append(sel);
    }
    row.append(err);
    this.nodes[key] = {row, err};
    return row;
  }
  paintOrigin(sel, s) {
    [...sel.options].forEach(o => { o.textContent = originName(o.value); });
    sel.value = s; sel.dataset.s = s; sel.title = `${originName(s)}: ${S.boot.statuses[s]}`;
    sel.selectedOptions[0].textContent = ORIGIN[s];
    sel.onfocus = () => { [...sel.options].forEach(o => { o.textContent = originName(o.value); }); };
    sel.onblur = () => { sel.selectedOptions[0].textContent = ORIGIN[sel.value]; };
  }

  control(f, target, id, err, touched) {
    if (f.kind === "choice") return h("select", {id, class: "wide", value: null, onchange: e => { target[f.name] = e.target.value; this.done(); }},
      f.choices.map(c => h("option", {value: c, selected: c === target[f.name]}, c)));
    if (f.kind === "text") return h("div", {class: "inp"}, h("input", {id, value: target[f.name], style: "text-align:left;font-family:inherit", onchange: e => { target[f.name] = e.target.value; this.done(); }}));
    const inp = h("input", {id, inputmode: "text", autocomplete: "off", value: String(+Number(target[f.name]).toPrecision(10)), "aria-describedby": err ? id + "_e" : null});
    const box = h("div", {class: "inp", title: f.note || null}, inp, f.unit ? h("span", {}, pretty(f.unit)) : null);
    const say = (m, bad) => { if (err) { err.textContent = m || ""; err.hidden = !m; err.classList.toggle("muted", !bad); } box.parentElement.classList.toggle("bad", !!bad); inp.setAttribute("aria-invalid", bad ? "true" : "false"); if (!err && bad) toast(`${f.title}: ${m}`); };
    const commit = () => {
      const q = parseQuantity(inp.value, f.unit);
      if (!q.error && f.kind === "integer" && !Number.isInteger(q.value)) q.error = "enter a whole number";
      if (!q.error && ((f.lo !== null && q.value < f.lo) || (f.hi !== null && q.value > f.hi))) q.error = `allowed: ${fmt(f.lo, 6)} to ${fmt(f.hi, 6)} ${f.unit}`;
      if (q.error) { this.invalid.add(id); say(q.error + ". The last valid value is still used.", true); return; }
      this.invalid.delete(id); say(q.converted || "", false);
      if (q.converted) inp.value = String(q.value);
      if (target[f.name] === q.value) return;
      target[f.name] = q.value; if (touched) touched(); this.done();
    };
    inp.addEventListener("change", commit);
    inp.addEventListener("keydown", e => {
      if (e.key === "Enter") commit();
      if ((e.key === "ArrowUp" || e.key === "ArrowDown") && !this.invalid.has(id)) {
        e.preventDefault();
        const v = target[f.name], step = f.kind === "integer" ? 1 : 10 ** Math.floor(Math.log10(Math.max(Math.abs(v), 0.1)) - (e.shiftKey ? 0 : 1) + 1e-9);
        inp.value = String(+(v + (e.key === "ArrowUp" ? step : -step)).toPrecision(10)); commit();
      }
    });
    return box;
  }

  table(t) {
    const rows = this.data[t.name];
    const redo = () => { this.render(); this.done(); };
    const body = rows.map((r, i) => h("tr", {"data-row": i}, h("td", {class: "num"}, i + 1),
      t.columns.map(c => h("td", {}, this.control(c, r, `t_${t.name}_${i}_${c.name}`, null))),
      h("td", {class: "actions"}, h("button", {type: "button", class: "btn small", title: `Insert a row after row ${i + 1}`, disabled: rows.length >= t.max_rows, onclick: () => { rows.splice(i + 1, 0, Object.fromEntries(t.columns.map(c => [c.name, c.default]))); redo(); }}, "+"),
        h("button", {type: "button", class: "btn small", title: `Delete row ${i + 1}`, disabled: rows.length <= t.min_rows, onclick: () => { rows.splice(i, 1); redo(); }}, "\u2212"))));
    return [h("h2", {}, t.title), h("div", {class: "scroll"}, h("table", {class: "edit"}, h("thead", {}, h("tr", {}, h("th", {}, "#"), t.columns.map(c => h("th", {title: c.note || null}, pretty(c.title))), h("th", {}, h("span", {class: "vh"}, "Rows")))), h("tbody", {}, body)))];
  }

  done() { changed(); this.onchange(); }
  serverErrors(fields) {
    Object.entries(fields || {}).forEach(([k, m]) => { const n = this.nodes[k]; if (n) { n.err.textContent = m; n.err.hidden = false; n.err.classList.remove("muted"); n.row.classList.add("bad"); } });
  }
  clearErrors() { Object.values(this.nodes).forEach(n => { if (n.row.classList.contains("bad") && !n.row.querySelector("[aria-invalid=true]")) { n.err.hidden = true; n.row.classList.remove("bad"); } }); }
}

/* ---------- common result blocks ---------- */
function readings(list) {
  return h("dl", {class: "read"}, list.filter(Boolean).map(([k, v, u, key]) => h("div", {"data-key": key || null}, h("dt", {}, k), h("dd", {class: typeof v === "string" ? "text" : null}, typeof v === "number" || v === null ? fmt(v) : v, u && v !== null ? h("small", {}, u) : null))));
}
const passTag = ok => h("span", {class: "tag " + (ok ? "good" : "bad")}, ok ? "\u2713 met" : "\u2715 not met");
function checksTable(checks, names = {}) {
  return h("table", {class: "checks"}, h("thead", {}, h("tr", {}, ["Requirement", "Calculated", "Limit", ""].map((t, i) => h("th", {class: i === 1 ? "num" : null}, t)))),
    h("tbody", {}, checks.map(c => { const n = names[c.name] || [c.name, c.unit || "", 1]; const val = c.value * (n[2] || 1);
      return h("tr", {}, h("td", {}, n[0]), h("td", {class: "num"}, `${fmt(val)} ${n[1]}`), h("td", {}, n[3] ? n[3](c) : pretty(c.limit)), h("td", {}, passTag(c.pass))); })));
}
function footer(r) {
  const d = S.boot.modules[r.module], v = r.outputs.verification || [];
  return h("div", {class: "panel foot"},
    v.map(c => h("p", {class: "note " + (c.pass ? "good" : "bad")}, `${c.pass ? "\u2713" : "\u2715"} Independent check: ${c.name}. `, h("span", {class: "num"}, `${fmt(c.engine, 6)} / ${fmt(c.independent, 6)}`))),
    h("details", {}, h("summary", {}, "Model, validity and references"), h("ul", {}, d.validity.map(t => h("li", {}, t)), d.references.map(t => h("li", {}, "Reference: " + t)))),
    h("p", {}, "Simulated by ", h("span", {class: "num"}, r.engine), ` in ${r.elapsed_s} s. Inputs `, h("span", {class: "num", title: r.input_digest}, r.input_digest.slice(0, 12)), ", result ", h("span", {class: "num", id: "rdigest", title: r.result_digest}, r.result_digest.slice(0, 12)), "."));
}
function pageHead(title, text, ...actions) { return h("div", {class: "pagehead"}, h("div", {}, h("h1", {}, title), h("p", {}, text)), h("div", {class: "actions"}, actions)); }
const btn = (t, fn, cls = "", attrs = {}) => h("button", {type: "button", class: "btn " + cls, onclick: fn, ...attrs}, t);
function segmented(opts, value, fn, label) {
  const el = h("span", {class: "seg", role: "group", "aria-label": label}, Object.entries(opts).map(([k, t]) => h("button", {type: "button", "aria-pressed": String(k === String(value)), "data-v": k, onclick: () => { el.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.v === k))); fn(k); }}, t)));
  return el;
}

/* A page that recalculates when an input changes. draw(result, first) fills the results. */
class Live {
  constructor(mod, box, draw, extra) {
    this.mod = mod; this.seq = 0; this.draw = draw; this.first = true;
    this.msg = h("p", {class: "note bad", hidden: true, role: "alert"});
    this.out = h("div", {class: "results"});
    this.form = new Form(mod, () => this.later(), extra);
    box.append(h("div", {class: "work"}, this.form.el, h("div", {class: "results"}, this.msg, this.out)));
  }
  later() { clearTimeout(this.t); this.t = setTimeout(() => this.run(), 160); }
  async run() {
    const n = ++this.seq;
    this.out.classList.add("stale"); this.out.setAttribute("aria-busy", "true");
    try {
      const r = await api("compute/" + this.mod, S.project.modules[this.mod]);
      if (n !== this.seq) return;
      S.results[this.mod] = r; this.form.clearErrors(); this.msg.hidden = true;
      this.draw(r, this.first); this.first = false;
      this.out.classList.remove("stale");
    } catch (e) {
      if (n !== this.seq) return;
      this.msg.textContent = e.message + (this.first ? "" : ". The results below belong to the last valid inputs."); this.msg.hidden = false;
      this.form.serverErrors(e.fields);
    }
    this.out.removeAttribute("aria-busy");
  }
}

/* ---------- jobs ---------- */
async function runJob(kind, body, onprogress) {
  const {id} = await api("jobs/" + kind, body);
  for (;;) {
    const j = await api("jobs/" + id);
    if (onprogress) onprogress(j);
    if (j.status !== "running") return j;
    await new Promise(r => setTimeout(r, 200));
  }
}
async function download(path, body, name) {
  const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  if (!r.ok) throw new Error((await r.json()).error);
  const a = h("a", {href: URL.createObjectURL(await r.blob()), download: name}); a.click(); URL.revokeObjectURL(a.href);
}
