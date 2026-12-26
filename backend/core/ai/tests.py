from django.test import SimpleTestCase, TestCase, override_settings
from unittest.mock import patch
from types import SimpleNamespace
from django.core.files.uploadedfile import SimpleUploadedFile
from .files import prepare_upload
from .exceptions import ProviderNotConfigured, ProviderRateLimitError, ProviderAuthenticationError
from .router import AIRouter
from .types import AIRequest, AIResponse

class FakeProvider:
    def __init__(self,response=None,error=None,configured=True): self.response,self.error,self.configured=response,error,configured
    def is_configured(self): return self.configured
    def generate(self,request):
        if self.error: raise self.error
        return self.response

class AIRouterTests(SimpleTestCase):
    def test_routes_to_default_provider(self):
        router=AIRouter({"primary":FakeProvider(AIResponse("ok","fake","test"))},"primary",[])
        self.assertEqual(router.generate(AIRequest("hello")).text,"ok")
    def test_falls_back_after_rate_limit(self):
        primary=FakeProvider(error=ProviderRateLimitError()); backup=FakeProvider(AIResponse("fallback","backup","backup-model"))
        result=AIRouter({"primary":primary,"backup":backup},"primary",["backup"]).generate(AIRequest("hello"))
        self.assertEqual(result.text,"fallback"); self.assertEqual(result.raw_metadata["fallback_attempts"],1)
    def test_missing_keys_fail_cleanly(self):
        with self.assertRaises(ProviderNotConfigured): AIRouter({"primary":FakeProvider(configured=False)},"primary",[]).generate(AIRequest("hello"))
    def test_auth_failure_does_not_fallback(self):
        primary=FakeProvider(error=ProviderAuthenticationError()); backup=FakeProvider(AIResponse("no","backup","model"))
        with self.assertRaises(ProviderAuthenticationError): AIRouter({"primary":primary,"backup":backup},"primary",["backup"]).generate(AIRequest("hello"))

    def test_model_provider_routing_does_not_depend_on_catalogue_availability(self):
        gemini = FakeProvider(configured=True)
        openai = FakeProvider(configured=True)
        router = AIRouter({"gemini": gemini, "openai": openai}, "gemini", [])
        self.assertEqual(router.provider_name_for_model("gpt-6-luna"), "openai")
        self.assertEqual(router.provider_name_for_model("gemini-3.8-flash"), "gemini")
        self.assertIsNone(router.provider_for_model("broken-or-unlisted-model"))

class AttachmentTests(SimpleTestCase):
    def test_text_upload_is_extracted(self):
        item=prepare_upload(SimpleUploadedFile("notes.txt",b"hello",content_type="text/plain"))
        self.assertEqual(item.mime_type,"text/plain"); self.assertIn(b"hello",item.data)
    def test_unsupported_upload_is_rejected(self):
        with self.assertRaises(ValueError): prepare_upload(SimpleUploadedFile("malware.exe",b"bad"))
    def test_large_upload_is_rejected(self):
        upload=SimpleNamespace(name="big.pdf",size=13*1024*1024)
        with self.assertRaises(ValueError): prepare_upload(upload)


