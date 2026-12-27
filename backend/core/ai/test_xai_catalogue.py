import io
import json
import urllib.error
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings

from .catalogue import thinking_supported
from .exceptions import ProviderAuthenticationError, ProviderRequestError, ProviderUnavailableError
from .providers.xai import XAIProvider
from .router import AIRouter
from .types import AIRequest


def response(data):
    return io.BytesIO(json.dumps(data).encode())


def failure(code):
    error = ProviderRequestError("safe message")
    error.status_code = code
    return error


class XAICatalogueTests(SimpleTestCase):
    @patch.dict("os.environ", {"XAI_API_KEY": "test", "XAI_MODEL": ""})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_dedicated_endpoints_recover_when_generic_catalogue_is_missing(self, request):
        def endpoint(path, **kwargs):
            if path == "/models":
                raise failure(404)
            if path == "/language-models":
                return response({"models": [{"id": "grok-4.7", "output_modalities": ["text"]}, {"id": "grok-4.5"}, {"id": "grok-voice", "output_modalities": ["audio"]}]})
            if path == "/image-generation-models":
                return response({"models": [{"id": "grok-imagine-image-2.0", "output_modalities": ["image"]}, {"id": "grok-imagine-video-1.5", "output_modalities": ["video"]}]})
            self.fail(path)
        request.side_effect = endpoint
        provider = XAIProvider()
        models = provider.list_models()
        self.assertEqual([item["id"] for item in models], ["grok-4.7", "grok-4.5", "grok-imagine-image-2.0"])
        self.assertEqual(provider.catalogue_diagnostics["catalogue_status"], "available")
        self.assertEqual(provider.catalogue_diagnostics["catalogue_error"], "")
        self.assertEqual(set(provider.catalogue_diagnostics["catalogue_sources"]), {"language-models", "image-generation-models"})
        self.assertEqual({call.args[0] for call in request.call_args_list}, {"/models", "/language-models", "/image-generation-models"})

    @patch.dict("os.environ", {"XAI_API_KEY": "test"})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_generic_catalogue_accepts_aliases_and_does_not_duplicate_known_ids(self, request):
        request.return_value = response({"data": [{"id": "latest", "aliases": ["grok-4.7"]}, {"id": "grok-4.7", "aliases": ["grok-4.7-latest"]}, {"id": "grok-imagine-image"}]})
        provider = XAIProvider()
        self.assertEqual([item["id"] for item in provider.list_models()], ["grok-4.7", "grok-imagine-image"])
        self.assertEqual(provider.catalogue_diagnostics["catalogue_sources"], ["models"])
        request.assert_called_once()

    @patch.dict("os.environ", {"XAI_API_KEY": "test"})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_partial_catalogue_preserves_chat_models_and_reports_image_failure(self, request):
        def endpoint(path, **kwargs):
            if path == "/models":
                return response({"data": [{"id": "grok-4.7"}]})
            if path == "/image-generation-models":
                raise failure(404)
            self.fail(path)
        request.side_effect = endpoint
        provider = XAIProvider()
        self.assertEqual([item["id"] for item in provider.list_models()], ["grok-4.7"])
        self.assertEqual(provider.catalogue_diagnostics["catalogue_status"], "partial")
        self.assertEqual(provider.catalogue_diagnostics["catalogue_error"], "endpoint_not_found")
        self.assertIn("مدل‌های شناخته‌شده", provider.catalogue_diagnostics["catalogue_message"])
        self.assertEqual(provider.catalogue_diagnostics["chat_catalogue_status"], "available")
        self.assertEqual(provider.catalogue_diagnostics["image_catalogue_status"], "unavailable")

    @patch.dict("os.environ", {"XAI_API_KEY": "test"})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_generic_catalogue_accepts_strings_and_dated_dynamic_models(self, request):
        def endpoint(path, **kwargs):
            if path == "/models":
                return response({"data": ["grok-9-preview", {"id": "models/grok-4.7-2026-12-23", "aliases": ["grok-4.7", "grok-4.7-latest"], "output_modalities": ["text"]}, {"id": "grok-imagine-image-9", "output_modalities": ["image"]}]})
            self.fail(path)
        request.side_effect = endpoint
        provider = XAIProvider()
        ids = {item["id"] for item in provider.list_models()}
        self.assertTrue({"grok-9-preview", "grok-4.7", "grok-4.7-2026-12-23", "grok-imagine-image-9"}.issubset(ids))
        self.assertNotIn("grok-4.7-latest", ids)
        self.assertEqual(provider.catalogue_diagnostics["chat_catalogue_status"], "available")
        self.assertEqual(provider.catalogue_diagnostics["image_catalogue_status"], "available")
        request.assert_called_once()

    @patch.dict("os.environ", {"XAI_API_KEY": "test"})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_malformed_generic_response_recovers_from_dedicated_endpoints(self, request):
        def endpoint(path, **kwargs):
            if path == "/models":
                return response({"unexpected": []})
            if path == "/language-models":
                return response({"data": [{"id": "grok-4.6"}]})
            if path == "/image-generation-models":
                return response({"models": [{"id": "grok-imagine-image"}]})
            self.fail(path)
        request.side_effect = endpoint
        provider = XAIProvider()
        self.assertEqual({item["id"] for item in provider.list_models()}, {"grok-4.6", "grok-imagine-image"})
        self.assertEqual(provider.catalogue_diagnostics["catalogue_status"], "available")

    @patch.dict("os.environ", {"XAI_API_KEY": "test"})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_authentication_is_distinguished_from_unconfigured_and_never_echoes_raw_errors(self, request):
        def endpoint(path, **kwargs):
            error = ProviderAuthenticationError("private upstream content: secret-token")
            error.status_code = 403
            raise error
        request.side_effect = endpoint
        provider = XAIProvider()
        self.assertEqual(provider.list_models(), [])
        self.assertTrue(provider.is_configured())
        self.assertEqual(provider.catalogue_diagnostics["catalogue_status"], "unavailable")
        self.assertEqual(provider.catalogue_diagnostics["catalogue_error"], "authentication_failed")
        self.assertNotIn("secret-token", json.dumps(provider.catalogue_diagnostics))
        self.assertIn("شبکه", provider.catalogue_diagnostics["catalogue_message"])

    @patch.dict("os.environ", {"XAI_API_KEY": ""})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_no_key_does_not_call_xai(self, request):
        provider = XAIProvider()
        self.assertEqual(provider.list_models(), [])
        self.assertEqual(provider.catalogue_diagnostics["catalogue_status"], "not_configured")
        request.assert_not_called()

    @patch.dict("os.environ", {"XAI_API_KEY": "test", "XAI_MODEL": ""})
    def test_key_alone_provides_a_default_model(self):
        provider = XAIProvider()
        self.assertEqual(provider.model, "grok-4.7")
        self.assertFalse(provider.explicit_model)
        self.assertEqual(provider._payload(AIRequest("hello"))["model"], "grok-4.7")

    @patch.dict("os.environ", {"XAI_API_KEY": "test", "XAI_MODEL": ""})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_generation_uses_default_and_top_level_output_text(self, request):
        request.return_value = response({"output_text": "سلام", "model": None, "usage": {"input_tokens": 2, "output_tokens": 3, "total_tokens": 5}})
        result = XAIProvider().generate(AIRequest("hello"))
        self.assertEqual(result.text, "سلام")
        self.assertEqual(result.model, "grok-4.7")
        self.assertEqual(result.total_tokens, 5)

    @patch.dict("os.environ", {"XAI_API_KEY": "test"})
    def test_thinking_effort_matches_documented_model_limits(self):
        provider = XAIProvider()
        self.assertEqual(provider._payload(AIRequest("hello", model="grok-4.3", thinking_mode=True))["reasoning"], {"effort": "medium"})
        self.assertEqual(provider._payload(AIRequest("hello", model="grok-4.5", thinking_mode=True))["reasoning"], {"effort": "high"})
        self.assertEqual(provider._payload(AIRequest("hello", model="grok-4.7-latest", thinking_mode=True))["reasoning"], {"effort": "high"})
        self.assertTrue(thinking_supported("xai", "grok-4.5"))
        self.assertTrue(thinking_supported("xai", "grok-4.7-latest"))

    @patch.dict("os.environ", {"XAI_API_KEY": "test"})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_stream_parses_crlf_and_final_frame_without_a_blank_line(self, request):
        request.return_value = io.BytesIO(b'event: response.output_text.delta\r\ndata: {"delta":"hello"}\r\n\r\nevent: response.reasoning.delta\r\ndata: {"delta":"private"}\r\n\r\nevent: response.completed\r\ndata: {"response":{"model":"grok-4.7"}}')
        provider = XAIProvider()
        self.assertEqual(list(provider.generate_stream(AIRequest("hello", model="grok-4.7"))), ["hello"])
        self.assertEqual(provider.last_stream_model, "grok-4.7")

    @patch.dict("os.environ", {"XAI_API_KEY": "test"})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_stream_failure_at_eof_is_not_silently_ignored(self, request):
        request.return_value = io.BytesIO(b'event: response.failed\ndata: {"error":{"message":"secret"}}')
        with self.assertRaises(ProviderUnavailableError):
            list(XAIProvider().generate_stream(AIRequest("hello", model="grok-4.7")))

    @patch.dict("os.environ", {"XAI_API_KEY": "test"})
    @patch("core.ai.providers.xai.urllib.request.urlopen")
    def test_http_error_status_is_available_but_body_is_not_exposed(self, urlopen):
        urlopen.side_effect = urllib.error.HTTPError("https://example.invalid", 403, "Forbidden", {}, io.BytesIO(b"secret-token"))
        provider = XAIProvider()
        with self.assertRaises(ProviderAuthenticationError) as caught:
            provider._request("/models")
        self.assertEqual(caught.exception.status_code, 403)
        self.assertNotIn("secret-token", str(caught.exception))
        self.assertEqual(urlopen.call_args.args[0].get_header("User-agent"), "VORNEX-SPECTRA/1.0")
        self.assertIsNone(urlopen.call_args.args[0].get_header("Content-type"))

    @patch.dict("os.environ", {"XAI_API_KEY": "test"})
    @patch("core.ai.providers.xai.urllib.request.urlopen")
    def test_html_403_is_distinguished_from_a_json_access_denial_without_exposing_body(self, urlopen):
        def denied(request, **kwargs):
            raise urllib.error.HTTPError("https://example.invalid", 403, "Forbidden", {"Content-Type": "text/html"}, io.BytesIO(b"<!DOCTYPE html><html>secret-token</html>"))
        urlopen.side_effect = denied
        provider = XAIProvider()
        self.assertEqual(provider.list_models(), [])
        self.assertEqual(provider.catalogue_diagnostics["catalogue_error"], "network_blocked")
        self.assertEqual(provider.catalogue_diagnostics["catalogue_http_status"], 403)
        self.assertIn("HTTP 403", provider.catalogue_diagnostics["catalogue_message"])
        self.assertIn("شبکه", provider.catalogue_diagnostics["catalogue_message"])
        self.assertEqual(provider.catalogue_diagnostics["catalogue_endpoints"]["chat"], {"http_status": 403, "error": "network_blocked"})
        self.assertNotIn("secret-token", json.dumps(provider.catalogue_diagnostics))

    @patch.dict("os.environ", {"XAI_API_KEY": "test"})
    @patch("core.ai.providers.xai.urllib.request.urlopen")
    def test_json_403_is_an_access_denial_not_a_confirmed_bad_key(self, urlopen):
        def denied(request, **kwargs):
            raise urllib.error.HTTPError("https://example.invalid", 403, "Forbidden", {"Content-Type": "application/json"}, io.BytesIO(b'{"error":"secret-token"}'))
        urlopen.side_effect = denied
        provider = XAIProvider()
        self.assertEqual(provider.list_models(), [])
        self.assertEqual(provider.catalogue_diagnostics["catalogue_error"], "authentication_failed")
        self.assertEqual(provider.catalogue_diagnostics["catalogue_http_status"], 403)
        self.assertNotIn("secret-token", json.dumps(provider.catalogue_diagnostics))

    @patch.dict("os.environ", {"XAI_API_KEY": "test"})
    @patch("core.ai.providers.xai.urllib.request.urlopen")
    def test_dedicated_language_endpoint_recovers_when_generic_is_html_blocked(self, urlopen):
        def endpoint(request, **kwargs):
            if request.full_url.endswith("/models"):
                raise urllib.error.HTTPError("https://example.invalid", 403, "Forbidden", {"Content-Type": "text/html"}, io.BytesIO(b"<html>private</html>"))
            if request.full_url.endswith("/language-models"):
                return response({"models": [{"id": "grok-4.7", "output_modalities": ["text"]}]})
            raise urllib.error.HTTPError("https://example.invalid", 404, "Not found", {}, io.BytesIO(b"private"))
        urlopen.side_effect = endpoint
        provider = XAIProvider()
        self.assertEqual([item["id"] for item in provider.list_models()], ["grok-4.7"])
        self.assertEqual(provider.catalogue_diagnostics["chat_catalogue_status"], "available")
        self.assertEqual(provider.catalogue_diagnostics["catalogue_endpoints"]["models"]["error"], "network_blocked")
        self.assertEqual(provider.catalogue_diagnostics["catalogue_endpoints"]["chat"]["http_status"], 200)


