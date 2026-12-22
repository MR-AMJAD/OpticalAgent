/* Component selection page.  The server searches, calculates and checks; this file shows the result.  Synthetic components carry
   their label wherever they are named, and nothing that is unknown is shown as passed. */
"use strict";

const CLASS_TAG = {synthetic: ["Synthetic", "warn"], manufacturer_verified: ["Verified manufacturer data", "good"], user_entered: ["User-entered", ""]};
const CS_FIELDS = [["wavelength_nm", "Wavelength", "nm", 1], ["magnification", "Magnification", "x", 1], ["input_diameter_mm", "Input beam, 1/e\u00b2 diameter", "mm", 1], ["max_length_mm", "Maximum length", "mm", 1],
  ["max_clipping", "Clipping limit", "%", 100], ["magnification_tolerance", "Magnification tolerance", "%", 100], ["m2", "Beam quality M\u00b2", "", 1], ["pulse_duration_fs", "Pulse duration", "fs", 1], ["pulse_energy_uj", "Pulse energy", "\u00b5J", 1]];
const CS_CHECKS = {coating_lens_1: "Coating, lens 1", coating_lens_2: "Coating, lens 2", focal_length_lens_1: "Focal length, lens 1", focal_length_lens_2: "Focal length, lens 2", geometry: "Air gap", configuration: "Type",
  magnification: "Magnification", length: "Length", clipping: "Clipping", mounting: "Tube", damage: "Damage threshold", verification: "Independent calculation"};
const CS_NAMES = {gdd_fs2: "group delay dispersion", efl_mm: "effective focal length", bfl_mm: "back focal length"};
const plain = t => micro((CS_NAMES[t] || t).replace(/_/g, " ").replace(/\^2/g, "\u00b2"));
const signed = v => (v > 0 ? "+" : "") + fmt(v);
const lossValue = v => v < 1e-12 ? "< 1e\u221212" : fmt(v, 3);
const stateTag = s => s === "pass" ? h("span", {class: "tag good"}, "\u2713 met") : s === "fail" ? h("span", {class: "tag bad"}, "\u2715 not met") : h("span", {class: "tag warn"}, "? not known");
const checkTag = v => !v ? h("span", {class: "tag warn"}, "not calculated") : v.verdict === "verified" ? h("span", {class: "tag good"}, "\u2713 verified") : h("span", {class: "tag warn"}, "partly checked");
const lossText = c => !c || c.sum === null ? "not known" : (c.upper_limit && c.sum >= 1e-12 ? "at most " : "") + lossValue(c.sum);

