import hashlib
import hmac
import json

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.core.cache import cache
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.csrf import csrf_failure as django_csrf_failure
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST


LOGIN_RATE_LIMIT = 5
LOGIN_RATE_WINDOW_SECONDS = 15 * 60


def _payload(request):
    try:
        value = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _login_throttle_keys(username, remote_addr):
    normalized = username.strip().casefold()
    # Do not persist raw usernames or IP addresses in cache keys.
    secret = settings.SECRET_KEY.encode("utf-8")
    username_digest = hmac.new(secret, normalized.encode("utf-8"), hashlib.sha256).hexdigest()
    ip_digest = hmac.new(secret, (remote_addr or "unknown").encode("utf-8"), hashlib.sha256).hexdigest()
    return (
        f"spectra:login:user:{username_digest}",
        f"spectra:login:ip:{ip_digest}",
    )


def _is_login_throttled(keys):
    return any((cache.get(key) or 0) >= LOGIN_RATE_LIMIT for key in keys)


def _record_failed_login(keys):
    for key in keys:
        if not cache.add(key, 1, timeout=LOGIN_RATE_WINDOW_SECONDS):
            try:
                cache.incr(key)
            except ValueError:
                cache.add(key, 1, timeout=LOGIN_RATE_WINDOW_SECONDS)


def csrf_failure(request, reason=""):
    if request.path.startswith("/api/"):
        return JsonResponse({"error": "csrf_failed"}, status=403)
    return django_csrf_failure(request, reason=reason)


@never_cache
@ensure_csrf_cookie
@require_GET
def auth_session(request):
    return JsonResponse({
        "authenticated": bool(request.user.is_authenticated),
        "username": request.user.get_username() if request.user.is_authenticated else None,
        "csrf_token": get_token(request),
    })


@require_POST
def auth_login(request):
    data = _payload(request)
    if data is None:
        return JsonResponse({"error": "invalid_json"}, status=400)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not username.strip() or not isinstance(password, str) or not password:
        return JsonResponse({"error": "credentials_required"}, status=400)

    keys = _login_throttle_keys(username, request.META.get("REMOTE_ADDR", ""))
    if _is_login_throttled(keys):
        response = JsonResponse({"error": "too_many_attempts", "retry_after_seconds": LOGIN_RATE_WINDOW_SECONDS}, status=429)
        response["Retry-After"] = str(LOGIN_RATE_WINDOW_SECONDS)
        return response

    user = authenticate(request, username=username.strip(), password=password)
    if user is None or not user.is_active:
        _record_failed_login(keys)
        return JsonResponse({"error": "invalid_credentials"}, status=401)

    for key in keys:
        cache.delete(key)
    login(request, user)
    # login() rotates Django's CSRF secret; return the new masked token so the
    # next mutation works even if a separate session refresh is unavailable.
    return JsonResponse({
        "authenticated": True, "username": user.get_username(), "csrf_token": get_token(request),
    })


@require_POST
def auth_logout(request):
    if request.user.is_authenticated:
        logout(request)
    return JsonResponse({"authenticated": False, "csrf_token": get_token(request)})
