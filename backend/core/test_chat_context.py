import json
from datetime import datetime, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings

from core.ai.context import build_prompt, conversation_context, live_clock
from core.ai.types import AIResponse
from core.models import ChatMessage, Conversation, WebsiteAudit


class ClockTests(SimpleTestCase):
    def test_live_clock_uses_server_time_and_valid_local_timezone(self):
        now = datetime(2026, 12, 23, 18, 30, tzinfo=timezone.utc)
        clock = live_clock("America/Los_Angeles", now)
        self.assertEqual(clock["utc"], "2026-12-23T18:30:00+00:00")
        self.assertEqual(clock["local"], "2026-12-23T10:30:00-08:00")
        self.assertEqual(clock["date"], "2026-12-23")
        self.assertEqual(clock["weekday"], "Wednesday")

    def test_invalid_timezone_falls_back_to_utc(self):
        clock = live_clock("invalid/timezone", datetime(2026, 12, 23, 18, 30, tzinfo=timezone.utc))
        self.assertEqual(clock["time_zone"], "UTC")
        self.assertEqual(clock["local"], clock["utc"])


class _Provider:
    name = "gemini"
    model = "gemini-3.8-flash"

    def is_configured(self):
        return True

    def list_models(self):
        return [{"id": self.model, "name": self.model, "group": "recommended"}]


class _Router:
    default_provider = "gemini"
    def _provider(self, name):
        return _Provider() if name == "gemini" else None
    def all_models(self):
        return _Provider().list_models()
    def provider_for_model(self, model):
        return _Provider() if model.startswith(("gemini-", "gpt-")) else None


