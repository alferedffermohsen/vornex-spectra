import ast
import inspect as python_inspect
import json
import os
import re
import tempfile
import textwrap
from datetime import datetime, timezone as dt_timezone
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from playwright.sync_api import Error as PlaywrightError
from core.models import WebsiteAudit
from core.website_audit import (
    WebsiteAuditError, build_findings, inspect_website, inspect_website_crawl, validate_target_url,
    _load_robots_policy, _robots_allows, _parse_sitemap_document, _discover_sitemap_urls, _parse_robots_rules,
    inspect_keyboard_focus, _crawl_page_priority, _detect_access_challenge,
)


class WebsiteTargetValidationTests(TestCase):
    def test_blocks_local_and_private_targets(self):
        for url in (
            "http://localhost/", "http://127.0.0.1/", "http://10.0.0.5/",
            "http://192.168.1.1/", "http://169.254.169.254/",
            "http://service.internal/",
        ):
            with self.subTest(url=url), self.assertRaises(WebsiteAuditError):
                validate_target_url(url)

    def test_rejects_non_http_credentials_and_nonstandard_ports(self):
        for url in (
            "ftp://example.com/", "https://user:pass@example.com/",
            "https://example.com:8443/", "http://example.com:443/",
        ):
            with self.subTest(url=url), self.assertRaises(WebsiteAuditError):
                validate_target_url(url)

    def test_rejects_sensitive_query_parameters(self):
        with self.assertRaises(WebsiteAuditError) as error:
            validate_target_url("https://example.com/?access_token=secret")
        self.assertEqual(error.exception.code, "sensitive_query_not_allowed")

    @patch("core.website_audit.socket.getaddrinfo")
    def test_resolves_and_pins_a_public_ipv4_address(self, getaddrinfo):
        getaddrinfo.return_value = [(2, 1, 6, "", ("93.184.216.34", 0))]
        target = validate_target_url("https://Example.com/path?q=1#section")
        self.assertEqual(target["host"], "example.com")
        self.assertEqual(target["ip"], "93.184.216.34")
        self.assertEqual(target["url"], "https://example.com/path?q=1")

    @patch("core.website_audit.socket.getaddrinfo")
    def test_rejects_mixed_public_and_private_dns_answers(self, getaddrinfo):
        getaddrinfo.return_value = [
            (2, 1, 6, "", ("93.184.216.34", 0)),
            (2, 1, 6, "", ("127.0.0.1", 0)),
        ]
        with self.assertRaises(WebsiteAuditError) as error:
            validate_target_url("https://example.com/")
        self.assertEqual(error.exception.code, "target_not_public")

    def test_deterministic_findings_include_evidence_provenance(self):
        observed = datetime(2026, 12, 13, tzinfo=dt_timezone.utc)
        findings = build_findings(
            "https://example.com/", {"title": "", "description": "", "h1_count": 0,
            "lang": "", "viewport": "", "images_missing_alt": 2, "images_total": 3,
            "buttons_missing_name": 1}, 200, {}, observed,
        )
        self.assertGreaterEqual(len(findings), 7)
        self.assertTrue(all(item["state"] == "observed" for item in findings))
        self.assertTrue(all(item["evidence"]["source_url"] == "https://example.com/" for item in findings))
        self.assertTrue(all(item["evidence"]["observed_at"] == observed.isoformat() for item in findings))


    def test_access_challenge_detection_uses_status_headers_and_interstitial_signals(self):
        cloudflare = _detect_access_challenge(
            200, {"cf-mitigated": "challenge"}, "Just a moment...", "Performing security verification"
        )
        self.assertTrue(cloudflare["detected"])
        self.assertEqual(cloudflare["kind"], "security_challenge")
        self.assertEqual(cloudflare["provider"], "cloudflare")

        forbidden = _detect_access_challenge(403, {}, "Access denied", "Request blocked")
        self.assertTrue(forbidden["detected"])
        self.assertEqual(forbidden["kind"], "access_denied")

        ordinary = _detect_access_challenge(200, {}, "Example", "Normal website content")
        self.assertFalse(ordinary["detected"])

    @patch("core.website_audit.sync_playwright")
    def test_inspection_short_circuits_cloudflare_challenge_before_dom_analysis(self, playwright_factory):
        class Response:
            status = 403
            headers = {"server": "cloudflare", "cf-mitigated": "challenge"}

        class Body:
            def inner_text(self, timeout=None):
                return "Performing security verification"

        class Page:
            url = "https://93.184.216.34/"

            def route(self, *args, **kwargs):
                pass

            def goto(self, *args, **kwargs):
                return Response()

            def wait_for_timeout(self, *args, **kwargs):
                pass

            def title(self):
                return "Just a moment..."

            def locator(self, selector):
                return Body()

        class Context:
            def new_page(self):
                return Page()

            def close(self):
                pass

        class Browser:
            def new_context(self, **kwargs):
                return Context()

            def close(self):
                pass

        class Chromium:
            def launch(self, **kwargs):
                return Browser()

        class Playwright:
            chromium = Chromium()

        class Manager:
            def __enter__(self):
                return Playwright()

            def __exit__(self, *args):
                pass

        playwright_factory.return_value = Manager()
        from core.website_audit import inspect_website
        inspected = inspect_website("https://93.184.216.34/", capture_screenshots=False)
        result = inspected["result"]
        self.assertEqual(result["http_status"], 403)
        self.assertTrue(result["page_data"]["access_state"]["detected"])
        self.assertEqual([item["category"] for item in result["findings"]], ["availability"])
        self.assertIsNone(inspected["screenshot"])
        self.assertIsNone(inspected["mobile_screenshot"])

    def test_blocked_page_produces_only_one_availability_finding(self):
        observed = datetime(2026, 12, 13, tzinfo=dt_timezone.utc)
        data = {
            "title": "",
            "description": "",
            "access_state": {
                "detected": True,
                "kind": "security_challenge",
                "provider": "cloudflare",
                "http_status": 200,
                "signals": ["just a moment"],
            },
        }
        findings = build_findings("https://example.com/", data, 200, {}, observed)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["category"], "availability")
        self.assertNotIn("seo", {item["category"] for item in findings})

    def test_deeper_seo_accessibility_and_performance_findings_are_evidence_backed(self):
        observed = datetime(2026, 12, 13, tzinfo=dt_timezone.utc)
        data = {
            "title": "Example", "description": "Description", "canonical": "https://example.com/",
            "lang": "en", "viewport": "width=device-width", "h1_count": 1,
            "images_missing_alt": 0, "images_total": 2, "buttons_missing_name": 0,
            "og_title": "", "og_description": "", "robots_noindex": True,
            "robots_directives": "noindex, nofollow", "headings_skipped_levels": 1,
            "main_landmark_count": 0, "links_missing_name": 2,
            "contrast_sample_count": 10, "contrast_low_count": 4,
            "jsonld_invalid_count": 1,
        }
        findings = build_findings("https://example.com/", data, 200, {}, observed)
        titles = {item["title"] for item in findings}
        self.assertIn("عنوان Open Graph صفحه تعریف نشده", titles)
        self.assertIn("صفحه دارای دستور noindex است", titles)
        self.assertIn("در سلسله‌مراتب تیترها یک یا چند سطح رد شده است", titles)
        self.assertIn("نشانگر محتوای اصلی صفحه وجود ندارد", titles)
        self.assertIn("پیوندهای بدون نام دسترس‌پذیر شناسایی شدند", titles)
        self.assertIn("احتمال کنتراست پایین در بخشی از متن‌ها", titles)
        self.assertIn("ساختار JSON-LD نامعتبر شناسایی شد", titles)
        for finding in findings:
            self.assertEqual(finding["state"], "observed")
            self.assertEqual(finding["evidence"]["source_url"], "https://example.com/")
            self.assertEqual(finding["evidence"]["observed_at"], observed.isoformat())

    def test_accessibility_and_mobile_findings_include_affected_element_evidence(self):
        observed = datetime(2026, 12, 15, tzinfo=dt_timezone.utc)
        data = {
            "title": "Example", "description": "Description", "lang": "en",
            "viewport": "width=device-width", "h1_count": 1,
            "images_missing_alt": 0, "images_total": 1, "buttons_missing_name": 0,
            "links_missing_name": 2,
            "links_missing_name_items": [
                {"selector": "a.icon-link", "href": "https://example.com/account", "text": ""},
                {"selector": "a#search", "href": "https://example.com/search", "aria_label": ""},
            ],
            "mobile_layout": {
                "viewport_width": 390, "small_tap_target_count": 5,
                "small_tap_targets": [
                    {"tag": "a", "selector": "a.icon-link", "text": "Account",
                     "href": "https://example.com/account", "width": 24, "height": 24}
                ],
            },
        }
        findings = build_findings("https://example.com/", data, 200, {}, observed)
        unnamed = next(item for item in findings if item["title"] == "پیوندهای بدون نام دسترس‌پذیر شناسایی شدند")
        self.assertEqual(unnamed["evidence"]["details"]["total_affected"], 2)
        self.assertEqual(unnamed["evidence"]["details"]["affected_elements"][0]["selector"], "a.icon-link")
        mobile = next(item for item in findings if item["title"] == "Several mobile controls have small touch targets")
        self.assertEqual(mobile["evidence"]["details"]["viewport_width"], 390)
        self.assertEqual(mobile["evidence"]["details"]["affected_elements"][0]["width"], 24)

    def test_noindex_and_contrast_findings_require_actual_signals(self):
        observed = datetime(2026, 12, 13, tzinfo=dt_timezone.utc)
        data = {
            "title": "Example", "description": "Description", "canonical": "https://example.com/",
            "lang": "en", "viewport": "width=device-width", "h1_count": 1,
            "images_missing_alt": 0, "images_total": 2, "buttons_missing_name": 0,
            "og_title": "Example", "og_description": "Description",
            "robots_noindex": False, "headings_skipped_levels": 0, "main_landmark_count": 1,
            "links_missing_name": 0, "contrast_sample_count": 4, "contrast_low_count": 4,
            "jsonld_invalid_count": 0,
        }
        findings = build_findings("https://example.com/", data, 200, {}, observed)
        titles = {item["title"] for item in findings}
        self.assertNotIn("صفحه دارای دستور noindex است", titles)
        self.assertNotIn("احتمال کنتراست پایین در بخشی از متن‌ها", titles)



