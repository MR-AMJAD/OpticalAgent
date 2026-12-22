"""Vector figures drawn once and rendered to SVG (HTML reports) or PDF.  Print palette on a white surface."""
from __future__ import annotations

import base64
import html
import math
import struct
import zlib
from dataclasses import dataclass, field

SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
INK, MUTED, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
SEQUENTIAL = ("#ffffff", "#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e")
DIVERGING = ("#1757ac", "#84b9f3", "#efefef", "#f3a5a5", "#b32829")


def rgb(hexcolor: str) -> tuple:
    return tuple(int(hexcolor[i:i + 2], 16) for i in (1, 3, 5))


def colormap(v: float, stops) -> tuple:
    v = 0.0 if v != v else min(1.0, max(0.0, v)) * (len(stops) - 1)
    i = min(int(v), len(stops) - 2)
    a, b, t = rgb(stops[i]), rgb(stops[i + 1]), v - i
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def raster(z, lo: float, hi: float, stops) -> tuple:
    """(width, height, RGB bytes) of a 2-D list whose first row is the lowest y; None cells are white."""
    span = (hi - lo) or 1.0
    rows = [b"".join(b"\xff\xff\xff" if v is None else bytes(colormap((v - lo) / span, stops)) for v in row)
            for row in reversed(z)]
    return len(z[0]), len(z), b"".join(rows)


def png(w: int, h: int, data: bytes) -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = b"".join(b"\0" + data[i * w * 3:(i + 1) * w * 3] for i in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ticks(lo: float, hi: float, n: int = 5) -> list:
    if not hi > lo:
        return [lo]
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw * (1 - 1e-9)), 10 * mag)
    k, out = math.ceil(lo / step - 1e-9), []
    while k * step <= hi + 1e-9 * step:
        out.append(round(k * step, 12))
        k += 1
    return out


def num(v: float) -> str:
    return "0" if v == 0 else f"{v:.4g}"


@dataclass
class Figure:
    title: str
    xlabel: str = ""
    ylabel: str = ""
    series: list = field(default_factory=list)      # {name, x, y, color?, dash?, points?, width?}
    bars: list = field(default_factory=list)        # {x0, x1, y, color?}
    hbars: list = field(default_factory=list)       # {label, value, color?, text?}
    image: dict | None = None                       # {z, x0, x1, y0, y1, lo, hi, stops, label}
    vlines: list = field(default_factory=list)      # (x, label)
    hlines: list = field(default_factory=list)      # (y, label)
    equal: bool = False
    xlim: tuple | None = None
    ylim: tuple | None = None
    caption: str = ""
    width: float = 460.0
    height: float = 250.0

    def draw(self, c) -> None:
        """Draw on a canvas with text / line / rect / dot / image methods (top-left origin)."""
        W, H = self.width, self.height
        c.text(8, 14, self.title, 10.5, INK, bold=True)
        if self.hbars:
            self._draw_hbars(c)
            return
        L, R, T, B = 52, 62 if self.image else 14, 34, 36
        w, h = W - L - R, H - T - B
        x0, x1, y0, y1 = self._limits()
        if self.equal:
            s = max((x1 - x0) / w, (y1 - y0) / h)
            if self.image:                            # shrink the frame around the image
                w2, h2 = (x1 - x0) / s, (y1 - y0) / s
                L, w, T, h = L + (w - w2) / 2, w2, T + (h - h2) / 2, h2
            else:
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                x0, x1, y0, y1 = cx - s * w / 2, cx + s * w / 2, cy - s * h / 2, cy + s * h / 2

        def X(v):
            return L + (v - x0) / (x1 - x0) * w

        def Y(v):
            return T + (1 - (v - y0) / (y1 - y0)) * h
        if self.image:
            im = self.image
            iw, ih, data = raster(im["z"], im["lo"], im["hi"], im["stops"])
            c.image(X(im["x0"]), Y(im["y1"]), X(im["x1"]) - X(im["x0"]), Y(im["y0"]) - Y(im["y1"]), iw, ih, data)
            n = 24
            for i in range(n):
                col = "#%02x%02x%02x" % colormap((i + 0.5) / n, im["stops"])
                c.rect(L + w + 8, T + h * (1 - (i + 1) / n), 8, h / n + 0.4, col)
            c.text(L + w + 19, T + 7, num(im["hi"]), 7.5, MUTED)
            c.text(L + w + 19, T + h, num(im["lo"]), 7.5, MUTED)
            c.text(L + w + 19, T + h / 2 + 3, im.get("label", ""), 7.5, MUTED)
        for t in ticks(x0, x1, 6 if w > 150 else 3):
            if not self.image:
                c.line([(X(t), T), (X(t), T + h)], GRID, 0.5)
            c.text(X(t), T + h + 11, num(t), 8, MUTED, "middle")
        for t in ticks(y0, y1, 5 if h > 90 else 3):
            if not self.image:
                c.line([(L, Y(t)), (L + w, Y(t))], GRID, 0.5)
            c.text(L - 4, Y(t) + 3, num(t), 8, MUTED, "end")
        for b in self.bars:
            c.rect(X(b["x0"]) + 0.5, Y(b["y"]), max(0.5, X(b["x1"]) - X(b["x0"]) - 1), Y(y0) - Y(b["y"]),
                   b.get("color", SERIES[0]))
        for i, s in enumerate(self.series):
            col = s.get("color") or SERIES[i % len(SERIES)]
            pts = [(X(a), Y(b)) for a, b in zip(s["x"], s["y"])
                   if a is not None and b is not None and math.isfinite(b)]
            if s.get("points"):
                for p in pts:
                    c.dot(p[0], p[1], 1.6, col)
            elif len(pts) > 1:
                c.line(pts, col, s.get("width", 1.4), s.get("dash", False), (L, T, w, h))
        for v, label in self.vlines:
            c.line([(X(v), T), (X(v), T + h)], INK, 0.7, True)
            c.text(X(v) + 3, T + 9, label, 7.5, INK)
        for v, label in self.hlines:
            c.line([(L, Y(v)), (L + w, Y(v))], INK, 0.7, True)
            c.text(L + w - 3, Y(v) - 3, label, 7.5, INK, "end")
        c.line([(L, T), (L, T + h), (L + w, T + h)], AXIS, 0.8)
        c.text(L + w / 2, T + h + 24, self.xlabel, 8.5, MUTED, "middle")
        c.text(L - 36, T + h / 2, self.ylabel, 8.5, MUTED, "middle", rotate=True)
        named = [(s["name"], s.get("color") or SERIES[i % len(SERIES)])
                 for i, s in enumerate(self.series) if s.get("name")]
        if len(named) > 1:
            x = L
            for name, col in named:
                c.rect(x, 22, 10, 2.5, col)
                c.text(x + 13, 26, name, 8, MUTED)
                x += 22 + 4.4 * len(name)

    def _limits(self):
        xs = [v for s in self.series for v in s["x"] if v is not None]
        xs += [b[k] for b in self.bars for k in ("x0", "x1")] + [v[0] for v in self.vlines]
        ys = [v for s in self.series for v in s["y"] if v is not None and math.isfinite(v)]
        ys += [b["y"] for b in self.bars] + ([0.0] if self.bars else []) + [v[0] for v in self.hlines]
        if self.image:
            xs += [self.image["x0"], self.image["x1"]]
            ys += [self.image["y0"], self.image["y1"]]
        x0, x1 = self.xlim or (min(xs, default=0.0), max(xs, default=1.0))
        y0, y1 = self.ylim or (min(ys, default=0.0), max(ys, default=1.0))
        if not self.image and not self.ylim:
            pad = 0.06 * ((y1 - y0) or abs(y1) or 1)
            y0, y1 = (y0 if self.bars else y0 - pad), y1 + pad
        if x1 == x0:
            x0, x1 = x0 - 0.5, x1 + 0.5
        return x0, x1, y0, y1

    def _draw_hbars(self, c) -> None:
        L, top, row = 185, 28, 17
        span = self.width - L - 75
        m = max([abs(b["value"]) for b in self.hbars] + [1e-300])
        for i, b in enumerate(self.hbars):
            y, bw = top + i * row, abs(b["value"]) / m * span
            c.text(L - 6, y + 9, b["label"], 8, INK, "end")
            c.rect(L, y + 1, max(0.5, bw), 11, b.get("color", SERIES[0]))
            c.text(L + bw + 5, y + 9, b.get("text") or num(b["value"]), 8, MUTED)
        c.text(L, top + len(self.hbars) * row + 12, self.xlabel, 8.5, MUTED)


