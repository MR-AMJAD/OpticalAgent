"""Minimal PDF 1.4 writer (standard library only): A4 pages, built-in Helvetica fonts, vector figures, RGB images.

Output is identical for identical content: no timestamps, no user or machine metadata.
"""
from __future__ import annotations

import zlib

from opticalagent_core.figure import AXIS, GRID, INK, MUTED, Figure, rgb

W, H, M = 595.28, 841.89, 50.0
_WIDTHS = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + [
    278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667,
    778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556,
    556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]
_SUBST = {"\u2264": "<=", "\u2265": ">=", "\u2212": "-", "\u03bb": "lambda", "\u03c0": "pi", "\u03bc": "\u00b5",
          "\u03c3": "sigma", "\u2192": "->", "\u2009": " "}


def clean(s) -> str:
    s = str(s)
    for a, b in _SUBST.items():
        s = s.replace(a, b)
    return s.encode("cp1252", "replace").decode("cp1252")


def text_width(s: str, size: float, bold: bool = False) -> float:
    w = sum(_WIDTHS[ord(ch) - 32] if 32 <= ord(ch) < 127 else 556 for ch in s)
    return w * size / 1000 * (1.07 if bold else 1.0)


def wrap(s, size: float, width: float, bold: bool = False) -> list:
    out, cur = [], ""
    for word in clean(s).split():
        while text_width(word, size, bold) > width and len(word) > 1:      # hard break of long tokens
            k = len(word)
            while k > 1 and text_width(word[:k], size, bold) > width:
                k -= 1
            if cur:
                out.append(cur)
                cur = ""
            out.append(word[:k])
            word = word[k:]
        t = f"{cur} {word}".strip()
        if cur and text_width(t, size, bold) > width:
            out.append(cur)
            cur = word
        else:
            cur = t
    return out + ([cur] if cur or not out else [])


class PageCanvas:
    """Figure canvas that maps a top-left origin box to PDF page coordinates."""

    def __init__(self, pdf, ox: float, oy: float, scale: float = 1.0):
        self.pdf, self.ox, self.oy, self.s = pdf, ox, oy, scale

    def _p(self, x, y):
        return self.ox + x * self.s, self.oy - y * self.s

    def text(self, x, y, s, size, color, anchor="start", bold=False, rotate=False):
        s = clean(s)
        if not s:
            return
        size *= self.s
        d = {"start": 0.0, "middle": 0.5, "end": 1.0}[anchor] * text_width(s, size, bold)
        x, y = self._p(x, y)
        m = f"0 1 -1 0 {x:.2f} {y - d:.2f}" if rotate else f"1 0 0 1 {x - d:.2f} {y:.2f}"
        self.pdf.op(f"BT {self.pdf.fill(color)} /{'F2' if bold else 'F1'} {size:.2f} Tf {m} Tm ({self.pdf.esc(s)}) Tj ET")

    def line(self, pts, color, width=1.0, dash=False, clip=None):
        r, g, b = (v / 255 for v in rgb(color))
        path = " ".join(f"{x:.2f} {y:.2f} {'m' if i == 0 else 'l'}"
                        for i, (x, y) in enumerate(self._p(*p) for p in pts))
        region = ""
        if clip:
            x, y = self._p(clip[0], clip[1] + clip[3])
            region = f"{x:.2f} {y:.2f} {clip[2] * self.s:.2f} {clip[3] * self.s:.2f} re W n "
        self.pdf.op(f"q {region}{r:.3f} {g:.3f} {b:.3f} RG {width * self.s:.2f} w 1 j "
                    f"{'[4 3] 0 d ' if dash else ''}{path} S Q")

    def rect(self, x, y, w, h, color):
        a, b = self._p(x, y + h)
        self.pdf.op(f"{self.pdf.fill(color)} {a:.2f} {b:.2f} {w * self.s:.2f} {h * self.s:.2f} re f")

    def dot(self, x, y, r, color):
        self.rect(x - r, y - r, 2 * r, 2 * r, color)

    def image(self, x, y, w, h, iw, ih, data):
        a, b = self._p(x, y + h)
        name = self.pdf.add_image(iw, ih, data)
        self.pdf.op(f"q {w * self.s:.2f} 0 0 {h * self.s:.2f} {a:.2f} {b:.2f} cm /{name} Do Q")


