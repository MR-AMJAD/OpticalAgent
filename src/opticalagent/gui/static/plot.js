/* Interactive plots on canvas: lines, points, bars, outlines and maps with one set of controls.
   Drag pans, the buttons or the wheel (after a click into the plot) zoom, double-click resets, hover reads values,
   and every plot offers its numbers as a table and as CSV. */
"use strict";

const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const seriesColor = i => css(`--s${(i % 8) + 1}`);

function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "class") e.className = v;
    else if (k === "value") e.value = v;
    else if (v === true) e.setAttribute(k, "");
    else e.setAttribute(k, v);
  }
  for (const c of kids.flat(3)) if (c !== null && c !== undefined && c !== false) e.append(c.nodeType ? c : String(c));
  return e;
}

function fill(e, ...kids) { e.replaceChildren(...kids.flat(3).filter(c => c !== null && c !== undefined && c !== false)); }

function fmt(v, sig = 4) {
  if (v === null || v === undefined || Number.isNaN(v)) return "not defined";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v !== "number") return String(v);
  const a = Math.abs(v);
  if (a < 1e-12) return "0";
  if (a >= 1e6 || a < 1e-3) return v.toExponential(Math.max(1, sig - 2)).replace("-", "\u2212").replace("e-", "e\u2212").replace("e+", "e");
  return String(+v.toPrecision(sig)).replace("-", "\u2212");
}

function ticks(lo, hi, n) {
  if (!(hi > lo)) return [lo];
  const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw * (1 - 1e-9)) || 10 * mag;
  const out = [];
  for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + 1e-9 * step && out.length < 40; k++) out.push(+(k * step).toPrecision(12));
  return out;
}

const hex = c => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16));
function ramp(stops) {
  const s = stops.map(hex), lut = new Uint8Array(256 * 3);
  for (let i = 0; i < 256; i++) {
    const t = i / 255 * (s.length - 1), k = Math.min(Math.floor(t), s.length - 2);
    for (let c = 0; c < 3; c++) lut[3 * i + c] = Math.round(s[k][c] + (s[k + 1][c] - s[k][c]) * (t - k));
  }
  return lut;
}
const rampOf = kind => ramp(css(kind === "diverging" ? "--ramp-div" : "--ramp-seq").split(/\s+/));

class Plot {
  /* o: {title, note, xlabel, ylabel, height, equal, xlim, ylim, series:[{name,x,y,color,dash,width,points,quiet,fill}],
         bars:[{x0,x1,y,name}], image:{z,a,b,lo,hi,kind,label,log}, vlines:[[v,text]], hlines:[[v,text]], legend, onhover,
         onpick(key): a click on a point of a series with keys, together with nearest} */
  constructor(box, o) {
    this.box = box; this.o = o; this.view = null; this.hover = null;
    box.classList.add("plot");
    fill(box);
    this.canvas = h("canvas", {tabindex: "0", role: "img", "aria-label": `${o.title}. ${o.note || ""} Use the Table button for the numbers.`});
    this.tip = h("div", {class: "tip", hidden: true});
    this.table = h("div", {class: "datatable", hidden: true});
    const b = (t, label, fn) => h("button", {type: "button", title: label, "aria-label": `${label}: ${o.title}`, onclick: fn}, t);
    this.head = h("div", {class: "plothead"}, h("div", {}, h("h3", {}, o.title), o.note ? h("p", {}, o.note) : null),
      h("div", {class: "plottools"}, b("+", "Zoom in", () => this.zoom(0.7)), b("\u2212", "Zoom out", () => this.zoom(1 / 0.7)),
        b("Reset", "Reset view", () => { this.view = null; this.draw(); }), b("Table", "Show the numbers", () => this.toggleTable())));
    this.legend = h("div", {class: "legend"});
    box.append(this.head, this.legend, h("div", {class: "stage"}, this.canvas, this.tip), this.table);
    this.events();
    this.ro = new ResizeObserver(() => this.draw());
    this.ro.observe(box);
  }

