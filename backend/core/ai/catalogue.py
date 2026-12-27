"""Chat and image model catalogues; API access is controlled by provider configuration."""

import os
import re
from datetime import datetime, timezone


CANDIDATES = {
    "gemini": (
        ("gemini-4-hydrogen", "Gemini 4 Hydrogen", "recommended"),
        ("gemini-3.8-flash", "Gemini 3.8 Flash", "fast"),
        ("gemini-3.6-flash", "Gemini 3.6 Flash", "fast"),
        ("gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite", "fast"),
        ("gemini-3.1-flash-lite", "Gemini 3.1 Flash Lite", "fast"),
        ("gemini-3-flash-preview", "Gemini 3 Flash Preview", "fast"),
        ("gemini-4-carbon", "Gemini 4 Carbon", "general"),
        ("gemini-4-neon", "Gemini 4 Neon", "general"),
        ("gemini-4-argon", "Gemini 4 Argon", "general"),
        ("gemini-3.1-pro-preview", "Gemini 3.1 Pro Preview", "reasoning"),
        ("gemini-3.1-pro-preview-customtools", "Gemini 3.1 Pro Preview Customtools", "reasoning"),
    ),
    "openai": (
        ("gpt-6-luna", "GPT-6 Luna", "recommended"),
        ("gpt-6.1-terra", "GPT-6.1 Terra", "general"),
        ("gpt-6.2-sol", "GPT-6.2 Sol", "general"),
        ("gpt-6.3-astra", "GPT-6.3 Astra", "general"),
    ),
    "xai": (
        ("grok-4.7", "Grok 4.7", "recommended"),
        ("grok-4.6", "Grok 4.6", "reasoning"),
        ("grok-4.5", "Grok 4.5", "general"),
        ("grok-4.3", "Grok 4.3", "fast"),
    ),
}

IMAGE_MODELS = {
    "xai": (
        ("grok-imagine-image-2.0", "Grok Imagine 2.0"),
        ("grok-imagine-image", "Grok Imagine"),
    ),
    "openai": (
        ("gpt-image-2.6-sunburst", "GPT Image 2.6 Sunburst"),
        ("gpt-image-2.6-flare", "GPT Image 2.6 Flare"),
        ("gpt-image-2.5-sunburst", "GPT Image 2.5 Sunburst"),
        ("gpt-image-2.5-flare", "GPT Image 2.5 Flare"),
    ),
    "gemini": (
        ("gemini-nano-banana-3", "Gemini Nano Banana 3"),
        ("gemini-nano-banana-2.1", "Gemini Nano Banana 2.1"),
        ("gemini-3-pro-image", "Gemini 3 Pro Image"),
        ("gemini-3.1-flash-image", "Gemini 3.1 Flash Image"),
        ("gemini-3.1-flash-lite-image", "Gemini 3.1 Flash Lite Image"),
    ),
}

PRICING_URLS = {
    "gemini": "https://ai.google.dev/gemini-api/docs/pricing",
    "openai": "https://developers.openai.com/api/docs/pricing",
    "xai": "https://docs.x.ai/developers/pricing",
}

GEMINI_FREE_TIER = frozenset({"gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3-flash-preview"})
GEMINI_PAID = frozenset({"gemini-4-carbon", "gemini-4-neon", "gemini-4-argon", "gemini-3.1-pro-preview", "gemini-3.1-pro-preview-customtools"})
OPENAI_KNOWN_PAID = frozenset(model_id for model_id, _, _ in CANDIDATES["openai"])
XAI_KNOWN_PAID = frozenset(model_id for model_id, _, _ in CANDIDATES["xai"])
XAI_THINK_MODELS = frozenset({"grok-4.7", "grok-4.6", "grok-4.5", "grok-4.3"})
XAI_IMAGE_MODELS = frozenset(model_id for model_id, _ in IMAGE_MODELS["xai"])
IMAGE_IDS = frozenset(model_id for candidates in IMAGE_MODELS.values() for model_id, _ in candidates)


