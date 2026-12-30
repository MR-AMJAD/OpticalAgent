"""Page Practical alignment in Chrome and Edge: PASS, FAIL and INCONCLUSIVE.  Skipped without the optional package playwright."""
import re
import tempfile
import threading
import unittest

from opticalagent.gui.server import serve

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None


class States:
    channel = ""

    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            raise unittest.SkipTest("playwright is not installed")
        cls.play = sync_playwright().start()
        cls.addClassCleanup(cls.play.stop)
        try:
            cls.browser = cls.play.chromium.launch(channel=cls.channel)
        except Error:
            raise unittest.SkipTest(f"{cls.channel} is not installed") from None
        cls.addClassCleanup(cls.browser.close)
        cls.dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.dir.cleanup)
        httpd, _, url = serve(0, cls.dir.name)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        cls.addClassCleanup(httpd.server_close)
        cls.addClassCleanup(httpd.shutdown)
        cls.page, cls.errors = cls.browser.new_page(), []
        cls.page.on("pageerror", lambda e: cls.errors.append(str(e)))
        cls.page.goto(url + "#alignment")
        cls.page.wait_for_selector("#alstates td", timeout=60000)

    def test_required_accuracy(self):
        rows = [r.inner_text() for r in self.page.locator("#alrequired tbody tr").all()]
        self.assertEqual(len(rows), 8)
        for part, state in (("70 \u00b5m", "PASS"), ("80 \u00b5m", "INCONCLUSIVE"), ("120 \u00b5m", "FAIL")):
            row = next(r for r in rows if part in r)
            self.assertEqual(re.findall("PASS|FAIL|INCONCLUSIVE", row), [state])
        self.assertIn("94.59 % to 95.77 %", next(r for r in rows if "80 \u00b5m" in r))
        text = self.page.inner_text("#alcoarsest")
        self.assertIn("70 \u00b5m is the coarsest tested adjuster resolution demonstrated to meet the target", text)
        self.assertIn("not a physical validation", text)

    def test_conditions(self):
        states = [t.get_attribute("data-state") for t in self.page.locator("#alverified [data-state]").all()]
        self.assertEqual(states, ["FAIL", "FAIL", "FAIL", "PASS", "PASS"])

    def test_note_of_every_curve(self):
        want = {"lateral_grade": "PASS up to 70 \u00b5m; INCONCLUSIVE at 80 \u00b5m; FAIL from 100 \u00b5m", "lateral_accuracy": "PASS up to 110 \u00b5m; FAIL from 120 \u00b5m",
                "lateral_lock_shift": "PASS up to 40 \u00b5m; INCONCLUSIVE at 50 \u00b5m; FAIL from 75 \u00b5m", "lateral_backlash": "PASS up to 500 \u00b5m, the largest simulated"}
        for k, t in want.items():
            self.page.select_option("#alcurve", k)
            self.assertIn(t, self.page.inner_text("#alaccuracy"))

    def test_own_hardware(self):
        for grade, state in (("10", "PASS"), ("70", "INCONCLUSIVE"), ("300", "FAIL")):
            self.page.click(f"[data-grade='{grade}']")
            self.page.select_option("#alsamples", "250")
            self.page.wait_for_timeout(300)
            self.page.click("#alrun")
            tag = self.page.wait_for_selector("#aldecision", timeout=120000)
            self.assertEqual(tag.get_attribute("data-state"), state, grade)
            self.assertIn(state, tag.inner_text())
        self.assertEqual(self.errors, [])


class Chrome(States, unittest.TestCase):
    channel = "chrome"


class Edge(States, unittest.TestCase):
    channel = "msedge"


if __name__ == "__main__":
    unittest.main()