  set(o) { this.o = {...this.o, ...o}; this.draw(); if (!this.table.hidden) this.fillTable(); }

  color(s, i) { return s.color ? (s.color.startsWith("--") ? css(s.color) : s.color) : seriesColor(i); }

  limits() {
    const o = this.o;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    const px = v => { if (v !== null && isFinite(v)) { if (v < x0) x0 = v; if (v > x1) x1 = v; } };
    const py = v => { if (v !== null && isFinite(v)) { if (v < y0) y0 = v; if (v > y1) y1 = v; } };
    (o.series || []).forEach(s => { s.x.forEach(px); s.y.forEach(py); });
    (o.bars || []).forEach(b => { px(b.x0); px(b.x1); py(b.y); py(0); });
    (o.hlines || []).forEach(v => py(v[0]));
    (o.vlines || []).forEach(v => { if (!v[2]) px(v[0]); });
    if (o.image) { const {a, b} = o.image; px(a[0]); px(a[a.length - 1]); py(b[0]); py(b[b.length - 1]); }
    if (!isFinite(x0)) { x0 = 0; x1 = 1; }
    if (!isFinite(y0)) { y0 = 0; y1 = 1; }
    if (!o.image) {
      const p = 0.06 * ((y1 - y0) || Math.abs(y1) || 1);
      y1 += p; if (!(o.bars && y0 === 0)) y0 -= p;
      if (o.equal || (o.series || []).some(q => q.points)) { const q = 0.03 * (x1 - x0); x0 -= q; x1 += q; }
    }
    if (o.xlim) [x0, x1] = o.xlim;
    if (o.ylim) [y0, y1] = o.ylim;
    if (x1 === x0) { x0 -= 0.5; x1 += 0.5; }
    if (y1 === y0) { y0 -= 0.5; y1 += 0.5; }
    return [x0, x1, y0, y1];
  }

