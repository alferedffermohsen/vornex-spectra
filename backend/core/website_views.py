import json
import logging
import threading
import uuid
from django.db import close_old_connections
from decimal import Decimal
from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import JsonResponse, HttpResponse
from django.utils.html import escape
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from core.models import Prospect, ProspectEvidence, ProspectFinding, WebsiteAudit
from core.website_audit import WebsiteAuditCancelled, WebsiteAuditError, inspect_website, inspect_website_crawl, validate_target_url
from core.ai.operations import OperationControl, cancel_operation, operation_id, owner_for, register_operation
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

logger = logging.getLogger(__name__)

# Bound concurrent Playwright jobs to protect the small production container.
_BROWSER_AUDIT_SLOTS = threading.BoundedSemaphore(1)


def _owner_filter(request):
    return {"owner": request.user if request.user.is_authenticated else None}


def _error(message, status=400):
    return JsonResponse({"error": message}, status=status)


def _audit_json(audit, include_result=False):
    data = {
        "id": str(audit.id), "prospect_id": str(audit.prospect_id) if audit.prospect_id else None,
        "submitted_url": audit.submitted_url, "final_url": audit.final_url,
        "status": audit.status, "http_status": audit.http_status,
        "progress": audit.progress or {},
        "page_title": audit.page_title, "error_code": audit.error_code,
        "screenshot_available": bool(audit.screenshot),
        "mobile_screenshot_available": bool(audit.mobile_screenshot),
        "created_at": audit.created_at.isoformat(),
        "completed_at": audit.completed_at.isoformat() if audit.completed_at else None,
    }
    if include_result:
        data["result"] = audit.result
    return data


