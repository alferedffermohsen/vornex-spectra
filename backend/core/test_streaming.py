import json
from unittest.mock import patch
from django.test import TestCase, override_settings
from core.models import ChatMessage
from core.ai.views import ai_chat_stream


class _StreamingProvider:
    name = "gemini"
    model = "gemini-3.8-flash"
    def is_configured(self):
        return True
    def list_models(self):
        return [{"id": self.model, "name": self.model}]
    def generate_stream(self, request):
        yield "Hello"
        yield " from"
        yield " SPECTRA"


class _StreamingRouter:
    def provider_for_model(self, model):
        return _StreamingProvider() if model == "gemini-3.8-flash" else None


class _EmptyStreamingProvider(_StreamingProvider):
    def generate_stream(self, request):
        yield " "


@override_settings(DEBUG=True)
class StreamingChatTests(TestCase):
    @patch("core.ai.views.AIRouter", return_value=_StreamingRouter())
    def test_stream_sends_deltas_and_persists_final_assistant_message(self, _router):
        response = self.client.post("/api/ai/chat/stream/", {
            "prompt": "Say hello",
            "model": "gemini-3.8-flash",
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/event-stream"))
        body = b"".join(response.streaming_content).decode("utf-8")
        self.assertIn('"type": "delta"', body)
        self.assertIn("Hello", body)
        self.assertIn('"type": "done"', body)
        assistant = ChatMessage.objects.get(role=ChatMessage.Role.ASSISTANT)
        self.assertEqual(assistant.content, "Hello from SPECTRA")

    @patch("core.ai.views.AIRouter", return_value=_StreamingRouter())
    @patch("core.ai.views.search_web")
    def test_stream_sends_sources_and_persists_them(self, search, _router):
        search.return_value = {"state": "ok", "engine": "duckduckgo", "query": "latest news", "sources": [{"title": "Example", "url": "https://example.com", "snippet": "Verified snippet"}]}
        response = self.client.post("/api/ai/chat/stream/", {"prompt": "latest news", "model": "gemini-3.8-flash", "web_search": "on", "timezone": "Asia/Tehran"})
        body = b"".join(response.streaming_content).decode("utf-8")
        events = [json.loads(frame[5:].strip()) for frame in body.split("\n\n") if frame.startswith("data:")]
        self.assertEqual(events[0]["type"], "start")
        self.assertEqual(events[1]["type"], "sources")
        self.assertEqual(events[1]["sources"][0]["title"], "Example")
        self.assertEqual(events[-1]["type"], "done")
        assistant = ChatMessage.objects.get(role=ChatMessage.Role.ASSISTANT)
        self.assertEqual(assistant.sources[0]["title"], "Example")
        self.assertEqual(assistant.search_info["engine"], "duckduckgo")
        detail = self.client.get(f"/api/ai/conversations/{assistant.conversation_id}/")
        self.assertEqual(detail.json()["messages"][1]["sources"][0]["title"], "Example")

    @patch("core.ai.views.AIRouter", return_value=_StreamingRouter())
    def test_think_mode_is_sent_to_provider_and_persisted(self, _router):
        with patch.object(_StreamingProvider, "generate_stream", autospec=True) as stream:
            def generate(provider, request):
                self.assertTrue(request.thinking_mode)
                self.assertIn("THINK MODE IS ON", request.system_instruction)
                yield "A concise rationale"
            stream.side_effect = generate
            response = self.client.post("/api/ai/chat/stream/", {"prompt": "Analyze options", "model": "gemini-3.8-flash", "thinking_mode": "true"})
            events = [json.loads(frame[5:].strip()) for frame in b"".join(response.streaming_content).decode().split("\n\n") if frame.startswith("data:")]
        self.assertTrue(events[0]["thinking_mode"])
        self.assertTrue(events[-1]["thinking_mode"])
        assistant = ChatMessage.objects.get(role=ChatMessage.Role.ASSISTANT)
        self.assertTrue(assistant.thinking_mode)
        detail = self.client.get(f"/api/ai/conversations/{assistant.conversation_id}/")
        self.assertTrue(detail.json()["messages"][1]["thinking_mode"])

    @patch("core.ai.views.AIRouter", return_value=_StreamingRouter())
    def test_explicit_gpt_model_reports_missing_provider_instead_of_being_disabled(self, _router):
        response = self.client.post("/api/ai/chat/stream/", {"prompt": "hello", "model": "gpt-6-luna"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"], "ai_not_configured")

    @patch("core.ai.views.AIRouter")
    def test_explicit_gpt_model_streams_when_provider_is_configured(self, router):
        class OpenAI(_StreamingProvider):
            name = "openai"
        router.return_value.provider_for_model.return_value = OpenAI()
        response = self.client.post("/api/ai/chat/stream/", {"prompt": "hello", "model": "gpt-6-luna"})
        self.assertEqual(response.status_code, 200)
        body = b"".join(response.streaming_content).decode()
        self.assertIn('"type": "done"', body)
        self.assertEqual(ChatMessage.objects.get(role=ChatMessage.Role.ASSISTANT).model, "gpt-6-luna")

    @patch("core.ai.views.AIRouter")
    def test_empty_stream_returns_error_without_persisting_an_empty_assistant(self, router):
        router.return_value.provider_for_model.return_value = _EmptyStreamingProvider()
        response = self.client.post("/api/ai/chat/stream/", {"prompt": "hello", "model": "gemini-3.8-flash"})
        body = b"".join(response.streaming_content).decode("utf-8")
        events = [json.loads(frame[5:].strip()) for frame in body.split("\n\n") if frame.startswith("data:")]
        self.assertEqual(events[-1]["type"], "error")
        self.assertIn("پاسخ متنی", events[-1]["message"])
        self.assertNotIn("done", [item["type"] for item in events])
        self.assertFalse(ChatMessage.objects.filter(role=ChatMessage.Role.ASSISTANT).exists())

    @patch("core.ai.views.AIRouter", return_value=_StreamingRouter())
    @patch("core.ai.views.search_web")
    def test_stream_explicitly_off_does_not_search(self, search, _router):
        response = self.client.post("/api/ai/chat/stream/", {"prompt": "latest news", "model": "gemini-3.8-flash", "web_search": "off"})
        b"".join(response.streaming_content)
        search.assert_not_called()