class SvgCanvas:
    _count = 0

    def __init__(self, w, h):
        self.w, self.h, self.p = w, h, []

    def text(self, x, y, s, size, color, anchor="start", bold=False, rotate=False):
        if s:
            extra = " font-weight='600'" if bold else ""
            extra += f" transform='rotate(-90 {x:.1f} {y:.1f})'" if rotate else ""
            self.p.append(f"<text x='{x:.1f}' y='{y:.1f}' font-size='{size}' fill='{color}' text-anchor='{anchor}'"
                          f"{extra}>{html.escape(str(s))}</text>")

    def line(self, pts, color, width=1.0, dash=False, clip=None):
        extra = " stroke-dasharray='4 3'" if dash else ""
        if clip:
            SvgCanvas._count += 1
            cid = f"clip{SvgCanvas._count}"
            self.p.append(f"<clipPath id='{cid}'><rect x='{clip[0]:.1f}' y='{clip[1]:.1f}' width='{clip[2]:.1f}' "
                          f"height='{clip[3]:.1f}'/></clipPath>")
            extra += f" clip-path='url(#{cid})'"
        d = " ".join(f"{x:.2f},{y:.2f}" for x, y in pts)
        self.p.append(f"<polyline points='{d}' fill='none' stroke='{color}' stroke-width='{width}'{extra}/>")

    def rect(self, x, y, w, h, color):
        self.p.append(f"<rect x='{x:.2f}' y='{y:.2f}' width='{w:.2f}' height='{h:.2f}' fill='{color}'/>")

    def dot(self, x, y, r, color):
        self.p.append(f"<circle cx='{x:.2f}' cy='{y:.2f}' r='{r}' fill='{color}'/>")

    def image(self, x, y, w, h, iw, ih, data):
        b = base64.b64encode(png(iw, ih, data)).decode()
        self.p.append(f"<image x='{x:.2f}' y='{y:.2f}' width='{w:.2f}' height='{h:.2f}' preserveAspectRatio='none' "
                      f"href='data:image/png;base64,{b}'/>")

    def result(self) -> str:
        return (f"<svg viewBox='0 0 {self.w:g} {self.h:g}' role='img' font-family='Segoe UI,Helvetica,Arial,sans-serif'>"
                + "".join(self.p) + "</svg>")


def to_svg(fig: Figure) -> str:
    c = SvgCanvas(fig.width, fig.height)
    fig.draw(c)
    return c.result()
