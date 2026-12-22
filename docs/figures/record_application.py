"""Animations and screenshots of the running application for docs/DEMONSTRATION.md.   python docs/figures/record_application.py [NAME ...]

Starts the installed application with an empty workspace and operates it in a real browser, as a user would.  Needs matplotlib, playwright
and Chrome or Edge.  The orange ring that marks the pointer is added by this script; everything else is the page as the browser shows it.
The script stops if a result differs from the one described in the documentation.
"""
import io
import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright
from style import animate

OUT = Path(__file__).resolve().parents[1] / "images"
SIZE = {"width": 1200, "height": 760}
REQUEST = "Design a 4x beam expander at 1064 nm with a 2 mm input beam and a maximum length of 300 mm."


class Recorder:
    """Collects screenshots with the time each of them is shown."""

    def __init__(self, page):
        self.page, self.frames, self.seconds, self.at = page, [], [], None

    def shot(self, seconds):
        image = Image.open(io.BytesIO(self.page.screenshot())).convert("RGB")
        if self.at:
            x, y = self.at
            big = Image.new("L", (128, 128))
            ImageDraw.Draw(big).ellipse((8, 8, 120, 120), outline=255, width=16)
            image.paste("#e76624", (round(x) - 16, round(y) - 16), big.resize((32, 32), Image.Resampling.LANCZOS))
        self.frames.append(image)
        self.seconds.append(seconds)

    def point(self, selector, seconds=0.8):
        """Moves the pointer to an element and shows it."""
        e = self.page.locator(selector).first
        e.scroll_into_view_if_needed()
        b = e.bounding_box()
        self.at = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        self.page.mouse.move(*self.at)
        self.page.wait_for_timeout(250)
        self.shot(seconds)

    def click(self, selector, seconds=0.8):
        self.point(selector, seconds)
        self.page.mouse.click(*self.at)

    def scroll_to(self, selector, seconds, margin=80, steps=2):
        """Scrolls in steps until the element is near the top of the window."""
        self.at = None
        self.page.mouse.move(2, 2)
        distance = self.page.locator(selector).first.bounding_box()["y"] - margin
        for _ in range(steps):
            self.page.evaluate("""d => { let e = document.querySelector('.panel');
                while (e && e.scrollHeight <= e.clientHeight + 1 || e && getComputedStyle(e).overflowY === 'visible') e = e.parentElement;
                (e || document.scrollingElement).scrollBy(0, d); }""", distance / steps)
            self.page.wait_for_timeout(60)
            self.shot(0.12)
        self.page.wait_for_timeout(250)
        self.shot(seconds)

    def save(self, name):
        animate(self.frames, self.seconds, OUT / f"{name}.png")


def text(page, selector):
    return " ".join(page.locator(selector).first.inner_text().split())


def expect(found, wanted):
    for w in [wanted] if isinstance(wanted, str) else wanted:
        if w not in found:
            raise SystemExit(f"expected {w!r}, the page shows {found[:300]!r}")


def selection(page, url, facts):
    page.goto(url + "#selection")
    page.wait_for_selector("#csrequest")
    page.fill("#csrequest", "")
    r = Recorder(page)
    r.point("#csrequest", 0.6)
    for n in range(12, len(REQUEST) + 12, 12):
        page.fill("#csrequest", REQUEST[:n])
        r.shot(0.12)
    r.shot(0.8)
    r.click("#csread")
    t = time.perf_counter()
    page.wait_for_selector("#csverdict")
    facts["selection_seconds"] = round(time.perf_counter() - t, 2)
    page.wait_for_timeout(400)
    facts["selection"] = text(page, "#csverdict")
    expect(facts["selection"], ["SYN-PCV-24-48-NIR + SYN-PCX-24-192-L1064"])
    r.scroll_to("#csverdict", 3.0)
    r.scroll_to("#cschosen", 2.5)
    r.scroll_to("#cslayout", 3.5)
    r.save("demo_selection")