@override_settings(DEBUG=True)
class XAICatalogueAPITests(TestCase):
    @patch.dict("os.environ", {"XAI_API_KEY": "test", "XAI_MODEL": "grok-9-preview", "GEMINI_API_KEY": "test", "GEMINI_MODEL": "gemini-3.8-flash", "OPENAI_API_KEY": "", "AI_DEFAULT_PROVIDER": "gemini"})
    @patch("core.ai.providers.gemini.genai.Client")
    @patch("core.ai.providers.gemini.GeminiProvider.list_models", return_value=[])
    @patch("core.ai.providers.xai.XAIProvider.list_models", return_value=[{"id": "grok-9-preview", "provider": "xai", "available": True}])
    def test_configured_gemini_remains_default_even_when_xai_model_is_explicit(self, xai, gemini, client):
        data = self.client.get("/api/ai/models/").json()
        self.assertEqual(data["default_model"], "gemini-3.8-flash")
        self.assertTrue(any(item["id"] == "grok-9-preview" for item in data["models"]))
        configured = next(item for item in data["models"] if item["id"] == "gemini-3.8-flash")
        self.assertEqual(configured["catalogue_source"], "configured")

    @patch.dict("os.environ", {"XAI_API_KEY": "test", "XAI_MODEL": "", "GEMINI_API_KEY": "", "OPENAI_API_KEY": "", "AI_DEFAULT_PROVIDER": "gemini"})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_configured_xai_remains_selectable_when_all_catalogue_paths_fail(self, request):
        request.side_effect = ProviderUnavailableError("private upstream detail")
        data = self.client.get("/api/ai/models/").json()
        self.assertEqual(data["default_model"], "grok-4.7")
        self.assertEqual(data["catalog_status"], "catalogue_fallback")
        self.assertTrue(data["providers"]["xai"]["configured"])
        self.assertEqual(data["providers"]["xai"]["catalogue_status"], "unavailable")
        self.assertEqual(data["providers"]["xai"]["catalogue_error"], "connection_failed")
        self.assertEqual(data["providers"]["xai"]["catalogue_models"], 0)
        self.assertEqual(data["providers"]["xai"]["catalogue_http_status"], None)
        self.assertEqual(data["providers"]["xai"]["catalogue_endpoints"]["chat"], {"http_status": None, "error": "connection_failed"})
        self.assertEqual([item["id"] for item in data["models"]], ["grok-4.7", "grok-4.6", "grok-4.5", "grok-4.3"])
        self.assertTrue(all(item["available"] and item["verification_status"] == "curated" for item in data["models"]))
        self.assertNotIn("private upstream detail", json.dumps(data))

    @patch.dict("os.environ", {"XAI_API_KEY": "test", "XAI_MODEL": "grok-4.3", "GEMINI_API_KEY": "", "OPENAI_API_KEY": "", "AI_DEFAULT_PROVIDER": "gemini"})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_explicit_xai_model_is_used_without_duplicate_catalogue_entries(self, request):
        request.side_effect = ProviderUnavailableError("offline")
        data = self.client.get("/api/ai/models/").json()
        self.assertEqual(data["default_model"], "grok-4.3")
        ids = [item["id"] for item in data["models"]]
        self.assertEqual(ids.count("grok-4.3"), 1)

    @patch.dict("os.environ", {"XAI_API_KEY": "test", "GEMINI_API_KEY": "", "OPENAI_API_KEY": ""})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_router_reuses_provider_and_preserves_safe_diagnostics(self, request):
        request.side_effect = ProviderUnavailableError("offline")
        router = AIRouter()
        self.assertEqual(router.all_models(), [])
        self.assertEqual(router.catalogue_diagnostics["xai"]["catalogue_error"], "connection_failed")
        self.assertIs(router._provider("xai"), router._provider("xai"))
        self.assertEqual(router.status()["providers"]["xai"]["catalogue_status"], "unavailable")

    @patch.dict("os.environ", {"XAI_API_KEY": "test", "XAI_MODEL": "", "GEMINI_API_KEY": "", "OPENAI_API_KEY": "", "AI_DEFAULT_PROVIDER": "gemini"})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_chat_and_stream_share_configured_fallback_selection(self, request):
        def endpoint(path, payload=None, **kwargs):
            if path == "/responses":
                if kwargs.get("stream"):
                    return io.BytesIO(b'data: {"type":"response.output_text.delta","delta":"streamed"}\n\ndata: {"type":"response.completed","response":{"model":"grok-4.7"}}')
                return response({"output": [{"type": "reasoning", "summary": [{"text": "private"}]}, {"type": "message", "content": [{"type": "output_text", "text": "completed"}]}], "model": "grok-4.7"})
            raise ProviderUnavailableError("offline")
        request.side_effect = endpoint
        plain = self.client.post("/api/ai/chat/", data=json.dumps({"prompt": "Hello", "web_search": False}), content_type="application/json")
        self.assertEqual(plain.status_code, 200)
        self.assertEqual(plain.json()["model"], "grok-4.7")
        self.assertEqual(plain.json()["text"], "completed")
        stream = self.client.post("/api/ai/chat/stream/", data=json.dumps({"prompt": "Hello", "web_search": False}), content_type="application/json")
        self.assertEqual(stream.status_code, 200)
        events = [json.loads(frame[6:]) for frame in b"".join(stream.streaming_content).decode().split("\n\n") if frame.startswith("data: ")]
        self.assertEqual([event["type"] for event in events], ["start", "delta", "done"])
        self.assertEqual(events[1]["text"], "streamed")
        self.assertEqual(events[-1]["model"], "grok-4.7")
        self.assertEqual(events[-1]["provider"], "xai")
        self.assertEqual([call.args[1]["model"] for call in request.call_args_list if call.args[0] == "/responses"], ["grok-4.7", "grok-4.7"])

    @patch.dict("os.environ", {"XAI_API_KEY": "test", "XAI_MODEL": "", "GEMINI_API_KEY": "", "OPENAI_API_KEY": ""})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_selected_dynamic_grok_model_is_routed_without_catalogue_dependency(self, request):
        def endpoint(path, payload=None, **kwargs):
            if path == "/responses":
                self.assertEqual(payload["model"], "grok-9-preview")
                return response({"output_text": "dynamic", "model": "grok-9-preview"})
            self.fail(path)
        request.side_effect = endpoint
        result = self.client.post("/api/ai/chat/", data=json.dumps({"prompt": "Hello", "model": "grok-9-preview", "web_search": False}), content_type="application/json")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["model"], "grok-9-preview")
        self.assertEqual(result.json()["provider"], "xai")
        request.assert_called_once()
