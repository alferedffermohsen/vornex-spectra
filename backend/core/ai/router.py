import os
import logging
from concurrent.futures import ThreadPoolExecutor

from .catalogue import image_model, model_allowed, provider_for_model
from .exceptions import AIError, ProviderNotConfigured, ProviderAuthenticationError, ProviderRateLimitError, ProviderUnavailableError
from .registry import build_provider_registry

logger = logging.getLogger(__name__)


class AIRouter:
    RETRYABLE = (ProviderRateLimitError, ProviderUnavailableError)

    def __init__(self, providers=None, default_provider=None, fallbacks=None):
        self.registry = providers if providers is not None else build_provider_registry()
        self.default_provider = default_provider or os.getenv("AI_DEFAULT_PROVIDER", "gemini")
        configured = os.getenv("AI_FALLBACK_PROVIDERS", "")
        self.fallbacks = fallbacks if fallbacks is not None else [x.strip() for x in configured.split(",") if x.strip()]
        self._instances = {}
        self.catalogue_diagnostics = {}

    def _provider(self, name):
        if name not in self._instances:
            factory = self.registry.get(name)
            self._instances[name] = (factory() if callable(factory) else factory) if factory is not None else None
        return self._instances[name]

    def provider_name_for_model(self, model):
        if not model:
            return None
        lowered = model.lower()
        if lowered.startswith("gemini-") and "gemini" in self.registry:
            provider = self._provider("gemini")
            return "gemini" if provider and provider.is_configured() else None
        if lowered.startswith(("gpt-", "dall-e-", "chatgpt-image-")) and "openai" in self.registry:
            provider = self._provider("openai")
            return "openai" if provider and provider.is_configured() else None
        if lowered.startswith("grok-") and "xai" in self.registry:
            provider = self._provider("xai")
            return "xai" if provider and provider.is_configured() else None
        return None

    def provider_for_model(self, model=None):
        if model:
            name = self.provider_name_for_model(model)
            return self._provider(name) if name else None
        return self._provider(self.default_provider)

    def all_models(self):
        def load(name):
            try:
                provider = self._provider(name)
                if not provider or not provider.is_configured():
                    return [], {"catalogue_status": "not_configured", "catalogue_error": "", "catalogue_message": "", "catalogue_sources": []}
                models = [item for item in provider.list_models() if isinstance(item, dict) and isinstance(item.get("id"), str)
                          and item["id"] and item.get("available", True) is not False]
                diagnostics = getattr(provider, "catalogue_diagnostics", {})
                if not isinstance(diagnostics, dict) or not diagnostics:
                    diagnostics = {"catalogue_status": "available" if models else "unavailable", "catalogue_error": "" if models else "provider_error",
                                   "catalogue_message": "" if models else "فهرست زندهٔ این ارائه‌دهنده در دسترس نیست؛ مدل‌های شناخته‌شده همچنان قابل انتخاب‌اند.",
                                   "catalogue_sources": ["models"] if models else []}
                return models, diagnostics
            except Exception:
                logger.exception("Could not load models for provider %s", name)
                return [], {"catalogue_status": "unavailable", "catalogue_error": "provider_error",
                            "catalogue_message": "فهرست زندهٔ این ارائه‌دهنده در دسترس نیست؛ مدل‌های شناخته‌شده همچنان قابل انتخاب‌اند.", "catalogue_sources": []}

        if not self.registry:
            self.catalogue_diagnostics = {}
            return []
        with ThreadPoolExecutor(max_workers=min(len(self.registry), 3)) as executor:
            results = list(executor.map(load, self.registry))
        self.catalogue_diagnostics = {name: diagnostics for name, (_, diagnostics) in zip(self.registry, results)}
        return [item for items, _ in results for item in items]

    def generate(self, request):
        selected_name = self.provider_name_for_model(request.model) if request.model else None
        if request.model and selected_name is None:
            raise ProviderNotConfigured("The selected model is not available for any configured provider.")
        if request.model and (not model_allowed({"id": request.model}) or image_model(provider_for_model(request.model), request.model)):
            raise ProviderNotConfigured("This model is not a supported chat model.")
        names = [selected_name] if selected_name else list(dict.fromkeys([self.default_provider, *self.fallbacks]))
        failures = []
        for name in names:
            current = self._provider(name)
            if current is None or not current.is_configured():
                failures.append((name, "not_configured"))
                continue
            if not request.model and getattr(current, "model", "") and not model_allowed({"id": current.model}):
                failures.append((name, "unsupported_model"))
                continue
            if not request.model and getattr(current, "model", "") and image_model(name, current.model):
                failures.append((name, "unsupported_model"))
                continue
            try:
                response = current.generate(request)
                response.raw_metadata["fallback_attempts"] = len(failures)
                return response
            except self.RETRYABLE as exc:
                logger.warning("AI provider %s failed transiently: %s", name, type(exc).__name__)
                failures.append((name, type(exc).__name__))
            except (ProviderAuthenticationError, ProviderNotConfigured):
                raise
            except AIError:
                raise
        if failures and all(reason == "not_configured" for _, reason in failures):
            raise ProviderNotConfigured("No AI provider has an API key configured.")
        raise AIError("All configured AI providers failed: " + ", ".join("%s (%s)" % (n, e) for n, e in failures))

    def status(self):
        return {"default_provider": self.default_provider, "fallback_providers": self.fallbacks,
                "providers": {name: {"configured": bool((provider := self._provider(name)) and provider.is_configured()),
                                     **(self.catalogue_diagnostics.get(name) or {"catalogue_status": "not_checked" if provider and provider.is_configured() else "not_configured"})}
                              for name in self.registry}}