def provider_for_model(model_id):
    model_id = (model_id or "").lower()
    if model_id.startswith(("gpt-", "dall-e-", "chatgpt-image-")):
        return "openai"
    if model_id.startswith("gemini-"):
        return "gemini"
    if model_id.startswith("grok-"):
        return "xai"
    return ""


def account_entitlement(provider, model_id):
    """Optional account metadata; it is not required to select or call a model."""
    known = {("gemini", model) for model in GEMINI_PAID} | {("openai", model) for model in OPENAI_KNOWN_PAID} | {("xai", model) for model in XAI_KNOWN_PAID | XAI_IMAGE_MODELS}
    if (provider, model_id) not in known:
        return False
    configured = {item.strip().lower() for item in os.getenv("AI_VERIFIED_FREE_MODEL_ENTITLEMENTS", "").split(",") if item.strip()}
    if f"{provider}:{model_id}" not in configured:
        return False
    expiry = os.getenv("AI_FREE_ENTITLEMENT_EXPIRES_AT", "").strip()
    if not expiry:
        return True
    try:
        expires = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return expires > datetime.now(timezone.utc)
    except ValueError:
        return False


def pricing_for(provider, model_id):
    if provider == "gemini" and model_id in GEMINI_FREE_TIER:
        return "free_tier", True
    if account_entitlement(provider, model_id):
        return "account_entitlement", True
    if provider in {"openai", "xai"} or (provider == "gemini" and model_id in GEMINI_PAID):
        return "paid_api", True
    return "unknown", False


def thinking_supported(provider, model_id):
    xai_base = re.sub(r"-(?:latest|\d{4}-\d{2}-\d{2})$", "", model_id or "")
    return ((provider == "gemini" and model_id in GEMINI_FREE_TIER)
            or (provider == "openai" and model_id == "gpt-6-luna")
            or (provider == "xai" and xai_base in XAI_THINK_MODELS))


def model_allowed(item):
    if not isinstance(item, dict) or not isinstance(item.get("id"), str):
        return False
    model_id = item["id"].lower()
    provider = item.get("provider") or provider_for_model(model_id)
    return bool(provider and (chat_model(provider, model_id) or image_model(provider, model_id)))


def model_name(provider, model_id):
    for candidate, name, _ in CANDIDATES.get(provider, ()):
        if candidate == model_id:
            return name
    for candidate, name in IMAGE_MODELS.get(provider, ()):
        if candidate == model_id:
            return name
    if provider == "openai" and model_id.startswith("gpt-image-"):
        return "GPT Image " + model_id.removeprefix("gpt-image-").replace("-", " ").title()
    if provider == "openai" and model_id.startswith("dall-e-"):
        return model_id.upper().replace("DALL-E-", "DALL·E ")
    if provider == "openai":
        parts = model_id.split("-")
        if len(parts) < 2 or not parts[1]:
            return model_id
        return "GPT-" + parts[1] + (" " + " ".join(item.title() for item in parts[2:]) if len(parts) > 2 else "")
    if provider == "xai":
        return "Grok " + model_id.removeprefix("grok-")
    return model_id.replace("-", " ").title()


def model_metadata(provider, model_id, name=None, group=None, available=True):
    pricing, verified = pricing_for(provider, model_id)
    return {
        "id": model_id,
        "name": name or model_name(provider, model_id),
        "provider": provider,
        "group": group or "general",
        "capability": "image" if image_model(provider, model_id) else "chat",
        "available": available,
        "verification_status": "catalogue_listed" if available else "unverified",
        "pricing": pricing,
        "pricing_verified": verified,
        "pricing_url": PRICING_URLS.get(provider, ""),
        "catalogue_source": "live_api" if available else "curated_candidate",
        "account_entitlement": account_entitlement(provider, model_id),
        "thinking_supported": thinking_supported(provider, model_id),
    }


