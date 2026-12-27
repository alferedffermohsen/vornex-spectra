import base64
import json
import logging
import os
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from ..base import AIProvider
from ..catalogue import chat_model, group_for, image_model, model_allowed, model_metadata, preferred_rank, thinking_supported
from ..exceptions import ProviderAuthenticationError, ProviderNotConfigured, ProviderRateLimitError, ProviderRequestError, ProviderUnavailableError
from ..files import attachment_content
from ..types import AIResponse

logger = logging.getLogger(__name__)


class XAIProvider(AIProvider):
    name = "xai"
    API = "https://api.x.ai/v1"
    DEFAULT_MODEL = "grok-4.7"
    CATALOGUE_MESSAGES = {
        "authentication_failed": "xAI دسترسی را تأیید نکرد؛ ممکن است سطح دسترسی حساب یا شبکهٔ سرور محدود باشد.",
        "network_blocked": "درخواست فهرست Grok با پاسخ HTML رد شد؛ ممکن است شبکهٔ سرور یا لایهٔ دسترسی مسیر را محدود کرده باشد. اعتبار کلید تأیید نشد؛ مدل‌های شناخته‌شده قابل انتخاب‌اند.",
        "rate_limited": "محدودیت درخواست یا اعتبار xAI فعال است؛ کمی بعد دوباره تلاش کن.",
        "endpoint_not_found": "مسیر فهرست مدل‌های xAI در دسترس نیست؛ مدل‌های شناخته‌شده همچنان قابل انتخاب‌اند.",
        "invalid_response": "پاسخ فهرست xAI معتبر نبود؛ مدل‌های شناخته‌شده همچنان قابل انتخاب‌اند.",
        "connection_failed": "ارتباط با فهرست xAI برقرار نشد یا زمان آن تمام شد؛ مدل‌های شناخته‌شده همچنان قابل انتخاب‌اند.",
        "no_models": "xAI مدلی برای این بخش برنگرداند؛ مدل‌های شناخته‌شده همچنان قابل انتخاب‌اند.",
        "provider_error": "فهرست زندهٔ xAI در دسترس نیست؛ مدل‌های شناخته‌شده همچنان قابل انتخاب‌اند.",
    }

    def __init__(self):
        self.api_key = os.getenv("XAI_API_KEY", "").strip()
        configured_model = os.getenv("XAI_MODEL", "").strip()
        self.explicit_model = bool(configured_model)
        self.model = configured_model or self.DEFAULT_MODEL
        self.timeout = int(os.getenv("XAI_HTTP_TIMEOUT_SECONDS", "90"))
        self.last_stream_model = self.model
        self.catalogue_diagnostics = {}

    def is_configured(self):
        return bool(self.api_key)

    def _request(self, path, payload=None, stream=False, timeout=None):
        data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
        headers = {"Authorization": "Bearer " + self.api_key, "Accept": "text/event-stream" if stream else "application/json",
                   "User-Agent": "VORNEX-SPECTRA/1.0"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.API + path, data=data, headers=headers, method="POST" if payload is not None else "GET",
        )
        try:
            return urllib.request.urlopen(request, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as exc:
            logger.warning("xAI API failed: status=%s", exc.code)
            if exc.code in (401, 403):
                html = False
                if exc.code == 403:
                    headers = getattr(exc, "headers", None) or {}
                    content_type = (headers.get("Content-Type") or headers.get("content-type") or "").lower()
                    html = "text/html" in content_type or "application/xhtml" in content_type
                    if not html:
                        try:
                            sample = exc.read(512)
                            if isinstance(sample, bytes):
                                sample = sample.decode("utf-8", "replace")
                            html = isinstance(sample, str) and bool(re.search(r"<\s*(?:!doctype\s+html|html|head)\b", sample, re.I))
                        except (OSError, ValueError, AttributeError):
                            pass
                error = ProviderAuthenticationError("xAI دسترسی را تأیید نکرد (HTTP %s)؛ ممکن است سطح دسترسی حساب یا شبکهٔ سرور محدود باشد." % exc.code)
                if html:
                    error.catalogue_code = "network_blocked"
            elif exc.code == 429:
                error = ProviderRateLimitError("محدودیت درخواست یا اعتبار xAI فعال شده است.")
            elif exc.code == 404:
                error = ProviderRequestError("مسیر یا مدل درخواستی در xAI پیدا نشد (HTTP 404).")
            elif exc.code >= 500:
                error = ProviderUnavailableError("سرویس xAI موقتاً در دسترس نیست.")
            else:
                error = ProviderRequestError("xAI درخواست را نپذیرفت (HTTP %s)." % exc.code)
            error.status_code = exc.code
            try:
                exc.close()
            except (AttributeError, OSError):
                pass
            raise error from exc
        except (TimeoutError, OSError) as exc:
            raise ProviderUnavailableError("ارتباط با xAI برقرار نشد یا زمان آن تمام شد.") from exc

    @staticmethod
    def _catalogue_ids(payload, capability=None):
        if isinstance(payload, dict):
            raw = payload.get("models") if isinstance(payload.get("models"), list) else payload.get("data")
        else:
            raw = payload
        if not isinstance(raw, list):
            raise ValueError("invalid_catalogue_response")
        ids = set()
        for item in raw:
            if isinstance(item, str):
                model_id, aliases, output = item, [], []
            elif isinstance(item, dict):
                model_id = item.get("id") or item.get("model") or item.get("name")
                aliases = item.get("aliases") if isinstance(item.get("aliases"), list) else []
                output = item.get("output_modalities") or item.get("modalities") or []
            else:
                continue
            if not isinstance(model_id, str):
                continue
            model_id = model_id.strip().lower()
            if not model_id:
                continue
            if model_id.startswith("models/"):
                model_id = model_id.removeprefix("models/")
            aliases = [alias.strip().lower().removeprefix("models/") for alias in aliases if isinstance(alias, str) and alias.strip().lower().removeprefix("models/").startswith("grok-")]
            candidates = [model_id] if model_id.startswith("grok-") else []
            if model_id.startswith("grok-"):
                # Keep stable aliases for dated IDs, but avoid redundant -latest entries.
                base = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model_id)
                if base != model_id:
                    candidates.extend(alias for alias in aliases if alias == base or (not alias.endswith("-latest") and alias.startswith(base + "-")))
            else:
                candidates.extend(alias for alias in aliases if not alias.endswith("-latest") or alias.removesuffix("-latest") not in aliases)
            if isinstance(output, str):
                output = [output]
            if isinstance(output, list):
                output = {str(value).lower() for value in output if isinstance(value, str)}
            else:
                output = set()
            for candidate in candidates:
                if not (chat_model("xai", candidate) or image_model("xai", candidate)):
                    continue
                if capability == "chat" and (not chat_model("xai", candidate) or (output and not output.intersection({"text", "output_text"}))):
                    continue
                if capability == "image" and (not image_model("xai", candidate) or (output and not output.intersection({"image", "output_image"}))):
                    continue
                ids.add(candidate)
        return ids

    @staticmethod
    def _http_status(exc):
        status = getattr(exc, "status_code", None) or getattr(exc, "status", None) or getattr(exc, "code", None) or getattr(getattr(exc, "__cause__", None), "code", None)
        return status if isinstance(status, int) and 100 <= status <= 599 else None

    @classmethod
    def _catalogue_error(cls, exc):
        status = cls._http_status(exc)
        if getattr(exc, "catalogue_code", None) == "network_blocked":
            return "network_blocked"
        if isinstance(exc, ProviderAuthenticationError) or status in (401, 403):
            return "authentication_failed"
        if isinstance(exc, ProviderRateLimitError) or status == 429:
            return "rate_limited"
        if status == 404:
            return "endpoint_not_found"
        if isinstance(exc, (ValueError, TypeError)) or isinstance(exc, ProviderRequestError) and status in (400, 422):
            return "invalid_response"
        if isinstance(exc, (TimeoutError, OSError, ProviderUnavailableError)):
            return "connection_failed" if not status else "provider_error"
        return "provider_error"

    def _catalogue(self, path, capability=None):
        try:
            with self._request(path, timeout=max(1, min(self.timeout, 5))) as response:
                status = self._http_status(response) or 200
                payload = json.load(response)
            return self._catalogue_ids(payload, capability), None, status
        except Exception as exc:
            return set(), self._catalogue_error(exc), self._http_status(exc)

    def list_models(self):
        if not self.is_configured():
            self.catalogue_diagnostics = {"catalogue_status": "not_configured", "catalogue_error": "", "catalogue_message": "", "catalogue_sources": []}
            return []
        ids, sources, errors, endpoint_states = set(), [], {}, {}
        generic, generic_error, generic_status = self._catalogue("/models")
        endpoint_states["models"] = {"http_status": generic_status, "error": generic_error or ""}
        if generic:
            ids.update(generic)
            sources.append("models")
        if generic_error:
            errors["models"] = generic_error
        chat = any(chat_model(self.name, model) for model in ids)
        images = any(image_model(self.name, model) for model in ids)
        endpoints = []
        if not chat:
            endpoints.append(("chat", "/language-models"))
        if not images:
            endpoints.append(("image", "/image-generation-models"))
        if endpoints:
            with ThreadPoolExecutor(max_workers=len(endpoints)) as executor:
                results = list(executor.map(lambda item: self._catalogue(item[1], item[0]), endpoints))
            for (capability, path), (items, error, http_status) in zip(endpoints, results):
                endpoint_states[capability] = {"http_status": http_status, "error": error or ""}
                if items:
                    ids.update(items)
                    sources.append(path.lstrip("/"))
                if error:
                    errors[capability] = error
        chat = any(chat_model(self.name, model) for model in ids)
        images = any(image_model(self.name, model) for model in ids)
        status = "available" if chat and images else "partial" if ids else "unavailable"
        priority = ("authentication_failed", "network_blocked", "rate_limited", "connection_failed", "provider_error", "endpoint_not_found", "invalid_response")
        if status == "partial":
            error = errors.get("chat" if not chat else "image") or "no_models"
        else:
            relevant = list(errors.values())
            error = next((code for code in priority if code in relevant), "no_models" if not ids else "")
        if status == "available":
            error = ""
        matching = [state.get("http_status") for state in endpoint_states.values() if state.get("error") == error and state.get("http_status")]
        http_status = matching[0] if matching else None
        message = self.CATALOGUE_MESSAGES.get(error, "")
        if message and http_status:
            message = f"{message} (HTTP {http_status})"
        if status == "partial" and chat and not images and error == "endpoint_not_found":
            message = "فهرست گفت‌وگوی Grok در دسترس است؛ فهرست تصویر موقتاً در دسترس نیست و مدل‌های شناخته‌شده همچنان قابل انتخاب‌اند."
        self.catalogue_diagnostics = {"catalogue_status": status, "catalogue_error": error,
                                      "catalogue_message": message, "catalogue_sources": sources,
                                      "catalogue_http_status": http_status, "catalogue_endpoints": endpoint_states,
                                      "chat_catalogue_status": "available" if chat else "unavailable",
                                      "image_catalogue_status": "available" if images else "unavailable"}
        if not ids:
            logger.warning("xAI model catalogue unavailable: %s", error)
        elif status == "partial":
            logger.info("xAI model catalogue partially available: %s", error)
        return [dict(model_metadata(self.name, model, group=group_for(self.name, model)), availability="catalogue_listed")
                for model in sorted(ids, key=lambda model: preferred_rank(self.name, model))]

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
            base = model.split("-latest")[0]
            effort = ("medium" if base.startswith("grok-4.3") else "high") if request.thinking_mode else "low"
            payload["reasoning"] = {"effort": effort}
        if request.task == "website_opportunity_analysis":
            payload["text"] = {"format": {"type": "json_object"}}
        return payload

    @staticmethod
    def _visible_text(data):
        if not isinstance(data, dict):
            return
        output = data.get("output") if isinstance(data.get("output"), list) else []
        found = False
        for item in output:
            if not isinstance(item, dict) or item.get("type") != "message":
                continue
            parts = item.get("content") if isinstance(item.get("content"), list) else []
            for part in parts:
                if isinstance(part, dict) and part.get("type") == "output_text" and isinstance(part.get("text"), str):
                    found = True
                    yield part["text"]
        if not found and isinstance(data.get("output_text"), str):
            yield data["output_text"]

    @staticmethod
    def _stream_events(response):
        event_type = ""
        data_lines = []
        for raw in response:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", "replace")
            if not isinstance(raw, str):
                continue
            line = raw.rstrip("\r\n")
            if not line:
                if data_lines:
                    try:
                        event = json.loads("\n".join(data_lines))
                        if isinstance(event, dict):
                            yield event.get("type") or event_type, event
                    except (ValueError, TypeError):
                        pass
                event_type, data_lines = "", []
            elif line.startswith("event:"):
                event_type = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            try:
                event = json.loads("\n".join(data_lines))
                if isinstance(event, dict):
                    yield event.get("type") or event_type, event
            except (ValueError, TypeError):
                pass

    def generate_image(self, prompt, model):
        if not self.is_configured():
            raise ProviderNotConfigured("XAI_API_KEY تنظیم نشده است.")
        if not image_model(self.name, model):
            raise ProviderRequestError("این مدل تصویری Grok پشتیبانی نمی‌شود.")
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
        if not chat_model(self.name, payload["model"]) or not model_allowed({"id": payload["model"], "provider": self.name}):
            raise ProviderRequestError("این مدل Grok برای گفتگو پشتیبانی نمی‌شود.")
        with self._request("/responses", payload) as response:
            data = json.load(response)
        usage = data.get("usage") if isinstance(data, dict) and isinstance(data.get("usage"), dict) else {}
        return AIResponse(text="".join(self._visible_text(data)), provider=self.name,
                          model=(data.get("model") if isinstance(data, dict) else None) or payload["model"],
                          input_tokens=usage.get("input_tokens", 0), output_tokens=usage.get("output_tokens", 0),
                          total_tokens=usage.get("total_tokens", 0), request_id=data.get("id") if isinstance(data, dict) else None)

    def generate_stream(self, request):
        if not self.is_configured():
            raise ProviderNotConfigured("XAI_API_KEY تنظیم نشده است.")
        payload = self._payload(request, stream=True)
        if not chat_model(self.name, payload["model"]) or not model_allowed({"id": payload["model"], "provider": self.name}):
            raise ProviderRequestError("این مدل Grok برای گفتگو پشتیبانی نمی‌شود.")
        self.last_stream_model = payload["model"]
        with self._request("/responses", payload, stream=True) as response:
            for kind, event in self._stream_events(response):
                if kind in {"error", "response.failed"}:
                    raise ProviderUnavailableError("پاسخ xAI با خطا متوقف شد.")
                if kind == "response.output_text.delta" and isinstance(event.get("delta"), str):
                    yield event["delta"]
                if kind in {"response.completed", "response.incomplete"} and isinstance(event.get("response"), dict):
                    self.last_stream_model = event["response"].get("model") or self.last_stream_model
                if kind == "response.completed":
                    return
