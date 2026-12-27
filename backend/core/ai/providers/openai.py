import base64
import json
import logging
import os
import urllib.error
import urllib.request

from ..base import AIProvider
from ..catalogue import chat_model, group_for, image_model, model_allowed, model_metadata, preferred_rank, thinking_supported
from ..exceptions import ProviderAuthenticationError, ProviderNotConfigured, ProviderRateLimitError, ProviderUnavailableError, ProviderRequestError
from ..files import attachment_content
from ..types import AIRequest, AIResponse

logger = logging.getLogger(__name__)


class OpenAIProvider(AIProvider):
    name = "openai"
    API = "https://api.openai.com/v1"

    def __init__(self):
        self.api_key = os.getenv("OPENAI_API_KEY", "").strip()
        self.model = os.getenv("OPENAI_MODEL", "").strip()
        self.timeout = int(os.getenv("OPENAI_HTTP_TIMEOUT_SECONDS", "90"))
        self.last_stream_model = self.model

    def is_configured(self):
        return bool(self.api_key)

    def _request(self, path, payload=None, stream=False, timeout=None):
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(
            self.API + path, data=data,
            headers={"Authorization": "Bearer " + self.api_key, "Content-Type": "application/json",
                     "Accept": "text/event-stream" if stream else "application/json"},
            method="POST" if payload is not None else "GET",
        )
        try:
            return urllib.request.urlopen(request, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as exc:
            body = exc.read(2000).decode("utf-8", "replace")
            logger.warning("OpenAI API failed: status=%s body=%s", exc.code, body[:400])
            if exc.code in (401, 403):
                raise ProviderAuthenticationError("OpenAI authentication failed. Check OPENAI_API_KEY.") from exc
            if exc.code == 429:
                raise ProviderRateLimitError("OpenAI rate limit or quota reached.") from exc
            if exc.code >= 500:
                raise ProviderUnavailableError("OpenAI is temporarily unavailable.") from exc
            raise ProviderRequestError("OpenAI rejected the request (HTTP %s)." % exc.code) from exc
        except (TimeoutError, OSError) as exc:
            raise ProviderUnavailableError("OpenAI connection failed or timed out.") from exc

    def list_models(self):
        if not self.is_configured():
            return []
        try:
            with self._request("/models", timeout=min(self.timeout, 8)) as response:
                raw = json.load(response).get("data", [])
            ids = [item.get("id", "") for item in raw if isinstance(item, dict) and (chat_model(self.name, item.get("id")) or image_model(self.name, item.get("id")))]
            ids.sort(key=lambda model: preferred_rank(self.name, model))
            return [dict(model_metadata(self.name, model, group=group_for(self.name, model)),
                         availability="catalogue_listed") for model in dict.fromkeys(ids)]
        except Exception:
            logger.exception("Could not retrieve OpenAI model catalogue")
            return []

    @staticmethod
    def _content(request):
        content = [{"type": "text", "text": request.prompt}]
        for attachment in request.attachments:
            for kind, name, value in attachment_content(attachment):
                if kind == "image":
                    encoded = base64.b64encode(value).decode("ascii")
                    mime = attachment.mime_type if attachment.mime_type.startswith("image/") else "image/png"
                    content.append({"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (mime, encoded)}})
                else:
                    content.append({"type": "text", "text": value})
        return content

    def _payload(self, request, stream=False):
        messages = []
        if request.system_instruction:
            messages.append({"role": "system", "content": request.system_instruction})
        messages.append({"role": "user", "content": self._content(request)})
        model = request.model or self.model
        if not model:
            models = [item for item in self.list_models() if item.get("capability") == "chat"]
            if not models:
                raise ProviderRequestError("No supported OpenAI chat models are available for this API key.")
            model = models[0]["id"]
        payload = {"model": model, "messages": messages, "stream": stream}
        if thinking_supported(self.name, model):
            payload["reasoning_effort"] = "high" if request.thinking_mode else "none"
        if request.task == "website_opportunity_analysis":
            payload["response_format"] = {"type": "json_object"}
        return payload

    def generate_image(self, prompt, model):
        if not self.is_configured():
            raise ProviderNotConfigured("کلید OpenAI تنظیم نشده است.")
        if not image_model(self.name, model):
            raise ProviderRequestError("این مدل تصویری OpenAI پشتیبانی نمی‌شود.")
        payload = {"model": model, "prompt": prompt, "n": 1, "size": "1024x1024"}
        if model.startswith("dall-e-"):
            payload["response_format"] = "b64_json"
        with self._request("/images/generations", payload) as response:
            data = json.load(response)
        items = data.get("data") or []
        if not items or not isinstance(items[0], dict) or not items[0].get("b64_json"):
            raise ProviderUnavailableError("OpenAI تصویر قابل دریافت برنگرداند.")
        try:
            return base64.b64decode(items[0]["b64_json"], validate=True)
        except (ValueError, TypeError) as exc:
            raise ProviderUnavailableError("تصویر برگشتی OpenAI معتبر نبود.") from exc

    def generate(self, request):
        if not self.is_configured():
            raise ProviderNotConfigured("OPENAI_API_KEY is not configured.")
        payload = self._payload(request)
        if not chat_model(self.name, payload["model"]) or not model_allowed({"id": payload["model"], "provider": self.name}):
            raise ProviderRequestError("This model is not a supported OpenAI chat model.")
        with self._request("/chat/completions", payload) as response:
            data = json.load(response)
        choice = (data.get("choices") or [{}])[0]
        usage = data.get("usage") or {}
        return AIResponse(text=(choice.get("message") or {}).get("content", "") or "",
                          provider=self.name, model=data.get("model", request.model or self.model),
                          input_tokens=usage.get("prompt_tokens", 0), output_tokens=usage.get("completion_tokens", 0),
                          total_tokens=usage.get("total_tokens", 0), request_id=data.get("id"))

    def generate_stream(self, request):
        if not self.is_configured():
            raise ProviderNotConfigured("OPENAI_API_KEY is not configured.")
        payload = self._payload(request, stream=True)
        if not chat_model(self.name, payload["model"]) or not model_allowed({"id": payload["model"], "provider": self.name}):
            raise ProviderRequestError("This model is not a supported OpenAI chat model.")
        self.last_stream_model = payload["model"]
        with self._request("/chat/completions", payload, stream=True) as response:
            for raw_line in response:
                line = raw_line.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                try:
                    event = json.loads(data)
                    delta = (event.get("choices") or [{}])[0].get("delta") or {}
                    piece = delta.get("content")
                    if isinstance(piece, str) and piece:
                        yield piece
                except (ValueError, IndexError, AttributeError):
                    continue
