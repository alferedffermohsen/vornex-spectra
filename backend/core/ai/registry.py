from .providers.gemini import GeminiProvider
from .providers.openai import OpenAIProvider
from .providers.xai import XAIProvider


def build_provider_registry():
    return {"gemini": GeminiProvider, "openai": OpenAIProvider, "xai": XAIProvider}