@require_http_methods(["GET", "POST", "DELETE"])
def website_audits(request):
    if not settings.DEBUG and not request.user.is_authenticated:
        return _error("authentication_required", 401)
    if request.method == "GET":
        owned = WebsiteAudit.objects.filter(**_owner_filter(request))
        return JsonResponse({"items": [_audit_json(item) for item in owned[:50]], "total": owned.count()})
    if request.method == "DELETE":
        try:
            payload = json.loads(request.body or b"{}")
        except (ValueError, UnicodeDecodeError):
            return _error("invalid_json")
        if not isinstance(payload, dict):
            return _error("invalid_json")
        owned = WebsiteAudit.objects.filter(**_owner_filter(request))
        if payload.get("all") is True:
            targets = owned
        else:
            ids = payload.get("ids")
            if not isinstance(ids, list) or not ids or len(ids) > 100:
                return _error("audit_ids_required")
            if any(not isinstance(item, str) for item in ids):
                return _error("invalid_audit_ids")
            try:
                parsed = {uuid.UUID(item) for item in ids}
            except (ValueError, AttributeError):
                return _error("invalid_audit_ids")
            targets = owned.filter(id__in=parsed)
        deleted_ids = []
        with transaction.atomic():
            for audit in targets.select_for_update().iterator():
                deleted_ids.append(str(audit.id))
                audit.delete()
        return JsonResponse({"deleted": len(deleted_ids), "deleted_ids": deleted_ids})

    try:
        payload = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return _error("invalid_json")
    if not isinstance(payload, dict):
        return _error("invalid_json")
    raw_url = payload.get("url")
    try:
        target = validate_target_url(raw_url)
    except WebsiteAuditError as exc:
        return _error({"code": exc.code, "message": exc.message}, exc.status)

    prospect = None
    prospect_id = payload.get("prospect_id")
    if prospect_id:
        prospect = Prospect.objects.filter(id=prospect_id, **_owner_filter(request)).first()
        if not prospect:
            return _error("prospect_not_found", 404)

    if not _BROWSER_AUDIT_SLOTS.acquire(blocking=False):
        response = _error("audit_busy", 429)
        response["Retry-After"] = "15"
        return response

    try:
        token = operation_id(payload.get("operation_id")) or uuid.uuid4()
        register_operation(token, owner_for(request))
        if WebsiteAudit.objects.filter(id=token).exists():
            _BROWSER_AUDIT_SLOTS.release()
            return _error("audit_id_conflict", 409)
    except ValueError as exc:
        _BROWSER_AUDIT_SLOTS.release()
        return _error(str(exc), 400 if str(exc) == "invalid_operation_id" else 404)
    audit = WebsiteAudit.objects.create(
        id=token, owner=request.user if request.user.is_authenticated else None,
        prospect=prospect, submitted_url=target["url"],
        status=WebsiteAudit.Status.RUNNING, started_at=timezone.now(),
    )
    control = OperationControl(token, owner_for(request))
    def check_cancelled():
        if control.check(force=True) or not WebsiteAudit.objects.filter(id=audit.id, status=WebsiteAudit.Status.RUNNING).exists():
            raise WebsiteAuditCancelled()
    try:
        inspection = inspect_website(target["url"], cancel_check=check_cancelled)
        result = inspection["result"]
        audit.final_url = result["final_url"]
        audit.http_status = result["http_status"]
        audit.page_title = result["title"][:300]
        audit.result = result
        audit.status = WebsiteAudit.Status.COMPLETED
        audit.completed_at = timezone.now()
        if not WebsiteAudit.objects.filter(id=audit.id, status=WebsiteAudit.Status.RUNNING).exists():
            return _error("audit_not_found", 404)
        if inspection.get("screenshot"):
            audit.screenshot.save(f"{audit.id}.jpg", ContentFile(inspection["screenshot"]), save=False)
        if inspection.get("mobile_screenshot"):
            audit.mobile_screenshot.save(
                f"{audit.id}-mobile.jpg", ContentFile(inspection["mobile_screenshot"]), save=False
            )
        if not WebsiteAudit.objects.filter(id=audit.id, status=WebsiteAudit.Status.RUNNING).exists():
            if audit.screenshot:
                audit.screenshot.delete(save=False)
            if audit.mobile_screenshot:
                audit.mobile_screenshot.delete(save=False)
            return _error("audit_not_found", 404)
        check_cancelled()
        changed = WebsiteAudit.objects.filter(id=audit.id, status=WebsiteAudit.Status.RUNNING).update(
            final_url=audit.final_url, http_status=audit.http_status, page_title=audit.page_title,
            result=audit.result, status=audit.status, completed_at=audit.completed_at,
            screenshot=audit.screenshot.name, mobile_screenshot=audit.mobile_screenshot.name,
            updated_at=timezone.now(),
        )
        if not changed:
            if audit.screenshot:
                audit.screenshot.delete(save=False)
            if audit.mobile_screenshot:
                audit.mobile_screenshot.delete(save=False)
            return _error("audit_cancelled", 409) if WebsiteAudit.objects.filter(id=audit.id, status=WebsiteAudit.Status.CANCELLED).exists() else _error("audit_not_found", 404)

        if prospect:
            observed_at = timezone.datetime.fromisoformat(result["observed_at"])
            evidence = ProspectEvidence.objects.create(
                prospect=prospect, kind=ProspectEvidence.Kind.WEBSITE,
                source_url=result["final_url"], title=f"Website inspection: {result['title'] or result['final_url']}",
                content=json.dumps({
                    "http_status": result["http_status"],
                    "page_data": result["page_data"],
                    "response_headers": result["response_headers"],
                    "request_count": result["request_count"],
                }, ensure_ascii=False),
                observed_at=observed_at, confidence=Decimal("0.980"), verified=False,
                metadata={"audit_id": str(audit.id), "capture_type": "playwright_passive"},
            )
            for finding in result["findings"]:
                ProspectFinding.objects.create(
                    prospect=prospect, evidence=evidence, category=finding["category"][:60],
                    severity=finding["severity"], state=ProspectFinding.State.OBSERVED,
                    title=finding["title"][:240], description=finding["description"],
                    business_impact=finding["business_impact"],
                    recommendation=finding["recommendation"],
                    confidence=Decimal(str(finding["confidence"])),
                )
        return JsonResponse(_audit_json(audit, include_result=True), status=201)
    except WebsiteAuditCancelled:
        _mark_audit_cancelled(audit.id)
        return _error("audit_cancelled", 409)
    except WebsiteAuditError as exc:
        audit.status = WebsiteAudit.Status.FAILED
        audit.error_code = exc.code
        audit.completed_at = timezone.now()
        WebsiteAudit.objects.filter(id=audit.id, status=WebsiteAudit.Status.RUNNING).update(status=audit.status, error_code=audit.error_code, completed_at=audit.completed_at, updated_at=timezone.now())
        return _error({"code": exc.code, "message": exc.message}, exc.status)
    except Exception:
        logger.exception("Website inspection failed for audit %s", audit.id)
        audit.status = WebsiteAudit.Status.FAILED
        audit.error_code = "inspection_failed"
        audit.completed_at = timezone.now()
        WebsiteAudit.objects.filter(id=audit.id, status=WebsiteAudit.Status.RUNNING).update(status=audit.status, error_code=audit.error_code, completed_at=audit.completed_at, updated_at=timezone.now())
        return _error({"code": "inspection_failed", "message": "Website inspection could not be completed."}, 502)
    finally:
        _BROWSER_AUDIT_SLOTS.release()


