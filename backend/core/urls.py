from django.urls import path, include
from .views import health
from .auth_views import auth_session, auth_login, auth_logout
from .website_views import website_audits, website_audit_crawl, website_audit_detail, website_audit_screenshot, website_audit_export, website_audit_cancel
from .ai_analysis_views import analyze_website_audit
from .owner_profile_views import owner_profile

urlpatterns = [
    path("health", health, name="health-no-slash"),
    path("health/", health, name="health"),
    path("auth/session/", auth_session, name="auth-session"),
    path("auth/login/", auth_login, name="auth-login"),
    path("auth/logout/", auth_logout, name="auth-logout"),
    path("ai/", include("core.ai.urls")),
    path("audits/", website_audits, name="website-audits"),
    path("audits/crawl/", website_audit_crawl, name="website-audit-crawl"),
    path("audits/<uuid:audit_id>/", website_audit_detail, name="website-audit-detail"),
    path("audits/<uuid:audit_id>/cancel/", website_audit_cancel, name="website-audit-cancel"),
    path("audits/<uuid:audit_id>/screenshot/", website_audit_screenshot, name="website-audit-screenshot"),
    path("audits/<uuid:audit_id>/analyze/", analyze_website_audit, name="website-audit-ai-analysis"),
    path("audits/<uuid:audit_id>/export/", website_audit_export, name="website-audit-export"),
    path("owner-profile/", owner_profile, name="owner-profile"),
    path("personalization/", owner_profile, name="personalization"),
]
