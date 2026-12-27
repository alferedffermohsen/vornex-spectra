import json
import uuid
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from core.ai.operations import OperationCancelled, OperationControl, cancel_operation, register_operation
from core.models import AIOperation, ChatMessage, Conversation, WebsiteAudit
from core.website_audit import WebsiteAuditCancelled, inspect_website_crawl
from core.website_views import _run_website_audit


@override_settings(DEBUG=True)
class OperationCancellationTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="operation-owner", password="test")
        self.other = get_user_model().objects.create_user(username="operation-other", password="test")
        self.client.force_login(self.owner)

    def test_cancel_endpoint_is_owner_scoped_and_idempotent(self):
        token = uuid.uuid4()
        register_operation(token, self.owner)
        self.client.force_login(self.other)
        response = self.client.post(reverse("ai-cancel-operation", args=[token]))
        self.assertEqual(response.status_code, 404)
        self.assertFalse(AIOperation.objects.get(id=token).cancelled)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(reverse("ai-cancel-operation", args=[token])).status_code, 200)
        self.assertEqual(self.client.post(reverse("ai-cancel-operation", args=[token])).json(), {"cancelled": True})
        self.assertTrue(OperationControl(token, self.owner).check(force=True))

    @patch("core.ai.views.AIRouter")
    def test_stream_stops_between_chunks_and_closes_provider(self, router):
        token = uuid.uuid4()
        closed = []

        class Provider:
            name = "gemini"
            model = "gemini-3.8-flash"

            def is_configured(self):
                return True

            def generate_stream(provider, request):
                try:
                    yield "first"
                    response = self.client.post(reverse("ai-cancel-operation", args=[token]))
                    self.assertEqual(response.status_code, 200)
                    yield "second"
                finally:
                    closed.append(True)

        router.return_value.provider_for_model.return_value = Provider()
        response = self.client.post("/api/ai/chat/stream/", {"prompt": "hello", "model": "gemini-3.8-flash", "operation_id": str(token)})
        self.assertEqual(response.status_code, 200)
        events = [json.loads(frame[5:].strip()) for frame in b"".join(response.streaming_content).decode().split("\n\n") if frame.startswith("data:")]
        self.assertEqual([event["type"] for event in events], ["start", "delta", "cancelled"])
        self.assertEqual(events[1]["text"], "first")
        self.assertEqual(closed, [True])
        self.assertFalse(ChatMessage.objects.filter(role=ChatMessage.Role.ASSISTANT).exists())
        self.assertTrue(ChatMessage.objects.filter(role=ChatMessage.Role.USER).exists())

    def test_audit_cancel_marks_running_but_preserves_completed_reports(self):
        audit = WebsiteAudit.objects.create(owner=self.owner, submitted_url="https://example.test/", status=WebsiteAudit.Status.RUNNING)
        register_operation(audit.id, self.owner)
        response = self.client.post(reverse("website-audit-cancel", args=[audit.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "cancelled")
        audit.refresh_from_db()
        self.assertEqual(audit.progress["stage"], "cancelled")
        self.assertTrue(AIOperation.objects.get(id=audit.id).cancelled)
        completed = WebsiteAudit.objects.create(owner=self.owner, submitted_url="https://example.test/done", status=WebsiteAudit.Status.COMPLETED)
        self.assertEqual(self.client.post(reverse("website-audit-cancel", args=[completed.id])).json()["status"], "completed")
        completed.refresh_from_db()
        self.assertEqual(completed.status, WebsiteAudit.Status.COMPLETED)

    @patch("core.website_views._BROWSER_AUDIT_SLOTS")
    @patch("core.website_views.inspect_website_crawl")
    def test_cancelled_worker_cannot_overwrite_audit(self, inspect, slots):
        audit = WebsiteAudit.objects.create(owner=self.owner, submitted_url="https://93.184.216.34/", status=WebsiteAudit.Status.RUNNING)
        register_operation(audit.id, self.owner)

        def cancel(*args, **kwargs):
            cancel_operation(audit.id, self.owner)
            kwargs["cancel_check"]()
            self.fail("Cancellation did not stop the worker")

        inspect.side_effect = cancel
        _run_website_audit(str(audit.id), audit.submitted_url, 2)
        audit.refresh_from_db()
        self.assertEqual(audit.status, WebsiteAudit.Status.CANCELLED)
        self.assertEqual(audit.progress["stage"], "cancelled")
        self.assertEqual(audit.result, {})
        slots.release.assert_called_once()

    @patch("core.ai_analysis_views.AIRouter")
    def test_audit_analysis_stops_provider_and_does_not_save_partial_result(self, router):
        audit = WebsiteAudit.objects.create(owner=self.owner, submitted_url="https://example.test/", status=WebsiteAudit.Status.COMPLETED, result={"page_data": {"title": "Example"}, "findings": []})
        register_operation(audit.id, self.owner)
        closed = []

        class Provider:
            name = "gemini"
            model = "gemini-3.8-flash"

            def is_configured(self):
                return True

            def generate_stream(provider, request):
                try:
                    yield '{"opportunities":'
                    cancel_operation(audit.id, self.owner)
                    yield '[]}'
                finally:
                    closed.append(True)

        router.return_value.provider_name_for_model.return_value = "gemini"
        router.return_value.provider_for_model.return_value = Provider()
        response = self.client.post(reverse("website-audit-ai-analysis", args=[audit.id]), data=json.dumps({"model": "gemini-3.8-flash", "operation_id": str(audit.id)}), content_type="application/json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "operation_cancelled")
        self.assertEqual(closed, [True])
        audit.refresh_from_db()
        self.assertNotIn("ai_analysis", audit.result)

    def test_cancelled_report_cannot_create_a_conversation(self):
        audit = WebsiteAudit.objects.create(owner=self.owner, submitted_url="https://example.test/", status=WebsiteAudit.Status.COMPLETED, result={})
        register_operation(audit.id, self.owner)
        cancel_operation(audit.id, self.owner)
        response = self.client.post(reverse("ai-conversation-from-audit"), data=json.dumps({"audit_id": str(audit.id), "operation_id": str(audit.id), "summary": "report"}), content_type="application/json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "operation_cancelled")
        self.assertFalse(Conversation.objects.exists())

    @patch("core.website_audit._discover_sitemap_urls", return_value={"documents": [], "candidates": [], "errors": []})
    @patch("core.website_audit._load_robots_policy", return_value={"state": "missing", "status": 404, "parser": None, "sitemaps": []})
    @patch("core.website_audit.inspect_website")
    def test_crawler_stops_between_pages_and_preserves_cancellation(self, inspect, robots, sitemap):
        root = "https://93.184.216.34/"
        second = root + "second"
        calls = []

        def page(url, **kwargs):
            calls.append(url)
            if url == second:
                raise WebsiteAuditCancelled()
            return {"result": {"submitted_url": url, "final_url": url, "http_status": 200, "title": "Root", "page_data": {"link_urls": [second]}, "findings": []}, "screenshot": None}

        inspect.side_effect = page
        with self.assertRaises(WebsiteAuditCancelled):
            inspect_website_crawl(root, max_pages=5, cancel_check=lambda: None)
        self.assertEqual(calls, [root, second])

    @patch("core.website_audit.inspect_website")
    def test_public_url_context_propagates_cancellation(self, inspect):
        from core.ai.views import _attach_public_url_context
        token = uuid.uuid4()
        register_operation(token, self.owner)
        cancel_operation(token, self.owner)

        def cancelled(*args, **kwargs):
            kwargs["cancel_check"]()
            self.fail("Cancellation callback was not passed")

        inspect.side_effect = cancelled
        with self.assertRaises(OperationCancelled):
            _attach_public_url_context("https://example.test/", OperationControl(token, self.owner))