def _mark_audit_cancelled(audit_id):
    audit = WebsiteAudit.objects.filter(id=audit_id, status=WebsiteAudit.Status.RUNNING).first()
    if not audit:
        return
    progress = dict(audit.progress or {})
    progress.update({"stage": "cancelled", "message": "بررسی سایت به درخواست شما متوقف شد.", "error_code": "audit_cancelled"})
    WebsiteAudit.objects.filter(id=audit_id, status=WebsiteAudit.Status.RUNNING).update(
        status=WebsiteAudit.Status.CANCELLED, error_code="audit_cancelled", progress=progress,
        completed_at=timezone.now(), updated_at=timezone.now(),
    )


def _run_website_audit(audit_id, target_url, max_pages, prospect_id=None):
    close_old_connections()
    try:
        audit = WebsiteAudit.objects.filter(id=audit_id).first()
        if not audit:
            return
        prospect = Prospect.objects.filter(id=prospect_id, owner=audit.owner).first() if prospect_id else None

        def persist_progress(payload):
            WebsiteAudit.objects.filter(id=audit_id, status=WebsiteAudit.Status.RUNNING).update(progress=payload)

        control = OperationControl(audit_id, audit.owner)
        def check_cancelled():
            if control.check(force=True) or not WebsiteAudit.objects.filter(id=audit_id, status=WebsiteAudit.Status.RUNNING).exists():
                raise WebsiteAuditCancelled()

        persist_progress({"stage":"starting","message":"آماده‌سازی بررسی سایت","percent":2,"pages_completed":0,"pages_total":max_pages})
        check_cancelled()
        inspection=inspect_website_crawl(target_url,max_pages=max_pages,progress_callback=persist_progress,cancel_check=check_cancelled)
        result=inspection["result"]
        if not WebsiteAudit.objects.filter(id=audit_id, status=WebsiteAudit.Status.RUNNING).exists():
            return
        audit.final_url=result.get("final_url") or target_url
        audit.http_status=result.get("http_status")
        audit.page_title=(result.get("title") or "")[:300]
        audit.result=result
        audit.status=WebsiteAudit.Status.COMPLETED
        audit.completed_at=timezone.now()
        audit.progress={"stage":"crawl_completed","message":"بررسی فنی صفحات تکمیل شد","percent":86,
                        "pages_completed":result.get("crawl",{}).get("pages_inspected",0),"pages_total":max_pages}
        if inspection.get("screenshot"):
            audit.screenshot.save(f"{audit.id}.jpg",ContentFile(inspection["screenshot"]),save=False)
        if inspection.get("mobile_screenshot"):
            audit.mobile_screenshot.save(f"{audit.id}-mobile.jpg",ContentFile(inspection["mobile_screenshot"]),save=False)
        with transaction.atomic():
            changed = WebsiteAudit.objects.filter(id=audit_id, status=WebsiteAudit.Status.RUNNING).update(
                final_url=audit.final_url, http_status=audit.http_status, page_title=audit.page_title,
                result=audit.result, status=audit.status, completed_at=audit.completed_at,
                progress=audit.progress, screenshot=audit.screenshot.name, mobile_screenshot=audit.mobile_screenshot.name,
                updated_at=timezone.now(),
            )
            if not changed:
                if audit.screenshot:
                    audit.screenshot.delete(save=False)
                if audit.mobile_screenshot:
                    audit.mobile_screenshot.delete(save=False)
                return
            if prospect:
                evidence=ProspectEvidence.objects.create(
                    prospect=prospect,kind=ProspectEvidence.Kind.WEBSITE,
                    source_url=result.get("final_url") or target_url,
                    title=f"Website crawl: {result.get('title') or target_url}",
                    content=json.dumps(result,ensure_ascii=False),
                    observed_at=timezone.datetime.fromisoformat(result["observed_at"]),
                    confidence=Decimal("0.980"),verified=False,
                    metadata={"audit_id":str(audit.id),"capture_type":"playwright_same_host_crawl"},
                )
                for finding in result.get("findings",[]):
                    ProspectFinding.objects.create(
                        prospect=prospect,evidence=evidence,category=finding["category"][:60],
                        severity=finding["severity"],state=ProspectFinding.State.OBSERVED,
                        title=finding["title"][:240],description=finding["description"],
                        business_impact=finding["business_impact"],recommendation=finding["recommendation"],
                        confidence=Decimal(str(finding["confidence"])),
                    )
        WebsiteAudit.objects.filter(id=audit_id).update(progress=audit.progress)
    except WebsiteAuditCancelled:
        _mark_audit_cancelled(audit_id)
    except WebsiteAuditError as exc:
        logger.exception("Website crawl failed for audit %s (%s)",audit_id,exc.code)
        WebsiteAudit.objects.filter(id=audit_id,status=WebsiteAudit.Status.RUNNING).update(
            status=WebsiteAudit.Status.FAILED,error_code=exc.code,completed_at=timezone.now(),
            progress={"stage":"failed","message":exc.message,"percent":100,"error_code":exc.code},
        )
    except Exception:
        logger.exception("Website crawl failed for audit %s",audit_id)
        WebsiteAudit.objects.filter(id=audit_id,status=WebsiteAudit.Status.RUNNING).update(
            status=WebsiteAudit.Status.FAILED,error_code="crawl_failed",completed_at=timezone.now(),
            progress={"stage":"failed","message":"بررسی سایت با خطای داخلی متوقف شد","percent":100,"error_code":"crawl_failed"},
        )
    finally:
        _BROWSER_AUDIT_SLOTS.release()
        close_old_connections()