class WebsiteCrawlTests(TestCase):
    @patch("core.website_audit._discover_sitemap_urls", return_value={"documents": [], "candidates": [], "errors": []})
    @patch("core.website_audit._load_robots_policy", return_value={"state": "missing", "status": 404, "parser": None, "sitemaps": []})
    @patch("core.website_audit.inspect_website")
    def test_crawl_stays_on_target_host_and_records_broken_internal_pages(self, inspect, robots, sitemap):
        root = "https://93.184.216.34/"
        about = "https://93.184.216.34/about"
        broken = "https://93.184.216.34/missing"
        external = "https://example.org/outside"
        def page(url, links, status=200, title="Page"):
            return {
                "result": {
                    "submitted_url": url, "final_url": url, "http_status": status,
                    "title": title, "observed_at": datetime(2026, 12, 13, tzinfo=dt_timezone.utc).isoformat(),
                    "page_data": {"link_urls": links}, "findings": [], "scope": "test",
                },
                "screenshot": b"root-image",
            }
        inspect.side_effect = [
            page(root, [about, broken, external]),
            page(about, [root], title="About"),
            page(broken, [], status=404, title="Missing"),
        ]
        progress = []
        result = inspect_website_crawl(root, max_pages=5, progress_callback=progress.append)["result"]
        self.assertEqual(result["crawl"]["pages_inspected"], 2)
        self.assertEqual(result["crawl"]["pages_failed"], 1)
        self.assertEqual(result["crawl"]["internal_links_discovered"], 3)
        self.assertEqual(len(result["crawl"]["broken_links"]), 1)
        self.assertEqual(result["crawl"]["broken_links"][0]["url"], broken)
        self.assertEqual(result["crawl"]["broken_links"][0]["source_page"], root)
        self.assertEqual(inspect.call_count, 3)
        self.assertTrue(all("example.org" not in call.args[0] for call in inspect.call_args_list))
        stages = {item["stage"] for item in progress}
        self.assertTrue({"preparing", "robots", "discovery", "crawling", "consolidating"}.issubset(stages))
        self.assertEqual(progress[-1]["percent"], 82)
        self.assertEqual(progress[-1]["pages_completed"], 2)

    @patch("core.website_audit._discover_sitemap_urls", return_value={"documents": [], "candidates": [], "errors": []})
    @patch("core.website_audit._load_robots_policy", return_value={"state": "missing", "status": 404, "parser": None, "sitemaps": []})
    @patch("core.website_audit.inspect_website")
    def test_blocked_root_is_reported_as_failed_without_fake_content_or_broken_link(self, inspect, robots, sitemap):
        root = "https://93.184.216.34/"
        inspect.return_value = {
            "result": {
                "submitted_url": root,
                "final_url": root,
                "http_status": 403,
                "title": "",
                "page_data": {
                    "title": "",
                    "access_state": {
                        "detected": True,
                        "kind": "security_challenge",
                        "provider": "cloudflare",
                        "http_status": 403,
                        "signals": ["just a moment"],
                    },
                    "content_summary": {"headings": [], "paragraphs": [], "calls_to_action": [], "navigation_labels": []},
                    "link_urls": [],
                },
                "findings": [{
                    "category": "availability",
                    "title": "Security challenge",
                    "evidence": {"source_url": root},
                }],
            },
            "screenshot": None,
            "mobile_screenshot": None,
        }
        result = inspect_website_crawl(root, max_pages=5)["result"]
        self.assertEqual(result["crawl"]["pages_inspected"], 0)
        self.assertEqual(result["crawl"]["pages_failed"], 1)
        self.assertEqual(result["crawl"]["pages"][0]["status"], "failed")
        self.assertEqual(result["crawl"]["broken_links"], [])
        self.assertEqual(result["page_summaries"], [])
        self.assertEqual([item["category"] for item in result["findings"]], ["availability"])

    def test_crawl_prioritizes_commercial_pages(self):
        self.assertLess(_crawl_page_priority("https://example.com/contact"), _crawl_page_priority("https://example.com/blog"))
        self.assertLess(_crawl_page_priority("https://example.com/services/web-design"), _crawl_page_priority("https://example.com/random"))

    @patch("core.website_audit._discover_sitemap_urls")
    @patch("core.website_audit._load_robots_policy", return_value={"state": "missing", "status": 404, "parser": None, "sitemaps": []})
    @patch("core.website_audit.inspect_website")
    def test_crawl_reports_page_budget_truncation_and_inspects_homepage_first(self, inspect, robots, sitemap):
        root = "https://93.184.216.34/"
        contact = "https://93.184.216.34/contact"
        about = "https://93.184.216.34/about"
        sitemap.return_value = {
            "documents": [], "errors": [],
            "candidates": [
                {"url": contact, "from_sitemap": "https://93.184.216.34/sitemap.xml"},
                {"url": about, "from_sitemap": "https://93.184.216.34/sitemap.xml"},
            ],
        }
        def page(url):
            return {"result": {
                "submitted_url": url, "final_url": url, "http_status": 200, "title": url.rsplit("/", 1)[-1] or "Home",
                "observed_at": datetime(2026, 12, 15, tzinfo=dt_timezone.utc).isoformat(),
                "page_data": {"link_urls": []}, "findings": [], "scope": "test",
            }, "screenshot": None, "mobile_screenshot": None}
        inspect.side_effect = [page(root), page(contact)]
        result = inspect_website_crawl(root, max_pages=2)["result"]
        self.assertEqual(inspect.call_args_list[0].args[0], root)
        self.assertEqual(result["crawl"]["pages_inspected"], 2)
        self.assertTrue(result["crawl"]["crawl_limit_reached"])

    def test_crawl_rejects_page_limits_outside_safe_budget(self):
        for limit in (1, 5001, "many"):
            with self.subTest(limit=limit), self.assertRaises(WebsiteAuditError):
                inspect_website_crawl("https://93.184.216.34/", max_pages=limit)