  draw() {
    const o = this.o, W = this.canvas.parentElement.clientWidth, H = o.height || 260;
    if (!W) return;
    const dpr = window.devicePixelRatio || 1, cv = this.canvas;
    cv.style.height = H + "px";
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    const c = cv.getContext("2d");
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    let L = 54, T = 10, w = W - L - (o.image ? 58 : 14), hh = H - T - 40;
    let [x0, x1, y0, y1] = this.view || this.limits();
    if (o.equal) {
      const s = Math.max((x1 - x0) / w, (y1 - y0) / hh);
      if (o.image && !this.view) {
        const w2 = (x1 - x0) / s, h2 = (y1 - y0) / s;
        L += (w - w2) / 2; T += (hh - h2) / 2; w = w2; hh = h2;
        this.frame = [L, T, w, hh];
      } else if (o.image) { [L, T, w, hh] = this.frame; } else {
        const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
        x0 = cx - s * w / 2; x1 = cx + s * w / 2; y0 = cy - s * hh / 2; y1 = cy + s * hh / 2;
      }
    }
    const X = v => L + (v - x0) / (x1 - x0) * w, Y = v => T + (1 - (v - y0) / (y1 - y0)) * hh;
    this.m = {L, T, w, h: hh, x0, x1, y0, y1, X, Y};
    const ink = css("--ink"), mut = css("--muted"), grid = css("--grid");
    c.font = "11px " + css("--sans"); c.textBaseline = "middle";
    const tx = ticks(x0, x1, Math.max(4, Math.floor(w / 80))), ty = ticks(y0, y1, Math.max(3, Math.floor(hh / 44)));
    c.lineWidth = 1; c.strokeStyle = grid; c.fillStyle = mut;
    c.beginPath();
    if (!o.image) {
      tx.forEach(t => { const p = Math.round(X(t)) + 0.5; c.moveTo(p, T); c.lineTo(p, T + hh); });
      ty.forEach(t => { const p = Math.round(Y(t)) + 0.5; c.moveTo(L, p); c.lineTo(L + w, p); });
    }
    c.stroke();
    c.textAlign = "center"; tx.forEach(t => c.fillText(fmt(t), X(t), T + hh + 12));
    c.textAlign = "right"; ty.forEach(t => c.fillText(fmt(t), L - 6, Y(t)));
    c.textAlign = "center"; c.fillText(o.xlabel || "", L + w / 2, T + hh + 29);
    c.save(); c.translate(Math.max(9, L - 44), T + hh / 2); c.rotate(-Math.PI / 2); c.fillText(o.ylabel || "", 0, 0); c.restore();
    c.save(); c.beginPath(); c.rect(L, T, w, hh); c.clip();
    if (o.image) this.drawImage(c, X, Y);
    (o.bars || []).forEach(b => {
      c.fillStyle = b.color ? css(b.color) : seriesColor(0);
      c.fillRect(X(b.x0) + 1, Y(b.y), Math.max(1, X(b.x1) - X(b.x0) - 2), Y(0) - Y(b.y));
    });
    (o.series || []).forEach((s, i) => {
      c.strokeStyle = c.fillStyle = this.color(s, i);
      c.lineWidth = s.width || 2; c.lineJoin = "round"; c.setLineDash(s.dash ? [6, 4] : []);
      if (s.points) {
        s.x.forEach((v, k) => { c.beginPath(); c.arc(X(v), Y(s.y[k]), s.points === true ? 2.5 : s.points, 0, 7); if (s.ring) c.stroke(); else c.fill(); });
        return;
      }
      c.beginPath();
      let pen = false;
      s.x.forEach((v, k) => {
        const y = s.y[k];
        if (v === null || y === null || !isFinite(y)) { pen = false; return; }
        pen ? c.lineTo(X(v), Y(y)) : c.moveTo(X(v), Y(y)); pen = true;
      });
      if (s.fill) { c.globalAlpha = 0.13; c.fill(); c.globalAlpha = 1; }
      c.stroke();
    });
    c.setLineDash([4, 3]); c.lineWidth = 1; c.strokeStyle = mut; c.fillStyle = ink; c.textAlign = "left";
    (o.vlines || []).forEach(([v, t], i) => {
      c.beginPath(); c.moveTo(X(v), T); c.lineTo(X(v), T + hh); c.stroke();
      if (t) { const right = X(v) + c.measureText(t).width + 8 > L + w; c.textAlign = right ? "right" : "left"; c.fillText(t, X(v) + (right ? -4 : 4), T + 8 + 13 * (i % 2)); }
    });
    c.textAlign = "right";
    (o.hlines || []).forEach(([v, t]) => { c.beginPath(); c.moveTo(L, Y(v)); c.lineTo(L + w, Y(v)); c.stroke(); if (t) c.fillText(t, L + w - 4, Y(v) + (Y(v) - T < 16 ? 9 : -8)); });
    c.setLineDash([]);
    this.drawHover(c, X, Y);
    c.restore();
    c.strokeStyle = css("--axis"); c.lineWidth = 1;
    c.beginPath(); c.moveTo(L + 0.5, T); c.lineTo(L + 0.5, T + hh + 0.5); c.lineTo(L + w, T + hh + 0.5); c.stroke();
    if (o.image) this.drawBar(c, L + w + 10, T, hh, mut);
    const named = (o.series || []).map((s, i) => [s, i]).filter(([s]) => s.name && !s.nolegend);
    const items = o.legend || (named.length > 1 ? named.map(([s, i]) => [s.name, this.color(s, i), s.dash]) : []);
    fill(this.legend, ...items.map(([n, col, dash]) => h("span", {}, h("i", {style: `border-top:${dash ? "2px dashed" : "3px solid"} ${col.startsWith("--") ? css(col) : col}`}), n)));
  }

