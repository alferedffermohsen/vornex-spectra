import os
from pathlib import Path
from dotenv import load_dotenv
import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR.parent / ".env")

DEBUG = os.getenv("DJANGO_DEBUG", "false").strip().lower() == "true"
_configured_secret = os.getenv("DJANGO_SECRET_KEY", "").strip()
if not _configured_secret:
    if DEBUG:
        _configured_secret = "dev-only-change-before-deployment"
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be configured when DEBUG is false.")
SECRET_KEY = _configured_secret

_raw_allowed_hosts = os.getenv("DJANGO_ALLOWED_HOSTS", "").strip()
if not DEBUG and not _raw_allowed_hosts:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must be configured when DEBUG is false.")
ALLOWED_HOSTS = [
    host.strip()
    for host in (_raw_allowed_hosts or "localhost,127.0.0.1").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if not DEBUG and not DATABASE_URL:
    raise ImproperlyConfigured("DATABASE_URL must be configured when DEBUG is false.")
if DATABASE_URL:
    DATABASES = {"default": dj_database_url.parse(DATABASE_URL, conn_max_age=60, ssl_require=not DEBUG)}
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

def _origins(value):
    return [origin.strip() for origin in value.split(",") if origin.strip()]


# Only the known SPECTRA deployment gets these defaults. Other production
# hosts remain explicitly configured and never inherit a permissive wildcard.
SPECTRA_API_HOST = "vornex-spectra.ethiodeploy.app"
SPECTRA_PAGES_ORIGIN = "https://vornex-spectra.pages.dev"
SPECTRA_PAGES_PREVIEW_ORIGIN = "https://*.vornex-spectra.pages.dev"
_known_deployment = any(host.rstrip(".").lower() == SPECTRA_API_HOST for host in ALLOWED_HOSTS)

CORS_ALLOWED_ORIGINS = _origins(os.getenv(
    "CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173" if DEBUG else ""
))
if _known_deployment and SPECTRA_PAGES_ORIGIN not in CORS_ALLOWED_ORIGINS:
    CORS_ALLOWED_ORIGINS.append(SPECTRA_PAGES_ORIGIN)
CORS_ALLOWED_ORIGIN_REGEXES = _origins(os.getenv("CORS_ALLOWED_ORIGIN_REGEXES", ""))
if _known_deployment:
    # Cloudflare preview deployments belong to this project, not to all pages.dev.
    preview_pattern = r"^https://[a-z0-9-]+\.vornex-spectra\.pages\.dev$"
    if preview_pattern not in CORS_ALLOWED_ORIGIN_REGEXES:
        CORS_ALLOWED_ORIGIN_REGEXES.append(preview_pattern)
CORS_ALLOW_CREDENTIALS = True
CORS_URLS_REGEX = r"^/api(?:/|$)"

_csrf_trusted_origins = os.getenv("CSRF_TRUSTED_ORIGINS", "").strip()
if DEBUG and not _csrf_trusted_origins:
    _csrf_trusted_origins = "http://localhost:5173,http://127.0.0.1:5173"
CSRF_TRUSTED_ORIGINS = _origins(_csrf_trusted_origins)
if _known_deployment:
    for origin in (SPECTRA_PAGES_ORIGIN, SPECTRA_PAGES_PREVIEW_ORIGIN):
        if origin not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(origin)
CSRF_FAILURE_VIEW = "core.auth_views.csrf_failure"

# Secure browser defaults for non-debug deployments. Cross-origin frontend/API
# requests require SameSite=None so session and CSRF cookies can be sent.
CACHES = {
    "default": (
        {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "vornex-spectra-local",
            "TIMEOUT": 900,
        }
        if DEBUG
        else {
            "BACKEND": "django.core.cache.backends.db.DatabaseCache",
            "LOCATION": "spectra_cache",
            "TIMEOUT": 900,
            "OPTIONS": {"MAX_ENTRIES": 10000, "CULL_FREQUENCY": 3},
        }
    )
}

SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "None" if not DEBUG else "Lax"
CSRF_COOKIE_SAMESITE = "None" if not DEBUG else "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_SSL_REDIRECT = os.getenv("DJANGO_SECURE_SSL_REDIRECT", "false").strip().lower() == "true"
SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_HSTS_SECONDS", "0")) if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv("DJANGO_HSTS_INCLUDE_SUBDOMAINS", "false").strip().lower() == "true"
SECURE_HSTS_PRELOAD = os.getenv("DJANGO_HSTS_PRELOAD", "false").strip().lower() == "true"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
}

AI_DEFAULT_PROVIDER = os.getenv("AI_DEFAULT_PROVIDER", "gemini")
AI_FALLBACK_PROVIDERS = [
    item.strip() for item in os.getenv("AI_FALLBACK_PROVIDERS", "").split(",") if item.strip()
]
MEDIA_ROOT = BASE_DIR.parent / "storage"
MEDIA_URL = "/media/"
