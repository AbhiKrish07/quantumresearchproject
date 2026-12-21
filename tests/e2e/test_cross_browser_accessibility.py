"""Cross-engine smoke tests; require a separately running local QRA server.

Run with `python -m unittest tests.e2e.test_cross_browser_accessibility -v`.
Install Playwright browser binaries separately; unavailable engines are skipped,
never silently counted as passed.
"""
import os
import unittest
from tests.e2e.session import onboard_test_user
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, Error as PlaywrightError


class CrossBrowserAccessibility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = os.environ.get("QRA_E2E_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
        try:
            urlopen(cls.base + "/api/health", timeout=2).close()
        except Exception as exc:
            raise unittest.SkipTest(f"Start the app at {cls.base} first: {exc}")

    def _exercise(self, engine_name):
        with sync_playwright() as p:
            engine = getattr(p, engine_name)
            try:
                browser = engine.launch(headless=True)
            except PlaywrightError as exc:
                self.skipTest(f"{engine_name} browser binary is unavailable: {exc}")
            try:
                page = browser.new_page(viewport={"width": 390, "height": 844})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                onboard_test_user(page, self.base)
                page.goto(self.base + "/app", wait_until="domcontentloaded")
                page.locator("#q-home").wait_for()
                toggle = page.locator("#sidebar-toggle")
                self.assertEqual(toggle.get_attribute("aria-label"), "Show sidebar")
                toggle.focus()
                toggle.press("Enter")
                self.assertEqual(toggle.get_attribute("aria-label"), "Hide sidebar")
                self.assertEqual(toggle.get_attribute("aria-expanded"), "true")
                toggle.press("Enter")
                theme = page.locator("#theme-toggle")
                theme.click()
                self.assertEqual(theme.get_attribute("aria-pressed"), "true")
                self.assertEqual(page.locator("html").get_attribute("data-theme"), "dark")
                for width in (390, 768, 1280):
                    page.set_viewport_size({"width": width, "height": 844})
                    page.wait_for_timeout(50)
                    metrics = page.evaluate("({viewport:innerWidth, page:document.documentElement.scrollWidth})")
                    self.assertLessEqual(metrics["page"], metrics["viewport"] + 2, f"horizontal overflow at {width}px: {metrics}")
                self.assertFalse(errors, "; ".join(errors))
            finally:
                browser.close()

    def test_chromium(self): self._exercise("chromium")
    def test_firefox(self): self._exercise("firefox")
    def test_webkit(self): self._exercise("webkit")


if __name__ == "__main__":
    unittest.main()