@override_settings(DEBUG=True)
class ConversationContextTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="spectra-owner", password="pass")
        self.conversation = Conversation.objects.create(owner=self.owner, title="Project Alpha", selected_model="gemini-3.8-flash", context_summary="Alpha summary")
        self.other = Conversation.objects.create(owner=self.owner, title="Project Beta", selected_model="gpt-6-luna", context_summary="Beta secret")
        ChatMessage.objects.create(conversation=self.conversation, role="user", content="Alpha private brief")
        ChatMessage.objects.create(conversation=self.conversation, role="assistant", content="Alpha answer", provider="openai", model="gpt-6-luna")
        ChatMessage.objects.create(conversation=self.other, role="user", content="Beta private brief")

    def test_context_is_isolated_and_identifies_prior_and_current_models(self):
        context = conversation_context(self.conversation, "gemini-3.8-flash", "spectra-owner", "Asia/Tehran", now=datetime(2026, 12, 23, 18, 30, tzinfo=timezone.utc))
        serialized = json.dumps(context, ensure_ascii=False)
        self.assertIn("Alpha private brief", serialized)
        self.assertIn("Alpha answer", serialized)
        self.assertIn("Alpha summary", serialized)
        self.assertIn("gpt-6-luna", serialized)
        self.assertIn("gemini-3.8-flash", serialized)
        self.assertIn("spectra-owner", serialized)
        self.assertIn("2026-12-23T22:00:00+03:30", serialized)
        self.assertNotIn("Beta private brief", serialized)
        self.assertNotIn("Beta secret", serialized)
        self.assertEqual(context["history"][1]["participant"], "SPECTRA")
        self.assertEqual(context["history"][1]["provider"], "openai")
        self.assertTrue(context["history"][1]["created_at"])

    def test_participants_include_models_older_than_raw_history_window(self):
        ChatMessage.objects.create(conversation=self.conversation, role="assistant", content="New Gemini message", provider="gemini", model="gemini-3.8-flash")
        context = conversation_context(self.conversation, "gemini-3.8-flash", "spectra-owner", limit=1)
        self.assertEqual(len(context["history"]), 1)
        self.assertEqual(context["history"][0]["model"], "gemini-3.8-flash")
        self.assertIn("gpt-6-luna", [item.get("model") for item in context["participants"]])

    def test_missing_historical_metadata_stays_unknown_and_sources_keep_snippets(self):
        unknown = ChatMessage.objects.create(conversation=self.conversation, role="assistant", content="Older answer")
        known_model = ChatMessage.objects.create(conversation=self.conversation, role="assistant", content="Known ID only", model="gemini-3.8-flash", sources=[{"title": "Example", "url": "https://example.com", "snippet": "Public evidence"}])
        context = conversation_context(self.conversation, "gpt-6-luna", "spectra-owner")
        records = {item["content"]: item for item in context["history"]}
        self.assertIsNone(records[unknown.content]["model"])
        self.assertIsNone(records[unknown.content]["provider"])
        self.assertEqual(records[known_model.content]["model"], "gemini-3.8-flash")
        self.assertIsNone(records[known_model.content]["provider"])
        self.assertEqual(records[known_model.content]["sources"][0]["snippet"], "Public evidence")
        self.assertIn({"role": "assistant", "participant": "SPECTRA", "provider": None, "model": "gemini-3.8-flash"}, context["participants"])
        self.client.force_login(self.owner)
        detail = self.client.get(f"/api/ai/conversations/{self.conversation.id}/").json()
        self.assertIsNone(next(item for item in detail["messages"] if item["id"] == str(unknown.id))["model"])
        self.assertIsNone(next(item for item in detail["messages"] if item["id"] == str(known_model.id))["provider"])

    def test_new_conversation_has_no_history_from_other_conversations(self):
        context = conversation_context(None, "gemini-3.8-flash", "spectra-owner")
        self.assertEqual(context["history"], [])
        self.assertEqual(context["continuity_summary"], "")
        self.assertEqual(context["participants"][0]["participant"], "spectra-owner")

    @patch("core.ai.views.AIRouter", return_value=_Router())
    @patch("core.ai.views.generate_text")
    def test_non_streaming_switch_keeps_history_and_sends_live_clock(self, generate, _router):
        generate.return_value = AIResponse(text="Continued", provider="gemini", model="gemini-3.8-flash")
        self.client.force_login(self.owner)
        response = self.client.post("/api/ai/chat/", data=json.dumps({
            "prompt": "Continue Alpha", "conversation_id": str(self.conversation.id), "model": "gemini-3.8-flash", "timezone": "America/Los_Angeles", "web_search": False,
        }), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        prompt = generate.call_args.args[0]
        instruction = generate.call_args.kwargs["system_instruction"]
        self.assertIn("Alpha private brief", prompt)
        self.assertIn("gpt-6-luna", prompt)
        self.assertNotIn("Beta private brief", prompt)
        self.assertIn("America/Los_Angeles", instruction)
        self.assertIn("current_participant", instruction)
        self.assertIn("spectra-owner", instruction)
        self.assertIn("naturally cheerful", instruction)
        self.conversation.refresh_from_db()
        self.assertEqual(self.conversation.selected_model, "gemini-3.8-flash")

    @patch("core.ai.views.AIRouter", return_value=_Router())
    @patch("core.ai.views.generate_text")
    def test_historical_paid_model_falls_back_to_free_without_losing_context(self, generate, _router):
        generate.return_value = AIResponse(text="Continued", provider="gemini", model="gemini-3.8-flash")
        self.client.force_login(self.owner)
        response = self.client.post("/api/ai/chat/", data=json.dumps({"prompt": "Continue Beta", "conversation_id": str(self.other.id), "web_search": False}), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(generate.call_args.kwargs["model"], "gemini-3.8-flash")
        self.assertIn("Beta private brief", generate.call_args.args[0])
        self.other.refresh_from_db()
        self.assertEqual(self.other.selected_model, "gemini-3.8-flash")

    @patch("core.ai.views.AIRouter", return_value=_Router())
    def test_reopening_historical_paid_audit_selects_free_but_preserves_report_model(self, _router):
        audit = WebsiteAudit.objects.create(owner=self.owner, submitted_url="https://example.com/", status=WebsiteAudit.Status.COMPLETED, result={"ai_analysis": {"model": "gpt-6-luna"}})
        self.client.force_login(self.owner)
        response = self.client.post("/api/ai/conversations/from-audit/", data=json.dumps({"audit_id": str(audit.id), "summary": "Historical report", "model": "gpt-6-luna"}), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["model"], "gemini-3.8-flash")
        self.assertEqual(data["messages"][0]["model"], "gpt-6-luna")
        self.assertEqual(Conversation.objects.get(id=data["conversation_id"]).selected_model, "gemini-3.8-flash")
        audit.refresh_from_db()
        self.assertEqual(audit.result["conversation_id"], data["conversation_id"])

    @patch("core.ai.views.AIRouter", return_value=_Router())
    @patch("core.ai.views.generate_text")
    def test_empty_non_streaming_response_does_not_create_an_empty_conversation(self, generate, _router):
        generate.return_value = AIResponse(text="  ", provider="gemini", model="gemini-3.8-flash")
        self.client.force_login(self.owner)
        response = self.client.post("/api/ai/chat/", data=json.dumps({"prompt": "hello", "model": "gemini-3.8-flash", "web_search": False}), content_type="application/json")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["error"], "ai_provider_error")
        self.assertIn("پاسخ متنی", response.json()["detail"])
        self.assertEqual(Conversation.objects.filter(owner=self.owner).count(), 2)

    def test_detail_exposes_pin_provider_timestamps_and_sources(self):
        self.client.force_login(self.owner)
        response = self.client.get(f"/api/ai/conversations/{self.conversation.id}/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertFalse(data["pinned"])
        self.assertEqual(data["provider"], "gemini")
        self.assertTrue(data["updated_at"])
        self.assertEqual(data["messages"][1]["provider"], "openai")
        self.assertEqual(data["messages"][1]["sources"], [])
        self.assertTrue(data["messages"][1]["created_at"])

    def test_pin_does_not_change_activity_timestamp(self):
        self.client.force_login(self.owner)
        before = self.conversation.updated_at
        response = self.client.patch(f"/api/ai/conversations/{self.conversation.id}/", data=json.dumps({"pinned": True}), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.conversation.refresh_from_db()
        self.assertTrue(self.conversation.is_pinned)
        self.assertEqual(self.conversation.updated_at, before)

    def test_unpin_returns_to_normal_activity_order(self):
        self.client.force_login(self.owner)
        self.conversation.is_pinned = True
        self.conversation.save(update_fields=["is_pinned"])
        response = self.client.patch(f"/api/ai/conversations/{self.conversation.id}/", data=json.dumps({"pinned": False}), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.conversation.refresh_from_db()
        self.assertFalse(self.conversation.is_pinned)
        listing = self.client.get("/api/ai/conversations/").json()["items"]
        self.assertEqual(listing[0]["id"], str(self.other.id))

    def test_model_selection_can_be_saved_without_sending_a_message(self):
        self.client.force_login(self.owner)
        response = self.client.patch(f"/api/ai/conversations/{self.conversation.id}/", data=json.dumps({"model": "gemini-3.5-flash-lite"}), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.conversation.refresh_from_db()
        self.assertEqual(self.conversation.selected_model, "gemini-3.5-flash-lite")
        self.assertEqual(self.conversation.messages.count(), 2)

    def test_invalid_conversation_id_returns_bad_request(self):
        response = self.client.post("/api/ai/chat/", {"prompt": "hello", "conversation_id": "not-a-uuid", "model": "gemini-3.8-flash"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_conversation_id")

    def test_prompt_includes_explicit_current_user_message(self):
        context = conversation_context(self.conversation, "gpt-6-luna", "spectra-owner")
        prompt = build_prompt(context, "new request", ["Earlier attachment: brief.txt"])
        self.assertIn("Current user message", prompt)
        self.assertIn("User: new request", prompt)
        self.assertIn("Earlier attachment: brief.txt", prompt)