@override_settings(DEBUG=True)
class WebsiteAuditAPITests(TestCase):
    def test_audit_history_is_owner_scoped(self):
        own = WebsiteAudit.objects.create(
            owner=None, submitted_url="https://example.com/own",
            status=WebsiteAudit.Status.COMPLETED, result={"findings": []},
        )
        other_owner = get_user_model().objects.create_user(username="audit-history-other", password="unused")
        WebsiteAudit.objects.create(
            owner=other_owner, submitted_url="https://private.example/",
            status=WebsiteAudit.Status.COMPLETED, result={"findings": []},
        )
        response = self.client.get("/api/audits/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.json()["items"]], [str(own.id)])

    def test_bulk_deletion_is_owner_scoped_and_returns_deleted_ids(self):
        owner = get_user_model().objects.create_user(username="audit-delete-owner", password="unused")
        other = get_user_model().objects.create_user(username="audit-delete-other", password="unused")
        own = WebsiteAudit.objects.create(owner=owner, submitted_url="https://example.com/own", status=WebsiteAudit.Status.FAILED)
        foreign = WebsiteAudit.objects.create(owner=other, submitted_url="https://example.com/foreign", status=WebsiteAudit.Status.FAILED)
        self.client.force_login(owner)
        response = self.client.delete("/api/audits/", data=json.dumps({"ids": [str(own.id), str(foreign.id), str(own.id)]}), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"deleted": 1, "deleted_ids": [str(own.id)]})
        self.assertFalse(WebsiteAudit.objects.filter(id=own.id).exists())
        self.assertTrue(WebsiteAudit.objects.filter(id=foreign.id).exists())
        self.assertEqual(self.client.get("/api/audits/").json()["total"], 0)

    def test_bulk_delete_rejects_malformed_ids_without_deleting_reports(self):
        own = WebsiteAudit.objects.create(owner=None, submitted_url="https://example.com/own")
        response = self.client.delete("/api/audits/", data=json.dumps({"ids": [str(own.id), "invalid"]}), content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_audit_ids")
        self.assertTrue(WebsiteAudit.objects.filter(id=own.id).exists())

    def test_bulk_delete_all_removes_failed_and_running_reports_only_for_owner(self):
        owner = get_user_model().objects.create_user(username="audit-delete-all", password="unused")
        other = get_user_model().objects.create_user(username="audit-delete-all-other", password="unused")
        for status in (WebsiteAudit.Status.FAILED, WebsiteAudit.Status.RUNNING, WebsiteAudit.Status.COMPLETED):
            WebsiteAudit.objects.create(owner=owner, submitted_url="https://example.com/" + status, status=status)
        foreign = WebsiteAudit.objects.create(owner=other, submitted_url="https://example.com/foreign")
        self.client.force_login(owner)
        response = self.client.delete("/api/audits/", data=json.dumps({"all": True}), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["deleted"], 3)
        self.assertEqual(self.client.get("/api/audits/").json()["items"], [])
        self.assertTrue(WebsiteAudit.objects.filter(id=foreign.id).exists())

    def test_screenshot_storage_error_does_not_prevent_deletion(self):
        audit = WebsiteAudit.objects.create(owner=None, submitted_url="https://example.com/", screenshot="website_audits/missing.jpg", mobile_screenshot="website_audits/mobile/missing.jpg")
        with patch("django.core.files.storage.FileSystemStorage.delete", side_effect=OSError("storage unavailable")):
            response = self.client.delete(f"/api/audits/{audit.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["deleted_ids"], [str(audit.id)])
        self.assertFalse(WebsiteAudit.objects.filter(id=audit.id).exists())

    @patch("core.website_views._BROWSER_AUDIT_SLOTS")
    @patch("core.website_views.inspect_website_crawl")
    def test_deleted_running_audit_is_not_recreated_by_worker(self, inspect, _slots):
        from core.website_views import _run_website_audit
        audit = WebsiteAudit.objects.create(owner=None, submitted_url="https://example.com/", status=WebsiteAudit.Status.RUNNING)
        def inspection(*args, **kwargs):
            WebsiteAudit.objects.filter(id=audit.id).delete()
            return {"result": {"title": "Late result", "findings": []}, "screenshot": b"late screenshot"}
        inspect.side_effect = inspection
        _run_website_audit(str(audit.id), audit.submitted_url, 2)
        self.assertFalse(WebsiteAudit.objects.filter(id=audit.id).exists())

    @override_settings(MEDIA_ROOT=tempfile.gettempdir())
    @patch("core.website_views.inspect_website")
    def test_audit_persists_result_screenshot_and_findings(self, inspect):
        observed = datetime(2026, 12, 13, tzinfo=dt_timezone.utc).isoformat()
        inspect.return_value = {
            "result": {
                "submitted_url": "https://93.184.216.34/", "final_url": "https://93.184.216.34/",
                "http_status": 200, "title": "Example", "description": "Public example",
                "observed_at": observed, "page_data": {"title": "Example"},
                "response_headers": {}, "request_count": 5,
                "findings": [{
                    "category": "seo", "severity": "low", "state": "observed",
                    "title": "Example finding", "description": "A test observation.",
                    "business_impact": "Test impact.", "recommendation": "Test recommendation.",
                    "confidence": 0.98,
                }],
                "scope": "single public page; passive inspection only",
            },
            "screenshot": bytes.fromhex("ffd8ff") + b"test-image-bytes",
        }
        response = self.client.post("/api/audits/", data=json.dumps({
            "url": "https://93.184.216.34/",
        }), content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        audit = WebsiteAudit.objects.get()
        self.assertEqual(audit.status, WebsiteAudit.Status.COMPLETED)
        self.assertTrue(audit.screenshot)
        self.assertEqual(audit.result["findings"][0]["title"], "Example finding")
        self.assertNotIn("prospect_id", response.json())
        screenshot_path = audit.screenshot.path
        screenshot_response = self.client.get(f"/api/audits/{audit.id}/screenshot/")
        self.assertEqual(screenshot_response.status_code, 200)
        self.assertEqual(screenshot_response["Content-Type"], "image/jpeg")
        screenshot_response.close()
        delete_response = self.client.delete(f"/api/audits/{audit.id}/")
        self.assertEqual(delete_response.status_code, 200)
        self.assertEqual(delete_response.json()["deleted_ids"], [str(audit.id)])
        self.assertFalse(WebsiteAudit.objects.filter(id=audit.id).exists())
        self.assertFalse(os.path.exists(screenshot_path))

    @patch(
        "core.website_views._start_audit_worker",
        side_effect=lambda audit_id, url, max_pages: __import__(
            "core.website_views", fromlist=["_run_website_audit"]
        )._run_website_audit(audit_id, url, max_pages),
    )
    @patch("core.website_views.inspect_website_crawl")
    def test_crawl_api_persists_aggregate_and_evidence(self, inspect, start_worker):
        observed = datetime(2026, 12, 13, tzinfo=dt_timezone.utc).isoformat()
        inspect.return_value = {
            "result": {
                "submitted_url": "https://93.184.216.34/", "final_url": "https://93.184.216.34/",
                "http_status": 200, "title": "Crawl root", "observed_at": observed,
                "scope": "same-host crawl; 2 pages inspected",
                "crawl": {"pages_inspected": 2, "pages_failed": 0, "broken_links": [], "pages": []},
                "findings": [],
            },
            "screenshot": b"crawl-image",
        }
        response = self.client.post("/api/audits/crawl/", data=json.dumps({
            "url": "https://93.184.216.34/", "max_pages": 4,
        }), content_type="application/json")
        self.assertEqual(response.status_code, 202, response.content)
        audit = WebsiteAudit.objects.get()
        self.assertEqual(audit.status, WebsiteAudit.Status.COMPLETED)
        self.assertEqual(audit.progress["percent"], 86)
        self.assertEqual(audit.result["crawl"]["pages_inspected"], 2)
        self.assertEqual(audit.result["crawl"]["pages_inspected"], 2)
        self.assertNotIn("prospect_id", response.json())

    @patch("core.website_views._start_audit_worker", side_effect=lambda audit_id, url, max_pages: __import__("core.website_views", fromlist=["_run_website_audit"])._run_website_audit(audit_id, url, max_pages))
    @patch("core.website_views.inspect_website_crawl", side_effect=RuntimeError("internal fixture failure"))
    def test_crawl_worker_persists_the_internal_error_code(self, inspect, start_worker):
        response = self.client.post("/api/audits/crawl/", data=json.dumps({"url": "https://93.184.216.34/", "max_pages": 4}), content_type="application/json")
        self.assertEqual(response.status_code, 202)
        audit = WebsiteAudit.objects.get()
        self.assertEqual(audit.status, WebsiteAudit.Status.FAILED)
        self.assertEqual(audit.error_code, "crawl_failed")
        self.assertEqual(audit.progress["error_code"], "crawl_failed")

    @patch("core.website_views._start_audit_worker", side_effect=RuntimeError("worker fixture failure"))
    def test_worker_start_failure_preserves_a_retryable_code(self, start_worker):
        response = self.client.post("/api/audits/crawl/", data=json.dumps({"url": "https://93.184.216.34/", "max_pages": 4}), content_type="application/json")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "worker_start_failed")
        audit = WebsiteAudit.objects.get()
        self.assertEqual(audit.progress["error_code"], "worker_start_failed")

    @patch("core.website_views._BROWSER_AUDIT_SLOTS")
    def test_crawl_returns_retryable_429_when_browser_slot_is_busy(self, slots):
        slots.acquire.return_value = False
        response = self.client.post("/api/audits/crawl/", data=json.dumps({"url": "https://93.184.216.34/", "max_pages": 4}), content_type="application/json")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["error"], "audit_busy")
        self.assertEqual(response["Retry-After"], "15")
        self.assertEqual(WebsiteAudit.objects.count(), 0)
        slots.release.assert_not_called()

    @patch("core.website_views._BROWSER_AUDIT_SLOTS")
    def test_single_page_audit_returns_retryable_429_when_browser_slot_is_busy(self, slots):
        slots.acquire.return_value = False
        response = self.client.post("/api/audits/", data=json.dumps({"url": "https://93.184.216.34/"}), content_type="application/json")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["error"], "audit_busy")
        self.assertEqual(WebsiteAudit.objects.count(), 0)
        slots.release.assert_not_called()

    def test_crawl_api_rejects_page_limit_above_cap(self):
        response = self.client.post("/api/audits/crawl/", data=json.dumps({
            "url": "https://93.184.216.34/", "max_pages": 5001,
        }), content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(WebsiteAudit.objects.count(), 0)

    def test_private_target_is_rejected_before_audit_record_creation(self):
        response = self.client.post("/api/audits/", data=json.dumps({
            "url": "http://127.0.0.1/",
        }), content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(WebsiteAudit.objects.count(), 0)

    def test_removed_crm_routes_are_not_available(self):
        for path in ("/api/prospects/", "/api/strategy-memory/", "/api/analytics/outcomes/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)


class RobotsAndSitemapTests(TestCase):
    def setUp(self):
        self.target = {"url": "https://example.com/", "host": "example.com", "ip": "93.184.216.34", "scheme": "https"}

    @patch("core.website_audit._fetch_same_host_resource")
    def test_robots_allow_disallow_and_longest_matching_rule(self, fetch):
        fetch.return_value = {
            "status": 200, "body": b"User-agent: *\nDisallow: /private\nAllow: /private/public\nSitemap: https://example.com/sitemap.xml",
        }
        policy = _load_robots_policy(self.target)
        self.assertEqual(policy["state"], "loaded")
        self.assertFalse(_robots_allows(policy, "https://example.com/private/data"))
        self.assertTrue(_robots_allows(policy, "https://example.com/private/public/info"))
        self.assertTrue(_robots_allows(policy, "https://example.com/contact"))
        self.assertEqual(policy["sitemaps"], ["https://example.com/sitemap.xml"])

    @patch("core.website_audit._fetch_same_host_resource")
    def test_missing_robots_is_explicitly_permissive(self, fetch):
        fetch.return_value = {"status": 404, "body": b""}
        policy = _load_robots_policy(self.target)
        self.assertEqual(policy["state"], "missing")
        self.assertTrue(_robots_allows(policy, "https://example.com/anywhere"))

    @patch("core.website_audit._fetch_same_host_resource")
    def test_robots_server_error_and_redirect_fail_closed(self, fetch):
        fetch.return_value = {"status": 503, "body": b""}
        policy = _load_robots_policy(self.target)
        self.assertEqual(policy["state"], "unavailable_fail_closed")
        self.assertFalse(_robots_allows(policy, "https://example.com/"))
        fetch.return_value = {"status": 301, "body": b"", "redirect_blocked": True}
        policy = _load_robots_policy(self.target)
        self.assertFalse(_robots_allows(policy, "https://example.com/"))

    def test_sitemap_parser_supports_urlset_and_index_and_rejects_entities(self):
        kind, urls = _parse_sitemap_document(
            b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.com/a</loc></url></urlset>'
        )
        self.assertEqual(kind, "urlset")
        self.assertEqual(urls, ["https://example.com/a"])
        kind, urls = _parse_sitemap_document(
            b'<sitemapindex><sitemap><loc>https://example.com/child.xml</loc></sitemap></sitemapindex>'
        )
        self.assertEqual(kind, "sitemapindex")
        self.assertEqual(urls, ["https://example.com/child.xml"])
        with self.assertRaises(ValueError):
            _parse_sitemap_document(b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///c:/windows/win.ini">]><urlset>&e;</urlset>')

    @patch("core.website_audit._fetch_same_host_resource")
    def test_sitemap_index_is_bounded_and_urls_are_same_host_deduplicated(self, fetch):
        root_xml = b'<sitemapindex><sitemap><loc>https://example.com/child.xml</loc></sitemap><sitemap><loc>https://example.com/child.xml</loc></sitemap></sitemapindex>'
        child_xml = b'<urlset><url><loc>https://example.com/a#top</loc></url><url><loc>https://example.com/a</loc></url><url><loc>https://other.example/a</loc></url><url><loc>http://example.com/insecure</loc></url></urlset>'
        fetch.side_effect = [
            {"status": 200, "body": root_xml},
            {"status": 200, "body": child_xml},
        ]
        policy = {"state": "loaded", "status": 200, "parser": type("P", (), {"can_fetch": lambda self, agent, url: True})(), "sitemaps": ["https://example.com/index.xml"]}
        result = _discover_sitemap_urls(self.target, policy, max_documents=3, max_urls=10)
        self.assertEqual(result["documents"], ["https://example.com/index.xml", "https://example.com/child.xml"])
        self.assertEqual([x["url"] for x in result["candidates"]], ["https://example.com/a"])
        self.assertEqual(fetch.call_count, 2)


    @patch("core.website_audit._fetch_same_host_resource")
    def test_sitemap_rejects_cross_host_private_and_invalid_xml_resources(self, fetch):
        xml = b'<urlset><url><loc>https://example.com/good</loc></url><url><loc>https://other.example/away</loc></url><url><loc>http://127.0.0.1/admin</loc></url></urlset>'
        fetch.side_effect = [
            {"status": 200, "body": xml},
            {"status": 200, "body": b"<not-xml"},
        ]
        policy = {"state": "loaded", "status": 200, "parser": type("P", (), {"can_fetch": lambda self, agent, url: True})(), "sitemaps": ["https://example.com/sitemap.xml", "https://example.com/bad.xml"]}
        result = _discover_sitemap_urls(self.target, policy, max_documents=3, max_urls=10)
        self.assertEqual([x["url"] for x in result["candidates"]], ["https://example.com/good"])
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(fetch.call_count, 2)


    @patch("core.website_audit._fetch_same_host_resource")
    def test_sitemap_redirect_is_not_followed(self, fetch):
        fetch.return_value = {"status": 302, "body": b"", "redirect_blocked": True}
        policy = {"state": "loaded", "status": 200, "rules": [], "sitemaps": ["https://example.com/sitemap.xml"]}
        result = _discover_sitemap_urls(self.target, policy, max_documents=3, max_urls=10)
        self.assertEqual(result["documents"], [])
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["errors"][0]["reason"], "fetch_unavailable")
        self.assertEqual(fetch.call_count, 1)

    @patch("core.website_audit._fetch_same_host_resource")
    def test_sitemap_index_document_cap_is_enforced(self, fetch):
        index = b'<sitemapindex><sitemap><loc>https://example.com/a.xml</loc></sitemap><sitemap><loc>https://example.com/b.xml</loc></sitemap></sitemapindex>'
        child = b'<urlset><url><loc>https://example.com/page</loc></url></urlset>'
        fetch.side_effect = [{"status": 200, "body": index}, {"status": 200, "body": child}]
        policy = {"state": "loaded", "status": 200, "parser": type("P", (), {"can_fetch": lambda self, agent, url: True})(), "sitemaps": ["https://example.com/index.xml"]}
        result = _discover_sitemap_urls(self.target, policy, max_documents=2, max_urls=10)
        self.assertEqual(len(result["documents"]), 2)
        self.assertEqual(fetch.call_count, 2)

    def test_robots_wildcard_and_end_anchor_matching(self):
        fetch_body = b"User-agent: *\nDisallow: /private/*/draft$\nAllow: /private/public"
        with patch("core.website_audit._fetch_same_host_resource", return_value={"status": 200, "body": fetch_body}):
            policy = _load_robots_policy(self.target)
        self.assertFalse(_robots_allows(policy, "https://example.com/private/team/draft"))
        self.assertTrue(_robots_allows(policy, "https://example.com/private/team/draft/final"))
        self.assertTrue(_robots_allows(policy, "https://example.com/private/public/draft"))

    @patch("core.website_audit._discover_sitemap_urls", return_value={"documents": [], "candidates": [], "errors": []})
    @patch("core.website_audit._load_robots_policy")
    @patch("core.website_audit.inspect_website")
    def test_crawler_skips_disallowed_internal_paths(self, inspect, load_robots, discover):
        rules = _parse_robots_rules("User-agent: *\nDisallow: /private")
        load_robots.return_value = {"state": "loaded", "status": 200, "rules": rules, "sitemaps": []}
        root = "https://93.184.216.34/"
        private = "https://93.184.216.34/private/secret"
        inspect.return_value = {
            "result": {
                "submitted_url": root, "final_url": root, "http_status": 200, "title": "Root",
                "observed_at": datetime(2026, 12, 13, tzinfo=dt_timezone.utc).isoformat(),
                "page_data": {"link_urls": [private]}, "findings": [], "scope": "test",
            },
            "screenshot": b"root",
        }
        crawl_result = inspect_website_crawl(root, max_pages=4)["result"]
        result = crawl_result["crawl"]
        self.assertEqual(crawl_result["page_data"]["link_urls"], [private])
        self.assertEqual(result["pages_inspected"], 1)
        self.assertEqual(result["skipped_robots_disallowed"], 1)
        self.assertEqual(inspect.call_count, 1)


class _FakeKeyboard:
    def __init__(self):
        self.pressed = []

    def press(self, key):
        self.pressed.append(key)


class _FakeFocusPage:
    def __init__(self, states, candidates):
        self.keyboard = _FakeKeyboard()
        self.states = list(states)
        self.candidates = candidates
        self.calls = 0

    def evaluate(self, script):
        self.calls += 1
        if self.calls == 1:
            return self.candidates
        return self.states.pop(0) if self.states else None


class KeyboardFocusSamplingTests(TestCase):
    def test_tab_sampling_records_order_and_missing_focus_indicators(self):
        page = _FakeFocusPage([
            {"element_index": 0, "tag": "a", "role": "", "type": "", "name": "Home",
             "href": "https://example.com/", "tab_index": 0, "focus_visible": True,
             "focus_indicator_visible": True, "outline": "solid 2px rgb(1, 2, 3)", "box_shadow": "none"},
            {"element_index": 1, "tag": "button", "role": "", "type": "button", "name": "Menu",
             "href": None, "tab_index": 0, "focus_visible": True,
             "focus_indicator_visible": False, "outline": "none 0px rgb(0, 0, 0)", "box_shadow": "none"},
            None,
        ], 2)
        result = inspect_keyboard_focus(page, max_steps=10)
        self.assertEqual(result["candidate_count"], 2)
        self.assertEqual(result["focused_count"], 2)
        self.assertEqual(result["missing_indicator_count"], 1)
        self.assertEqual(result["sequence"][0]["order"], 1)
        self.assertEqual(result["missing_indicators"][0]["name"], "Menu")
        self.assertEqual(page.keyboard.pressed, ["Tab", "Tab", "Tab"])

    def test_tab_sampling_stops_when_focus_order_cycles(self):
        state = {"element_index": 0, "tag": "button", "role": "", "type": "button",
                 "name": "First", "href": None, "tab_index": 0, "focus_visible": True,
                 "focus_indicator_visible": True, "outline": "auto", "box_shadow": "none"}
        page = _FakeFocusPage([state, state], 1)
        result = inspect_keyboard_focus(page, max_steps=8)
        self.assertTrue(result["cycle_detected"])
        self.assertEqual(result["focused_count"], 1)
        self.assertEqual(page.keyboard.pressed, ["Tab", "Tab"])

    def test_focus_indicator_finding_is_observation_with_evidence(self):
        observed = datetime(2026, 12, 13, tzinfo=dt_timezone.utc)
        data = {
            "title": "Example", "description": "Description", "canonical": "https://example.com/",
            "lang": "en", "viewport": "width=device-width", "h1_count": 1,
            "images_missing_alt": 0, "images_total": 1, "buttons_missing_name": 0,
            "keyboard_focus": {
                "focused_count": 5, "missing_indicator_count": 2,
                "missing_indicators": [{"name": "Menu"}, {"name": "Search"}],
            },
        }
        findings = build_findings("https://example.com/", data, 200, {}, observed)
        focus = [item for item in findings if "focus indicator" in item["title"]]
        self.assertEqual(len(focus), 1)
        self.assertEqual(focus[0]["state"], "observed")
        self.assertEqual(focus[0]["evidence"]["source_url"], "https://example.com/")
        self.assertIn("Menu", focus[0]["description"])


@override_settings(DEBUG=True)
class WebsiteAuditExportTests(TestCase):
    def setUp(self):
        self.audit = WebsiteAudit.objects.create(
            owner=None,
            submitted_url="https://example.com/",
            final_url="https://example.com/",
            status=WebsiteAudit.Status.COMPLETED,
            http_status=200,
            page_title="<script>alert('x')</script>",
            result={
                "observed_at": "2026-12-13T00:00:00+00:00",
                "scope": "bounded passive test",
                "ai_analysis": {
                    "executive_summary": "Evidence-backed company review.",
                    "company_snapshot": [{
                        "field": "products_services",
                        "claim": "<script>alert(2)</script> sells custom websites",
                        "supporting_quote": "We build custom websites for clients.",
                        "source_url": "https://example.com/",
                    }],
                    "opportunities": [{
                        "title": "Clarify the main service offer",
                        "priority": "high",
                        "priority_reason": "The core offer is not obvious above the fold.",
                        "confidence_reason": "The homepage sample supports this; no conversion data is available.",
                        "evidence": "The homepage does not explain the service clearly.",
                        "business_implication": "Visitors may not understand the offer.",
                        "recommended_action": "Rewrite the main heading.",
                        "service_fit": "website",
                        "effort": "low",
                        "confidence": 0.88,
                    }],
                    "limitations": ["One bounded crawl sample."],
                },
                "page_data": {
                    "title": "<script>alert('x')</script>",
                    "link_urls": ["https://example.com/path?token=private&ref=public"],
                },
                "findings": [{
                    "category": "accessibility", "severity": "medium", "state": "observed",
                    "title": "<img src=x onerror=alert(1)>",
                    "description": "A test finding.",
                    "business_impact": "Test impact.",
                    "recommendation": "Test recommendation.",
                    "confidence": 0.76,
                    "evidence": {
                        "source_url": "https://example.com/?api_key=private",
                        "observed_at": "2026-12-13T00:00:00+00:00",
                    },
                }],
            },
        )

    def test_json_export_is_structured_and_redacts_sensitive_url_parameters(self):
        response = self.client.get(f"/api/audits/{self.audit.id}/export/?format=json")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Disposition"].endswith(".json\""))
        payload = response.json()
        self.assertEqual(payload["audit"]["id"], str(self.audit.id))
        self.assertEqual(
            payload["result"]["page_data"]["link_urls"][0],
            "https://example.com/path?ref=public",
        )
        self.assertEqual(
            payload["result"]["findings"][0]["evidence"]["source_url"],
            "https://example.com/",
        )

    def test_html_export_escapes_untrusted_site_content_and_sets_security_headers(self):
        response = self.client.get(f"/api/audits/{self.audit.id}/export/?format=html")
        self.assertEqual(response.status_code, 200)
        body = response.content.decode("utf-8")
        self.assertIn("&lt;script&gt;", body)
        self.assertIn("&lt;img", body)
        self.assertIn("AI business analysis", body)
        self.assertIn("Clarify the main service offer", body)
        self.assertIn("The core offer is not obvious above the fold.", body)
        self.assertIn("no conversion data is available", body)
        self.assertIn("&lt;script&gt;alert(2)&lt;/script&gt;", body)
        self.assertNotIn("<script>alert", body)
        self.assertIn("default-src 'none'", response["Content-Security-Policy"])
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_markdown_export_contains_scope_findings_and_page_data(self):
        response = self.client.get(f"/api/audits/{self.audit.id}/export/?format=md")
        self.assertEqual(response.status_code, 200)
        body = response.content.decode("utf-8")
        self.assertIn("# VORNEX SPECTRA", body)
        self.assertIn("## Scope", body)
        self.assertIn("## Findings", body)
        self.assertIn("Test recommendation.", body)
        self.assertIn("Captured page data", body)
        self.assertIn("AI business analysis", body)
        self.assertIn("Evidence-backed company review.", body)
        self.assertIn("Clarify the main service offer", body)
        self.assertIn("Priority rationale", body)
        self.assertIn("Confidence rationale", body)
        self.assertIn("We build custom websites for clients.", body)
        self.assertNotIn("<script>alert", body)

    def test_export_rejects_unknown_format(self):
        response = self.client.get(f"/api/audits/{self.audit.id}/export/?format=pdf")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "unsupported_export_format")

    def test_export_does_not_cross_owner_boundaries(self):
        user = get_user_model().objects.create_user(username="other-owner", password="unused")
        other = WebsiteAudit.objects.create(
            owner=user, submitted_url="https://private.example/", status=WebsiteAudit.Status.COMPLETED,
            result={"findings": []},
        )
        response = self.client.get(f"/api/audits/{other.id}/export/?format=json")
        self.assertEqual(response.status_code, 404)

    @override_settings(DEBUG=False)
    def test_export_requires_authentication_outside_debug(self):
        response = self.client.get(f"/api/audits/{self.audit.id}/export/?format=json")
        self.assertEqual(response.status_code, 401)


