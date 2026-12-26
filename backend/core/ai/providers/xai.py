import base64
import json
import logging
import os
import urllib.error
import urllib.request

from ..base import AIProvider
from ..catalogue import chat_model, group_for, model_allowed, model_metadata, preferred_rank, thinking_supported
from ..exceptions import ProviderAuthenticationError, ProviderNotConfigured, ProviderRateLimitError, ProviderRequestError, ProviderUnavailableError
from ..files import attachment_content
from ..types import AIResponse

logger = logging.getLogger(__name__)


class XAIProvider(AIProvider):
    name = "xai"
    API = "https://api.x.ai/v1"

    def __init__(self):
        self.api_key = os.getenv("XAI_API_KEY", "").strip()
        self.model = os.getenv("XAI_MODEL", "").strip()
        self.timeout = int(os.getenv("XAI_HTTP_TIMEOUT_SECONDS", "90"))
        self.last_stream_model = self.model

    def is_configured(self):
        return bool(self.api_key)

    def _request(self, path, payload=None, stream=False, timeout=None):
        data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
        request = urllib.request.Request(
            self.API + path, data=data,
            headers={"Authorization": "Bearer " + self.api_key, "Content-Type": "application/json",
                     "Accept": "text/event-stream" if stream else "application/json"},
            method="POST" if payload is not None else "GET",
        )
        try:
            return urllib.request.urlopen(request, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as exc:
            logger.warning("xAI API failed: status=%s", exc.code)
            if exc.code in (401, 403):
                raise ProviderAuthenticationError("احراز هویت xAI انجام نشد؛ کلید و دسترسی مدل را بررسی کن.") from exc
            if exc.code == 429:
                raise ProviderRateLimitError("محدودیت درخواست یا اعتبار xAI فعال شده است.") from exc
            if exc.code == 404:
                raise ProviderRequestError("این مدل Grok برای کلید فعلی در دسترس نیست.") from exc
            if exc.code >= 500:
                raise ProviderUnavailableError("سرویس xAI موقتاً در دسترس نیست.") from exc
            raise ProviderRequestError("xAI درخواست را نپذیرفت (HTTP %s)." % exc.code) from exc
        except (TimeoutError, OSError) as exc:
            raise ProviderUnavailableError("ارتباط با xAI برقرار نشد یا زمان آن تمام شد.") from exc

    def list_models(self):
        if not self.is_configured():
            return []
        try:
            with self._request("/models", timeout=min(self.timeout, 8)) as response:
                raw = json.load(response).get("data", [])
            ids = [item.get("id", "") for item in raw if isinstance(item, dict) and chat_model(self.name, item.get("id"))]
            ids.sort(key=lambda model: preferred_rank(self.name, model))
            return [dict(model_metadata(self.name, model, group=group_for(self.name, model)), availability="catalogue_listed")
                    for model in dict.fromkeys(ids)]
        except Exception:
            logger.warning("Could not retrieve the xAI live model catalogue.")
            return []

    @staticmethod
    def _content(request):
        content = [{"type": "input_text", "text": request.prompt}]
        for attachment in request.attachments:
            for kind, name, value in attachment_content(attachment):
                if kind == "image":
                    encoded = base64.b64encode(value).decode("ascii")
                    mime = attachment.mime_type if attachment.mime_type.startswith("image/") else "image/png"
                    content.append({"type": "input_image", "image_url": "data:%s;base64,%s" % (mime, encoded), "detail": "high"})
                else:
                    content.append({"type": "input_text", "text": value})
        return content

    def _payload(self, request, stream=False):
        model = request.model or self.model
        if not model:
            raise ProviderRequestError("مدل Grok انتخاب نشده است.")
        if not chat_model(self.name, model):
            raise ProviderRequestError("این مدل Grok پشتیبانی نمی‌شود.")
        messages = []
        if request.system_instruction:
            messages.append({"role": "system", "content": request.system_instruction})
        messages.append({"role": "user", "content": self._content(request)})
        payload = {"model": model, "input": messages, "stream": stream, "store": False}
        if thinking_supported(self.name, model):
            payload["reasoning"] = {"effort": "high" if request.thinking_mode else "low"}
        if request.task == "website_opportunity_analysis":
            payload["text"] = {"format": {"type": "json_object"}}
        return payload

    @staticmethod
    def _visible_text(data):
        for item in data.get("output", []) if isinstance(data, dict) else []:
            if not isinstance(item, dict) or item.get("type") != "message":
                continue
            for part in item.get("content", []) or []:
                if isinstance(part, dict) and part.get("type") == "output_text" and isinstance(part.get("text"), str):
                    yield part["text"]

    def generate_image(self, prompt, model):
        if not self.is_configured():
            raise ProviderNotConfigured("XAI_API_KEY تنظیم نشده است.")
        from ..catalogue import XAI_IMAGE_MODELS, account_entitlement
        if model not in XAI_IMAGE_MODELS or not account_entitlement(self.name, model):
            raise ProviderRequestError("تولید تصویر Grok بدون تأیید دسترسی رایگان حساب مجاز نیست.")
        with self._request("/images/generations", {"model": model, "prompt": prompt, "n": 1, "response_format": "b64_json"}) as response:
            data = json.load(response)
        items = data.get("data") or []
        if not items or not isinstance(items[0], dict) or not items[0].get("b64_json"):
            raise ProviderUnavailableError("xAI تصویر قابل دریافت برنگرداند.")
        try:
            return base64.b64decode(items[0]["b64_json"], validate=True)
        except (ValueError, TypeError) as exc:
            raise ProviderUnavailableError("تصویر برگشتی xAI معتبر نبود.") from exc

    def generate(self, request):
        if not self.is_configured():
            raise ProviderNotConfigured("XAI_API_KEY تنظیم نشده است.")
        payload = self._payload(request)
        if not model_allowed({"id": payload["model"], "provider": self.name}):
            raise ProviderNotConfigured("این مدل Grok بدون تأیید دسترسی رایگان حساب قابل استفاده نیست.")
        with self._request("/responses", payload) as response:
            data = json.load(response)
        usage = data.get("usage") or {}
        return AIResponse(text="".join(self._visible_text(data)), provider=self.name,
                          model=data.get("model", request.model or self.model),
                          input_tokens=usage.get("input_tokens", 0), output_tokens=usage.get("output_tokens", 0),
                          total_tokens=usage.get("total_tokens", 0), request_id=data.get("id"))

    def generate_stream(self, request):
        if not self.is_configured():
            raise ProviderNotConfigured("XAI_API_KEY تنظیم نشده است.")
        payload = self._payload(request, stream=True)
        if not model_allowed({"id": payload["model"], "provider": self.name}):
            raise ProviderNotConfigured("این مدل Grok بدون تأیید دسترسی رایگان حساب قابل استفاده نیست.")
        self.last_stream_model = payload["model"]
        with self._request("/responses", payload, stream=True) as response:
            event_type = ""
            data_lines = []
            for raw in response:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if not line:
                    if data_lines:
                        try:
                            event = json.loads("\n".join(data_lines))
                        except ValueError:
                            event = {}
                        kind = event.get("type") or event_type
                        if kind == "error" or kind == "response.failed":
                            raise ProviderUnavailableError("پاسخ xAI با خطا متوقف شد.")
                        if kind == "response.output_text.delta" and isinstance(event.get("delta"), str):
                            yield event["delta"]
                        if kind in {"response.completed", "response.incomplete"} and isinstance(event.get("response"), dict):
                            self.last_stream_model = event["response"].get("model") or self.last_stream_model
                        if kind == "response.completed":
                            return
                    event_type, data_lines = "", []
                elif line.startswith("event:"):
                    event_type = line[6:].strip()
                elif line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
            if data_lines:
                try:
                    event = json.loads("\n".join(data_lines))
                    if event.get("type") == "response.output_text.delta" and isinstance(event.get("delta"), str):
                        yield event["delta"]
                except ValueError:
                    pass
