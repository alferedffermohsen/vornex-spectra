import os
import shutil
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.test import SimpleTestCase
from playwright.sync_api import Page, sync_playwright

from core.website_audit import inspect_website, inspect_website_crawl


ROOT = "https://93.184.216.34/"
HTML = """<!doctype html><html lang="en"><head><title>SPECTRA local fixture</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="description" content="A synthetic public-site fixture.">
<link rel="canonical" href="https://93.184.216.34/"></head><body><main><h1>Local fixture</h1>
<p>Evidence from a synthetic public website, without external network access.</p>
<a href="/contact">Contact us</a><img src="/fixture.png" alt="Fixture"></main></body></html>"""


def browser_available():
    if os.getenv("SPECTRA_CHROMIUM_EXECUTABLE"):
        return Path(os.environ["SPECTRA_CHROMIUM_EXECUTABLE"]).is_file()
    if any(shutil.which(name) for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")):
        return True
    try:
        with sync_playwright() as playwright:
            return Path(playwright.chromium.executable_path).is_file()
    except Exception:
        return False


def fixture_navigation(original):
    def navigate(page, url, **kwargs):
        def serve(route):
            if route.request.url == ROOT:
                route.fulfill(status=200, content_type="text/html; charset=utf-8", body=HTML)
            else:
                route.fulfill(status=404, content_type="text/plain", body="")
        page.route("**/*", serve)
        return original(page, url, **kwargs)
    return navigate


@skipUnless(browser_available(), "Install Chromium or set SPECTRA_CHROMIUM_EXECUTABLE to run real-browser tests")
class WebsiteBrowserIntegrationTests(SimpleTestCase):
    def test_real_browser_executes_dom_and_mobile_scripts_and_preserves_screenshots(self):
        with patch.object(Page, "goto", new=fixture_navigation(Page.goto)):
            inspection = inspect_website(ROOT, capture_screenshots=True)
        result = inspection["result"]
        page = result["page_data"]
        self.assertEqual(result["inspection_mode"], "browser")
        self.assertEqual(result["http_status"], 200)
        self.assertEqual(page["title"], "SPECTRA local fixture")
        self.assertEqual(page["h1_count"], 1)
        self.assertEqual(page["content_summary"]["headings"], ["Local fixture"])
        self.assertEqual(page["content_summary"]["calls_to_action"], ["Contact us"])
        self.assertEqual(page["mobile_layout"]["viewport_width"], 390)
        self.assertIn("keyboard_focus", page)
        self.assertTrue(inspection["screenshot"].startswith(b"\xff\xd8\xff"))
        self.assertTrue(inspection["mobile_screenshot"].startswith(b"\xff\xd8\xff"))

    @patch("core.website_audit._discover_sitemap_urls", return_value={"documents": [], "candidates": [], "errors": []})
    @patch("core.website_audit._load_robots_policy", return_value={"state": "missing", "status": 404, "rules": [], "sitemaps": []})
    def test_crawl_uses_real_dom_evidence_without_requesting_an_external_site(self, robots, sitemap):
        with patch.object(Page, "goto", new=fixture_navigation(Page.goto)):
            inspection = inspect_website_crawl(ROOT, max_pages=2)
        result = inspection["result"]
        self.assertEqual(result["crawl"]["pages_inspected"], 1)
        self.assertEqual(result["crawl"]["pages_failed"], 1)
        self.assertEqual(result["crawl"]["broken_links"][0]["http_status"], 404)
        self.assertEqual(result["page_summaries"][0]["title"], "SPECTRA local fixture")
        self.assertEqual(result["page_data"]["content_summary"]["headings"], ["Local fixture"])
