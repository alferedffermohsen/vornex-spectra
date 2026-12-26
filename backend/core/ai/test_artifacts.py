import base64
import io
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pymupdf as fitz
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image

from .artifacts import artifact_intent, create_artifact, image_bytes, pdf_bytes
from .catalogue import account_entitlement, candidate_models, model_allowed, model_metadata, thinking_supported
from .files import prepare_upload
from .providers.openai import OpenAIProvider
from .providers.xai import XAIProvider
from .types import AIRequest


class ArtifactRenderingTests(SimpleTestCase):
    def test_intent_distinguishes_explicit_generation_from_capability_questions(self):
        self.assertEqual(artifact_intent("لطفاً یک PDF بساز: گزارش فروش"), "pdf")
        self.assertEqual(artifact_intent("Generate a chart: A: 10, B: 20"), "image")
        self.assertIsNone(artifact_intent("آیا می‌توانی PDF بسازی؟"))
        self.assertIsNone(artifact_intent("Can you generate an image?"))
        self.assertIsNone(artifact_intent("این PDF را تحلیل کن"))

    def test_pdf_is_a_real_document_with_persian_font_and_multiple_pages(self):
        data = pdf_bytes("گزارش فروش", "\n".join(["فروش این ماه افزایش داشت."] * 75))
        self.assertTrue(data.startswith(b"%PDF-"))
        with fitz.open(stream=data, filetype="pdf") as document:
            self.assertGreaterEqual(document.page_count, 2)
            self.assertTrue(document[0].get_fonts())
            self.assertIn("SPECTRA", document[0].get_text())

    def test_image_is_a_real_png_and_chart_values_are_rendered(self):
        data = image_bytes("Sales", "A: 10, B: 20")
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(image.size, (1200, 760))
            image.verify()

    def test_missing_content_and_photorealistic_requests_are_honest(self):
        artifact, notice = create_artifact("pdf", "یک PDF بساز")
        self.assertIsNone(artifact)
        self.assertIn("متن", notice)
        artifact, notice = create_artifact("image", "یک عکس واقع‌گرایانه از غروب بساز")
        self.assertIsNone(artifact)
        self.assertIn("مدل تصویری", notice)


class FileReadingTests(SimpleTestCase):
    def test_real_image_signatures_and_utf8_text_are_accepted(self):
        output = io.BytesIO()
        Image.new("RGB", (8, 8), "blue").save(output, format="PNG")
        item = prepare_upload(SimpleUploadedFile("sample.png", output.getvalue(), content_type="image/png"))
        self.assertEqual(item.mime_type, "image/png")
        text = prepare_upload(SimpleUploadedFile("notes.txt", "سلام\nخط دوم".encode(), content_type="text/plain"))
        self.assertIn(b"\n", text.data)
        self.assertNotIn(b"\\n", text.data)

    def test_pdf_text_is_extracted_and_page_number_is_preserved(self):
        with fitz.open() as document:
            page = document.new_page()
            page.insert_text((72, 72), "SPECTRA evidence on page one")
            data = document.tobytes()
        item = prepare_upload(SimpleUploadedFile("evidence.pdf", data, content_type="application/octet-stream"))
        self.assertEqual(item.mime_type, "application/pdf")
        self.assertIn("[Page 1]", item.text)
        self.assertIn("SPECTRA evidence", item.text)
        self.assertIn("1 page", item.note)

    def test_scanned_pdf_has_a_safe_visual_preview(self):
        image = io.BytesIO()
        Image.new("RGB", (80, 80), "red").save(image, format="PNG")
        with fitz.open() as document:
            page = document.new_page(width=150, height=150)
            page.insert_image(fitz.Rect(10, 10, 90, 90), stream=image.getvalue())
            data = document.tobytes()
        item = prepare_upload(SimpleUploadedFile("scan.pdf", data, content_type="application/pdf"))
        self.assertFalse(item.text)
        self.assertEqual(len(item.previews), 1)
        self.assertIn("No extractable text", item.note)
        self.assertTrue(item.previews[0].startswith(b"\x89PNG"))


