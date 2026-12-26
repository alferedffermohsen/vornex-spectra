"""Public free tiers and explicitly owner-verified account entitlements are distinct."""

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
    ),
    "xai": (
        ("grok-4.7", "Grok 4.7", "recommended"),
        ("grok-4.6", "Grok 4.6", "reasoning"),
        ("grok-4.5", "Grok 4.5", "general"),
        ("grok-4.3", "Grok 4.3", "fast"),
    ),
}

PRICING_URLS = {
    "gemini": "https://ai.google.dev/gemini-api/docs/pricing",
    "openai": "https://developers.openai.com/api/docs/pricing",
    "xai": "https://docs.x.ai/developers/pricing",
}

GEMINI_FREE_TIER = frozenset({"gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3-flash-preview"})
GEMINI_PAID = frozenset({"gemini-4-carbon", "gemini-4-neon", "gemini-4-argon", "gemini-3.1-pro-preview", "gemini-3.1-pro-preview-customtools"})
OPENAI_KNOWN_PAID = frozenset({"gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol"})
XAI_KNOWN_PAID = frozenset(model_id for model_id, _, _ in CANDIDATES["xai"])
XAI_THINK_MODELS = frozenset({"grok-4.7", "grok-4.6", "grok-4.3"})
XAI_IMAGE_MODELS = frozenset({"grok-imagine-image", "grok-imagine-image-2.0"})


def provider_for_model(model_id):
    model_id = (model_id or "").lower()
    if model_id.startswith("gpt-"):
        return "openai"
    if model_id.startswith("gemini-"):
        return "gemini"
    if model_id.startswith("grok-"):
        return "xai"
    return ""


def account_entitlement(provider, model_id):
    """The owner must independently verify a zero-cost grant, not just a model listing.

    This is an opt-in local configuration, never evidence of a public free tier.
    Expiry is checked on every request; an invalid/expired date fails closed.
    """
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
    return ((provider == "gemini" and model_id in GEMINI_FREE_TIER)
            or (provider == "openai" and model_id == "gpt-6-luna")
            or (provider == "xai" and model_id in XAI_THINK_MODELS))


def model_allowed(item):
    if not isinstance(item, dict) or not isinstance(item.get("id"), str):
        return False
    model_id = item["id"].lower()
    provider = item.get("provider") or provider_for_model(model_id)
    if provider == "gemini":
        return model_id in GEMINI_FREE_TIER or (model_id in GEMINI_PAID and account_entitlement(provider, model_id))
    if provider == "openai":
        return model_id in OPENAI_KNOWN_PAID and account_entitlement(provider, model_id)
    if provider == "xai":
        return model_id in XAI_KNOWN_PAID and account_entitlement(provider, model_id)
    return False


def model_name(provider, model_id):
    for candidate, name, _ in CANDIDATES.get(provider, ()):
        if candidate == model_id:
            return name
    if model_id in OPENAI_KNOWN_PAID:
        return {"gpt-6-luna": "GPT-6 Luna", "gpt-6.1-terra": "GPT-6.1 Terra", "gpt-6.2-sol": "GPT-6.2 Sol"}[model_id]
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
        "capability": "chat",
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
    return [dict(model_metadata(provider, model_id, name, group, False),
                 availability=("account_entitlement_not_in_catalogue" if account_entitlement(provider, model_id)
                               else "paid_api" if pricing_for(provider, model_id)[0] == "paid_api"
                               else "not_configured" if not configured else "not_in_catalogue"))
            for model_id, name, group in CANDIDATES.get(provider, ())]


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
        if not model_id.startswith("gemini-"):
            return False
        if re.search(r"(?:embedding|aqa|robotics|computer-use|image|audio|live|tts|transcribe|veo|nano-banana|diffusion)", model_id):
            return False
        if "-1." in model_id or "-2." in model_id or "-2-" in model_id:
            return False
        return True
    if provider == "openai":
        if not model_id.startswith("gpt-"):
            return False
        if re.search(r"(?:codex|audio|realtime|transcribe|tts|embedding|moderation|image|instruct|search|oss|chat-latest)", model_id):
            return False
        return True
    if provider == "xai":
        if not model_id.startswith("grok-"):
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
    match = re.search(r"(?:gemini|gpt|grok)-(\d+(?:\.\d+)*)", model_id)
    version = tuple(int(x) for x in match.group(1).split(".")) if match else (0,)
    version += (0,) * max(0, 3 - len(version))
    return 1, tuple(-value for value in version), model_id