class DeeperTechnicalSignalFindingTests(TestCase):
    def test_canonical_open_graph_jsonld_and_resource_findings_are_evidence_backed(self):
        observed = datetime(2026, 12, 13, tzinfo=dt_timezone.utc)
        data = {
            "title": "Example", "description": "Description", "canonical": "https://other.example/page",
            "canonical_valid": True, "canonical_same_origin": False,
            "lang": "en", "viewport": "width=device-width", "h1_count": 1,
            "images_missing_alt": 0, "images_total": 1, "buttons_missing_name": 0,
            "og_title": "Example", "og_description": "Description",
            "og_url": "https://other.example/page", "og_url_valid": True, "og_url_same_origin": False,
            "og_image": "", "og_image_present": False, "og_image_valid": False,
            "jsonld_count": 2, "jsonld_invalid_count": 0, "jsonld_type_count": 1,
            "jsonld_blocks_without_type": 1, "resource_count": 95,
            "resource_transfer_bytes": 4 * 1024 * 1024, "ttfb_ms": 1300, "fcp_ms": 3400,
            "main_landmark_count": 1, "headings_skipped_levels": 0,
            "links_missing_name": 0, "contrast_sample_count": 8, "contrast_low_count": 0,
            "keyboard_focus": {"focused_count": 2, "missing_indicator_count": 0},
        }
        findings = build_findings("https://example.com/", data, 200, {}, observed)
        titles = {item["title"] for item in findings}
        expected = {
            "Canonical URL points to a different origin",
            "Open Graph URL points to a different origin",
            "Open Graph image is not declared",
            "Some JSON-LD blocks have no detectable @type",
            "High number of page resource entries",
            "High known resource transfer volume",
            "Slow sampled time to first byte",
            "Slow sampled first contentful paint",
        }
        self.assertTrue(expected.issubset(titles))
        for finding in findings:
            if finding["title"] in expected:
                self.assertEqual(finding["state"], "observed")
                self.assertEqual(finding["evidence"]["source_url"], "https://example.com/")
                self.assertEqual(finding["evidence"]["observed_at"], observed.isoformat())

    def test_invalid_canonical_and_open_graph_urls_are_reported(self):
        observed = datetime(2026, 12, 13, tzinfo=dt_timezone.utc)
        data = {
            "title": "Example", "description": "Description", "canonical": "javascript:alert(1)",
            "canonical_valid": False, "canonical_same_origin": False,
            "lang": "en", "viewport": "width=device-width", "h1_count": 1,
            "images_missing_alt": 0, "images_total": 1, "buttons_missing_name": 0,
            "og_title": "Example", "og_description": "Description",
            "og_url": "data:text/html,unsafe", "og_url_valid": False, "og_url_same_origin": False,
            "og_image": "", "og_image_present": True, "og_image_valid": False,
            "jsonld_count": 0, "jsonld_invalid_count": 0, "jsonld_type_count": 0,
            "jsonld_blocks_without_type": 0, "resource_count": 5,
            "resource_transfer_bytes": 1000, "ttfb_ms": 100, "fcp_ms": 300,
            "main_landmark_count": 1, "headings_skipped_levels": 0,
            "links_missing_name": 0, "contrast_sample_count": 8, "contrast_low_count": 0,
            "keyboard_focus": {"focused_count": 1, "missing_indicator_count": 0},
        }
        findings = build_findings("https://example.com/", data, 200, {}, observed)
        titles = {item["title"] for item in findings}
        self.assertIn("Canonical URL uses an unsupported or invalid URL", titles)
        self.assertIn("Open Graph URL is invalid", titles)
        self.assertIn("Open Graph image URL is invalid", titles)

    def test_valid_same_origin_metadata_and_small_resource_budget_do_not_trigger_new_findings(self):
        observed = datetime(2026, 12, 13, tzinfo=dt_timezone.utc)
        data = {
            "title": "Example", "description": "Description", "canonical": "https://example.com/",
            "canonical_valid": True, "canonical_same_origin": True,
            "lang": "en", "viewport": "width=device-width", "h1_count": 1,
            "images_missing_alt": 0, "images_total": 1, "buttons_missing_name": 0,
            "og_title": "Example", "og_description": "Description",
            "og_url": "https://example.com/", "og_url_valid": True, "og_url_same_origin": True,
            "og_image": "https://cdn.example.com/preview.jpg", "og_image_present": True,
            "og_image_valid": True, "og_image_secure": True,
            "jsonld_count": 1, "jsonld_invalid_count": 0, "jsonld_type_count": 1,
            "jsonld_blocks_without_type": 0, "resource_count": 12,
            "resource_transfer_bytes": 800000, "ttfb_ms": 250, "fcp_ms": 900,
            "main_landmark_count": 1, "headings_skipped_levels": 0,
            "links_missing_name": 0, "contrast_sample_count": 8, "contrast_low_count": 0,
            "keyboard_focus": {"focused_count": 2, "missing_indicator_count": 0},
        }
        findings = build_findings("https://example.com/", data, 200, {}, observed)
        titles = {item["title"] for item in findings}
        self.assertNotIn("Canonical URL points to a different origin", titles)
        self.assertNotIn("Open Graph URL points to a different origin", titles)
        self.assertNotIn("Open Graph image is not declared", titles)
        self.assertNotIn("High number of page resource entries", titles)
        self.assertNotIn("High known resource transfer volume", titles)
        self.assertNotIn("Slow sampled time to first byte", titles)
        self.assertNotIn("Slow sampled first contentful paint", titles)