class ProviderCapabilityTests(SimpleTestCase):
    @patch.dict("os.environ", {"XAI_API_KEY": "test", "AI_VERIFIED_FREE_MODEL_ENTITLEMENTS": ""})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_xai_catalogue_lists_chat_and_image_models_without_assuming_free(self, request):
        request.return_value.__enter__.return_value = io.BytesIO(json.dumps({"data": [
            {"id": "grok-4.3"}, {"id": "grok-4.7"}, {"id": "grok-4.6"}, {"id": "grok-4.5"}, {"id": "grok-3"}, {"id": "grok-imagine-image"},
        ]}).encode())
        models = XAIProvider().list_models()
        self.assertEqual([item["id"] for item in models if item["capability"] == "chat"], ["grok-4.7", "grok-4.6", "grok-4.5", "grok-4.3", "grok-3"])
        self.assertTrue(all(item["pricing"] == "paid_api" for item in models))
        self.assertTrue(models[0]["thinking_supported"])
        self.assertTrue(any(item["id"] == "grok-imagine-image" and item["capability"] == "image" for item in models))
        self.assertTrue(all(model_allowed(item) for item in models))
        self.assertTrue(all(item["available"] for item in candidate_models("xai", True)))

    @patch.dict("os.environ", {"AI_VERIFIED_FREE_MODEL_ENTITLEMENTS": ""})
    def test_known_models_are_visible_for_every_provider_without_entitlement(self):
        for provider in ("gemini", "openai", "xai"):
            candidates = candidate_models(provider, False)
            self.assertTrue(candidates)
            self.assertTrue(all(item["provider"] == provider and item["available"] is True for item in candidates))
        self.assertIn("gpt-6.1-terra", [item["id"] for item in candidate_models("openai")])
        self.assertIn("grok-4.5", [item["id"] for item in candidate_models("xai")])
        self.assertIn("gemini-4-carbon", [item["id"] for item in candidate_models("gemini")])

    @patch.dict("os.environ", {"AI_VERIFIED_FREE_MODEL_ENTITLEMENTS": "openai:gpt-6-luna,xai:grok-4.7", "AI_FREE_ENTITLEMENT_EXPIRES_AT": "2999-01-01T00:00:00Z"})
    def test_explicit_account_entitlement_is_distinct_from_public_free_tier(self):
        self.assertTrue(account_entitlement("openai", "gpt-6-luna"))
        self.assertTrue(model_allowed({"id": "gpt-6-luna"}))
        self.assertEqual(model_metadata("openai", "gpt-6-luna")["pricing"], "account_entitlement")
        self.assertTrue(thinking_supported("xai", "grok-4.7"))
        self.assertTrue(model_allowed({"id": "grok-4.6"}))

    @patch.dict("os.environ", {"AI_VERIFIED_FREE_MODEL_ENTITLEMENTS": "openai:gpt-6-luna", "AI_FREE_ENTITLEMENT_EXPIRES_AT": "2000-01-01"})
    def test_expired_entitlement_only_changes_optional_metadata(self):
        self.assertFalse(account_entitlement("openai", "gpt-6-luna"))
        self.assertTrue(model_allowed({"id": "gpt-6-luna"}))

    @patch.dict("os.environ", {"XAI_API_KEY": "test", "AI_VERIFIED_FREE_MODEL_ENTITLEMENTS": "xai:grok-4.7", "AI_FREE_ENTITLEMENT_EXPIRES_AT": ""})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_xai_stream_only_exposes_visible_text_and_honors_think(self, request):
        request.return_value.__enter__.return_value = io.BytesIO(b'event: response.output_text.delta\ndata: {"type":"response.output_text.delta","delta":"hello"}\n\nevent: response.reasoning.delta\ndata: {"type":"response.reasoning.delta","delta":"private"}\n\nevent: response.completed\ndata: {"type":"response.completed","response":{"model":"grok-4.7"}}\n\n')
        provider = XAIProvider()
        output = list(provider.generate_stream(AIRequest("question", model="grok-4.7", thinking_mode=True)))
        self.assertEqual(output, ["hello"])
        payload = request.call_args.args[1]
        self.assertFalse(payload["store"])
        self.assertEqual(payload["reasoning"], {"effort": "high"})
        self.assertEqual(provider.last_stream_model, "grok-4.7")

    @patch.dict("os.environ", {"OPENAI_API_KEY": "test"})
    def test_luna_think_uses_provider_supported_reasoning_effort(self):
        provider = OpenAIProvider()
        self.assertEqual(provider._payload(AIRequest("question", model="gpt-6-luna", thinking_mode=True))["reasoning_effort"], "high")
        self.assertEqual(provider._payload(AIRequest("question", model="gpt-6-luna"))["reasoning_effort"], "none")

    @patch.dict("os.environ", {"XAI_API_KEY": "test", "OPENAI_API_KEY": "test", "AI_VERIFIED_FREE_MODEL_ENTITLEMENTS": ""})
    @patch("core.ai.providers.xai.XAIProvider._request")
    @patch("core.ai.providers.openai.OpenAIProvider._request")
    def test_configured_chat_providers_can_call_inference_without_entitlement(self, openai_request, xai_request):
        openai_request.return_value.__enter__.return_value = io.BytesIO(b'{"choices":[{"message":{"content":"OpenAI"}}]}')
        xai_request.return_value.__enter__.return_value = io.BytesIO(b'{"output":[{"type":"message","content":[{"type":"output_text","text":"Grok"}]}]}')
        self.assertEqual(OpenAIProvider().generate(AIRequest("question", model="gpt-6-luna")).text, "OpenAI")
        self.assertEqual(XAIProvider().generate(AIRequest("question", model="grok-4.7")).text, "Grok")
        openai_request.assert_called_once()
        xai_request.assert_called_once()

    @patch.dict("os.environ", {"XAI_API_KEY": "test", "AI_VERIFIED_FREE_MODEL_ENTITLEMENTS": ""})
    @patch("core.ai.providers.xai.XAIProvider._request")
    def test_image_model_can_be_called_without_entitlement(self, request):
        raw = b"image"
        request.return_value.__enter__.return_value = io.BytesIO(json.dumps({"data": [{"b64_json": base64.b64encode(raw).decode()}]}).encode())
        self.assertEqual(XAIProvider().generate_image("test", "grok-imagine-image-2.0"), raw)


