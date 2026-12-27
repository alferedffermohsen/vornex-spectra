import json

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from core.models import OwnerProfile


DEFAULT_PROFILE = {
    "display_name": "", "about": "", "goals": "", "preferences": "", "personal_notes": [], "memory_enabled": True,
    "brand_name": "VORNEX",
    "services": ["Company and personal websites", "Full-stack web applications (Django + React)", "E-commerce websites and online stores", "Custom admin panels and business dashboards", "Debugging and bug fixing", "Website maintenance and technical support", "Performance optimization", "Responsive and mobile UI improvements", "UI/UX refinement and frontend implementation", "REST API development and third-party integrations", "Technical SEO improvements", "Deployment and production configuration"],
    "technical_stack": ["HTML", "CSS", "JavaScript", "Python", "Django", "Django REST Framework", "React", "TypeScript", "PostgreSQL", "REST APIs", "Playwright", "Git"],
    "preferred_work": ["Complete company website builds", "E-commerce projects", "Custom dashboards and internal tools", "Website debugging and maintenance"],
    "target_markets": ["International clients"], "positioning": "", "outreach_language": "en", "translation_language": "fa",
    "communication_style": "Professional, concise, specific, evidence-based",
    "do_not_claim": ["Do not claim unverified results or capabilities", "Do not send outreach without owner approval"],
}
TEXT_LIMITS = {"display_name": 100, "about": 4000, "goals": 4000, "preferences": 4000, "brand_name": 100, "positioning": 2000, "communication_style": 120}
LIST_LIMITS = {"services": (20, 160), "technical_stack": (20, 160), "preferred_work": (20, 160), "target_markets": (20, 160), "do_not_claim": (20, 160), "personal_notes": (1000, 4000)}


def _error(code, status=400):
    return JsonResponse({"error": code}, status=status)


def _serialize(profile, exists=True):
    data = {key: getattr(profile, key) for key in DEFAULT_PROFILE}
    data.update(exists=exists, confirmed=profile.is_confirmed, confirmed_at=profile.confirmed_at.isoformat() if profile.confirmed_at else None,
                updated_at=profile.updated_at.isoformat() if exists else None)
    return data


def _validate_list(value, key):
    if not isinstance(value, list):
        return None
    max_items, max_length = LIST_LIMITS[key]
    if len(value) > max_items:
        return None
    cleaned = []
    for item in value:
        if not isinstance(item, str) or not item.strip() or len(item.strip()) > max_length:
            return None
        if item.strip() not in cleaned:
            cleaned.append(item.strip())
    return cleaned


@require_http_methods(["GET", "PUT", "PATCH"])
def owner_profile(request):
    if not request.user.is_authenticated:
        return _error("authentication_required", 401)
    profile = OwnerProfile.objects.filter(owner=request.user).first()
    if request.method == "GET":
        if profile is None:
            return JsonResponse({**DEFAULT_PROFILE, "exists": False, "confirmed": False, "confirmed_at": None, "updated_at": None})
        return JsonResponse(_serialize(profile))
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return _error("invalid_json")
    if not isinstance(data, dict):
        return _error("invalid_json")
    if profile is None:
        profile = OwnerProfile(owner=request.user)
    for key, limit in TEXT_LIMITS.items():
        if key not in data:
            continue
        value = data[key]
        if not isinstance(value, str) or len(value.strip()) > limit:
            return _error(f"{key}_invalid")
        if key == "brand_name" and not value.strip():
            return _error("brand_name_required")
        setattr(profile, key, value.strip())
    for key in LIST_LIMITS:
        if key not in data:
            continue
        value = _validate_list(data[key], key)
        if value is None:
            return _error(f"{key}_invalid")
        setattr(profile, key, value)
    for key, allowed in {"outreach_language": {"en", "fa"}, "translation_language": {"fa", "en", "none"}}.items():
        if key in data:
            if data[key] not in allowed:
                return _error(f"{key}_invalid")
            setattr(profile, key, data[key])
    if "memory_enabled" in data:
        if not isinstance(data["memory_enabled"], bool):
            return _error("memory_enabled_invalid")
        profile.memory_enabled = data["memory_enabled"]
    if "confirm_profile" in data:
        confirm = data["confirm_profile"]
        if not isinstance(confirm, bool):
            return _error("confirm_profile_invalid")
        if confirm:
            profile.confirmed_at = profile.confirmed_at or timezone.now()
        else:
            profile.confirmed_at = None
    try:
        profile.full_clean()
    except ValidationError as exc:
        return _error(exc.message_dict if hasattr(exc, "message_dict") else exc.messages)
    profile.save()
    return JsonResponse(_serialize(profile))


if settings.DEBUG:
    owner_profile = csrf_exempt(owner_profile)