class Pdf:
    def __init__(self, title: str, footer: str = ""):
        self.title, self.footer = clean(title), clean(footer)
        self.pages, self.images = [], []
        self.y = 0.0
        self.new_page()

    # ------------------------------------------------------------------ primitives
    @staticmethod
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    @staticmethod
    def fill(color: str) -> str:
        return "%.3f %.3f %.3f rg" % tuple(v / 255 for v in rgb(color))

    def op(self, s: str) -> None:
        self.pages[-1].append(s)

    def add_image(self, w, h, data) -> str:
        self.images.append((w, h, data))
        return f"I{len(self.images)}"

    def new_page(self) -> None:
        self.pages.append([])
        self.y = H - M

    def need(self, h: float) -> None:
        if self.y - h < M + 14:
            self.new_page()

    def put(self, x, y, s, size, color=INK, bold=False) -> None:
        PageCanvas(self, x, y).text(0, 0, s, size, color, bold=bold)

    def rule(self, x0, x1, color, width) -> None:
        PageCanvas(self, 0, 0).line([(x0, -self.y), (x1, -self.y)], color, width)

    # ------------------------------------------------------------------ flow content
    def paragraph(self, s, size: float = 9.5, color: str = INK, bold: bool = False, indent: float = 0.0,
                  after: float = 5.0) -> None:
        for ln in wrap(s, size, W - 2 * M - indent, bold):
            self.need(size * 1.35)
            self.y -= size * 1.35
            self.put(M + indent, self.y, ln, size, color, bold)
        self.y -= after

    def heading(self, s: str, level: int = 2) -> None:
        size = {1: 19, 2: 13, 3: 10.5}[level]
        self.need(size * 1.35 + (120 if level == 2 else 50))
        self.y -= 8 if level > 1 else 0
        self.paragraph(s, size, bold=True, after=3)
        if level == 2:
            self.rule(M, W - M, AXIS, 0.6)
            self.y -= 6

    def bullets(self, items) -> None:
        for it in items:
            self.need(9.2 * 1.35)
            self.put(M + 3, self.y - 9.2 * 1.35, "\u2022", 9.2)
            self.paragraph(it, 9.2, indent=12, after=2)
        self.y -= 4

    def table(self, header, rows) -> None:
        n, size, pad, total = len(header), 8.2, 4.0, W - 2 * M
        natural = [max(text_width(clean(r[i]), size, r is header) for r in [header] + rows) + 2 * pad + 1
                   for i in range(n)]
        widths = natural
        if sum(natural) > total:
            base = [min(v, total / n * 0.6) for v in natural]
            extra = sum(a - b for a, b in zip(natural, base)) or 1.0
            widths = [b + (total - sum(base)) * (a - b) / extra for a, b in zip(natural, base)]

        def row(cells, head):
            lines = [wrap(c, size, w - 2 * pad, head) for c, w in zip(cells, widths)]
            h = max(len(v) for v in lines) * size * 1.3 + 5
            if self.y - h < M + 14:
                self.new_page()
                if not head:
                    row(header, True)
            x = M
            for ls, w in zip(lines, widths):
                for i, ln in enumerate(ls):
                    self.put(x + pad, self.y - (i + 1) * size * 1.3, ln, size, MUTED if head else INK, head)
                x += w
            self.y -= h
            self.rule(M, M + sum(widths), AXIS if head else GRID, 0.5)
        self.need(40)
        row(header, True)
        for r in rows:
            row(r, False)
        self.y -= 8

    def figures(self, figs: list, per_row: int = 1) -> None:
        gap = 12.0
        w = (W - 2 * M - gap * (per_row - 1)) / per_row
        for i in range(0, len(figs), per_row):
            group: list[Figure] = figs[i:i + per_row]
            height = max(f.height * w / f.width for f in group)
            self.need(height + 22)
            for k, f in enumerate(group):
                f.draw(PageCanvas(self, M + k * (w + gap), self.y, w / f.width))
            self.y -= height + 4
            for f in group:
                if f.caption:
                    self.paragraph(f.caption, 8, MUTED, after=2)
            self.y -= 6

    # ------------------------------------------------------------------ file
    def result(self) -> bytes:
        objs = [b"", b"",                                     # catalog and page tree, filled in below
                b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
                b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"]

        def add(b: bytes) -> int:
            objs.append(b)
            return len(objs)

        def stream(d: str, data: bytes) -> bytes:
            z = zlib.compress(data, 9)
            return f"<< {d} /Filter /FlateDecode /Length {len(z)} >>\nstream\n".encode() + z + b"\nendstream"
        refs = [add(stream(f"/Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceRGB "
                           "/BitsPerComponent 8", d)) for w, h, d in self.images]
        xobj = " ".join(f"/I{i + 1} {n} 0 R" for i, n in enumerate(refs))
        kids, saved = [], self.pages
        for i, ops in enumerate(saved):
            self.pages = [[]]
            label = f"page {i + 1} of {len(saved)}"
            self.put(M, 30, self.footer, 7.5, MUTED)
            self.put(W - M - text_width(label, 7.5), 30, label, 7.5, MUTED)
            body = add(stream("", "\n".join(ops + self.pages[0]).encode("cp1252", "replace")))
            kids.append(add(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W} {H}] /Contents {body} 0 R /Resources "
                            f"<< /Font << /F1 3 0 R /F2 4 0 R >> /XObject << {xobj} >> >> >>".encode()))
        self.pages = saved
        info = add(f"<< /Title ({self.esc(self.title)}) /Producer (opticalagent) >>".encode("cp1252"))
        objs[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
        objs[1] = f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(f'{k} 0 R' for k in kids)}] >>".encode()
        out, offsets = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
        for i, o in enumerate(objs):
            offsets.append(len(out))
            out += f"{i + 1} 0 obj\n".encode() + o + b"\nendobj\n"
        start = len(out)
        out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
        out += b"".join(f"{v:010d} 00000 n \n".encode() for v in offsets)
        out += f"trailer << /Size {len(objs) + 1} /Root 1 0 R /Info {info} 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()
        return bytes(out)