@override_settings(DEBUG=True)
class ArtifactChatTests(TestCase):
    def setUp(self):
        self.temp_storage = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_storage.cleanup)
        self.settings_override = override_settings(MEDIA_ROOT=Path(self.temp_storage.name))
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

    def router(self, router):
        router.return_value.all_models.return_value = []
        router.return_value.registry = {}
        router.return_value.default_provider = "gemini"
        router.return_value._provider.return_value = None

    @patch("core.ai.views.AIRouter")
    def test_local_pdf_works_without_a_paid_model_and_download_is_private(self, router):
        self.router(router)
        owner = get_user_model().objects.create_user(username="artifact-owner", password="test")
        other = get_user_model().objects.create_user(username="artifact-other", password="test")
        self.client.force_login(owner)
        response = self.client.post("/api/ai/chat/", {"prompt": "یک PDF بساز: گزارش خصوصی فروش"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["provider"], "local")
        self.assertEqual(data["artifacts"][0]["mime_type"], "application/pdf")
        download = self.client.get(data["artifacts"][0]["url"])
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Cache-Control"], "private, no-store")
        self.assertTrue(b"".join(download.streaming_content).startswith(b"%PDF-"))
        self.client.force_login(other)
        self.assertEqual(self.client.get(data["artifacts"][0]["url"]).status_code, 404)

    def test_capability_manifest_is_explicit_and_does_not_claim_external_actions(self):
        data = self.client.get("/api/ai/capabilities/").json()
        self.assertTrue(data["capabilities"]["pdf_generation"]["local"])
        self.assertIn("PDF", data["capabilities"]["files"]["formats"])
        self.assertFalse(data["capabilities"]["external_actions"]["available"])
        self.assertEqual(data["pricing_policy"], "provider_account")
        self.assertTrue(data["capabilities"]["image_generation"]["models"])

    @patch("core.ai.views.AIRouter")
    def test_stream_emits_artifact_and_persists_it(self, router):
        self.router(router)
        response = self.client.post("/api/ai/chat/stream/", {"prompt": "یک تصویر ساده بساز: کارت معرفی VORNEX"})
        self.assertEqual(response.status_code, 200)
        events = [json.loads(frame[5:].strip()) for frame in b"".join(response.streaming_content).decode().split("\n\n") if frame.startswith("data:")]
        self.assertIn("artifacts", [event["type"] for event in events])
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(events[-1]["artifacts"][0]["kind"], "image")
        detail = self.client.get(f"/api/ai/conversations/{events[-1]['conversation_id']}/")
        self.assertEqual(detail.json()["messages"][1]["artifacts"][0]["kind"], "image")

    @patch("core.ai.views.AIRouter")
    def test_local_artifact_works_when_conversation_model_is_no_longer_configured(self, router):
        from core.models import Conversation
        self.router(router)
        router.return_value.provider_for_model.return_value = None
        owner = get_user_model().objects.create_user(username="artifact-stale", password="test")
        self.client.force_login(owner)
        conversation = Conversation.objects.create(owner=owner, title="Prior chat", selected_model="gemini-3.8-flash")
        response = self.client.post("/api/ai/chat/", {"prompt": "Create PDF: retained content", "conversation_id": str(conversation.id)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["provider"], "local")
        self.assertEqual(response.json()["artifacts"][0]["kind"], "pdf")