def _start_audit_worker(audit_id,target_url,max_pages,prospect_id=None):
    threading.Thread(
        target=_run_website_audit,
        args=(audit_id,target_url,max_pages,prospect_id),
        name=f"spectra-audit-{audit_id}",daemon=True,
    ).start()


@require_http_methods(["POST"])
def website_audit_crawl(request):
    if not settings.DEBUG and not request.user.is_authenticated:
        return _error("authentication_required",401)
    try:
        payload=json.loads(request.body or b"{}")
    except (ValueError,UnicodeDecodeError):
        return _error("invalid_json")
    if not isinstance(payload,dict):
        return _error("invalid_json")
    try:
        target=validate_target_url(payload.get("url"))
        max_pages=int(payload.get("max_pages",250))
        if not 2<=max_pages<=5000:
            raise WebsiteAuditError("invalid_page_limit","Page limit must be between 2 and 5000.")
    except (WebsiteAuditError,TypeError,ValueError) as exc:
        if isinstance(exc,WebsiteAuditError):
            return _error({"code":exc.code,"message":exc.message},exc.status)
        return _error({"code":"invalid_page_limit","message":"Page limit must be an integer between 2 and 5000."})

    prospect=None
    prospect_id=payload.get("prospect_id")
    if prospect_id:
        prospect=Prospect.objects.filter(id=prospect_id,**_owner_filter(request)).first()
        if not prospect:
            return _error("prospect_not_found",404)
    if not _BROWSER_AUDIT_SLOTS.acquire(blocking=False):
        response=_error("audit_busy",429)
        response["Retry-After"]="15"
        return response

    try:
        token = operation_id(payload.get("operation_id"))
        if token:
            register_operation(token, owner_for(request))
            if WebsiteAudit.objects.filter(id=token).exists():
                _BROWSER_AUDIT_SLOTS.release()
                return _error("audit_id_conflict", 409)
    except ValueError as exc:
        _BROWSER_AUDIT_SLOTS.release()
        return _error(str(exc), 400 if str(exc) == "invalid_operation_id" else 404)
    if not token:
        token = uuid.uuid4()
        register_operation(token, owner_for(request))
    audit=WebsiteAudit.objects.create(
        id=token,
        owner=request.user if request.user.is_authenticated else None,
        prospect=prospect,submitted_url=target["url"],status=WebsiteAudit.Status.RUNNING,
        started_at=timezone.now(),
        progress={"stage":"queued","message":"در صف آماده‌سازی بررسی","percent":1,
                  "pages_completed":0,"pages_total":max_pages},
    )
    try:
        _start_audit_worker(str(audit.id),target["url"],max_pages,str(prospect.id) if prospect else None)
    except Exception:
        _BROWSER_AUDIT_SLOTS.release()
        audit.status=WebsiteAudit.Status.FAILED
        audit.error_code="worker_start_failed"
        audit.completed_at=timezone.now()
        audit.progress={"stage":"failed","message":"اجرای پردازش بررسی سایت آغاز نشد","percent":100,"error_code":"worker_start_failed"}
        audit.save(update_fields=["status","error_code","completed_at","progress","updated_at"])
        logger.exception("Could not start website audit worker %s",audit.id)
        return _error({"code":"worker_start_failed","message":"اجرای بررسی سایت آغاز نشد."},503)
    return JsonResponse(_audit_json(audit),status=202)