def correction(page, url, facts):
    page.goto(url + "#redesign")
    page.wait_for_selector("[data-example=expander]")
    r = Recorder(page)
    r.click("[data-example=expander]", 1.5)
    t = time.perf_counter()
    page.wait_for_selector("#rdchangetable")
    facts["correction_seconds"] = round(time.perf_counter() - t, 2)
    page.wait_for_timeout(400)
    facts["correction"] = {k: text(page, "#" + k) for k in ("rdverdict", "rdoriginal", "rdcause", "rdchangetable", "rdperformance")}
    expect(facts["correction"]["rdverdict"], "Correction found and verified")
    r.at = None
    r.scroll_to("#rdverdict", 3.0)
    r.scroll_to("#rdcause", 3.0)
    r.scroll_to("#rdchanges", 2.5)
    r.scroll_to("#rdoptics", 3.5)
    r.scroll_to("#rdperformance", 3.5)
    r.save("demo_correction")
    sharp = page.context.browser.new_page(viewport={"width": 1400, "height": 900}, device_scale_factor=2)
    sharp.goto(url + "#home")
    sharp.fill("#newname", "Still image")
    sharp.click("#create")
    sharp.wait_for_timeout(5000)
    sharp.goto(url + "#redesign")
    sharp.click("[data-example=expander]")
    sharp.wait_for_selector("#rdoptics")
    sharp.wait_for_timeout(500)
    sharp.locator("#rdoptics").screenshot(path=str(OUT / "before_after.png"))
    sharp.close()


def assembly(page, url, facts):
    page.goto(url + "#cad")
    page.wait_for_selector("canvas.gl")
    page.wait_for_selector("#rdigest")
    page.wait_for_timeout(500)
    r = Recorder(page)
    box = page.locator("canvas.gl").bounding_box()
    x, y = box["x"] + 0.35 * box["width"], box["y"] + 0.6 * box["height"]
    r.at = x, y
    r.shot(1.0)
    page.mouse.move(x, y)
    page.mouse.down()
    for n in range(1, 16):
        r.at = x + 11 * n, y - 2 * n
        page.mouse.move(*r.at)
        page.wait_for_timeout(40)
        r.shot(0.09)
    page.mouse.up()
    slider = page.locator("#explode")
    b = slider.bounding_box()
    r.at = b["x"] + 8, b["y"] + b["height"] / 2
    page.mouse.move(*r.at)
    page.mouse.down()
    for n in range(1, 11):
        r.at = b["x"] + 8 + (b["width"] - 16) * n / 16, r.at[1]
        page.mouse.move(*r.at)
        page.wait_for_timeout(40)
        r.shot(0.09)
    page.mouse.up()
    r.shot(1.5)
    r.at = None
    r.click("button:text-is('Half cut')", 0.5)
    page.wait_for_timeout(200)
    r.shot(1.5)
    r.save("demo_assembly")
    facts["assembly"] = [text(page, f"[data-key={k}]") if page.locator(f"[data-key={k}]").count() else None for k in ("len", "od", "clear")]


def tolerance(page, url, facts):
    page.goto(url + "#tolerance")
    page.wait_for_selector("#runmc")
    r = Recorder(page)
    r.click("#runmc", 1.0)
    t = time.perf_counter()
    while not page.locator("#yields").count():
        r.shot(0.3)
        page.wait_for_timeout(700)
        if time.perf_counter() - t > 120:
            raise SystemExit("the tolerance run did not finish")
    facts["tolerance_seconds"] = round(time.perf_counter() - t, 1)
    page.wait_for_timeout(500)
    facts["tolerance"] = text(page, "#yields")
    r.at = None
    r.scroll_to("#yields", 4.0)
    r.save("demo_tolerance")


PARTS = {f.__name__: f for f in (selection, correction, assembly, tolerance)}


def main(names):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sync_playwright() as p:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, "-m", "opticalagent.gui", "--port", str(port), "--workspace", str(Path(tmp) / "workspace")],
                                  cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        url = f"http://127.0.0.1:{port}/"
        try:
            for _ in range(100):
                try:
                    urllib.request.urlopen(url, timeout=1)
                    break
                except OSError:
                    time.sleep(0.2)
            for channel in ("chrome", "msedge"):
                try:
                    browser = p.chromium.launch(channel=channel, args=["--enable-unsafe-swiftshader"])
                    break
                except Exception:  # noqa: BLE001   the next browser is tried
                    continue
            else:
                raise SystemExit("Chrome or Edge is needed")
            page, facts = browser.new_page(viewport=SIZE), {}
            page.goto(url + "#home")
            page.fill("#newname", "Demonstration")
            page.click("#create")
            page.wait_for_timeout(5000)            # the message 'Project created' disappears
            for name in names or PARTS:
                PARTS[name](page, url, facts)
            browser.close()
            print(json.dumps(facts, indent=1, ensure_ascii=True))
        finally:
            server.terminate()
            server.wait()


if __name__ == "__main__":
    main(sys.argv[1:])
