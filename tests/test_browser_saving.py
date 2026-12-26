"""Saving of projects in a real browser: nothing is lost silently, and "Saved" is shown only when the file holds the changes.

Needs the optional package playwright and an installed Chrome or Edge (`python -m pip install playwright`; no browser download).
Without them the tests are skipped.  The server is the real one; only its last step, writing the file, is delayed or fails.
"""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from opticalagent.gui.server import serve
from opticalagent.gui.workspace import Workspace

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None

FIELD = "[data-field=input_diameter_mm] input"
REASON = "simulated: no space left on the disk"


class Saving:
    channel = None

    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            raise unittest.SkipTest("playwright is not installed")
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        try:
            cls.browser = cls.pw.chromium.launch(channel=cls.channel)
        except Error:
            raise unittest.SkipTest(f"{cls.channel} is not installed") from None
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.httpd, self.app, self.url = serve(0, self.root)
        self.httpd.handle_error = lambda *a: None          # a reload cuts connections off, which is no error here
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.gate, self.failing, self.started, self.written = threading.Event(), False, 0, []
        self.gate.set()
        self.addCleanup(self.gate.set)
        real = self.app.ws.save

        def save(pid, p):
            self.started += 1
            self.gate.wait(30)
            if self.failing:
                raise ValueError(REASON)
            q = real(pid, p)
            self.written.append((pid, q["modules"]["beam"]["input_diameter_mm"]))
            return q
        self.app.ws.save = save
        ctx = self.browser.new_context(viewport={"width": 1400, "height": 900})
        self.addCleanup(ctx.close)
        self.page = ctx.new_page()
        self.page.set_default_timeout(10000)
        self.errors, self.prompts, self.answer = [], [], True
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("dialog", self.prompt)
        self.page.goto(self.url + "#beam")
        self.page.wait_for_selector(FIELD)
        self.first = self.page.evaluate("S.pid")
        self.start = self.disk()
        self.count = len(self.projects())

    def tearDown(self):
        self.assertEqual(self.errors, [])

    # ------------------------------------------------------------------ helpers
    def prompt(self, d):
        self.prompts.append(d.type)
        d.accept() if self.answer else d.dismiss()

    def disk(self, pid=None):
        p = json.loads((self.root / "projects" / f"{pid or self.first}.json").read_text(encoding="utf-8"))
        return p["modules"]["beam"]["input_diameter_mm"]

    def projects(self):
        return sorted(f.stem for f in (self.root / "projects").glob("*.json"))

    def until(self, test, what):
        end = time.time() + 10
        while time.time() < end:
            if test():
                return
            self.page.wait_for_timeout(25)
        raise AssertionError(f"{what}; header: {self.header()!r}, project: {self.page.evaluate('S.pid')}")


    def header(self):
        return self.page.inner_text("#saved")

    def edit(self, value):
        self.page.fill(FIELD, str(value))
        self.page.press(FIELD, "Tab")

    def saved(self):
        self.until(lambda: self.header() == "Saved", "'Saved' is not shown")

    def not_saved(self):
        self.until(lambda: self.header().startswith("Not saved"), "the failed save is not shown")

    def failed_edit(self, value):
        self.failing = True
        self.edit(value)
        self.not_saved()

    def home(self):
        self.page.click("#nav a[href='#home']")
        self.page.wait_for_selector("#projects tbody tr")

    def open_other(self):
        """Presses "Open" of another project and gives its id."""
        self.home()
        row = self.page.locator("#projects tbody tr:not(:has(button[disabled]))").first
        pid = row.get_attribute("data-id")
        row.get_by_role("button", name="Open", exact=True).click()
        return pid

    def opened(self, pid):
        self.until(lambda: self.page.evaluate("S.pid") == pid, f"{pid} was not opened")

    def asked(self):
        self.page.wait_for_selector("#unsaved[open]")
        self.assertIn(REASON, self.page.inner_text("#unsaved"))
        self.assertEqual(self.page.evaluate("S.pid"), self.first)

    def kept(self, value):
        """The first project is still open, with the change on the screen and never called saved."""
        self.assertEqual(self.page.evaluate("[S.pid, S.project.modules.beam.input_diameter_mm]"), [self.first, value])
        self.assertNotEqual(self.header(), "Saved")

    # ------------------------------------------------------------------ saving
    def test_successful_save(self):
        self.edit(2.5)
        self.assertEqual(self.header(), "Saving...")
        self.saved()
        self.assertEqual(self.disk(), 2.5)
        self.assertFalse(self.page.is_visible("#saveactions"))
        self.page.reload()
        self.page.wait_for_selector(FIELD)
        self.assertEqual((self.page.input_value(FIELD), self.header(), self.prompts), ("2.5", "Saved", []))

    def test_delayed_save_is_not_called_saved(self):
        self.gate.clear()
        self.edit(2.5)
        self.until(lambda: self.started == 1, "the save did not start")
        self.page.wait_for_timeout(500)
        self.assertEqual((self.header(), self.disk()), ("Saving...", self.start))
        self.gate.set()
        self.saved()
        self.assertEqual(self.disk(), 2.5)

    def test_failed_save_stays_unsaved_until_retry(self):
        self.failed_edit(2.5)
        self.assertIn(REASON, self.header())
        self.page.click("#saveretry")
        self.until(lambda: self.started == 2, "no second attempt")
        self.not_saved()
        self.assertEqual(self.disk(), self.start)
        for page in ("psf", "beam"):                       # another page of the application keeps the state
            self.page.click(f"#nav a[href='#{page}']")
            self.page.wait_for_selector(f"[data-page={page}]")
            self.not_saved()
        self.failing = False
        self.page.click("#saveretry")
        self.saved()
        self.assertEqual(self.disk(), 2.5)

    def test_next_edit_after_a_failed_save_saves_everything(self):
        self.failed_edit(2.5)
        self.failing = False
        self.page.fill("#pname", "New name")
        self.page.press("#pname", "Tab")
        self.saved()
        self.assertEqual((self.disk(), self.app.ws.load(self.first)["name"]), (2.5, "New name"))

    def test_server_that_does_not_answer(self):
        self.page.route("**/save", lambda r: r.abort())
        self.edit(2.5)
        self.not_saved()
        self.assertIn("does not answer", self.header())
        self.page.unroute("**/save")
        self.page.click("#saveretry")
        self.saved()
        self.assertEqual(self.disk(), 2.5)

    def test_rapid_edits_are_saved_with_the_last_value(self):
        for v in (2.1, 2.2, 2.3, 2.4, 2.5):
            self.edit(v)
        self.saved()
        self.assertEqual((self.disk(), self.started), (2.5, 1))

    def test_older_answer_does_not_clear_a_newer_edit(self):
        self.page.evaluate("""() => { window.seen = []; new MutationObserver(() => seen.push([document.querySelector('#saved').textContent,
            S.project.modules.beam.input_diameter_mm])).observe(document.querySelector('#saved'), {childList: true, subtree: true, characterData: true}); }""")
        self.gate.clear()
        self.edit(2.5)
        self.until(lambda: self.started == 1, "the save did not start")
        self.edit(2.8)
        self.gate.set()
        self.saved()
        self.assertEqual([v for _, v in self.written], [2.5, 2.8])
        self.assertEqual([v for t, v in self.page.evaluate("seen") if t == "Saved"], [2.8])

    # ------------------------------------------------------------------ reload
    def test_immediate_reload_asks_and_the_change_is_saved(self):
        self.answer = False                                # "Cancel": stay on the page
        self.edit(2.5)
        self.page.evaluate("setTimeout(() => location.reload(), 0)")
        self.until(lambda: self.prompts, "the browser did not ask")
        self.saved()
        self.assertEqual((self.prompts, self.disk(), self.page.input_value(FIELD)), (["beforeunload"], 2.5, "2.5"))

    def test_reload_takes_over_a_value_that_is_being_typed(self):
        self.answer = False
        self.page.fill(FIELD, "2.5")                       # the field keeps the focus, nothing was confirmed
        self.page.evaluate("setTimeout(() => location.reload(), 0)")
        self.until(lambda: self.prompts, "the browser did not ask")
        self.saved()
        self.assertEqual(self.disk(), 2.5)

    def test_reload_after_a_failed_save(self):
        self.answer = False
        self.failed_edit(2.5)
        self.page.evaluate("setTimeout(() => location.reload(), 0)")
        self.until(lambda: self.prompts, "the browser did not ask")
        self.not_saved()
        self.kept(2.5)
        self.answer = True                                 # "Reload": the user gives the change up
        self.page.reload()
        self.page.wait_for_selector(FIELD)
        self.assertEqual((float(self.page.input_value(FIELD)), self.header()), (self.start, "Saved"))
        self.assertEqual(self.disk(), self.start)

    # ------------------------------------------------------------------ another project
    def test_switch_waits_for_a_running_save(self):
        self.gate.clear()
        self.edit(2.5)
        self.until(lambda: self.started == 1, "the save did not start")
        other = self.open_other()
        self.page.wait_for_timeout(400)
        self.kept(2.5)
        self.gate.set()
        self.opened(other)
        self.assertEqual((self.disk(), self.header(), self.written), (2.5, "Saved", [(self.first, 2.5)]))

    def test_switch_right_after_an_edit_saves_first(self):
        self.edit(2.5)
        self.opened(self.open_other())
        self.assertEqual(self.disk(), 2.5)

    def test_edit_while_the_other_project_is_loading(self):
        other = next(p for p in self.projects() if p != self.first)
        held = []
        self.page.route(f"**/api/projects/{other}", held.append)
        self.page.evaluate("p => { openProject(p); }", other)
        self.until(lambda: held, "the project was not requested")
        self.edit(2.5)
        held[0].continue_()
        self.opened(other)
        self.assertEqual((self.disk(), self.header()), (2.5, "Saved"))

    def test_switch_during_a_save_that_then_fails(self):
        self.gate.clear()
        self.failing = True
        self.edit(2.5)
        self.until(lambda: self.started == 1, "the save did not start")
        self.open_other()
        self.gate.set()
        self.asked()
        self.page.keyboard.press("Escape")                 # the same as "Keep editing"
        self.page.wait_for_selector("#unsaved", state="detached")
        self.kept(2.5)

    def test_switch_after_a_failed_save_keep_editing(self):
        self.failed_edit(2.5)
        self.open_other()
        self.asked()
        self.page.click("#unsavedstay")
        self.page.wait_for_timeout(300)
        self.kept(2.5)
        self.assertTrue(self.header().startswith("Not saved"))
        self.assertEqual(self.disk(), self.start)

    def test_switch_after_a_failed_save_retry(self):
        self.failed_edit(2.5)
        other = self.open_other()
        self.asked()
        n = self.started
        self.page.click("#unsavedretry")                   # fails again: asked again
        self.until(lambda: self.started > n, "no second attempt")
        self.asked()
        self.failing = False
        self.page.click("#unsavedretry")
        self.opened(other)
        self.assertEqual((self.disk(), self.header()), (2.5, "Saved"))

    def test_switch_after_a_failed_save_discard(self):
        self.failed_edit(2.5)
        other = self.open_other()
        self.asked()
        before = (self.root / "projects" / f"{self.first}.json").read_bytes()
        self.page.click("#unsaveddiscard")
        self.opened(other)
        self.failing = False
        self.page.wait_for_timeout(900)                    # no late save of the discarded state, into either project
        self.assertEqual((self.root / "projects" / f"{self.first}.json").read_bytes(), before)
        self.assertEqual((self.written, self.header()), ([], "Saved"))

    def test_create_with_unsaved_edits(self):
        self.edit(2.5)
        self.home()
        self.page.fill("#newname", "Second")
        self.page.click("#create")
        self.opened("second")
        self.assertEqual(self.disk(), 2.5)

    def create_file(self):
        f = self.root / "import.json"
        f.write_text(json.dumps(self.app.ws.load(self.first) | {"name": "From a file"}), encoding="utf-8")
        return f

    def test_import_with_unsaved_edits(self):
        f = self.create_file()
        self.edit(2.5)
        self.home()
        self.page.set_input_files("#importfile", f)
        self.opened("from-a-file")
        self.assertEqual((self.disk(), self.disk("from-a-file")), (2.5, self.start))

    def test_create_import_and_duplicate_after_a_failed_save(self):
        f = self.create_file()
        self.failed_edit(2.5)
        self.home()
        open_row = self.page.locator(f"#projects tr[data-id='{self.first}']")
        for act in (lambda: self.page.click("#create"), lambda: self.page.set_input_files("#importfile", f),
                    lambda: open_row.get_by_role("button", name="Duplicate").click()):
            act()
            self.asked()
            self.page.click("#unsavedstay")
            self.page.wait_for_selector("#unsaved", state="detached")
            self.kept(2.5)
            self.assertEqual(len(self.projects()), self.count)       # nothing was created
        self.page.set_input_files("#importfile", f)
        self.asked()
        self.failing = False
        self.page.click("#unsaveddiscard")
        self.opened("from-a-file")
        self.assertEqual(self.disk(), self.start)

    def test_failed_creation_after_discard_keeps_the_edits(self):
        self.failed_edit(2.5)
        self.home()
        self.page.click("#create")
        self.asked()
        self.page.click("#unsaveddiscard")                 # the server refuses the new project too
        self.until(lambda: REASON in self.page.inner_text("#toast"), "the refusal is not shown")
        self.kept(2.5)

    # ------------------------------------------------------------------ explicit discard, reports, export
    def test_explicit_discard(self):
        self.failed_edit(2.5)
        self.answer = False
        self.page.click("#savediscard")
        self.kept(2.5)
        self.answer = True
        self.page.click("#savediscard")
        self.saved()
        self.page.wait_for_selector(FIELD)
        self.assertEqual((self.prompts, float(self.page.input_value(FIELD)), self.disk()), (["confirm"] * 2, self.start, self.start))
        self.failing = False
        self.edit(2.7)                                     # the project can be edited and saved as before
        self.saved()
        self.assertEqual(self.disk(), 2.7)

    def test_no_report_or_export_of_older_inputs(self):
        self.failed_edit(2.5)
        self.page.click("#nav a[href='#reports']")
        self.page.click("#make")
        self.page.wait_for_selector("text=Not created: the last changes are not saved")
        self.assertEqual(self.app.reports(self.first), [])
        self.home()
        link = self.page.locator(f"#projects tr[data-id='{self.first}'] a", has_text="Export")
        link.click()
        self.until(lambda: "Not exported" in self.page.inner_text("#toast"), "the export was not refused")
        self.failing = False
        with self.page.expect_download() as d:
            link.click()
        self.assertEqual(json.loads(Path(d.value.path()).read_text(encoding="utf-8"))["modules"]["beam"]["input_diameter_mm"], 2.5)

    def test_opening_does_not_change_project_files(self):
        folder = self.root / "projects"
        before = {f.name: f.read_bytes() for f in folder.glob("*.json")}
        for _ in range(3):
            self.opened(self.open_other())
        self.assertEqual({f.name: f.read_bytes() for f in folder.glob("*.json")}, before)
        self.assertEqual((self.started, self.prompts), (0, []))


class Chrome(Saving, unittest.TestCase):
    channel = "chrome"


class Edge(Saving, unittest.TestCase):
    channel = "msedge"


class Files(unittest.TestCase):
    def test_failed_write_keeps_the_last_valid_file(self):
        with tempfile.TemporaryDirectory() as t:
            ws = Workspace(Path(t))
            pid = ws.create("Kept")
            before = ws.path(pid).read_bytes()
            ws.path(pid).with_suffix(".tmp").mkdir()       # the new version cannot be written
            with self.assertRaises(OSError):
                ws.save(pid, ws.load(pid) | {"notes": "new"})
            self.assertEqual(ws.path(pid).read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