@override_settings(DEBUG=True)
class AIModelCatalogTests(TestCase):
    @patch("core.ai.views.AIRouter")
    def test_configured_default_is_used_when_multiple_recommended_models_are_listed(self, router_cls):
        class Provider:
            model = "gemini-3.8-flash"
            def is_configured(self): return True
        router_cls.return_value._provider.return_value = Provider()
        router_cls.return_value.all_models.return_value = [
            {"id": "gemini-4-hydrogen", "group": "recommended", "provider": "gemini"},
            {"id": "gemini-3.8-flash", "group": "fast", "provider": "gemini"},
            {"id": "gpt-6-luna", "group": "recommended", "provider": "openai", "available": False},
        ]
        router_cls.return_value.registry = {"gemini": Provider}
        router_cls.return_value.default_provider = "gemini"
        response = self.client.get("/api/ai/models/")
        self.assertEqual(response.json()["default_model"], "gemini-3.8-flash")
        self.assertEqual([item["id"] for item in response.json()["models"]], ["gemini-4-hydrogen", "gemini-3.8-flash"])

    @patch("core.ai.views.AIRouter")
    def test_model_catalog_exposes_only_verified_models_and_default(self, router_cls):
        class Provider:
            model = "gemini-3.8-flash"
            def is_configured(self): return True
            def list_models(self):
                return [
                    {"id": "gemini-3.8-flash", "name": "Gemini 3.8 Flash", "group": "recommended", "provider": "gemini", "available": True, "verification_status": "smoke_tested"},
                    {"id": "gemini-3.5-flash-lite", "name": "Gemini 3.5 Flash Lite", "group": "fast", "provider": "gemini", "available": True, "verification_status": "smoke_tested"},
                ]
        router_cls.return_value._provider.return_value = Provider()
        router_cls.return_value.all_models.return_value = Provider().list_models()
        router_cls.return_value.registry = {"gemini": Provider}
        router_cls.return_value.default_provider = "gemini"
        response = self.client.get("/api/ai/models/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["default_model"], "gemini-3.8-flash")
        self.assertEqual([x["id"] for x in data["models"]], ["gemini-3.8-flash", "gemini-3.5-flash-lite"])
        self.assertEqual(data["catalog_status"], "api_key_catalogue")
        self.assertTrue(data["capabilities"]["chat"]["available"])

    @patch("core.ai.views.AIRouter")
    def test_paid_and_unverified_pricing_models_are_visible_but_never_selectable(self, router_cls):
        class Provider:
            model = "gemini-3.8-flash"
            def is_configured(self): return True
        router_cls.return_value._provider.return_value = Provider()
        router_cls.return_value.all_models.return_value = [
            {"id": "gpt-6-luna", "provider": "openai", "available": True},
            {"id": "gemini-3.1-pro-preview", "provider": "gemini", "available": True},
            {"id": "gemini-3.7-flash", "provider": "gemini", "available": True},
            {"id": "gemini-4-hydrogen", "provider": "gemini", "available": True},
        ]
        router_cls.return_value.registry = {"gemini": Provider, "openai": Provider}
        router_cls.return_value.default_provider = "gemini"
        data = self.client.get("/api/ai/models/").json()
        self.assertEqual([item["id"] for item in data["models"]], ["gemini-4-hydrogen"])
        self.assertEqual(data["models"][0]["pricing"], "free_tier")
        self.assertTrue(data["models"][0]["pricing_verified"])
        self.assertTrue(data["models"][0]["thinking_supported"])
        catalogue = {item["id"]: item for item in data["catalogue"]}
        self.assertEqual(catalogue["gpt-6-luna"]["availability"], "catalogue_listed_paid")
        self.assertEqual(catalogue["gpt-6-luna"]["catalogue_source"], "live_api")
        self.assertFalse(catalogue["gpt-6-luna"]["available"])
        self.assertEqual(catalogue["gemini-3.1-pro-preview"]["pricing"], "paid_api")
        self.assertFalse(catalogue["gemini-3.1-pro-preview"]["available"])
        self.assertEqual(catalogue["gemini-3.7-flash"]["availability"], "catalogue_listed_unverified")
        self.assertFalse(catalogue["gemini-3.7-flash"]["available"])
        self.assertTrue(data["capabilities"]["thinking"]["available"])

    @patch("core.ai.views.AIRouter")
    def test_unconfigured_provider_does_not_publish_phantom_default(self, router_cls):
        class Provider:
            model = "gemini-3.8-flash"
            def is_configured(self): return False
            def list_models(self): return []
        router_cls.return_value._provider.return_value = Provider()
        router_cls.return_value.all_models.return_value = []
        router_cls.return_value.registry = {"gemini": Provider}
        router_cls.return_value.default_provider = "gemini"
        response = self.client.get("/api/ai/models/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["models"], [])
        self.assertEqual(data["default_model"], "")
        self.assertFalse(data["capabilities"]["chat"]["available"])
        self.assertEqual(data["catalog_status"], "no_configured_models")
        self.assertTrue(data["catalogue"])
        self.assertTrue(all(item["available"] is False for item in data["catalogue"]))
        self.assertTrue(all(item["verification_status"] == "unverified" for item in data["catalogue"]))
        self.assertTrue({"gemini", "openai", "xai"}.issubset(data["providers"]))
        self.assertTrue(any(item["provider"] == "openai" for item in data["catalogue"]))
        self.assertTrue(any(item["provider"] == "xai" for item in data["catalogue"]))


class GeminiVerifiedModelCatalogTests(SimpleTestCase):
    @patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"})
    @patch("core.ai.providers.gemini.genai.Client")
    def test_catalogue_uses_live_api_and_includes_all_chat_models(self, client):
        from core.ai.providers.gemini import GeminiProvider
        client.return_value.models.list.return_value = [
            SimpleNamespace(name="models/gemini-3.8-flash", supported_generation_methods=["generateContent"]),
            SimpleNamespace(name="models/gemini-3.1-pro-preview", supported_generation_methods=["generateContent"]),
            SimpleNamespace(name="models/gemini-3.5-flash-lite", supported_generation_methods=["generateContent"]),
            SimpleNamespace(name="models/gemini-3.8-live", supported_generation_methods=["generateContent"]),
            SimpleNamespace(name="models/gemini-embedding-001", supported_generation_methods=["embedContent"]),
        ]
        models = GeminiProvider().list_models()
        ids = [item["id"] for item in models]
        self.assertEqual(ids, ["gemini-3.8-flash", "gemini-3.1-pro-preview", "gemini-3.5-flash-lite"])
        self.assertEqual([item["verification_status"] for item in models], ["catalogue_listed"] * 3)
        self.assertEqual(models[1]["group"], "reasoning")
        self.assertEqual(models[1]["pricing"], "paid_api")
        self.assertEqual(models[2]["group"], "fast")
        self.assertNotIn("gemini-3.8-live", ids)
        client.return_value.models.list.assert_called_once()

    @patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"})
    @patch("core.ai.providers.gemini.genai.Client")
    def test_catalogue_failure_does_not_publish_stale_models(self, client):
        from core.ai.providers.gemini import GeminiProvider
        client.return_value.models.list.side_effect = RuntimeError("catalogue unavailable")
        self.assertEqual(GeminiProvider().list_models(), [])


class GeminiThinkingTests(SimpleTestCase):
    @patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"})
    @patch("core.ai.providers.gemini.genai.Client")
    def test_think_sets_high_thinking_without_exposing_private_thoughts(self, _client):
        from core.ai.providers.gemini import GeminiProvider
        from google.genai import types
        provider = GeminiProvider()
        config = provider._build_config(AIRequest("hello", model="gemini-3.5-flash-lite", thinking_mode=True))
        self.assertEqual(config.thinking_config.thinking_level, types.ThinkingLevel.HIGH)
        self.assertFalse(config.thinking_config.include_thoughts)
        self.assertIsNone(provider._build_config(AIRequest("hello", model="gemini-3.5-flash-lite")).thinking_config)
        self.assertIsNone(provider._build_config(AIRequest("hello", model="gemini-3.1-pro-preview", thinking_mode=True)).thinking_config)

    def test_private_thought_parts_are_never_streamed(self):
        from core.ai.providers.gemini import GeminiProvider
        chunk = SimpleNamespace(text="private and public", candidates=[SimpleNamespace(content=SimpleNamespace(parts=[SimpleNamespace(text="private", thought=True), SimpleNamespace(text="public", thought=False)]))])
        self.assertEqual(GeminiProvider._visible_text(chunk), "public")


class GeminiTransientRecoveryTests(SimpleTestCase):
    @patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"})
    @patch("core.ai.providers.gemini.time.sleep")
    @patch("core.ai.providers.gemini.genai.Client")
    def test_retries_a_transient_503_before_returning(self, client, sleep):
        from core.ai.providers.gemini import GeminiProvider
        class TemporaryUnavailable(Exception):
            status_code = 503
        client.return_value.models.generate_content.side_effect = [
            TemporaryUnavailable("503 UNAVAILABLE"),
            SimpleNamespace(text="recovered", usage_metadata=None),
        ]
        response = GeminiProvider().generate(AIRequest("hello", model="gemini-3.5-flash-lite"))
        self.assertEqual(response.text, "recovered")
        self.assertEqual(response.model, "gemini-3.5-flash-lite")
        self.assertEqual(client.return_value.models.generate_content.call_count, 2)
        sleep.assert_called_once_with(0.8)

    @patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"})
    @patch("core.ai.providers.gemini.time.sleep")
    @patch("core.ai.providers.gemini.genai.Client")
    def test_switches_to_alternate_model_after_repeated_503(self, client, sleep):
        from core.ai.providers.gemini import GeminiProvider
        class TemporaryUnavailable(Exception):
            status_code = 503
        client.return_value.models.generate_content.side_effect = [
            TemporaryUnavailable("503 UNAVAILABLE"),
            TemporaryUnavailable("503 UNAVAILABLE"),
            SimpleNamespace(text="alternate recovered", usage_metadata=None),
        ]
        response = GeminiProvider().generate(AIRequest("hello", model="gemini-3.5-flash-lite"))
        self.assertEqual(response.text, "alternate recovered")
        self.assertEqual(response.model, "gemini-3.8-flash")
        calls = client.return_value.models.generate_content.call_args_list
        self.assertEqual([call.kwargs["model"] for call in calls], [
            "gemini-3.5-flash-lite", "gemini-3.5-flash-lite", "gemini-3.8-flash"
        ])


class OpenAIProviderTests(SimpleTestCase):
    @patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"})
    @patch("core.ai.providers.openai.OpenAIProvider._request")
    def test_catalogue_returns_all_available_chat_gpt_models_in_priority_order(self, request):
        import json
        from io import BytesIO
        from core.ai.providers.openai import OpenAIProvider
        request.return_value.__enter__.return_value = BytesIO(json.dumps({
            "data": [
                {"id": "gpt-4o-mini"}, {"id": "gpt-6-luna"}, {"id": "gpt-6-astra"},
                {"id": "gpt-5.4-codex"}, {"id": "text-embedding-3-large"}, {"id": "gpt-4.1"},
                {"id": "gpt-5.4-2026-01-01"},
            ]
        }).encode())
        models = OpenAIProvider().list_models()
        ids = [item["id"] for item in models]
        self.assertEqual(ids, ["gpt-6-luna", "gpt-6-astra", "gpt-5.4-2026-01-01", "gpt-4.1", "gpt-4o-mini"])
        self.assertEqual(models[0]["verification_status"], "catalogue_listed")
        self.assertEqual(models[0]["pricing"], "paid_api")
        self.assertIn("gpt-6-astra", ids)
        self.assertIn("gpt-4o-mini", ids)
        self.assertNotIn("gpt-5.4-codex", ids)
        self.assertNotIn("text-embedding-3-large", ids)
        self.assertEqual(models[0]["group"], "recommended")

    @patch.dict("os.environ", {"OPENAI_API_KEY": ""})
    def test_openai_models_are_not_exposed_without_api_key(self):
        from core.ai.providers.openai import OpenAIProvider
        self.assertEqual(OpenAIProvider().list_models(), [])


class GeminiNetworkErrorClassificationTests(SimpleTestCase):
    def test_html_403_is_not_misreported_as_invalid_api_key(self):
        from core.ai.providers.gemini import GeminiProvider
        from core.ai.exceptions import ProviderRequestError
        class HtmlForbidden(Exception):
            status_code = 403
        error = HtmlForbidden("<html>403 Forbidden</html>")
        with self.assertRaises(ProviderRequestError):
            GeminiProvider._translate_error(error)
