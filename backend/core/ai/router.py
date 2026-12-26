import os
import logging
from concurrent.futures import ThreadPoolExecutor

from .catalogue import model_allowed, provider_for_model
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

    def _provider(self, name):
        factory = self.registry.get(name)
        return (factory() if callable(factory) else factory) if factory is not None else None

    def provider_name_for_model(self, model):
        if not model:
            return None
        lowered = model.lower()
        if lowered.startswith("gemini-") and "gemini" in self.registry:
            provider = self._provider("gemini")
            return "gemini" if provider and provider.is_configured() else None
        if lowered.startswith("gpt-") and "openai" in self.registry:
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
                    return []
                return [item for item in provider.list_models() if isinstance(item, dict) and isinstance(item.get("id"), str)
                        and item["id"] and item.get("available", True) is not False]
            except Exception:
                logger.exception("Could not load models for provider %s", name)
                return []

        if not self.registry:
            return []
        with ThreadPoolExecutor(max_workers=min(len(self.registry), 3)) as executor:
            return [item for items in executor.map(load, self.registry) for item in items]

    def generate(self, request):
        selected_name = self.provider_name_for_model(request.model) if request.model else None
        if request.model and selected_name is None:
            raise ProviderNotConfigured("The selected model is not available for any configured provider.")
        if request.model and provider_for_model(request.model) and not model_allowed({"id": request.model}):
            raise ProviderNotConfigured("This model has no verified free access for this account.")
        names = [selected_name] if selected_name else list(dict.fromkeys([self.default_provider, *self.fallbacks]))
        failures = []
        for name in names:
            current = self._provider(name)
            if current is None or not current.is_configured():
                failures.append((name, "not_configured"))
                continue
            if not request.model and name in {"openai", "xai"} and (not getattr(current, "model", "") or not model_allowed({"id": current.model})):
                failures.append((name, "no_verified_free_entitlement"))
                continue
            if not request.model and name == "gemini" and getattr(current, "model", "") and not model_allowed({"id": current.model}):
                failures.append((name, "no_verified_free_entitlement"))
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
                "providers": {name: {"configured": bool((provider := self._provider(name)) and provider.is_configured())}
                              for name in self.registry}}