@require_http_methods(["POST"])
def website_audit_cancel(request, audit_id):
    if not settings.DEBUG and not request.user.is_authenticated:
        return _error("authentication_required", 401)
    audit = WebsiteAudit.objects.filter(id=audit_id, **_owner_filter(request)).first()
    if not audit:
        return _error("audit_not_found", 404)
    if not cancel_operation(audit_id, owner_for(request)):
        return _error("audit_not_found", 404)
    if audit.status == WebsiteAudit.Status.RUNNING:
        _mark_audit_cancelled(audit_id)
        audit.refresh_from_db()
    return JsonResponse(_audit_json(audit))


@require_http_methods(["GET", "DELETE"])
def website_audit_detail(request, audit_id):
    if not settings.DEBUG and not request.user.is_authenticated:
        return _error("authentication_required", 401)
    audit = WebsiteAudit.objects.filter(id=audit_id, **_owner_filter(request)).first()
    if not audit:
        return _error("audit_not_found", 404)
    if request.method == "DELETE":
        deleted_id = str(audit.id)
        audit.delete()
        return JsonResponse({"deleted": True, "deleted_ids": [deleted_id]})
    return JsonResponse(_audit_json(audit, include_result=True))




@require_http_methods(["GET"])
def website_audit_screenshot(request, audit_id):
    from django.http import FileResponse
    if not settings.DEBUG and not request.user.is_authenticated:
        return _error("authentication_required", 401)
    audit = WebsiteAudit.objects.filter(id=audit_id, **_owner_filter(request)).first()
    if not audit or not audit.screenshot:
        return _error("screenshot_not_found", 404)
    is_jpeg = audit.screenshot.name.lower().endswith((".jpg", ".jpeg"))
    extension = "jpg" if is_jpeg else "png"
    response = FileResponse(audit.screenshot.open("rb"), content_type="image/jpeg" if is_jpeg else "image/png")
    response["Content-Disposition"] = f'inline; filename="{audit.id}.{extension}"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response


if settings.DEBUG:
    website_audits = csrf_exempt(website_audits)
    website_audit_crawl = csrf_exempt(website_audit_crawl)
    website_audit_detail = csrf_exempt(website_audit_detail)
    website_audit_cancel = csrf_exempt(website_audit_cancel)


def _sanitize_export_value(value):
    """Remove common credential-like URL query parameters from exported evidence."""
    sensitive = {"token", "access_token", "auth", "authorization", "api_key", "apikey",
                 "key", "password", "passwd", "secret", "session", "sessionid", "code"}
    if isinstance(value, dict):
        return {str(key): _sanitize_export_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize_export_value(item) for item in value]
    if isinstance(value, str):
        try:
            parts = urlsplit(value)
            if parts.scheme in ("http", "https") and parts.netloc and parts.query:
                query = [(key, item) for key, item in parse_qsl(parts.query, keep_blank_values=True)
                         if key.lower() not in sensitive]
                return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query, doseq=True), parts.fragment))
        except ValueError:
            pass
    return value