def candidate_models(provider, configured=False):
    return [dict(model_metadata(provider, model_id, name, group), catalogue_source="curated_candidate",
                 verification_status="curated", availability="curated_candidate")
            for model_id, name, group in CANDIDATES.get(provider, ())]


def candidate_image_models(provider=None):
    providers = (provider,) if provider else IMAGE_MODELS
    return [dict(model_metadata(name, model_id, label), catalogue_source="curated_candidate",
                 verification_status="curated", availability="curated_candidate")
            for name in providers for model_id, label in IMAGE_MODELS.get(name, ())]


def image_model(provider, model_id):
    if not isinstance(model_id, str):
        return False
    model_id = model_id.lower()
    if provider == "openai":
        return model_id.startswith(("gpt-image-", "chatgpt-image-", "dall-e-"))
    if provider == "gemini":
        return model_id.startswith("gemini-") and ("nano-banana" in model_id or ("image" in model_id and not re.search(r"(?:embedding|audio|video|live|tts|robotics)", model_id)))
    if provider == "xai":
        return model_id.startswith("grok-imagine-image") and not re.search(r"(?:video|audio|voice)", model_id)
    return False


def gemini_group(model_id):
    lowered = model_id.lower()
    if "pro" in lowered or "reason" in lowered:
        return "reasoning"
    if "flash" in lowered:
        return "fast"
    return "general"


def openai_group(model_id):
    lowered = model_id.lower()
    if "pro" in lowered or "reason" in lowered:
        return "reasoning"
    return "general"


def chat_model(provider, model_id):
    if not isinstance(model_id, str):
        return False
    model_id = model_id.lower()
    if provider == "gemini":
        if not model_id.startswith("gemini-") or image_model(provider, model_id):
            return False
        if re.search(r"(?:embedding|aqa|robotics|computer-use|image|audio|live|tts|transcribe|veo|nano-banana|diffusion)", model_id):
            return False
        if "-1." in model_id or "-2." in model_id or "-2-" in model_id:
            return False
        return True
    if provider == "openai":
        if not model_id.startswith("gpt-") or image_model(provider, model_id):
            return False
        if re.search(r"(?:codex|audio|realtime|transcribe|tts|embedding|moderation|image|instruct|search|oss|chat-latest)", model_id):
            return False
        return True
    if provider == "xai":
        if not model_id.startswith("grok-") or image_model(provider, model_id):
            return False
        return not re.search(r"(?:imagine|image|video|audio|voice|tts|embedding|moderation|transcribe)", model_id)
    return False


def group_for(provider, model_id):
    for candidate, _, group in CANDIDATES.get(provider, ()):
        if candidate == model_id:
            return group
    if model_id == "gpt-6-luna":
        return "recommended"
    if provider == "xai":
        if model_id == "grok-4.6" or "reason" in model_id or "think" in model_id:
            return "reasoning"
        if model_id == "grok-4.3" or any(word in model_id for word in ("fast", "mini", "lite")):
            return "fast"
        return "recommended" if model_id == "grok-4.7" else "general"
    return gemini_group(model_id) if provider == "gemini" else openai_group(model_id)


def preferred_rank(provider, model_id):
    known = [candidate for candidate, _, _ in CANDIDATES.get(provider, ())]
    if provider == "gemini" and model_id in GEMINI_PAID:
        return 0, 2
    if model_id in known:
        return 0, known.index(model_id)
    if provider == "openai" and model_id in OPENAI_KNOWN_PAID:
        return 0, sorted(OPENAI_KNOWN_PAID).index(model_id)
    if image_model(provider, model_id):
        images = [candidate for candidate, _ in IMAGE_MODELS.get(provider, ())]
        if model_id in images:
            return 2, images.index(model_id)
    match = re.search(r"(?:gemini|gpt|grok)-(\d+(?:\.\d+)*)", model_id)
    version = tuple(int(x) for x in match.group(1).split(".")) if match else (0,)
    version += (0,) * max(0, 3 - len(version))
    return 1, tuple(-value for value in version), model_id