class ScreenshotOptionalCrawlRegressionTests(TestCase):
    def test_dom_scripts_with_return_are_callable_in_python_playwright(self):
        tree = ast.parse(textwrap.dedent(python_inspect.getsource(inspect_website)))
        scripts = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "evaluate" and isinstance(node.func.value, ast.Name) and node.func.value.id == "page" and node.args:
                try:
                    script = ast.literal_eval(node.args[0])
                except (ValueError, TypeError):
                    continue
                if isinstance(script, str) and re.search(r"\breturn\b", script):
                    scripts.append(script)
        self.assertGreaterEqual(len(scripts), 2)
        for script in scripts:
            self.assertTrue(script.lstrip().startswith("() => {"), "Playwright Python evaluates strings with top-level return as invalid JavaScript")
            self.assertTrue(script.rstrip().endswith("}"))

    @patch("core.website_audit._inspect_static")
    @patch("core.website_audit.sync_playwright")
    def test_browser_dom_runtime_errors_fall_back_to_static_html(self, playwright, static):
        browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
        page = browser.new_context.return_value.new_page.return_value
        page.goto.return_value.status = 200
        page.goto.return_value.headers = {}
        page.title.return_value = "Example"
        page.locator.return_value.inner_text.return_value = "Public content"
        page.evaluate.side_effect = PlaywrightError("ReferenceError: page script failed")
        static.return_value = {"result": {"inspection_mode": "static_html"}, "screenshot": None}
        inspection = inspect_website("https://93.184.216.34/")
        self.assertEqual(inspection["result"]["inspection_mode"], "static_html")
        static.assert_called_once()

    @patch("core.website_audit._inspect_static")
    @patch("core.website_audit.sync_playwright")
    def test_unexpected_browser_errors_recover_from_public_html(self, playwright, static):
        browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
        page = browser.new_context.return_value.new_page.return_value
        static.return_value = {"result": {"inspection_mode": "static_html"}, "screenshot": None}
        for error in (RuntimeError("browser process failed"), OSError("browser process unavailable")):
            with self.subTest(error=type(error).__name__):
                page.goto.side_effect = error
                inspection = inspect_website("https://93.184.216.34/")
                self.assertEqual(inspection["result"]["inspection_mode"], "static_html")
        self.assertEqual(static.call_count, 2)

    @patch("core.website_audit._inspect_static")
    @patch("core.website_audit.sync_playwright")
    def test_static_failure_preserves_the_actionable_website_error(self, playwright, static):
        browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
        page = browser.new_context.return_value.new_page.return_value
        page.goto.side_effect = RuntimeError("browser process failed")
        static.side_effect = WebsiteAuditError("website_unreachable", "ارتباط با وب‌سایت برقرار نشد.", 502)
        with self.assertRaises(WebsiteAuditError) as error:
            inspect_website("https://93.184.216.34/")
        self.assertEqual(error.exception.code, "website_unreachable")

    @patch("core.website_audit._inspect_static")
    @patch("core.website_audit.sync_playwright")
    def test_cancelled_browser_failure_does_not_start_static_fallback(self, playwright, static):
        from core.website_audit import WebsiteAuditCancelled
        browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
        page = browser.new_context.return_value.new_page.return_value
        page.goto.side_effect = RuntimeError("browser process failed")
        from unittest.mock import Mock
        cancel = Mock(side_effect=[None, None, WebsiteAuditCancelled()])
        with self.assertRaises(WebsiteAuditCancelled):
            inspect_website("https://93.184.216.34/", cancel_check=cancel)
        static.assert_not_called()

    @patch("core.website_audit._inspect_static")
    @patch("core.website_audit.sync_playwright")
    def test_invalid_browser_page_data_uses_static_fallback(self, playwright, static):
        browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
        page = browser.new_context.return_value.new_page.return_value
        page.goto.return_value.status = 200
        page.goto.return_value.headers = {}
        page.title.return_value = "Example"
        page.locator.return_value.inner_text.return_value = "Public content"
        page.evaluate.return_value = None
        static.return_value = {"result": {"inspection_mode": "static_html"}, "screenshot": None}
        inspection = inspect_website("https://93.184.216.34/", capture_screenshots=False)
        self.assertEqual(inspection["result"]["inspection_mode"], "static_html")
        static.assert_called_once()

    @patch("core.website_audit._inspect_static")
    @patch("core.website_audit.sync_playwright")
    def test_missing_browser_headers_do_not_abort_inspection(self, playwright, static):
        browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
        page = browser.new_context.return_value.new_page.return_value
        page.url = "https://93.184.216.34/"
        page.goto.return_value.status = 200
        page.goto.return_value.headers = None
        page.title.return_value = "Example"
        page.locator.return_value.inner_text.return_value = "Public content"
        page.evaluate.side_effect = [{"title": "Example", "description": "Description"}, {}]
        inspection = inspect_website("https://93.184.216.34/", capture_screenshots=False)
        self.assertEqual(inspection["result"]["inspection_mode"], "browser")
        static.assert_not_called()

    @patch("core.website_audit._inspect_static")
    @patch("core.website_audit.sync_playwright")
    def test_mobile_failure_keeps_available_desktop_findings(self, playwright, static):
        browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
        page = browser.new_context.return_value.new_page.return_value
        page.url = "https://93.184.216.34/"
        page.goto.return_value.status = 200
        page.goto.return_value.headers = {}
        page.title.return_value = "Example"
        page.locator.return_value.inner_text.return_value = "Public content"
        page.evaluate.side_effect = [{"title": "Example", "description": "Description"}, RuntimeError("mobile sampling failed")]
        inspection = inspect_website("https://93.184.216.34/", capture_screenshots=False)
        self.assertEqual(inspection["result"]["inspection_mode"], "browser")
        self.assertTrue(inspection["result"]["page_data"]["mobile_layout_unavailable"])
        static.assert_not_called()

    @skipUnless(os.getenv("SPECTRA_CHROMIUM_EXECUTABLE"), "Set SPECTRA_CHROMIUM_EXECUTABLE to run real Chromium regressions")
    @patch("core.website_audit._fetch_same_host_resource")
    def test_real_browser_handles_svg_and_html_links_without_static_fallback(self, fetch):
        from playwright.sync_api import Page
        original = Page.goto
        html = '<html lang="en"><head><title>Fixture</title></head><body><main><h1>Fixture</h1><svg xmlns="http://www.w3.org/2000/svg"><a href="/svg"><text>SVG link</text></a><a xlink:href="/legacy" xmlns:xlink="http://www.w3.org/1999/xlink"><text>Legacy</text></a></svg><a href="/about">About</a></main></body></html>'
        def goto(page, *args, **kwargs):
            page.route("https://93.184.216.34/**", lambda route: route.fulfill(status=200, content_type="text/html", body=html))
            return original(page, *args, **kwargs)
        with patch.object(Page, "goto", goto):
            inspection = inspect_website("https://93.184.216.34/", capture_screenshots=False)
        self.assertEqual(inspection["result"]["inspection_mode"], "browser")
        self.assertEqual(inspection["result"]["page_data"]["links_count"], 3)
        self.assertEqual(set(inspection["result"]["page_data"]["link_urls"]), {"https://93.184.216.34/svg", "https://93.184.216.34/legacy", "https://93.184.216.34/about"})
        fetch.assert_not_called()

    def test_static_jsonld_excessive_depth_is_reported_without_failing_the_page(self):
        from core.website_static import PageParser
        html = '<html><head><title>Fixture</title><script type="application/ld+json">' + '[' * 1100 + '0' + ']' * 1100 + '</script></head><body><main><h1>Fixture</h1></main></body></html>'
        parser = PageParser("https://93.184.216.34/")
        parser.feed(html)
        parser.close()
        data, _ = parser.page_data()
        self.assertEqual(data["title"], "Fixture")
        self.assertEqual(data["jsonld_invalid_count"], 1)

    @patch("core.website_audit._discover_sitemap_urls", return_value={"documents": [], "candidates": [], "errors": []})
    @patch("core.website_audit._load_robots_policy", return_value={"state": "missing", "status": 404, "rules": [], "sitemaps": []})
    @patch("core.website_audit.inspect_website")
    def test_root_page_succeeds_without_screenshot(self, inspect, robots, sitemap):
        root = "https://93.184.216.34/"
        inspect.return_value = {"result": {"submitted_url": root, "final_url": root, "http_status": 200, "title": "Root", "observed_at": datetime(2026, 12, 13, tzinfo=dt_timezone.utc).isoformat(), "page_data": {"link_urls": []}, "findings": [], "scope": "test"}, "screenshot": None, "mobile_screenshot": None}
        inspection = inspect_website_crawl(root, max_pages=5)
        self.assertEqual(inspection["result"]["crawl"]["pages_inspected"], 1)
        self.assertEqual(inspection["result"]["crawl"]["pages_failed"], 0)
        self.assertIsNone(inspection["screenshot"])

    @patch("core.website_audit._fetch_same_host_resource")
    def test_static_fallback_reports_limitations_without_screenshots(self, fetch):
        from core.website_audit import _inspect_static
        fetch.return_value = {"status": 200, "headers": {"content-type": "text/html; charset=utf-8"}, "body": b'<html lang="en"><head><title>Example</title></head><body><main><h1>Example</h1><a href="/contact">Contact</a></main></body></html>'}
        target = validate_target_url("https://93.184.216.34/")
        inspection = _inspect_static(target, 1000)
        self.assertEqual(inspection["result"]["inspection_mode"], "static_html")
        self.assertEqual(inspection["result"]["page_data"]["title"], "Example")
        self.assertFalse(inspection["result"]["page_data"]["visual_review_available"])
        self.assertIsNone(inspection["screenshot"])
        self.assertIsNone(inspection["mobile_screenshot"])
        self.assertIn("keyboard", inspection["result"]["scope"])
