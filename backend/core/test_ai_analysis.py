import json
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from core.models import WebsiteAudit
from core.ai.types import AIResponse


class WebsiteAIAnalysisTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="ai-audit-owner", password="test-pass-12345")
        self.client.force_login(self.user)
        self.audit = WebsiteAudit.objects.create(
            owner=self.user,
            submitted_url="https://example.test/",
            final_url="https://example.test/",
            status=WebsiteAudit.Status.COMPLETED,
            http_status=200,
            result={
                "observed_at": "2026-12-13T10:00:00+00:00",
                "scope": "bounded passive sample",
                "page_data": {"title": "Example", "h1_count": 0, "images_missing_alt": 2},
                "page_summaries": [{
                    "url": "https://example.test/",
                    "title": "Example",
                    "headings": ["Custom software for growing teams"],
                    "paragraphs": ["We build custom e-commerce websites for independent retailers."],
                    "calls_to_action": ["Book a consultation"],
                    "navigation_labels": ["Services", "About"],
                }],
                "findings": [
                    {"category": "seo", "severity": "medium", "title": "Missing H1",
                     "description": "No H1 observed.", "business_impact": "May weaken page structure.",
                     "recommendation": "Add a descriptive H1.", "confidence": 0.9},
                    {"category": "accessibility", "severity": "low", "title": "Images missing alt",
                     "description": "Two images lack alt text.", "business_impact": "Some users may miss image context.",
                     "recommendation": "Add meaningful alt text.", "confidence": 0.85},
                ],
            },
        )

    @patch("core.ai_analysis_views.AIRouter")
    @patch("core.ai_analysis_views.generate_text")
    def test_known_gpt_and_grok_report_configuration_not_invalid_model(self, generate, router):
        router.return_value.provider_name_for_model.return_value = None
        for model in ("gpt-6-luna", "grok-4.7"):
            response = self.client.post(reverse("website-audit-ai-analysis", args=[self.audit.id]), data=json.dumps({"model": model}), content_type="application/json")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["error"], "ai_provider_not_configured")
        response = self.client.post(reverse("website-audit-ai-analysis", args=[self.audit.id]), data=json.dumps({"model": "gpt-image-2.6-sunburst"}), content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "model_not_available")
        generate.assert_not_called()

    @patch("core.ai_analysis_views.generate_text")
    def test_provider_rate_limit_returns_retryable_http_429(self, generate):
        from core.ai.exceptions import ProviderRateLimitError
        generate.side_effect = ProviderRateLimitError("rate limited")
        response = self.client.post(reverse("website-audit-ai-analysis", args=[self.audit.id]))
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["error"], "ai_rate_limited")

    @patch("core.ai_analysis_views.generate_text")
    def test_analysis_is_limited_to_valid_audit_finding_references(self, generate):
        generate.return_value = AIResponse(
            text=json.dumps({
                "executive_summary": "Two actionable observations.",
                "overall_assessment": "mixed",
                "opportunities": [
                    {"finding_indexes": [0], "priority": "high", "title": "Clarify page heading",
                     "evidence": "No H1 was observed.", "business_implication": "May reduce clarity.",
                     "recommended_action": "Add a descriptive H1.", "service_fit": "seo",
                     "effort": "low", "priority_reason": "This blocks the page's primary hierarchy.",
                     "confidence_reason": "The missing H1 is directly observed; commercial impact remains uncertain.",
                     "outreach_angle": "Ask whether the heading structure is a current priority.", "confidence": 0.9},
                    {"finding_indexes": [99], "priority": "high", "title": "Invented issue",
                     "evidence": "Not grounded", "business_implication": "Unknown",
                     "recommended_action": "Unknown", "service_fit": "unknown", "confidence": 0.9},
                ],
                "company_snapshot": [
                    {"field": "products_services", "claim": "The company builds e-commerce websites.",
                     "source_url": "https://example.test/",
                     "supporting_quote": "We build custom e-commerce websites for independent retailers."},
                    {"field": "target_audience", "claim": "They sell to everyone.",
                     "source_url": "https://example.test/", "supporting_quote": "This quote does not exist on the website."},
                ],
                "outreach_draft": {
                    "language": "en",
                    "message": "Hi, I noticed your site describes custom e-commerce websites for independent retailers. A clearer primary heading could make that offer easier to understand at a glance. I work on full-stack website builds and practical UX improvements. Would you be open to a quick idea?",
                    "translation_fa": "سلام، دیدم در سایتتان روی ساخت فروشگاه اینترنتی سفارشی برای خرده‌فروشان مستقل تمرکز دارید. عنوان اصلی واضح‌تر می‌تواند درک این پیشنهاد را سریع‌تر کند. من روی ساخت وب‌سایت فول‌استک و بهبود تجربه کاربری کار می‌کنم. مایلید یک پیشنهاد کوتاه بفرستم؟",
                    "source_url": "https://example.test/",
                    "evidence_quote": "We build custom e-commerce websites for independent retailers.",
                },
                "limitations": ["One bounded page sample."],
                "next_step": "Review the heading structure.",
            }),
            provider="gemini", model="gemini-3.8-flash",
        )
        response = self.client.post(reverse("website-audit-ai-analysis", args=[self.audit.id]))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["opportunities"]), 1)
        self.assertEqual(payload["opportunities"][0]["finding_indexes"], [0])
        self.assertEqual(payload["model"], "gemini-3.8-flash")
        self.assertEqual(payload["visual_review_status"], "unavailable")
        self.assertIn("اسکرین‌شات در این نوبت در دسترس نبود", payload["visual_scope"])
        self.assertEqual(payload["opportunities"][0]["effort"], "low")
        self.assertEqual(payload["opportunities"][0]["priority_reason"], "This blocks the page's primary hierarchy.")
        self.assertIn("commercial impact remains uncertain", payload["opportunities"][0]["confidence_reason"])
        self.assertEqual(len(payload["company_snapshot"]), 1)
        self.assertEqual(payload["company_snapshot"][0]["supporting_quote"], "We build custom e-commerce websites for independent retailers.")
        self.assertNotIn("recommended_outreach", payload)
        self.assertNotIn("\"outreach_draft\":", generate.call_args_list[0].args[0])
        self.assertNotIn("confirmed_vornex_profile", generate.call_args_list[0].args[0])
        self.assertIn("site_content", generate.call_args_list[0].args[0])
        self.assertEqual(generate.call_args_list[0].kwargs["task"], "website_opportunity_analysis")
        self.audit.refresh_from_db()
        self.assertIn("ai_analysis", self.audit.result)
        self.assertEqual(len(self.audit.result["ai_analysis"]["opportunities"]), 1)

    @patch("core.ai_analysis_views.generate_text")
    def test_blocked_page_cannot_become_a_business_or_visual_analysis(self, generate):
        self.audit.result["page_data"] = {
            "title": "",
            "access_state": {
                "detected": True,
                "kind": "security_challenge",
                "provider": "cloudflare",
                "http_status": 403,
                "signals": ["just a moment"],
            },
        }
        self.audit.result["page_summaries"] = []
        self.audit.result["findings"] = [{
            "category": "availability",
            "severity": "medium",
            "title": "Access restricted",
            "description": "HTTP 403",
            "business_impact": "Crawler could not access content.",
            "recommendation": "Request authorized crawler access.",
            "confidence": 0.99,
            "evidence": {"source_url": "https://example.test/", "observation": "HTTP 403"},
        }]
        self.audit.http_status = 403
        self.audit.save(update_fields=["result", "http_status"])
        generate.return_value = AIResponse(
            text=json.dumps({
                "executive_summary": "The site sells software.",
                "overall_assessment": "strong",
                "opportunities": [{
                    "finding_indexes": [0], "priority": "high", "title": "Improve SEO",
                    "evidence": "Missing metadata", "business_implication": "More sales",
                    "recommended_action": "Add metadata", "effort": "low", "confidence": 0.9,
                }],
                "company_snapshot": [{
                    "field": "products_services", "claim": "Software services",
                    "source_url": "https://example.test/", "supporting_quote": "Invented quote for test",
                }],
                "visual_summary": "The page has a clean layout.",
                "visual_strengths": ["Clear navigation"],
                "visual_review": [{
                    "category": "layout", "severity": "low", "viewport": "desktop",
                    "page_url": "https://example.test/", "location": "Header",
                    "observation": "Looks clean", "user_impact": "Good",
                    "recommendation": "Keep it", "confidence": 0.8,
                }],
                "limitations": [],
                "next_step": "Optimize metadata",
            }),
            provider="gemini", model="gemini-3.8-flash",
        )
        response = self.client.post(reverse("website-audit-ai-analysis", args=[self.audit.id]))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["overall_assessment"], "insufficient_evidence")
        self.assertEqual(payload["opportunities"], [])
        self.assertEqual(payload["company_snapshot"], [])
        self.assertEqual(payload["visual_review"], [])
        self.assertEqual(payload["visual_strengths"], [])
        self.assertIn("چالش امنیتی", payload["limitations"][0])
        self.assertIn("محتوای واقعی صفحه", payload["executive_summary"])
        generate.assert_not_called()

    @patch("core.ai_analysis_views.generate_text")
    def test_visual_review_uses_saved_screenshot_attachment(self, generate):
        from django.core.files.base import ContentFile
        # Valid 1x1 transparent PNG used only to verify the multimodal attachment path.
        import base64
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l2sAAAAASUVORK5CYII="
        )
        self.audit.screenshot.save("visual-test.png", ContentFile(png), save=True)
        self.audit.mobile_screenshot.save("visual-test-mobile.png", ContentFile(png), save=True)
        generate.return_value = AIResponse(
            text=json.dumps({
                "executive_summary": "بررسی محدود بصری.",
                "overall_assessment": "mixed",
                "opportunities": [],
                "company_snapshot": [],
                "visual_summary": "تصاویر دسکتاپ و موبایل بررسی شدند.",
                "visual_review": [{
                    "category": "visual_hierarchy",
                    "severity": "medium",
                    "viewport": "desktop",
                    "page_url": "https://example.test/",
                    "location": "ناحیه بالای صفحه",
                    "observation": "عنوان اصلی در تصویر از سایر متن‌ها متمایز نیست.",
                    "user_impact": "ممکن است اسکن سریع صفحه دشوارتر شود.",
                    "recommendation": "اندازه و وزن عنوان اصلی را تقویت کنید.",
                    "confidence": 0.82,
                }],
                "limitations": [],
                "next_step": "بازبینی دستی صفحه.",
            }),
            provider="gemini", model="gemini-3.8-flash",
        )
        response = self.client.post(reverse("website-audit-ai-analysis", args=[self.audit.id]))
        self.assertEqual(response.status_code, 200)
        attachments = generate.call_args.kwargs["attachments"]
        self.assertEqual(len(attachments), 2)
        self.assertEqual(attachments[0].mime_type, "image/png")
        self.assertEqual(attachments[1].mime_type, "image/png")
        self.assertEqual(response.json()["visual_review"][0]["category"], "visual_hierarchy")
        self.assertEqual(response.json()["visual_review_status"], "completed")
        self.audit.refresh_from_db()
        self.assertEqual(self.audit.result["ai_analysis"]["visual_review"][0]["severity"], "medium")


    @patch("core.ai_analysis_views.AIRouter")
    @patch("core.ai_analysis_views.generate_text")
    def test_analysis_uses_explicitly_selected_provider_model(self, generate, router_cls):
        router_cls.return_value.provider_name_for_model.return_value = "gemini"
        generate.return_value = AIResponse(
            text=json.dumps({
                "executive_summary": "خلاصه فارسی",
                "overall_assessment": "mixed",
                "opportunities": [],
                "company_snapshot": [],
                "limitations": [],
                "next_step": "بررسی شواهد",
            }, ensure_ascii=False),
            provider="gemini", model="gemini-4-hydrogen",
        )
        response = self.client.post(
            reverse("website-audit-ai-analysis", args=[self.audit.id]),
            data=json.dumps({"model": "gemini-4-hydrogen"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(generate.call_args.kwargs["model"], "gemini-4-hydrogen")
        self.assertEqual(response.json()["model"], "gemini-4-hydrogen")

    def test_analysis_rejects_another_owners_audit(self):
        other = get_user_model().objects.create_user(username="other-ai-audit", password="test-pass-12345")
        self.client.force_login(other)
        response = self.client.post(reverse("website-audit-ai-analysis", args=[self.audit.id]))
        self.assertEqual(response.status_code, 404)

    @patch("core.ai_analysis_views.generate_text")
    def test_analysis_requires_completed_audit(self, generate):
        self.audit.status = WebsiteAudit.Status.RUNNING
        self.audit.save(update_fields=["status"])
        response = self.client.post(reverse("website-audit-ai-analysis", args=[self.audit.id]))
        self.assertEqual(response.status_code, 409)
        generate.assert_not_called()
