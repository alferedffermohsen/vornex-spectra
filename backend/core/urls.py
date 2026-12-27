from django.urls import path, include
from .views import health
from .auth_views import auth_session, auth_login, auth_logout
from .prospect_views import prospect_source_policy, prospect_import_preview, prospect_import_commit, prospects, prospect_detail, prospect_evidence, prospect_insights, prospect_insight_suggestions, prospect_insight_suggestion_review, prospect_findings, prospect_outreach, prospect_interactions, prospect_outcomes, prospect_opportunity_score
from .website_views import website_audits, website_audit_crawl, website_audit_detail, website_audit_screenshot, website_audit_export, website_audit_cancel
from .ai_analysis_views import analyze_website_audit
from .strategy_views import strategy_memories, strategy_memory_detail, outcome_analytics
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
    path("strategy-memory/", strategy_memories, name="strategy-memories"),
    path("strategy-memory/<uuid:memory_id>/", strategy_memory_detail, name="strategy-memory-detail"),
    path("analytics/outcomes/", outcome_analytics, name="outcome-analytics"),
    path("prospects/source-policy/", prospect_source_policy, name="prospect-source-policy"),
    path("prospects/import/preview/", prospect_import_preview, name="prospect-import-preview"),
    path("prospects/import/commit/", prospect_import_commit, name="prospect-import-commit"),
    path("prospects/", prospects, name="prospects"),
    path("prospects/<uuid:prospect_id>/score/", prospect_opportunity_score, name="prospect-opportunity-score"),
    path("prospects/<uuid:prospect_id>/", prospect_detail, name="prospect-detail"),
    path("prospects/<uuid:prospect_id>/evidence/", prospect_evidence, name="prospect-evidence"),
    path("prospects/<uuid:prospect_id>/insights/", prospect_insights, name="prospect-insights"),
    path("prospects/<uuid:prospect_id>/insights/suggest/", prospect_insight_suggestions, name="prospect-insight-suggestions"),
    path("prospects/<uuid:prospect_id>/insights/suggest/<uuid:run_id>/review/", prospect_insight_suggestion_review, name="prospect-insight-suggestion-review"),
    path("prospects/<uuid:prospect_id>/findings/", prospect_findings, name="prospect-findings"),
    path("prospects/<uuid:prospect_id>/outreach/", prospect_outreach, name="prospect-outreach"),
    path("prospects/<uuid:prospect_id>/interactions/", prospect_interactions, name="prospect-interactions"),
    path("prospects/<uuid:prospect_id>/outcomes/", prospect_outcomes, name="prospect-outcomes"),
]
