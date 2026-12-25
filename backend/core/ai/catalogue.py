"""Curated candidates are distinct from live, selectable provider catalogue entries."""

import re


# These IDs are candidates, not a claim of access or pricing. The live provider
# catalogue is the only source that can promote one to selectable.
CANDIDATES = {
    "gemini": (
        ("gemini-4-hydrogen", "Gemini 4 Hydrogen", "recommended"),
        ("gemini-3.8-flash", "Gemini 3.8 Flash", "fast"),
        ("gemini-3.7-flash", "Gemini 3.7 Flash", "fast"),
        ("gemini-3.6-flash", "Gemini 3.6 Flash", "fast"),
        ("gemini-3.1-pro-preview", "Gemini 3.1 Pro Preview", "reasoning"),
        ("gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite", "fast"),
    ),
    "openai": (
        ("gpt-6-luna", "GPT-6 Luna", "recommended"),
        ("gpt-6.1-terra", "GPT-6.1 Terra", "general"),
        ("gpt-6.2-sol", "GPT-6.2 Sol", "general"),
    ),
}

PRICING_URLS = {
    "gemini": "https://ai.google.dev/gemini-api/docs/pricing",
    "openai": "https://developers.openai.com/api/docs/pricing",
}


def model_name(provider, model_id):
    for candidate, name, _ in CANDIDATES.get(provider, ()):
        if candidate == model_id:
            return name
    if provider == "openai":
        parts = model_id.split("-")
        if len(parts) < 2 or not parts[1]:
            return model_id
        return "GPT-" + parts[1] + (" " + " ".join(item.title() for item in parts[2:]) if len(parts) > 2 else "")
    return model_id.replace("-", " ").title()


def model_metadata(provider, model_id, name=None, group=None, available=True):
    return {
        "id": model_id,
        "name": name or model_name(provider, model_id),
        "provider": provider,
        "group": group or "general",
        "capability": "chat",
        "available": available,
        "verification_status": "catalogue_listed" if available else "unverified",
        "pricing": "unknown" if provider == "gemini" else "paid_api",
        "pricing_url": PRICING_URLS.get(provider, ""),
        "catalogue_source": "live_api" if available else "curated_candidate",
    }


def candidate_models(provider, configured=False):
    return [dict(model_metadata(provider, model_id, name, group, False),
                 availability="not_configured" if not configured else "not_in_catalogue")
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
        if re.search(r"(?:codex|audio|realtime|transcribe|tts|embedding|moderation|image|instruct|search|mini|nano|oss|chat-latest|gpt-4|gpt-3)", model_id):
            return False
        if re.search(r"-20\d{2}(?:-\d{2}-\d{2})?$", model_id):
            return False
        return True
    return False


def group_for(provider, model_id):
    for candidate, _, group in CANDIDATES.get(provider, ()):
        if candidate == model_id:
            return group
    return gemini_group(model_id) if provider == "gemini" else openai_group(model_id)


def preferred_rank(provider, model_id):
    known = [candidate for candidate, _, _ in CANDIDATES.get(provider, ())]
    if model_id in known:
        return 0, known.index(model_id)
    match = re.search(r"(?:gemini|gpt)-(\d+(?:\.\d+)*)", model_id)
    version = tuple(int(x) for x in match.group(1).split(".")) if match else (0,)
    return 1, tuple(-value for value in version), model_id