def _audit_export_payload(audit):
    return {
        "report_version": "1.0",
        "generated_at": timezone.now().isoformat(),
        "audit": {
            "id": str(audit.id), "status": audit.status,
            "submitted_url": audit.submitted_url, "final_url": audit.final_url,
            "http_status": audit.http_status, "page_title": audit.page_title,
            "created_at": audit.created_at.isoformat(),
            "completed_at": audit.completed_at.isoformat() if audit.completed_at else None,
            "error_code": audit.error_code, "screenshot_available": bool(audit.screenshot),
            "prospect_id": str(audit.prospect_id) if audit.prospect_id else None,
        },
        "result": _sanitize_export_value(audit.result or {}),
    }


def _markdown_escape(value):
    tick = chr(96)
    return (str(value if value is not None else "—")
            .replace("\\", "\\\\").replace(tick, "\\" + tick)
            .replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;"))


def _render_audit_markdown(report):
    audit = report["audit"]
    result = report["result"]
    lines = [
        "# VORNEX SPECTRA — Website Audit Report", "",
        f"- Report version: {report['report_version']}",
        f"- Generated at: {_markdown_escape(report['generated_at'])}",
        f"- Audit ID: {_markdown_escape(audit['id'])}",
        f"- Status: {_markdown_escape(audit['status'])}",
        f"- Submitted URL: {_markdown_escape(audit['submitted_url'])}",
        f"- Final URL: {_markdown_escape(audit['final_url'])}",
        f"- HTTP status: {_markdown_escape(audit['http_status'])}",
        f"- Page title: {_markdown_escape(audit['page_title'])}",
        f"- Observed at: {_markdown_escape(result.get('observed_at'))}",
        "", "## Scope", "", _markdown_escape(result.get("scope", "No scope metadata available.")), "",
        "## Findings", "",
    ]
    ai = result.get("ai_analysis")
    if isinstance(ai, dict):
        lines.extend(["## AI business analysis", "",
                      _markdown_escape(ai.get("executive_summary") or "No AI summary was recorded."), ""])
        snapshot = ai.get("company_snapshot") or []
        if snapshot:
            lines.extend(["### Evidence-backed company context", ""])
            for item in snapshot:
                if not isinstance(item, dict):
                    continue
                lines.extend([
                    f"- **{_markdown_escape(item.get('field'))}:** {_markdown_escape(item.get('claim'))}",
                    f"  - Supporting quote: {_markdown_escape(item.get('supporting_quote'))}",
                    f"  - Source: {_markdown_escape(item.get('source_url'))}",
                ])
            lines.append("")
        opportunities = ai.get("opportunities") or []
        if opportunities:
            lines.extend(["### Prioritized opportunities", ""])
            for index, item in enumerate(opportunities, 1):
                if not isinstance(item, dict):
                    continue
                lines.extend([
                    f"#### {index}. {_markdown_escape(item.get('title'))}",
                    f"- Priority: {_markdown_escape(item.get('priority'))}",
                    f"- Priority rationale: {_markdown_escape(item.get('priority_reason'))}",
                    f"- Evidence: {_markdown_escape(item.get('evidence'))}",
                    f"- Business implication: {_markdown_escape(item.get('business_implication'))}",
                    f"- Recommended action: {_markdown_escape(item.get('recommended_action'))}",
                    f"- VORNEX service fit: {_markdown_escape(item.get('service_fit'))}",
                    f"- Estimated effort: {_markdown_escape(item.get('effort'))}",
                    f"- Qualitative confidence estimate: {_markdown_escape(item.get('confidence'))}",
                    f"- Confidence rationale: {_markdown_escape(item.get('confidence_reason'))}",
                    "",
                ])
        limitations = ai.get("limitations") or []
        if limitations:
            lines.extend(["### AI analysis limitations", ""])
            lines.extend(f"- {_markdown_escape(item)}" for item in limitations if isinstance(item, str))
            lines.append("")
    findings = result.get("findings") or []
    if not findings:
        lines.append("No findings were recorded.")
    for index, finding in enumerate(findings, 1):
        evidence = finding.get("evidence") or {}
        lines.extend([
            f"### {index}. {_markdown_escape(finding.get('title'))}",
            f"- Category: {_markdown_escape(finding.get('category'))}",
            f"- Severity: {_markdown_escape(finding.get('severity'))}",
            f"- State: {_markdown_escape(finding.get('state'))}",
            f"- Confidence: {_markdown_escape(finding.get('confidence'))}",
            f"- Source: {_markdown_escape(evidence.get('source_url'))}",
            f"- Observed at: {_markdown_escape(evidence.get('observed_at'))}",
            "", _markdown_escape(finding.get("description")), "",
            f"**Business impact:** {_markdown_escape(finding.get('business_impact'))}", "",
            f"**Recommendation:** {_markdown_escape(finding.get('recommendation'))}", "",
        ])
    crawl = result.get("crawl")
    if crawl:
        lines.extend(["## Crawl summary", "",
                      f"- Pages inspected: {_markdown_escape(crawl.get('pages_inspected'))}",
                      f"- Pages failed: {_markdown_escape(crawl.get('pages_failed'))}",
                      f"- Internal links discovered: {_markdown_escape(crawl.get('internal_links_discovered'))}",
                      f"- Broken links: {_markdown_escape(len(crawl.get('broken_links') or []))}", "",
                      "### Inspected pages", ""])
        for page in crawl.get("pages") or []:
            lines.append(f"- {_markdown_escape(page.get('http_status'))} — {_markdown_escape(page.get('title'))} — {_markdown_escape(page.get('url'))}")
        lines.append("")
    fence = chr(96) * 3
    json_block = json.dumps(result.get("page_data") or {}, ensure_ascii=False, indent=2).replace(fence, " " + chr(96) + " " + chr(96) + " " + chr(96)).replace("<", "\\u003c").replace(">", "\\u003e")
    lines.extend(["## Captured page data", "", fence + "json", json_block, fence, ""])
    return "\n".join(lines)


def _render_audit_html(report):
    audit = report["audit"]
    result = report["result"]
    findings = result.get("findings") or []
    finding_cards = []
    for finding in findings:
        evidence = finding.get("evidence") or {}
        finding_cards.append(
            "<article class='finding'>"
            f"<div class='top'><h2>{escape(str(finding.get('title') or 'Untitled finding'))}</h2>"
            f"<span>{escape(str(finding.get('severity') or 'unknown'))}</span></div>"
            f"<p>{escape(str(finding.get('description') or ''))}</p>"
            f"<p><b>Business impact:</b> {escape(str(finding.get('business_impact') or ''))}</p>"
            f"<p><b>Recommendation:</b> {escape(str(finding.get('recommendation') or ''))}</p>"
            f"<small>Category: {escape(str(finding.get('category') or ''))} · "
            f"State: {escape(str(finding.get('state') or ''))} · "
            f"Confidence: {escape(str(finding.get('confidence') or ''))}</small>"
            f"<small>Source: {escape(str(evidence.get('source_url') or ''))} · "
            f"Observed: {escape(str(evidence.get('observed_at') or ''))}</small></article>"
        )
    if not finding_cards:
        finding_cards.append("<p>No findings were recorded.</p>")
    page_data = escape(json.dumps(result.get("page_data") or {}, ensure_ascii=False, indent=2))
    ai = result.get("ai_analysis")
    ai_html = ""
    if isinstance(ai, dict):
        ai_summary = escape(str(ai.get("executive_summary") or "No AI summary was recorded."))
        snapshot_cards = []
        for item in (ai.get("company_snapshot") or []):
            if not isinstance(item, dict):
                continue
            snapshot_cards.append(
                "<article class='finding'>"
                f"<h3>{escape(str(item.get('field') or 'Company context'))}</h3>"
                f"<p>{escape(str(item.get('claim') or ''))}</p>"
                f"<blockquote>{escape(str(item.get('supporting_quote') or ''))}</blockquote>"
                f"<small>Source: {escape(str(item.get('source_url') or ''))}</small></article>"
            )
        opportunity_cards = []
        for item in (ai.get("opportunities") or []):
            if not isinstance(item, dict):
                continue
            opportunity_cards.append(
                "<article class='finding'>"
                f"<div class='top'><h3>{escape(str(item.get('title') or 'Opportunity'))}</h3>"
                f"<span>{escape(str(item.get('priority') or 'unknown'))}</span></div>"
                f"<p>{escape(str(item.get('evidence') or ''))}</p>"
                f"<p><b>Business implication:</b> {escape(str(item.get('business_implication') or ''))}</p>"
                f"<p><b>Priority rationale:</b> {escape(str(item.get('priority_reason') or ''))}</p>"
                f"<p><b>Recommended action:</b> {escape(str(item.get('recommended_action') or ''))}</p>"
                f"<p><b>Confidence rationale:</b> {escape(str(item.get('confidence_reason') or ''))}</p>"
                f"<small>Service fit: {escape(str(item.get('service_fit') or 'unknown'))} · "
                f"Qualitative confidence estimate: {escape(str(item.get('confidence') or 'unknown'))} · "
                f"Effort: {escape(str(item.get('effort') or 'unknown'))} · "
                f"Confidence: {escape(str(item.get('confidence') or 'unknown'))}</small></article>"
            )
        limitations = [escape(str(item)) for item in (ai.get("limitations") or []) if isinstance(item, str)]
        ai_html = (
            "<section><h2>AI business analysis</h2>"
            f"<article class='finding'><p>{ai_summary}</p></article>"
            + "".join(snapshot_cards)
            + ("<h2>Prioritized opportunities</h2>" + "".join(opportunity_cards) if opportunity_cards else "")
            + ("<h2>Analysis limitations</h2><ul>" + "".join(f"<li>{item}</li>" for item in limitations) + "</ul>" if limitations else "")
            + "</section>"
        )
    metadata = [
        ("Submitted URL", audit.get("submitted_url")), ("Final URL", audit.get("final_url")),
        ("HTTP status", audit.get("http_status")), ("Audit status", audit.get("status")),
        ("Observed at", result.get("observed_at")), ("Generated at", report.get("generated_at")),
    ]
    rows = "".join(
        f"<div><dt>{escape(str(label))}</dt><dd>{escape(str(value if value is not None else '—'))}</dd></div>"
        for label, value in metadata
    )
    title = escape(str(audit.get("page_title") or audit.get("final_url") or "Website Audit"))
    scope = escape(str(result.get("scope") or "No scope metadata available."))
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{title} — SPECTRA Audit</title><style>"
        "body{font:15px/1.6 system-ui,sans-serif;max-width:1000px;margin:40px auto;padding:0 20px;color:#18202c;background:#f6f7fb}"
        "h1{font-size:28px}h2{font-size:18px}.meta,.finding,details{background:#fff;border:1px solid #dfe3eb;border-radius:12px;padding:18px;margin:14px 0}"
        ".meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px}.meta div{min-width:0}dt{font-size:12px;color:#647084}dd{margin:2px 0;overflow-wrap:anywhere}"
        ".top{display:flex;justify-content:space-between;gap:12px}.top span{font-size:12px;text-transform:uppercase;color:#7a4c18}"
        "p,small{overflow-wrap:anywhere}small{display:block;color:#657084;margin-top:8px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;background:#111827;color:#e5e7eb;padding:18px;border-radius:10px}"
        "blockquote{margin:12px 0;padding:10px 14px;border-left:3px solid #347fc2;background:#f1f6fb;color:#334155}"
        "</style></head><body>"
        "<header><p>VORNEX SPECTRA · TECHNICAL INTELLIGENCE</p>"
        f"<h1>{title}</h1><p>{scope}</p></header>"
        f"<section class='meta'>{rows}</section>"
        + ai_html
        + f"<h2>Technical findings ({len(findings)})</h2>"
        + "".join(finding_cards)
        + "<details><summary>Captured page data (JSON)</summary><pre>" + page_data + "</pre></details>"
        + "</body></html>"
    )


@require_http_methods(["GET"])
def website_audit_export(request, audit_id):
    if not settings.DEBUG and not request.user.is_authenticated:
        return _error("authentication_required", 401)
    audit = WebsiteAudit.objects.filter(id=audit_id, **_owner_filter(request)).first()
    if not audit:
        return _error("audit_not_found", 404)
    export_format = (request.GET.get("format") or "html").strip().lower()
    if export_format not in {"html", "json", "md"}:
        return _error({"code": "unsupported_export_format", "message": "Supported formats are html, json, and md."}, 400)
    report = _audit_export_payload(audit)
    filename = f"vornex-spectra-audit-{audit.id}.{export_format}"
    if export_format == "json":
        response = JsonResponse(report, json_dumps_params={"ensure_ascii": False, "indent": 2})
    elif export_format == "md":
        response = HttpResponse(_render_audit_markdown(report), content_type="text/markdown; charset=utf-8")
    else:
        response = HttpResponse(_render_audit_html(report), content_type="text/html; charset=utf-8")
        response["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response
