/* 3-D viewer for coaxial solids: the calculated (r, z) profiles are revolved into triangles and drawn with WebGL.
   Drag rotates, Shift-drag or right-drag pans, the wheel (after a click) or the buttons zoom. */
"use strict";

function earclip(poly) {
  // triangles (index triplets) of a simple polygon given as [x, y] points
  const n = poly.length, idx = [...Array(n).keys()], out = [];
  let area = 0;
  poly.forEach((p, i) => { const q = poly[(i + 1) % n]; area += p[0] * q[1] - q[0] * p[1]; });
  if (area < 0) idx.reverse();
  const cross = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
  let guard = 0;
  while (idx.length > 2 && guard++ < 5000) {
    let cut = false;
    for (let i = 0; i < idx.length; i++) {
      const ia = idx[(i + idx.length - 1) % idx.length], ib = idx[i], ic = idx[(i + 1) % idx.length];
      const a = poly[ia], b = poly[ib], c = poly[ic], k = cross(a, b, c);
      if (k < -1e-12) continue;
      if (k > 1e-12 && idx.some(j => j !== ia && j !== ib && j !== ic && cross(a, b, poly[j]) > 1e-12 && cross(b, c, poly[j]) > 1e-12 && cross(c, a, poly[j]) > 1e-12)) continue;
      if (k > 1e-12) out.push(ia, ib, ic);
      idx.splice(i, 1); cut = true; break;
    }
    if (!cut) break;
  }
  return out;
}

function revolve(profile, sweep, smooth) {
  // interleaved position + normal; z axis = optical axis; closed by flat faces when sweep < 360 degrees
  const v = [], seg = Math.max(8, Math.round(sweep / 5)), rad = sweep * Math.PI / 180, n = profile.length;
  let area = 0;
  profile.forEach((p, i) => { const q = profile[(i + 1) % n]; area += p[0] * q[1] - q[0] * p[1]; });
  const s = area > 0 ? 1 : -1;
  const edge = i => { const p = profile[i], q = profile[(i + 1) % n], l = Math.hypot(q[0] - p[0], q[1] - p[1]) || 1; return [s * (q[1] - p[1]) / l, -s * (q[0] - p[0]) / l]; };
  const mean = (a, b) => (a[0] * b[0] + a[1] * b[1] > 0.9 ? [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] : null);
  for (let i = 0; i < n; i++) {
    const p = profile[i], q = profile[(i + 1) % n];
    if ((p[0] < 1e-9 && q[0] < 1e-9) || Math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-9) continue;
    const e = edge(i), np = smooth && mean(edge((i + n - 1) % n), e) || e, nq = smooth && mean(e, edge((i + 1) % n)) || e;
    for (let k = 0; k < seg; k++) {
      const a = rad * k / seg, b = rad * (k + 1) / seg, ca = Math.cos(a), sa = Math.sin(a), cb = Math.cos(b), sb = Math.sin(b);
      const P = (r, z, c, d, m) => [r * c, r * d, z, m[0] * c, m[0] * d, m[1]];
      const A = P(p[0], p[1], ca, sa, np), B = P(q[0], q[1], ca, sa, nq), C = P(q[0], q[1], cb, sb, nq), D = P(p[0], p[1], cb, sb, np);
      v.push(...A, ...B, ...C, ...A, ...C, ...D);
    }
  }
  if (sweep < 359.9) {
    const tri = earclip(profile);
    for (const [ang, sg] of [[0, -1], [rad, 1]]) {
      const c = Math.cos(ang), d = Math.sin(ang);
      tri.forEach(i => v.push(profile[i][0] * c, profile[i][0] * d, profile[i][1], -sg * d, sg * c, 0));
    }
  }
  return new Float32Array(v);
}

const M4 = {
  mul(a, b) { const o = new Float32Array(16); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) for (let k = 0; k < 4; k++) o[4 * j + i] += a[4 * k + i] * b[4 * j + k]; return o; },
  persp(f, asp, n, r) { const t = 1 / Math.tan(f / 2); return new Float32Array([t / asp, 0, 0, 0, 0, t, 0, 0, 0, 0, (r + n) / (n - r), -1, 0, 0, 2 * r * n / (n - r), 0]); }
};