async function pageSelection(box) {
  const D = S.boot.selection, starter = h("div", {class: "panel"}), form = h("div", {class: "inputs"}), out = h("div", {class: "results", id: "csout"}), work = h("div", {class: "work"}, form, out);
  let view = null, chosen = null, seq = 0, questions = [], errors = {};
  box.append(starter, h("div", {style: "height:14px"}), work);
  const block = () => S.project.selection, val = k => block().values[k] ?? D.defaults[k] ?? null;
  const classes = () => block().values.classes || D.default_classes, same = (a, b) => a.join() === b.join();

  /* ---------- the request ---------- */
  const text = h("textarea", {id: "csrequest", "aria-label": "Request", placeholder: "For example: " + D.examples[0].text});
  async function read(t) {
    text.value = t;
    try {
      const r = await api("action/selection_read", {text: t}), keep = block() && block().values.classes;
      S.project.selection = {text: t, values: {...r.values, ...(keep ? {classes: keep} : {})}};
      questions = r.questions; errors = {}; view = null; chosen = null; changed(); drawForm();
      if (questions.length) fill(out, h("section", {class: "panel", id: "csquestions"}, h("h2", {}, "The request leaves questions open"), h("ul", {}, questions.map(q => h("li", {}, plain(q)))),
        h("p", {class: "muted", style: "margin-top:8px"}, "Change the sentence, or complete the values on the left and select. Nothing is guessed.")));
      else await calculate();
    } catch (e) { toast(e.message); }
  }
  function drawStarter() {
    if (block()) text.value = block().text;
    fill(starter, h("div", {class: "ask"}, h("label", {for: "csrequest", class: "vh"}, "Request"), text), h("div", {class: "actions", style: "margin-top:8px"}, btn("Read and select", () => read(text.value), "main", {id: "csread"}),
      D.examples.map((e, i) => btn(e.title, () => read(e.text), "small", {"data-example": i}))),
      h("p", {class: "key", style: "margin-top:12px", id: "cscatalog"}, "Loaded: " + D.files.map(f => `${f.name} (${f.parts} parts${f.redistribution === "permitted" ? "" : ", for local use"})`).join("; ") + "."));
  }
  function edited() { changed(); seq++; if (view) { out.classList.add("stale"); $("#csstale").hidden = false; } }
  function drawForm() {
    work.hidden = !block();
    if (!block()) return;
    const v = block().values, row = (key, label, control, unit) => h("div", {class: "cq", "data-field": key}, h("label", {for: "cs_" + key}, label), control, h("span", {class: "muted"}, unit || ""), errors[key] ? h("p", {class: "err"}, plain(errors[key])) : null);
    const number = ([k, label, unit, scale]) => {
      const now = val(k), i = h("input", {id: "cs_" + k, class: "sel num", inputmode: "decimal", autocomplete: "off", value: now === null ? "" : String(+(now * scale).toPrecision(10)), placeholder: k in D.required ? "required" : "none", "aria-invalid": errors[k] ? "true" : null});
      i.addEventListener("change", () => {
        const t = i.value.trim().replace(/\u2212/g, "-"), x = t === "" ? null : Number(t), bad = x !== null && !Number.isFinite(x);
        i.setAttribute("aria-invalid", String(bad));
        if (bad) { toast(`${label}: enter one number. The last valid value is still used.`); return; }
        if (x === null) { delete v[k]; if (D.defaults[k] !== undefined && D.defaults[k] !== null) i.value = String(+(D.defaults[k] * scale).toPrecision(10)); } else v[k] = +(x / scale).toPrecision(12);
        edited();
      });
      return row(k, label, i, unit);
    };
    const choice = (k, label, options, get, set) => row(k, label, h("select", {id: "cs_" + k, class: "sel", onchange: e => { set(e.target.value); edited(); }}, options.map(([o, t]) => h("option", {value: o, selected: o === get}, t))));
    const flag = (k, label) => h("p", {}, h("label", {}, h("input", {type: "checkbox", id: "cs_" + k, checked: !!val(k), onchange: e => { v[k] = e.target.checked; edited(); }}), " " + label));
    const at = String(D.choices.findIndex(c => same(c.classes, classes())));
    fill(form, h("div", {class: "panel"}, h("div", {class: "actions", style: "margin-bottom:10px"}, btn("Select components", calculate, "main", {id: "csrun"})), h("p", {class: "note warn", id: "csstale", hidden: true, style: "margin-bottom:10px"}, "The request changed. The result belongs to the earlier request."),
      h("h2", {}, "Design requirements"), CS_FIELDS.map(number),
      choice("configuration", "Type", D.configurations.map(c => [c, first(c)]), val("configuration"), x => { v.configuration = x; }),
      choice("objective", "Rank by", Object.keys(D.objectives).map(o => [o, first(o)]), val("objective"), x => { v.objective = x; }),
      choice("classes", "Components", [...(at === "-1" ? [["-1", "Not loaded"]] : []), ...D.choices.map((c, i) => [String(i), `${c.title} (${c.lenses} lenses)`])], at, x => { if (D.choices[x]) v.classes = D.choices[x].classes; }),
      flag("require_tube", "One tube must hold both lenses"), flag("allow_uncoated", "Allow lenses without a coating"),
      h("p", {class: "key", style: "margin-top:10px"}, first(D.objectives[val("objective")]) + "."), weightForm()));
  }

  function weightForm() {
    const names = Object.keys(D.criteria), w = () => ({...D.defaults.weights, ...(block().values.weights || {})}), equal = () => names.every(k => w()[k] === 1), sum = h("summary", {id: "csweightstate"});
    const title = () => { sum.textContent = "Ranking weights: " + (equal() ? "equal (default)" : "own choice"); };
    const inputs = names.map(k => { const i = h("input", {id: "cs_w_" + k, class: "sel num", inputmode: "decimal", autocomplete: "off", value: String(w()[k])});
      i.addEventListener("change", () => {
        const t = i.value.trim(), x = Number(t), next = {...w(), [k]: x};
        if (t === "" || !Number.isFinite(x) || x < 0 || x > 100 || !names.some(n => next[n] > 0)) { toast("A weight is a number from 0 to 100, and at least one must be above 0."); i.value = String(w()[k]); return; }
        block().values.weights = next; title(); edited();
      });
      return h("div", {class: "cq", "data-field": "weight_" + k}, h("label", {for: "cs_w_" + k, title: `${first(D.criteria[k].measures)}. A penalty of 1 means ${D.criteria[k].penalty_1_means}.`}, first(k)), i, h("span", {class: "muted"}, "")); });
    title();
    return h("details", {class: "foot", id: "csweights", open: !equal() || !!errors.weights}, sum, errors.weights ? h("p", {class: "err"}, plain(errors.weights)) : null, inputs,
      h("p", {class: "key"}, "Only the ratios matter; 0 leaves a criterion out of the score."), btn("Equal weights", () => { delete block().values.weights; edited(); drawForm(); $("#csstale").hidden = !view; }, "small", {id: "csequal"}));
  }

  async function calculate() {
    const n = ++seq, pid = S.pid, sent = JSON.parse(JSON.stringify(block()));
    out.classList.add("stale"); out.setAttribute("aria-busy", "true");
    try {
      const j = await runJob("selection", {request: sent});
      if (n !== seq || pid !== S.pid || S.page !== "selection") return;
      if (j.status !== "finished") throw new Error(j.error);
      view = j.result; errors = {}; questions = []; chosen = (view.accepted[0] || view.conditional[0] || {id: null}).id;
      drawForm(); draw();
    } catch (e) { if (n === seq) { view = null; errors = e.fields || {}; drawForm(); fill(out, h("p", {class: "note bad", id: "cserror", role: "alert"}, plain(e.message))); } }
    if (n === seq) out.classList.remove("stale");
    out.removeAttribute("aria-busy");
  }

  /* ---------- the result ---------- */
  const panel = (id, title, ...kids) => h("section", {class: "panel", id}, h("h2", {}, title), kids);
  const table = (id, heads, rows) => h("div", {class: "scroll"}, h("table", {id}, h("thead", {}, h("tr", {}, heads.map(([t, c]) => h("th", {class: c || null}, t)))), h("tbody", {}, rows)));
  const cells = (heads, list) => list.map((x, i) => h("td", {class: heads[i][1] || null}, x));
  const P = id => view.parts[id], label = id => [h("b", {}, P(id).part_number), h("br"), h("span", {class: "muted"}, P(id).manufacturer)], short = e => `${P(e.lens_1).part_number} + ${P(e.lens_2).part_number}`;
  const nameOf = id => id.replace(/(syn|mfr|usr):[^/]*\//g, "");
  const ranked = () => [...view.accepted, ...view.conditional];
  const classTag = c => h("span", {class: "tag " + CLASS_TAG[c][1]}, CLASS_TAG[c][0]);

  function draw() {
    const v = view, n = v.counts, best = v.recommendation, synthetic = same(v.classes, ["synthetic"]);
    const banner = h("p", {class: "note " + (synthetic ? "warn" : ""), id: "csclass", "data-classes": v.classes.join()}, v.classes.map(classTag), " ", synthetic ? "Invented demonstration components. Nothing listed here can be bought." : first(v.class_note) + ".", v.contains_local_only_data ? " Local use only: do not pass this result on." : "");
    const [word, cls] = {recommended: ["Recommendation found", "good"], conditional_only: ["Not confirmed, data missing", "warn"], none: ["No pair found", "bad"]}[v.outcome];
    fill(out, h("section", {class: "panel", id: "csverdict", "data-outcome": v.outcome}, h("p", {class: "state"}, h("span", {class: "tag " + cls}, word)),
      best ? [h("p", {style: "font-size:16px"}, h("b", {}, short(v.accepted[0]))), h("p", {}, nameOf(best.why))] : h("p", {}, first(v.outcome_text) + "."), banner),
      ranked().length ? candidates() : null, h("div", {class: "results", id: "csdetail"}), rejected(),
      panel("csassumptions", "Assumptions", h("ul", {class: "plain"}, v.assumptions.map(a => h("li", {}, plain(a))))),
      h("div", {class: "panel foot"}, h("details", {}, h("summary", {}, "Conventions and limits of the model"), h("ul", {}, v.conventions.map(t => h("li", {}, t)))),
        h("p", {}, `Calculated from catalogue values. ${n.pairs} pairs of ${n.lenses} lenses: ${n.outside_magnification} outside the magnification tolerance, ${n.evaluated} evaluated, ${n.rejected} of these rejected. Result `, h("span", {class: "num", id: "csresult", title: v.result_sha256}, v.result_sha256.slice(0, 12)), ".")));
    if (chosen) detail();
  }

  function candidates() {
    const H = [["Rank"], ["Input lens"], ["Output lens"], ["Type"], ["Magnification", "num"], ["Air gap (mm)", "num"], ["Length (mm)", "num"], ["Clipping", "num"], ["Check"]];
    const rows = list => list.map(e => h("tr", {"data-pair": e.id, class: e.id === chosen ? "focus" : null}, cells(H, [
      h("label", {}, h("input", {type: "radio", name: "cspair", checked: e.id === chosen, "aria-label": `Show ${short(e)}`, onchange: () => { chosen = e.id; out.querySelectorAll("tr[data-pair]").forEach(r => r.classList.toggle("focus", r.dataset.pair === chosen)); detail(); }}), ` ${e.rank}`),
      label(e.lens_1), label(e.lens_2), first(e.configuration), signed(e.magnification), fmt(e.air_gap_mm), fmt(e.length_mm), lossText(e.clipping), checkTag(e.verification)])));
    const p = panel("cscandidates", "Ranked candidates", view.accepted.length ? table("csaccepted", H, rows(view.accepted)) : null);
    if (view.conditional.length) p.append(h("h3", {style: "margin-top:14px"}, "Nothing fails, but data are missing"), h("p", {class: "muted"}, "These pairs are never recommended."), table("csconditional", H, rows(view.conditional)));
    return p;
  }

  function partsTable(e) {
    const H = [["Position"], ["Part number"], ["Manufacturer"], ["Kind"], ["Focal length used", "num"], ["Origin"], ["Source"]];
    const link = s => s.url && /^https:\/\//.test(s.url) ? h("span", {}, h("a", {href: s.url, target: "_blank", rel: "noopener noreferrer"}, new URL(s.url).hostname), ` read ${s.retrieved}`) : s.url || "no address";
    const row = (id, i) => { const q = P(id), f = e.focal_lengths[i];
      return h("tr", {"data-part": id}, cells(H, [`Lens ${i + 1}, ${i ? "output" : "input"}`, h("b", {}, q.part_number), q.manufacturer, q.kind, h("span", {title: f.note}, fmt(f.efl_mm) + " mm"), classTag(q.class), q.class === "synthetic" ? "none, invented" : q.sources.length ? q.sources.map(link) : "none"])); };
    const data = id => h("details", {class: "foot"}, h("summary", {}, `All recorded values of ${P(id).part_number}`), h("table", {}, h("tbody", {}, P(id).fields.map(f => h("tr", {}, h("td", {title: f.meaning}, first(plain(CS_NAMES[f.name] || f.name.replace(/_(mm|nm|fs2|arcmin|rel)$/, "")))), h("td", {class: "num"}, f.text === null ? "" : `${f.text} ${pretty(f.unit)}`.trim()), h("td", {}, plain(f.status)))))));
    return panel("csparts", "Components of this pair", table("csparttable", H, [row(e.lens_1, 0), row(e.lens_2, 1)]), e.catalogue_pair ? h("p", {}, `Listed as a pair: ${nameOf(e.catalogue_pair)}`) : null, data(e.lens_1), e.lens_2 === e.lens_1 ? null : data(e.lens_2));
  }

  function detail() {
    const host = $("#csdetail"), e = ranked().find(x => x.id === chosen), b = e.beam, figs = view.figures[e.id], best = ranked()[0];
    const pics = h("section", {class: "panel", id: "cslayout"}, h("h2", {}, "Layout and beam"));
    fill(host, h("h2", {id: "cschosen", style: "margin:6px 0 0"}, `${short(e)}, rank ${e.rank}${view.accepted.includes(e) ? "" : " of the unconfirmed pairs"}`), b ? readings([["Magnification", signed(e.magnification) + " x"], ["Air gap", e.air_gap_mm, "mm"], ["Length", e.length_mm, "mm"], ["Output beam", b.output_diameter_mm, "mm"], ["Half divergence", b.output_half_divergence_mrad, "mrad"], ["Clipping", lossText(e.clipping)]]) : null,
      partsTable(e), pics, checks(e), clipping(e), mechanics(e), tradeOffs(e, best), missing(e), bom(e));
    if (!figs.length) pics.append(h("p", {class: "note warn"}, "The layout cannot be calculated: data are missing."));
    figs.forEach((f, i) => { const d = h("div", {style: i ? "margin-top:14px" : null}); pics.append(d);
      const line = f.series.map(q => ({x: q.x, y: q.y, color: ROLE[q.role], width: q.width || 1.8})), other = i === 1 && e !== best && view.figures[best.id][1];
      if (other) { line[0].name = short(e); line.push({x: other.series[0].x, y: other.series[0].y, color: "--s2", dash: [5, 4], width: 1.4, name: `rank 1: ${short(best)}`}); }
      new Plot(d, {title: f.title, note: f.note, xlabel: pretty(f.xlabel), ylabel: pretty(f.ylabel), series: line, vlines: f.vlines, ylim: f.ylim, height: i ? 220 : 270, legend: other ? undefined : []}); });
    if (b) pics.append(h("p", {class: "muted", style: "margin-top:6px"}, e.configuration === "keplerian" ? `Keplerian: inverted beam with a real focus of ${fmt(b.internal_focus.diameter_um)} \u00b5m diameter between the lenses.` : "Galilean: upright beam without a real focus."));
  }

  function checks(e) {
    const V = e.verification;
    return panel("cschecks", "Requirements and checks", h("table", {}, h("tbody", {}, e.checks.map(k => h("tr", {"data-check": k.check, "data-state": k.state}, h("td", {}, CS_CHECKS[k.check] || k.check), h("td", {}, plain(k.text)), h("td", {}, stateTag(k.state)))))),
      V ? h("details", {class: "foot", style: "margin-top:8px"}, h("summary", {}, "Independent calculation: ", V.verdict === "verified" ? "verified" : "partly checked"), V.note ? h("p", {}, first(V.note) + ".") : null,
        table(null, [["Quantity"], ["Selection", "num"], ["Independent", "num"], [""]], V.comparisons.map(c => h("tr", {}, h("td", {}, c.quantity), h("td", {class: "num"}, fmt(c.engine, 5)), h("td", {class: "num"}, fmt(c.independent, 5)), h("td", {}, c.ok ? "\u2713" : "\u2715"))))) : null);
  }
  function clipping(e) {
    const c = e.clipping;
    if (!c) return panel("csclipping", "Clipping", h("p", {class: "muted"}, "Not calculated: data are missing."));
    const H = [["Lens"], ["Beam (mm)", "num"], ["Clear aperture (mm)", "num"], ["Aperture / beam", "num"], ["Power lost", "num"]];
    return panel("csclipping", "Clipping estimate", table(null, H, c.lenses.map(x => h("tr", {}, cells(H, [x.lens, fmt(x.beam_diameter_mm), x.clear_aperture_mm === null ? "not known" : (x.basis === "lower limit" ? "at least " : "") + fmt(x.clear_aperture_mm), x.aperture_ratio === null ? "not known" : fmt(x.aperture_ratio), x.loss === null ? "not known" : (x.basis === "lower limit" && x.loss >= 1e-12 ? "at most " : "") + lossValue(x.loss)])))),
      h("p", {class: "foot", style: "margin-top:6px"}, `Sum: ${lossText(c)}. ${first(c.assumption)}.`));
  }
  function mechanics(e) {
    const m = e.mounting, words = {compatible: ["fits", "good"], unknown: ["not confirmed", "warn"], incompatible: ["does not fit", "bad"]}, all = m ? Object.keys(words).flatMap(k => m[k].map(t => [k, t])) : [];
    return panel("csmech", "Mechanical compatibility", all.length ? h("table", {}, h("tbody", {}, all.map(([k, t]) => h("tr", {"data-tube": t.id, "data-fit": k}, h("td", {style: "white-space:nowrap"}, h("b", {}, P(t.id).part_number)), h("td", {}, h("span", {class: "tag " + words[k][1]}, words[k][0])), h("td", {}, plain([...new Set(t.reasons)].join("; "))))))) : h("p", {class: "muted"}, m ? "No tube is in the catalogue." : "Not calculated: data are missing."),
      h("p", {class: "foot", style: "margin-top:6px"}, "One tube for both lenses. Stacked tubes, spacers and adapters are not evaluated."));
  }
  function tradeOffs(e, best) {
    const c = e.compared_with_best, T = [["Pair"], ["Magnification", "num"], ["Length", "num"], ["Clipping", "num"], ["Aberration", "num"], ["Evidence", "num"], ["Weighted sum", "num"]], tol = e.tolerances, list = (t, a) => a.length ? h("p", {}, h("b", {}, t + " "), a.map(plain).join("; ") + ".") : null;
    const group = view.accepted.includes(e) ? view.accepted : view.conditional;
    return panel("cstrade", "Trade-offs", c ? [h("p", {class: "muted"}, `Compared with rank 1, ${short(best)}:`), list("Better:", c.better), list("Worse:", c.worse), list("Different:", c.different), c.better.length + c.worse.length + c.different.length ? null : h("p", {}, "No notable difference.")] : h("p", {}, "This is the first pair of the ranking. Choose another candidate to compare it."),
      tol && tol.known ? h("p", {}, `With the stated focal length tolerances the magnification lies between ${fmt(tol.magnification_range[0], 3)} and ${fmt(tol.magnification_range[1], 3)}. The air gap needs \u00b1${fmt(tol.spacing_adjustment_mm, 2)} mm of adjustment.`) : h("p", {}, "The focal length tolerances are not known, so their effect is not estimated."),
      h("h3", {style: "margin-top:12px"}, "Ranking penalties, 0 is best"), table("cspenalties", T, [h("tr", {id: "csweightrow"}, cells(T, [h("i", {}, "Weight"), ...Object.keys(D.criteria).map(k => fmt(view.ranking.weights[k])), ""])), ...group.slice(0, 12).map(x => { const s = x.score.penalties; return h("tr", {class: x === e ? "focus" : null}, cells(T, [`${x.rank}. ${short(x)}`, ...["magnification", "length", "clipping", "aberration", "evidence"].map(k => fmt(s[k], 2)), h("b", {}, fmt(x.score.total, 3))])); })]),
      h("p", {class: "foot"}, first(view.ranking.meaning) + ". " + first(view.ranking.note) + "."), equivalence(),
      h("details", {class: "foot"}, h("summary", {}, "What the five criteria mean"), h("ul", {id: "cscriteria"}, Object.entries(view.ranking.criteria).map(([k, c]) => h("li", {}, h("b", {}, first(k)), `: ${c.measures}. A penalty of 1 means ${c.penalty_1_means}.`)))));
  }
  function equivalence() {
    const q = view.ranking.clipping_equivalence, low = q.lowest_calculated;
    return low ? h("p", {class: "foot", id: "csequivalence"}, `Clipping: ${q.pairs_below} pairs lose less than one part per million and count as equal. The lowest calculated loss is ${lossValue(low.loss)}, for ${nameOf(low.id)}.`) : null;
  }
  function missing(e) {
    const pulse = e.pulse, H = [["Lens"], ["Specification"], ["State"], ["Needed for"]];
    return panel("csmissing", "Missing specifications and cautions", e.cautions.map(c => h("p", {class: "note warn"}, first(plain(c)) + ".")), h("p", {class: "note warn", id: "cspulse"}, pulse.statement + (pulse.note ? " " + first(nameOf(pulse.note)) + "." : "")),
      (e.damage || []).map((d, i) => h("p", {class: "note"}, `Damage threshold, lens ${i + 1}: ${d.note}.` + (d.peak_fluence_j_cm2 ? ` Peak fluence in this request: ${fmt(d.peak_fluence_j_cm2, 3)} J/cm\u00b2.` : ""))),
      e.missing.length ? h("div", {style: "margin-top:8px"}, table("csmissingtable", H, e.missing.map(m => h("tr", {}, cells(H, [`${m.lens}: ${P(m.id).part_number}`, first(plain(m.field)), plain(m.status), plain(m.needed_for.join(", "))]))))) : null);
  }
  function bom(e) {
    const m = e.mounting || {compatible: [], unknown: []}, tubes = [...m.compatible.map(t => [t.id, ""]), ...m.unknown.map(t => [t.id, ", fit not confirmed"])];
    const tube = h("select", {id: "csbomtube", class: "sel", style: "width:auto", "aria-label": "Tube in the bill of materials"}, h("option", {value: ""}, "No tube"), tubes.map(([i, t]) => h("option", {value: i}, P(i).part_number + t)));
    const get = (what, name) => async () => { try { await download("/api/action/selection_export", {result_sha256: view.result_sha256, what, pair: e.id, tube: tube.value || null}, name); } catch (x) { toast(x.message); } };
    return panel("csbom", "Bill of materials and export", h("p", {class: "muted", style: "margin-bottom:8px"}, `Two lenses of rank ${e.rank}, and a tube if you choose one. Prices, spacers and adapters are not in the catalogue.` + (view.contains_local_only_data ? " The files hold manufacturer or user data for local use." : "")),
      h("div", {class: "actions"}, tube, btn("Bill of materials, CSV", get("bom", "bill_of_materials.csv"), "main", {id: "csbomget"}), btn("Full report, text", get("report", "component_selection.txt"), "", {id: "csreportget"}), btn("Result data, JSON", get("result", "component_selection.json"), "", {id: "csresultget"})));
  }
  function rejected() {
    const v = view, list = (title, rows, more) => rows.length ? h("details", {class: "foot"}, h("summary", {}, `${title} (${rows.length + (more || 0)})`), h("ul", {}, rows.map(x => h("li", {}, h("b", {}, nameOf(x.id)), ": " + plain(x.reasons.join("; ")))), more ? h("li", {}, `and ${more} more`) : null)) : null;
    const any = v.rejected.length + v.nearest_other_magnifications.length + v.rejected_lenses.length;
    const p = panel("csrejected", "Rejected alternatives", any ? null : h("p", {class: "muted"}, "Nothing was rejected."), list("Pairs that fail a requirement, closest first", v.rejected, v.rejected_not_listed), list("Nearest other magnifications", v.nearest_other_magnifications), list("Lenses that cannot be used", v.rejected_lenses));
    if (v.outcome === "none") p.querySelectorAll("details").forEach(d => { d.open = true; });
    return p;
  }

  drawStarter(); drawForm();
  if (block() && Object.keys(D.required).every(k => k in block().values)) await calculate();
}