  level(v) {
    const {lo, hi, log} = this.o.image;
    if (v === null) return -1;
    if (log) return Math.max(0, Math.min(1, 1 + Math.log10(Math.max(v / hi, 1e-30)) / log));
    return (v - lo) / ((hi - lo) || 1);
  }

  drawImage(c, X, Y) {
    const {z, a, b, kind} = this.o.image, ny = z.length, nx = z[0].length;
    const lut = rampOf(kind), im = new ImageData(nx, ny);
    for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
      const t = this.level(z[ny - 1 - j][i]), p = 4 * (j * nx + i);
      if (t < 0 && z[ny - 1 - j][i] === null) continue;
      const k = 3 * Math.round(255 * Math.max(0, Math.min(1, t)));
      im.data[p] = lut[k]; im.data[p + 1] = lut[k + 1]; im.data[p + 2] = lut[k + 2]; im.data[p + 3] = 255;
    }
    const t = document.createElement("canvas"); t.width = nx; t.height = ny;
    t.getContext("2d").putImageData(im, 0, 0);
    const dx = (a[nx - 1] - a[0]) / (nx - 1) / 2, dy = (b[ny - 1] - b[0]) / (ny - 1) / 2;
    c.imageSmoothingEnabled = true;
    c.drawImage(t, X(a[0] - dx), Y(b[ny - 1] + dy), X(a[nx - 1] + dx) - X(a[0] - dx), Y(b[0] - dy) - Y(b[ny - 1] + dy));
  }

  drawBar(c, x, T, hh, mut) {
    const {lo, hi, kind, label, log} = this.o.image, lut = rampOf(kind);
    for (let i = 0; i < hh; i++) {
      const k = 3 * Math.round(255 * (1 - i / hh));
      c.fillStyle = `rgb(${lut[k]},${lut[k + 1]},${lut[k + 2]})`; c.fillRect(x, T + i, 9, 1.5);
    }
    c.fillStyle = mut; c.textAlign = "left";
    c.fillText(log ? "1" : fmt(hi, 3), x + 13, T + 6);
    c.fillText(log ? `1e\u2212${log}` : fmt(lo, 3), x + 13, T + hh - 5);
    if (label) c.fillText(label, x + 13, T + hh / 2);
  }

  drawHover(c, X, Y) {
    if (!this.hover) return;
    const ink = css("--ink");
    c.strokeStyle = ink; c.lineWidth = 1; c.globalAlpha = 0.45;
    if (this.hover.cross) { c.beginPath(); c.moveTo(X(this.hover.x), 0); c.lineTo(X(this.hover.x), 1e4); c.stroke(); }
    c.globalAlpha = 1;
    (this.hover.dots || []).forEach(([x, y, col]) => {
      c.beginPath(); c.arc(X(x), Y(y), 4.5, 0, 7); c.fillStyle = css("--panel"); c.fill(); c.lineWidth = 2; c.strokeStyle = col; c.stroke();
    });
  }

  pick(ev) {
    const o = this.o, r = this.canvas.getBoundingClientRect(), m = this.m, px = ev.clientX - r.left, py = ev.clientY - r.top;
    if (!m || px < m.L || px > m.L + m.w || py < m.T || py > m.T + m.h) return null;
    const x = m.x0 + (px - m.L) / m.w * (m.x1 - m.x0), y = m.y1 - (py - m.T) / m.h * (m.y1 - m.y0);
    const ux = (o.xlabel || "x"), uy = (o.ylabel || "y");
    if (o.image) {
      const {z, a, b, label} = o.image;
      const i = Math.round((x - a[0]) / (a[a.length - 1] - a[0]) * (a.length - 1)), j = Math.round((y - b[0]) / (b[b.length - 1] - b[0]) * (b.length - 1));
      if (!z[j] || z[j][i] === undefined || z[j][i] === null) return null;
      return {px, py, dots: [[a[i], b[j], css("--ink")]], lines: [`${ux} ${fmt(a[i])}`, `${uy} ${fmt(b[j])}`, `value ${fmt(z[j][i])} ${label || ""}`]};
    }
    if (o.bars && o.bars.length) {
      const b = o.bars.find(q => x >= q.x0 && x < q.x1);
      return b ? {px, py, lines: [`${fmt(b.x0)} to ${fmt(b.x1)}`, `${b.y} ${uy}`]} : null;
    }
    if (o.nearest) {
      let best = null, d = 18 * 18;
      (o.series || []).forEach((s, i) => { if (s.quiet) return; s.x.forEach((v, k) => {
        if (v === null || s.y[k] === null) return;
        const q = (m.X(v) - px) ** 2 + (m.Y(s.y[k]) - py) ** 2;
        if (q < d) { d = q; best = {px, py, key: s.keys && s.keys[k], dots: [[v, s.y[k], this.color(s, i)]], lines: (s.tips && s.tips[k]) || [s.tip || s.name || "", `${ux} ${fmt(v)}`, `${uy} ${fmt(s.y[k])}`]}; }
      }); });
      return best || {px, py, lines: [`${ux} ${fmt(x)}`, `${uy} ${fmt(y)}`]};
    }
    const out = {px, py, x, cross: true, dots: [], lines: []};
    (o.series || []).forEach((s, i) => {
      if (s.quiet || !s.x.length) return;
      let k = 0, d = Infinity;
      s.x.forEach((v, q) => { const e = Math.abs(v - x); if (e < d) { d = e; k = q; } });
      if (s.y[k] === null) return;
      if (!out.lines.length) { out.x = s.x[k]; out.lines.push(`${ux} ${fmt(s.x[k])}`); }
      out.dots.push([s.x[k], s.y[k], this.color(s, i)]);
      out.lines.push(`${s.name || uy} ${fmt(s.y[k])}`);
    });
    return out.lines.length ? out : null;
  }

  zoom(f, cx, cy) {
    const m = this.m;
    if (!m) return;
    cx = cx ?? (m.x0 + m.x1) / 2; cy = cy ?? (m.y0 + m.y1) / 2;
    this.view = [cx - (cx - m.x0) * f, cx + (m.x1 - cx) * f, cy - (cy - m.y0) * f, cy + (m.y1 - cy) * f];
    this.draw();
  }

  events() {
    const cv = this.canvas;
    let pan = null;
    cv.addEventListener("pointerdown", e => { cv.focus({preventScroll: true}); if (this.m) { pan = {x: e.clientX, y: e.clientY, m: {...this.m}}; cv.setPointerCapture(e.pointerId); } });
    cv.addEventListener("pointermove", e => {
      if (pan && (Math.abs(e.clientX - pan.x) + Math.abs(e.clientY - pan.y) > 3)) {
        const {m} = pan, dx = (e.clientX - pan.x) / m.w * (m.x1 - m.x0), dy = (e.clientY - pan.y) / m.h * (m.y1 - m.y0);
        this.view = [m.x0 - dx, m.x1 - dx, m.y0 + dy, m.y1 + dy];
        this.tip.hidden = true; this.hover = null; this.draw(); return;
      }
      const p = this.pick(e);
      this.hover = p; this.tip.hidden = !p;
      if (p) {
        fill(this.tip, ...p.lines.filter(Boolean).map(t => h("div", {}, t)));
        const w = this.tip.offsetWidth, W = cv.clientWidth;
        this.tip.style.left = (p.px + 14 + w > W ? Math.max(0, p.px - w - 12) : p.px + 14) + "px"; this.tip.style.top = Math.max(0, p.py - 12) + "px";
      }
      if (this.o.onhover) this.o.onhover(p);
      this.draw();
    });
    const end = () => { pan = null; };
    cv.addEventListener("pointerup", e => {
      const still = pan && Math.abs(e.clientX - pan.x) + Math.abs(e.clientY - pan.y) <= 3; end();
      if (still && this.o.onpick) { const p = this.pick(e); if (p && p.key) this.o.onpick(p.key); }
    }); cv.addEventListener("pointercancel", end);
    cv.addEventListener("pointerleave", () => { this.hover = null; this.tip.hidden = true; this.draw(); });
    cv.addEventListener("dblclick", () => { this.view = null; this.draw(); });
    cv.addEventListener("wheel", e => {
      if (document.activeElement !== cv) return;
      e.preventDefault();
      const r = cv.getBoundingClientRect(), m = this.m;
      this.zoom(e.deltaY > 0 ? 1.18 : 1 / 1.18, m.x0 + (e.clientX - r.left - m.L) / m.w * (m.x1 - m.x0), m.y1 - (e.clientY - r.top - m.T) / m.h * (m.y1 - m.y0));
    }, {passive: false});
    cv.addEventListener("keydown", e => {
      const m = this.m, k = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1]}[e.key];
      if (k) { const dx = k[0] * (m.x1 - m.x0) / 10, dy = k[1] * (m.y1 - m.y0) / 10; this.view = [m.x0 + dx, m.x1 + dx, m.y0 + dy, m.y1 + dy]; } else if (e.key === "+") return this.zoom(0.8);
      else if (e.key === "-") return this.zoom(1.25); else if (e.key === "0") this.view = null; else return;
      e.preventDefault(); this.draw();
    });
  }

  rows() {
    const o = this.o;
    if (o.image) return [["", ...o.image.a.map(v => fmt(v))], ...o.image.z.map((r, j) => [fmt(o.image.b[j]), ...r.map(v => v === null ? "" : v)])];
    if (o.bars && o.bars.length) return [["from", "to", o.ylabel || "count"], ...o.bars.map(b => [b.x0, b.x1, b.y])];
    const out = [["series", o.xlabel || "x", o.ylabel || "y"]];
    (o.series || []).forEach(s => s.x.forEach((v, k) => out.push([s.tip || s.name || "", v, s.y[k]])));
    return out;
  }

  fillTable() {
    const rows = this.rows(), show = rows.slice(0, 201).map(r => r.slice(0, 12));
    fill(this.table, h("button", {type: "button", onclick: () => {
      const a = h("a", {href: URL.createObjectURL(new Blob([rows.map(r => r.join(",")).join("\n")], {type: "text/csv"})), download: this.o.title.replace(/\W+/g, "_").toLowerCase() + ".csv"});
      a.click(); URL.revokeObjectURL(a.href);
    }}, "Download CSV"), rows.length > 201 || rows[0].length > 12 ? h("span", {class: "muted"}, " Preview; the CSV has all values.") : null,
    h("table", {}, show.map((r, i) => h("tr", {}, r.map(v => h(i ? "td" : "th", {}, typeof v === "number" ? fmt(v, 5) : v))))));
  }

  toggleTable() { this.table.hidden = !this.table.hidden; if (!this.table.hidden) this.fillTable(); }
}

function hbars(box, o) {
  /* o: {title, note, unit, max, rows:[{label, value, text, color, range:[lo,hi], tip}]} */
  box.classList.add("plot");
  const m = o.max || Math.max(1e-300, ...o.rows.map(r => Math.abs(r.value)));
  fill(box, h("div", {class: "plothead"}, h("div", {}, h("h3", {}, o.title), o.note ? h("p", {}, o.note) : null)),
    h("div", {class: "hbars"}, o.rows.map(r => h("div", {class: "hbar", title: r.tip || `${r.label}: ${r.text || fmt(r.value)}`},
      h("span", {class: "hl"}, r.label), h("span", {class: "ht"},
        h("i", {style: `width:${Math.min(100, Math.abs(r.value) / m * 100)}%;background:var(${r.color || "--s1"})`}),
        r.range ? h("b", {style: `left:${r.range[0] / m * 100}%;width:${Math.max(0.3, (r.range[1] - r.range[0]) / m * 100)}%`}) : null),
      h("span", {class: "hv num"}, r.text || fmt(r.value))))));
}
