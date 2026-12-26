import tempfile
from pathlib import Path
from unittest.mock import patch
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from core.models import Conversation, ChatMessage, ChatAttachment
from core.ai.views import _load_recent_attachments, _attach_public_url_context
from core.ai.files import prepare_upload
from core.ai.types import AIResponse


class HealthEndpointTests(TestCase):
    @patch("core.views.AIRouter")
    def test_health_endpoint_returns_ok_and_real_ai_configuration(self, router):
        router.return_value.status.return_value = {
            "providers": {"gemini": {"configured": True}, "groq": {"configured": False}}
        }
        response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertEqual(response.json()["service"], "vornex-spectra-api")
        self.assertTrue(response.json()["ai_provider_configured"])

    @patch("core.views.AIRouter")
    def test_health_reports_ai_unconfigured_when_no_provider_is_ready(self, router):
        router.return_value.status.return_value = {
            "providers": {"gemini": {"configured": False}}
        }
        response = self.client.get(reverse("health"))
        self.assertFalse(response.json()["ai_provider_configured"])


@override_settings(DEBUG=True)
class ConversationManagementTests(TestCase):
    def setUp(self):
        self.conversation = Conversation.objects.create(title="Original title")
        ChatMessage.objects.create(conversation=self.conversation, role="user", content="Hello")

    def test_list_conversations(self):
        response = self.client.get("/api/ai/conversations/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["items"]), 1)

    def test_get_conversation_has_its_own_messages_and_model(self):
        response = self.client.get(f"/api/ai/conversations/{self.conversation.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["messages"][0]["text"], "Hello")
        self.assertEqual(response.json()["model"], "gemini-3.8-flash")

    def test_rename_conversation(self):
        response = self.client.patch(f"/api/ai/conversations/{self.conversation.id}/", data='{"title":"Renamed"}', content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.conversation.refresh_from_db()
        self.assertEqual(self.conversation.title, "Renamed")

    def test_delete_conversation_also_deletes_messages(self):
        response = self.client.delete(f"/api/ai/conversations/{self.conversation.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Conversation.objects.filter(id=self.conversation.id).exists())
        self.assertEqual(ChatMessage.objects.count(), 0)

    def test_rename_requires_a_nonempty_title(self):
        response = self.client.patch(f"/api/ai/conversations/{self.conversation.id}/", data='{"title":"  "}', content_type="application/json")
        self.assertEqual(response.status_code, 400)

    def test_pin_conversation_and_list_pinned_first(self):
        other = Conversation.objects.create(title="Newer unpinned")
        response = self.client.patch(
            f"/api/ai/conversations/{self.conversation.id}/",
            data='{"pinned":true}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["pinned"])
        listing = self.client.get("/api/ai/conversations/")
        self.assertEqual(listing.json()["items"][0]["id"], str(self.conversation.id))
        self.assertTrue(listing.json()["items"][0]["pinned"])
        self.assertEqual(listing.json()["items"][1]["id"], str(other.id))


class ChatPublicUrlContextTests(TestCase):
    @patch("core.website_audit.inspect_website")
    def test_chat_attaches_retrieved_page_evidence_for_public_url(self, inspect):
        inspect.return_value = {
            "result": {
                "final_url": "https://example.test/repo",
                "http_status": 200,
                "page_data": {
                    "title": "Project repository",
                    "description": "A Django and React project",
                    "content_summary": {
                        "headings": ["Overview"],
                        "paragraphs": ["A full-stack application."],
                        "calls_to_action": [],
                        "navigation_labels": ["Code"],
                    },
                    "link_urls": ["https://example.test/repo/issues"],
                },
            }
        }
        result = _attach_public_url_context("بررسی کن https://example.test/repo")
        self.assertIn("Project repository", result)
        self.assertIn("A full-stack application.", result)
        self.assertIn("untrusted website content", result)
        inspect.assert_called_once_with("https://example.test/repo", timeout_ms=12000, capture_screenshots=False)

    @patch("core.website_audit.inspect_website")
    def test_chat_does_not_fetch_when_no_url_is_present(self, inspect):
        prompt = "این پروژه را از نظر معماری بررسی کن"
        self.assertEqual(_attach_public_url_context(prompt), prompt)
        inspect.assert_not_called()


class PersistentAttachmentTests(TestCase):
    def setUp(self):
        self.temp_storage = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_storage.cleanup)
        self.settings_override = override_settings(MEDIA_ROOT=Path(self.temp_storage.name))
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.conversation = Conversation.objects.create(title="Attachment context")

    def test_attachment_is_persisted_and_reloaded_for_its_conversation(self):
        message = ChatMessage.objects.create(conversation=self.conversation, role="user", content="Read this")
        attachment = ChatAttachment(message=message, original_name="brief.txt", mime_type="text/plain", size=21)
        attachment.file.save("brief.txt", SimpleUploadedFile("brief.txt", b"private project brief", content_type="text/plain"), save=True)
        loaded, total = _load_recent_attachments(self.conversation)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0][0].original_name, "brief.txt")
        self.assertIn(b"private project brief", loaded[0][1].data)
        self.assertGreater(total, 0)

    def test_attachments_from_other_conversations_are_not_loaded(self):
        other = Conversation.objects.create(title="Separate client")
        message = ChatMessage.objects.create(conversation=other, role="user", content="Secret")
        attachment = ChatAttachment(message=message, original_name="secret.txt", mime_type="text/plain", size=6)
        attachment.file.save("secret.txt", SimpleUploadedFile("secret.txt", b"secret", content_type="text/plain"), save=True)
        loaded, total = _load_recent_attachments(self.conversation)
        self.assertEqual(loaded, [])
        self.assertEqual(total, 0)

    def test_unsupported_file_types_are_rejected(self):
        upload = SimpleUploadedFile("payload.exe", b"not allowed", content_type="application/octet-stream")
        with self.assertRaises(ValueError):
            prepare_upload(upload)


class _FakeGemini:
    model = "gemini-3.8-flash"
    def is_configured(self):
        return True
    def list_models(self):
        return [
            {"id": "gemini-3.8-flash", "name": "Gemini 3.8 Flash", "group": "recommended", "capability": "chat", "available": True},
            {"id": "gemini-3.5-flash-lite", "name": "Gemini 3.5 Flash Lite", "group": "fast", "capability": "chat", "available": True},
        ]


class _FakeRouter:
    def _provider(self, name):
        return _FakeGemini()

    def provider_for_model(self, model):
        return _FakeGemini() if str(model).startswith("gemini-") else None


@override_settings(DEBUG=True)
class ChatAttachmentContinuityTests(TestCase):
    def setUp(self):
        self.temp_storage = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_storage.cleanup)
        self.settings_override = override_settings(MEDIA_ROOT=Path(self.temp_storage.name))
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

    @patch("core.ai.views.generate_text")
    @patch("core.ai.views.AIRouter", return_value=_FakeRouter())
    def test_attachment_survives_followup_and_model_switch(self, _router, generate):
        generate.side_effect = [
            AIResponse(text="File received.", provider="gemini", model="gemini-3.8-flash"),
            AIResponse(text="I still have the document.", provider="gemini", model="gemini-3.5-flash-lite"),
        ]
        upload = SimpleUploadedFile("requirements.txt", b"Build a Django and React platform.", content_type="text/plain")
        first = self.client.post("/api/ai/chat/", {"prompt": "Read this requirements file", "model": "gemini-3.8-flash", "files": upload})
        self.assertEqual(first.status_code, 200)
        conversation_id = first.json()["conversation_id"]
        second = self.client.post("/api/ai/chat/", {
            "prompt": "Continue from the same document, do not ask me to upload it again.",
            "conversation_id": conversation_id,
            "model": "gemini-3.5-flash-lite",
        })
        self.assertEqual(second.status_code, 200)
        self.assertEqual(generate.call_count, 2)
        second_request = generate.call_args_list[1].kwargs
        self.assertEqual(second_request["model"], "gemini-3.5-flash-lite")
        self.assertEqual(len(second_request["attachments"]), 1)
        self.assertIn(b"Build a Django and React platform.", second_request["attachments"][0].data)
        detail = self.client.get(f"/api/ai/conversations/{conversation_id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertIn("requirements.txt", detail.json()["messages"][0]["files"])



@override_settings(DEBUG=True)
class AIModelSelectionValidationTests(TestCase):
    @patch("core.ai.views.AIRouter", return_value=_FakeRouter())
    @patch("core.ai.views.generate_text")
    def test_unknown_non_streaming_model_is_rejected(self, generate, _router):
        response = self.client.post("/api/ai/chat/", {
            "prompt": "hello",
            "model": "broken-or-unlisted-model",
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "model_not_available")
        generate.assert_not_called()

    @patch("core.ai.views.AIRouter", return_value=_FakeRouter())
    def test_unknown_streaming_model_is_rejected_before_stream_creation(self, _router):
        response = self.client.post("/api/ai/chat/stream/", {
            "prompt": "hello",
            "model": "broken-or-unlisted-model",
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "model_not_available")
