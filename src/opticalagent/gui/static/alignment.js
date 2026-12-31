/* Practical alignment: from the design on paper to one misaligned assembly, its alignment step by step, the yield and the required accuracy.
   Single assemblies are calculated by the server on request; the charts of 10,000 assemblies come from alignment_example.json. */
"use strict";

const AL_CASE = {none: ["Nothing adjusted", "--bad"], axial: ["Axial adjuster only", "--s4"], practical: ["Practical alignment", "--s1"], ideal: ["Ideal compensation (upper bound)", "--muted"], fixed: ["Fixed cells, axial adjuster", "--s7"]};
const AL_FAIL = {output_pointing_mrad: "output direction", "divergence_ratio max": "divergence", "magnification max": "magnification too large", "magnification min": "magnification too small", magnification: "magnification"};
const AL_STATE = {PASS: ["\u2713 PASS", "good"], FAIL: ["\u2715 FAIL", "bad"], INCONCLUSIVE: ["? INCONCLUSIVE", "warn"]};
const alTag = (s, id) => h("span", {class: "tag " + AL_STATE[s][1], "data-state": s, id: id || null}, AL_STATE[s][0]);
const AL_ERROR = "Hidden errors. The alignment procedure never receives them.";

async function pageAlignment(box) {
  const [D, E] = await Promise.all([api("action/alignment_overview", {}), fetch("static/alignment_example.json").then(r => r.json())]);
  const pct = v => (100 * v).toFixed(2) + " %", um = t => t.replace(/\bum\b/, "\u00b5m"), here = () => S.page === "alignment" && box.isConnected, size = p => Math.hypot(...p), H = D.limits.output_pointing_mrad.max;
  const panel = (id, title, ...kids) => h("section", {class: "panel", id}, h("h2", {}, title), kids);
  const table = (id, heads, rows) => h("div", {class: "scroll"}, h("table", {id}, h("thead", {}, h("tr", {}, heads.map(([t, c]) => h("th", {class: c || null}, t)))), h("tbody", {}, rows.map(r => h("tr", {}, r.map((x, i) => h("td", {class: heads[i][1] || null}, x)))))));
  const say = f => AL_FAIL[f] || f.replace(/_/g, " "), circle = r => { const t = Array.from({length: 121}, (_, i) => i * Math.PI / 60); return {x: t.map(q => r * Math.cos(q)), y: t.map(q => r * Math.sin(q)), quiet: true, color: "--good", dash: true, width: 1.5}; };
  let hw = {}, one = null, at = 0, timer = null, busy = false, seq = 0;

  /* ---------- 1. design ---------- */
  const m = D.metrics;
  const design = panel("aldesign", "1. The design on paper", h("img", {src: D.drawing, alt: "Section of the 4x expander with two lens cells, spacer and adjuster", class: "drawing"}),
    readings([["Magnification", m.magnification, "x"], ["Output beam", m.output_diameter_mm, "mm"], ["Divergence, times the smallest", m.divergence_ratio, ""], ["Output direction error", m.output_pointing_mrad, "mrad"], ["Transmission", 100 * m.transmission, "%"], ["Length", m.envelope_length_mm, "mm"]]),
    h("p", {class: "muted", style: "margin-top:8px"}, `Every requirement is met on paper. The output may point at most ${fmt(H)} mrad away from the axis, and at least ${pct(D.target)} of the assemblies must meet all requirements.`));

  /* ---------- 2. one assembly ---------- */
  const no = h("input", {id: "alnumber", class: "sel num", inputmode: "numeric", value: "132", style: "width:90px;padding:0 6px", "aria-label": "Number of the assembly"});
  no.addEventListener("change", () => load(no.value));
  const errors = h("div"), states = h("div"), msg = h("p", {class: "note bad", id: "alerror", role: "alert", hidden: true});
  const parts = panel("alparts", "2. Manufacturing variation in one assembly", h("div", {class: "toolbar"}, h("label", {}, "Assembly", no), btn("Random assembly", () => load(Math.floor(Math.random() * D.assemblies)), "small", {id: "alrandom"}), h("span", {class: "tag warn"}, "Hidden truth, shown only because this is a simulation")), msg, h("div", {class: "two"}, errors, states));

  /* ---------- 3. alignment ---------- */
  const slider = h("input", {type: "range", id: "alstep", min: 0, max: 1, value: 0, "aria-label": "Step of the alignment", style: "flex:1;min-width:160px", oninput: e => { stop(); step(+e.target.value); }});
  const play = btn("Play", () => timer ? stop() : start(), "main", {id: "alplay"}), text = h("p", {id: "altext", class: "state", role: "status"}), target = h("div", {class: "panel"}), curve = h("div", {class: "panel"}), curv = h("div", {class: "panel"});
  let pTarget = null, pDirection = null, pCurvature = null;
  const bench = panel("albench", "3. Alignment with simulated readings", h("p", {class: "muted"}, "The procedure turns three screws and sees noisy readings only: the wavefront curvature for the axial screw, the beam direction for the two lateral screws. Then it locks and tests."),
    h("div", {class: "toolbar", style: "margin-top:10px"}, play, btn("Previous", () => { stop(); step(at - 1); }, "small"), btn("Next", () => { stop(); step(at + 1); }, "small", {id: "alnext"}), slider), text, h("div", {class: "two"}, target, h("div", {}, curve, curv)));
  function stop() { clearInterval(timer); timer = null; play.textContent = "Play"; }
  function start() { if (!one) return; if (at >= one.steps.length) step(0); play.textContent = "Pause"; timer = setInterval(() => { if (!here()) return stop(); step(at + 1); if (at >= one.steps.length) stop(); return null; }, matchMedia("(prefers-reduced-motion: reduce)").matches ? 1500 : 650); }
  function describe(k) {
    if (!k) return "Assembled, nothing adjusted yet";
    const s = one.steps[k - 1], [name, axis, goal] = s.call;
    if (name === "curvature") return `Reads the wavefront: curvature ${fmt(1000 * s.seen, 3)} \u00d7 10\u207b\u00b3 1/m`;
    if (name === "pointing") return `Reads the direction: ${fmt(s.seen[0], 3)} and ${fmt(s.seen[1], 3)} mrad`;
    if (name === "lock") return "Locks the screws; the parts shift a little";
    return `Turns the ${axis === "axial" ? "axial" : "lateral " + axis} screw to ${fmt(goal, 3)} mm; the dial shows ${fmt(s.seen[0], 3)} mm${s.seen[1] ? ", a stop is felt" : ""}`;
  }
  function step(k) {
    if (!one) return;
    at = Math.max(0, Math.min(one.steps.length, k)); slider.value = at;
    const truth = [one.start, ...one.steps.map(s => ({pointing_mrad: s.true_pointing_mrad, curvature_per_m: s.true_curvature_per_m}))], past = truth.slice(0, at + 1), now = truth[at], reads = one.steps.map((s, i) => [i + 1, s]).slice(0, at), dir = reads.filter(([, s]) => s.call[0] === "pointing"), cu = reads.filter(([, s]) => s.call[0] === "curvature"), last = dir[dir.length - 1];
    const span = Math.max(1.15 * size(one.start.pointing_mrad), 0.8), end = at === one.steps.length, n = one.steps.length;
    text.textContent = `Step ${at} of ${n}. ${describe(at)}${end ? `. Test ${one.accepted ? "passed" : "failed"}; the true state ${one.states.practical.passes ? "meets every requirement" : "does not meet the requirements (" + one.states.practical.failed.map(say).join(", ") + ")"}.` : ""}`;
    const o1 = {title: "Direction of the output beam", note: `Inside the dashed circle the direction is within ${fmt(H)} mrad.`, xlabel: "x (mrad)", ylabel: "y (mrad)", equal: true, height: 420, xlim: [-span, span], ylim: [-span, span], nearest: true,
      series: [{name: `limit ${fmt(H)} mrad`, ...circle(H)}, {name: "true path (hidden)", x: past.map(t => t.pointing_mrad[0]), y: past.map(t => t.pointing_mrad[1]), color: "--muted", width: 1.5}, {name: "true direction now (hidden)", x: [now.pointing_mrad[0]], y: [now.pointing_mrad[1]], points: 7, color: "--s2"}, {name: "last reading", x: last ? [last[1].seen[0]] : [], y: last ? [last[1].seen[1]] : [], points: 9, ring: true, color: "--s1"}]};
    const o2 = {title: "Direction error during the alignment", xlabel: "step", ylabel: "mrad", height: 175, xlim: [0, n], ylim: [0, 1.1 * Math.max(...truth.map(t => size(t.pointing_mrad)), H)], hlines: [[H, "limit"]], series: [{name: "true (hidden)", x: past.map((_, i) => i), y: past.map(t => size(t.pointing_mrad)), color: "--s2"}, {name: "reading", x: dir.map(q => q[0]), y: dir.map(q => size(q[1].seen)), points: 4, ring: true, color: "--s1"}]};
    const K = one.known.curvature_limit_per_m * 1000, top = 1.1 * Math.max(K, ...truth.map(t => Math.abs(1000 * t.curvature_per_m)));
    const o3 = {title: "Wavefront curvature during the alignment", xlabel: "step", ylabel: "10\u207b\u00b3 1/m", height: 175, xlim: [0, n], ylim: [-top, top], hlines: [[K, "limit"], [-K, ""]], series: [{name: "true (hidden)", x: past.map((_, i) => i), y: past.map(t => 1000 * t.curvature_per_m), color: "--s2"}, {name: "reading", x: cu.map(q => q[0]), y: cu.map(q => 1000 * q[1].seen), points: 4, ring: true, color: "--s1"}]};
    if (pTarget) { pTarget.set(o1); pDirection.set(o2); pCurvature.set(o3); } else { pTarget = new Plot(target, o1); pDirection = new Plot(curve, o2); pCurvature = new Plot(curv, o3); }
  }
  async function load(n) {
    const k = ++seq, v = Number(n); stop(); msg.hidden = true;
    try {
      const r = await api("action/alignment_assembly", {assembly: String(n).trim() === "" ? null : v, hardware: hw});
      if (k !== seq || !here()) return;
      one = r; no.value = r.assembly; slider.max = r.steps.length; drawOne(); step(0);
    } catch (e) { if (k === seq) { msg.textContent = first(e.message); msg.hidden = false; } }
  }
  function drawOne() {
    fill(errors, h("h3", {}, AL_ERROR), table("alerrors", [["Error"], ["Part"], ["This assembly", "num"], ["Tolerance", "num"]], one.errors.map(e => [first(e.title), e.part, `${fmt(e.value, 3)} ${um(e.unit)}`, `${fmt(e.limit, 3)} ${um(e.unit)}`])));
    fill(states, h("h3", {}, "The same assembly after each kind of adjustment"), table("alstates", [["State"], ["Direction (mrad)", "num"], ["Divergence", "num"], ["Magnification", "num"], [""]], Object.entries(one.states).map(([c, s]) => [AL_CASE[c][0], size(s.pointing_mrad) < 1e-9 ? "0" : fmt(size(s.pointing_mrad), 3), fmt(s.divergence_ratio, 5), fmt(s.magnification, 4), h("span", {}, passTag(s.passes), s.failed.length ? h("div", {class: "muted"}, s.failed.map(say).join(", ")) : null)])),
      h("p", {class: "muted", style: "margin-top:8px"}, `The second lens has to be moved sideways by ${fmt(1000 * one.states.axial.lateral_error_mm, 3)} \u00b5m. The axial screw cannot do that. The ideal compensation knows the true errors, so no bench can reach it.`));
    drawBudget();
  }

  /* ---------- 4. yield ---------- */
  const C = E.conditions, hb = h("div", {class: "panel"}), clouds = h("div", {class: "three"}), why = h("div");
  const yields = panel("alyield", "4. Yield of 10,000 simulated assemblies", hb, h("div", {style: "height:14px"}), clouds, why);
  hbars(hb, {title: "Assemblies that meet every requirement", note: "Bars: simulated share. Marks: bounds that hold for all statements of the study together with 95 %.", max: 1, rows: ["none", "axial", "fixed", "practical", "ideal"].map(k => ({label: AL_CASE[k][0], value: C[k].yield, text: pct(C[k].yield), color: AL_CASE[k][1], range: [C[k].lower_bound, C[k].upper_bound], tip: `${C[k].passed} of ${C[k].samples}, ${pct(C[k].lower_bound)} to ${pct(C[k].upper_bound)}`}))});
  for (const k of ["none", "axial", "practical"]) {
    const b = h("div", {class: "panel"}), q = C[k].first, of = p => q.filter(t => t[2] === p); clouds.append(b);
    new Plot(b, {title: AL_CASE[k][0], note: `True output direction of the first ${q.length} assemblies`, xlabel: "x (mrad)", ylabel: "y (mrad)", equal: true, height: 270, xlim: [-4, 4], ylim: [-4, 4], nearest: true, series: [{name: "fails", x: of(0).map(t => t[0]), y: of(0).map(t => t[1]), points: 1.8, color: "--s8"}, {name: "meets every requirement", x: of(1).map(t => t[0]), y: of(1).map(t => t[1]), points: 1.8, color: "--s1"}, {name: "limit", ...circle(H)}]});
  }
  fill(why, table("alverified", [["Condition"], ["Passing", "num"], ["Bounds"], ["Required " + pct(D.target)], ["Most frequent failures"]], ["none", "axial", "fixed", "practical", "ideal"].map(k => [AL_CASE[k][0] + (k === "fixed" ? " (another design)" : ""), pct(C[k].yield), `${pct(C[k].lower_bound)} to ${pct(C[k].upper_bound)}`, alTag(C[k].decision), Object.entries(C[k].failure_modes).slice(0, 3).map(([f, n]) => `${say(f)} ${n}`).join(", ")])),
    h("p", {class: "note warn", style: "margin-top:10px"}, "The practical alignment equals the upper bound only because the direction limit of 0.5 mrad is generous for these screws. The remaining failures have a wrong magnification from the two focal lengths, which no screw corrects."));

  /* ---------- 5. residual uncertainty ---------- */
  const hist = h("div", {class: "panel"}), bud = h("div", {class: "panel"}), bat = h("div", {class: "panel"});
  const residual = panel("alresidual", "5. What remains after the alignment", h("div", {class: "two"}, hist, bud), h("div", {style: "height:14px"}), bat);
  const P = C.practical;
  new Plot(hist, {title: "Remaining direction error", note: `Stated hardware, 10,000 assemblies: half below ${fmt(P.median_mrad, 2)} mrad, 95 % below ${fmt(P.p95_mrad, 2)} mrad, limit ${fmt(H)} mrad`, xlabel: "true direction error (mrad)", ylabel: "assemblies", height: 260, xlim: [0, 0.55], bars: P.histogram.map((n, i) => ({x0: i * E.bin_mrad, x1: (i + 1) * E.bin_mrad, y: n})), vlines: [[H, "limit"]]});
  function drawBudget() {
    const same = !Object.keys(hw).length;
    fill(bud, h("h3", {}, "Where it comes from, estimated with a formula"), table("albudget", [["Source"], ["1 sigma per axis (mrad)", "num"], [""]], one.budget.map(b => [first(b.source), fmt(b.sigma_mrad, 2), b.kind])),
      h("p", {class: "muted", style: "margin-top:8px"}, same ? `The simulation gives ${fmt(P.sigma_axis_mrad, 2)} mrad per axis. The formula does not use the simulation, so the two check each other.` : "Estimate for your hardware. The histogram still shows the stated hardware."));
  }
  const B = [["pointing reference", 0.05, "reference axis, 0.05 mrad"], ["pointing reference", 0.15, "reference axis, 0.15 mrad"], ["wavefront sensor", 0.0005, "wavefront sensor, 0.0005 1/m"], ["wavefront sensor", 0.0015, "wavefront sensor, 0.0015 1/m"]];
  fill(bat, h("h3", {}, "One bench builds a whole batch with the same constant error"), table("albatch", [["Constant error, in standard deviations"], ...B.map(b => [first(b[2]), "num"])], [0, 1, 2, 2.5, 3].map(k => [String(k), ...B.map(b => pct(E.batch.find(q => q.instrument === b[0] && q.standard_deviation === b[1] && q.error_in_standard_deviations === k).yield))])),
    h("p", {class: "muted", style: "margin-top:8px"}, "The average yield hides this. The calibration of the bench needs its own limit. 2,000 assemblies per value."));

  /* ---------- 6. required accuracy ---------- */
  const pr = h("div", {class: "panel"}), lim = h("div", {class: "panel"}), names = {lateral_grade: "Complete adjuster grade", lateral_accuracy: "Final setting error alone", lateral_resolution: "Resolution alone", lateral_lock_shift: "Shift when locked", lateral_repeatability: "Repeatability", lateral_backlash: "Backlash", pointing_reference: "Reference axis", axial_resolution: "Axial resolution", curvature_bias: "Wavefront sensor"};
  let pReq = null;
  const pick = h("select", {id: "alcurve", class: "sel", style: "width:240px", onchange: () => sweep(pick.value)}, Object.entries(names).map(([k, t]) => h("option", {value: k}, t)));
  const need = Object.entries(E.confirmed), row = (tag, name) => need.find(([k]) => k.startsWith(name) && k.includes(tag)), span = q => `${pct(q.lower_bound)} to ${pct(q.upper_bound)}`;
  const accuracy = panel("alaccuracy", "6. How precise must the adjustment be?", h("div", {class: "toolbar"}, h("label", {}, "Property", pick)), h("div", {class: "two"}, pr, lim), h("h3", {style: "margin-top:14px"}, "Decided with 10,000 new assemblies each"),
    table("alrequired", [["Meaning of accuracy"], ["Tested level", "num"], ["Yield", "num"], ["Bounds"], ["Required " + pct(D.target)]], [["Lateral adjuster grade", "Complete adjuster: resolution g, backlash 2 g, repeatability 0.3 g, lock shift 0.5 g"], ["Lateral setting error", "Final setting error alone, 3 sigma per axis"], ["Lateral resolution alone", "Resolution alone"], ["Residual pointing", "Error of the reference axis, 1 sigma per axis"]].flatMap(([key, t]) => ["required", "next coarser"].map((tag, i) => { const [k, q] = row(tag, key), lv = um(k.split(", ").pop()); return [i ? "" : t, i ? lv : h("b", {}, lv), pct(q.yield), span(q), alTag(q.decision)]; }))),
    h("p", {class: "muted", id: "alrule", style: "margin-top:8px"}, `PASS: the lower bound meets ${pct(D.target)}. FAIL: the upper bound is below it. INCONCLUSIVE: the bounds include it, so these assemblies do not decide. The bounds of this table hold together with 95 %.`),
    h("p", {class: "note warn", id: "alcoarsest"}, `${fmt(E.sweeps.lateral_grade.classification.coarsest_pass)} \u00b5m is the coarsest tested adjuster resolution demonstrated to meet the target, with the other errors of the adjuster growing as stated and all other assumptions unchanged. This is a simulation and not a physical validation.`));
  function sweep(k) {
    const s = E.sweeps[k], u = um(s.unit), y = f => s.points.map(p => 100 * p[f]), c = s.classification, list = v => v.map(x => fmt(x)).join(", "), at = q => s.levels.map((x, i) => [x, y("yield")[i]]).filter((_, i) => c.states[i] === q), dots = (q, color) => ({name: q, x: at(q).map(p => p[0]), y: at(q).map(p => p[1]), points: 4.5, color});
    const says = [`PASS up to ${fmt(c.coarsest_pass)} ${u}${c.inconclusive.length || c.first_fail !== null ? "" : ", the largest simulated"}`, c.inconclusive.length ? `INCONCLUSIVE at ${list(c.inconclusive)} ${u}` : "", c.first_fail !== null ? `FAIL from ${fmt(c.first_fail)} ${u}` : ""].filter(Boolean).join("; ");
    const o = {title: names[k], note: `${first(s.meaning)}. ${says}. ${c.source.includes("verification") ? "The levels in the table below were decided with 10,000 new assemblies, the others with 2,000." : "Decided with 2,000 assemblies per level, not confirmed with new ones."}`, xlabel: `${names[k].toLowerCase()} (${u})`, ylabel: "yield (%)", height: 300, ylim: [0, 102], hlines: [[100 * D.target, "required 95 %"]], vlines: [[c.coarsest_pass, "coarsest PASS"]], series: [{name: "simulated yield", x: s.levels, y: y("yield"), color: "--s1", width: 2.5}, {name: "bounds, 95 % for all curves together", x: s.levels, y: y("lower_bound"), color: "--s1", dash: true, width: 1}, {name: "", nolegend: true, x: s.levels, y: y("upper_bound"), color: "--s1", dash: true, width: 1}, dots("PASS", "--good"), dots("INCONCLUSIVE", "--s4"), dots("FAIL", "--bad")]};
    if (pReq) { pReq.view = null; pReq.set(o); pReq.head.querySelector("h3").textContent = o.title; pReq.head.querySelector("p").textContent = o.note; } else pReq = new Plot(pr, o);
  }
  new Plot(lim, {title: "Tighter direction limits need finer hardware", note: "Yield against the complete adjuster grade for different limits. At 0.1 mrad the reference axis decides, not the screw.", xlabel: "adjuster grade (\u00b5m)", ylabel: "yield (%)", height: 300, ylim: [0, 102], xlim: [0, 200], hlines: [[100 * D.target, "required 95 %"]], series: E.limits.map((q, i) => ({name: `${fmt(q.pointing_limit_mrad)} mrad`, x: q.levels, y: q.yield.map(v => 100 * v), color: `--s${i + 1}`}))});

  /* ---------- 7. other hardware ---------- */
  const form = h("div"), prog = h("div", {hidden: true}), result = h("div", {id: "alresult"}), bad = h("p", {class: "note bad", id: "alhwerror", role: "alert", hidden: true}), count = h("select", {id: "alsamples", class: "sel", style: "width:110px"}, D.samples.map(n => h("option", {value: n, selected: n === 500}, n)));
  function drawForm() {
    fill(form, D.hardware.map(f => { const id = "al_" + f.key.replace(/\W/g, "_"), i = h("input", {id, class: "sel num", inputmode: "decimal", autocomplete: "off", value: String(hw[f.key] ?? f.value), "data-default": f.key in hw ? null : "yes"});
      i.addEventListener("change", () => { const v = Number(i.value.trim().replace(/\u2212/g, "-")); if (i.value.trim() === "" || !Number.isFinite(v) || v < 0 || v > f.max) { i.setAttribute("aria-invalid", "true"); bad.textContent = `${first(f.title)}: allowed 0 to ${f.max} ${um(f.unit)}. The last valid value is still used.`; bad.hidden = false; return; }
        i.removeAttribute("aria-invalid"); bad.hidden = true; if (v === f.value) delete hw[f.key]; else hw[f.key] = v; i.toggleAttribute("data-default", !(f.key in hw)); fill(result); load(no.value); });
      return h("div", {class: "cq"}, h("label", {for: id}, first(um(f.title))), i, h("span", {class: "muted"}, um(f.unit))); }));
  }
  const grade = g => { Object.assign(hw, {"lateral/resolution_mm": g, "lateral/backlash_mm": 2 * g, "lateral/repeatability_mm": +(0.3 * g).toFixed(6), "lateral/lock_shift_mm": 0.5 * g}); bad.hidden = true; drawForm(); fill(result); load(no.value); };
  const run = btn("Simulate the yield", async () => {
    if (busy) return; let id = null; const t = h("span", {}, "Starting"), bar = h("progress", {"aria-label": "Progress"}), used = {...hw}; busy = true; run.disabled = true; prog.hidden = false; bad.hidden = true;
    fill(prog, h("div", {class: "toolbar", style: "margin-top:10px"}, t, btn("Cancel", () => id && api(`jobs/${id}/cancel`, {}), "small", {id: "alcancel"})), bar);
    try {
      const j = await runJob("alignment_yield", {hardware: used, samples: +count.value}, q => { id = q.id; t.textContent = `${first(q.note || "Calculating")}, ${q.done} of ${q.total || "?"}`; if (q.total) { bar.max = q.total; bar.value = q.done; } });
      if (!here()) return;
      if (j.status === "cancelled") toast("Cancelled; no result was kept"); else if (j.status !== "finished") throw new Error(j.error);
      else { const r = j.result, d = r.decision, b = h("div"); fill(result, h("p", {class: "state", style: "margin-top:12px"}, alTag(d, "aldecision"), {PASS: " The lower bound meets 95 %.", FAIL: " The upper bound is below 95 %.", INCONCLUSIVE: " The bounds include 95 %. Use more assemblies."}[d]), b, JSON.stringify(used) === JSON.stringify(hw) ? null : h("p", {class: "note warn"}, "The hardware was changed after this run."));
        hbars(b, {title: `Your hardware, ${r.cases.practical.samples} assemblies`, note: "Other random numbers than in section 4. Marks: 95 % bounds of each line.", max: 1, rows: Object.entries(r.cases).map(([k, q]) => ({label: AL_CASE[k][0], value: q.yield, text: pct(q.yield), color: AL_CASE[k][1], range: [q.lower_bound, q.upper_bound], tip: `${q.passed} of ${q.samples}`}))}); }
    } catch (e) { if (here()) { bad.textContent = first(e.message); bad.hidden = false; } } finally { busy = false; run.disabled = false; prog.hidden = true; }
  }, "main", {id: "alrun"});
  const own = panel("alhardware", "7. Try other hardware", h("p", {class: "muted"}, "Change the invented values and see the effect. Sections 2 and 3 follow at once; mounts and lenses stay the invented ones."),
    h("div", {class: "toolbar", style: "margin-top:10px"}, "Complete lateral grade", [1, 10, 70, 150, 300].map(g => btn(`${g} \u00b5m`, () => grade(g), "small", {"data-grade": g})), btn("Stated hardware", () => { hw = {}; bad.hidden = true; drawForm(); fill(result); load(no.value); }, "small", {id: "alreset"})),
    h("div", {class: "two"}, form, h("div", {}, h("div", {class: "toolbar"}, h("label", {}, "Assemblies", count), run), bad, prog, result)));

  box.append(h("p", {class: "note warn", id: "alnotice"}, "Simulation. All screws, instruments, mounts and lenses are invented, and the mounting tolerances are assumed. Nothing here was built or measured."), h("div", {class: "results", style: "margin-top:14px"}, design, parts, bench, yields, residual, accuracy, own),
    h("div", {class: "panel foot", style: "margin-top:14px"}, h("details", {}, h("summary", {}, "Model, limits and origin of the numbers"), h("ul", {}, E.limits_of_model.map(t => h("li", {}, first(t) + "."))), h("p", {}, `Sections 4 to 6 show a stored run of the study ${E.study} (seed ${E.seed}, result ${E.result_sha256.slice(0, 12)}). Sections 2, 3 and 7 are calculated now. Assembly n here is assembly n of the stored run.`))));
  drawForm(); sweep("lateral_grade"); await load(132);
}