class View3D {
  constructor(box, onpick) {
    this.box = box;
    this.canvas = h("canvas", {tabindex: "0", class: "gl", role: "img", "aria-label": "3-D assembly view. Arrow keys rotate, plus and minus zoom, 0 resets."});
    box.append(this.canvas);
    const gl = this.gl = this.canvas.getContext("webgl", {antialias: true, preserveDrawingBuffer: true});
    this.ok = !!gl;
    if (!gl) { box.append(h("p", {class: "note"}, "This browser has no WebGL, so the 3-D view cannot be drawn. The section drawing and the clearance table show the same geometry.")); return; }
    const sh = (t, s) => { const o = gl.createShader(t); gl.shaderSource(o, s); gl.compileShader(o); if (!gl.getShaderParameter(o, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(o)); return o; };
    const p = this.p = gl.createProgram();
    gl.attachShader(p, sh(gl.VERTEX_SHADER, "attribute vec3 a,n;uniform mat4 P,V;uniform float dz;varying vec3 N,Q;void main(){vec4 q=V*vec4(a.x,a.y,a.z+dz,1.);Q=q.xyz;N=(V*vec4(n,0.)).xyz;gl_Position=P*q;}"));
    gl.attachShader(p, sh(gl.FRAGMENT_SHADER, "precision mediump float;varying vec3 N,Q;uniform vec4 c;void main(){vec3 n=normalize(N);vec3 e=normalize(-Q);if(dot(n,e)<0.)n=-n;float d=.38+.5*max(dot(n,normalize(vec3(.35,.75,.6))),0.)+.18*max(dot(n,normalize(vec3(-.7,-.2,.5))),0.);float s=pow(max(dot(n,normalize(e+vec3(.35,.75,.6))),0.),40.)*.22;float r=c.a<.99?pow(1.-abs(dot(n,e)),2.)*.45:0.;gl_FragColor=vec4(c.rgb*d+s,min(1.,c.a+r));}"));
    gl.linkProgram(p); gl.useProgram(p);
    this.u = Object.fromEntries(["P", "V", "dz", "c"].map(k => [k, gl.getUniformLocation(p, k)]));
    this.items = []; this.explode = 0; this.hidden = new Set(); this.sweep = 270; this.reset(false);
    this.events();
    new ResizeObserver(() => this.draw()).observe(box);
  }

  reset(draw = true) { this.yaw = -0.62; this.pitch = 0.42; this.dist = 2.05; this.pan = [0, 0]; if (draw) this.draw(); }

  load(parts, beam) {
    if (!this.ok) return;
    this.parts = parts; this.beam = beam;
    const z = parts.flatMap(p => p.profile.map(q => q[1])), r = parts.flatMap(p => p.profile.map(q => q[0]));
    this.zc = (Math.min(...z) + Math.max(...z)) / 2; this.size = Math.max(Math.max(...z) - Math.min(...z), 2 * Math.max(...r));
    this.build();
  }

  build() {
    const gl = this.gl;
    this.items.forEach(i => gl.deleteBuffer(i.buf));
    const buf = (d) => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, d, gl.STATIC_DRAW); return b; };
    this.items = this.parts.map(p => {
      const full = p.kind === "lens", d = revolve(p.profile, full ? 360 : this.sweep, true);
      return {id: p.id, kind: p.kind, buf: buf(d), n: d.length / 6, z: (Math.min(...p.profile.map(q => q[1])) + Math.max(...p.profile.map(q => q[1]))) / 2};
    });
    const d = revolve(this.beam.profile, 360, true);
    this.items.push({id: "beam", kind: "beam", buf: buf(d), n: d.length / 6, z: this.zc});
    this.draw();
  }

  offset(i) {
    // exploded view: parts move along the axis in stacking order; the tube moves away from the inner parts
    if (!this.explode || i.kind === "beam") return 0;
    const inner = this.items.filter(q => q.kind !== "beam" && q.kind !== "tube").sort((a, b) => a.z - b.z);
    if (i.kind === "tube") return this.explode * this.size * 1.5;
    return this.explode * this.size * 0.16 * (inner.indexOf(i) - (inner.length - 1) / 2);
  }

  color(k) {
    const m = {cell: "--p-cell", ring: "--p-ring", spacer: "--p-spacer", tube: "--p-tube", lens: "--p-lens", adjuster: "--p-adjuster", stop: "--p-stop", beam: "--s8"}[k];
    const [r, g, b] = hex(css(m)); return [r / 255, g / 255, b / 255, k === "lens" ? 0.42 : k === "beam" ? 0.3 : 1];
  }

  draw() {
    if (!this.ok || !this.items.length) return;
    const gl = this.gl, cv = this.canvas, dpr = window.devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight;
    if (!W) return;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
    gl.viewport(0, 0, cv.width, cv.height);
    const [r, g, b] = hex(css("--stage")); gl.clearColor(r / 255, g / 255, b / 255, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST);
    const s = 1 / this.size, cy = Math.cos(this.yaw), sy = Math.sin(this.yaw), cp = Math.cos(this.pitch), sp = Math.sin(this.pitch);
    // optical axis (z) points to the right at yaw 0; then yaw about vertical, pitch about horizontal
    const base = new Float32Array([0, 0, s, 0, 0, s, 0, 0, s, 0, 0, 0, -this.zc * s, 0, 0, 1]);
    const ry = new Float32Array([cy, 0, -sy, 0, 0, 1, 0, 0, sy, 0, cy, 0, 0, 0, 0, 1]), rx = new Float32Array([1, 0, 0, 0, 0, cp, sp, 0, 0, -sp, cp, 0, 0, 0, 0, 1]);
    const tr = new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, this.pan[0], this.pan[1], -this.dist, 1]);
    const V = M4.mul(tr, M4.mul(rx, M4.mul(ry, base)));
    gl.uniformMatrix4fv(this.u.P, false, M4.persp(0.6, W / H, 0.05, 60)); gl.uniformMatrix4fv(this.u.V, false, V);
    const a = gl.getAttribLocation(this.p, "a"), n = gl.getAttribLocation(this.p, "n");
    gl.enableVertexAttribArray(a); gl.enableVertexAttribArray(n);
    const put = i => {
      gl.bindBuffer(gl.ARRAY_BUFFER, i.buf); gl.vertexAttribPointer(a, 3, gl.FLOAT, false, 24, 0); gl.vertexAttribPointer(n, 3, gl.FLOAT, false, 24, 12);
      gl.uniform1f(this.u.dz, this.offset(i)); gl.uniform4fv(this.u.c, this.color(i.kind)); gl.drawArrays(gl.TRIANGLES, 0, i.n);
    };
    const vis = this.items.filter(i => !this.hidden.has(i.id));
    gl.disable(gl.BLEND); gl.depthMask(true); vis.filter(i => !["lens", "beam"].includes(i.kind)).forEach(put);
    gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false);
    vis.filter(i => i.kind === "beam").forEach(put); vis.filter(i => i.kind === "lens").forEach(put); gl.depthMask(true);
  }

  events() {
    const cv = this.canvas; let g = null;
    cv.addEventListener("contextmenu", e => e.preventDefault());
    cv.addEventListener("pointerdown", e => { cv.focus({preventScroll: true}); g = {x: e.clientX, y: e.clientY, pan: e.shiftKey || e.button === 2}; cv.setPointerCapture(e.pointerId); });
    cv.addEventListener("pointermove", e => {
      if (!g) return;
      const dx = e.clientX - g.x, dy = e.clientY - g.y; g.x = e.clientX; g.y = e.clientY;
      if (g.pan) { this.pan[0] += dx * this.dist / 900; this.pan[1] -= dy * this.dist / 900; } else { this.yaw += dx * 0.008; this.pitch = Math.max(-1.55, Math.min(1.55, this.pitch + dy * 0.008)); }
      this.draw();
    });
    cv.addEventListener("pointerup", () => { g = null; });
    cv.addEventListener("wheel", e => { if (document.activeElement !== cv) return; e.preventDefault(); this.zoom(e.deltaY > 0 ? 1.12 : 1 / 1.12); }, {passive: false});
    cv.addEventListener("keydown", e => {
      const k = {ArrowLeft: () => { this.yaw -= 0.12; }, ArrowRight: () => { this.yaw += 0.12; }, ArrowUp: () => { this.pitch -= 0.12; }, ArrowDown: () => { this.pitch += 0.12; },
        "+": () => this.zoom(0.88), "-": () => this.zoom(1.14), "0": () => this.reset()}[e.key];
      if (k) { e.preventDefault(); k(); this.draw(); }
    });
  }

  zoom(f) { this.dist = Math.max(0.5, Math.min(14, this.dist * f)); this.draw(); }
}
