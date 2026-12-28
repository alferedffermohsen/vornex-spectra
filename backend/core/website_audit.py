import ipaddress
import http.client
import socket
import ssl
import xml.etree.ElementTree as ET
import os
import logging
import fnmatch
import shutil
import re
import time
from urllib.parse import parse_qsl, urlsplit, urlunsplit, urljoin, urldefrag

from django.utils import timezone
from playwright.sync_api import Error as PlaywrightError, sync_playwright


logger = logging.getLogger(__name__)


def _detect_access_challenge(status, headers, title, body_text):
    """Identify HTTP access failures and common anti-bot challenge interstitials."""
    normalized_headers = {
        str(key).lower(): str(value).lower()
        for key, value in (headers or {}).items()
    }
    sample = " ".join((str(title or ""), str(body_text or "")[:12000])).lower()
    signals = (
        "just a moment",
        "performing security verification",
        "checking your browser",
        "verify you are human",
        "attention required! | cloudflare",
        "cf-chl-",
        "/cdn-cgi/challenge-platform/",
        "security challenge",
        "complete the security check",
        "enable javascript and cookies to continue",
    )
    matched = [signal for signal in signals if signal in sample]
    cloudflare_challenge = "challenge" in normalized_headers.get("cf-mitigated", "")
    blocked_status = status in (401, 403, 429)
    detected = bool(cloudflare_challenge or matched or blocked_status)
    if not detected:
        return {"detected": False, "kind": None, "provider": None, "http_status": status, "signals": []}
    kind = "security_challenge" if cloudflare_challenge or matched else "access_denied"
    provider = "cloudflare" if (
        cloudflare_challenge or "cloudflare" in sample or "cf-chl-" in sample
    ) else "unknown"
    return {
        "detected": True,
        "kind": kind,
        "provider": provider,
        "http_status": status,
        "signals": matched[:5] or [f"http_{status}"],
    }


class WebsiteAuditError(Exception):
    def __init__(self, code, message, status=400):
        self.code = code
        self.message = message
        self.status = status
        super().__init__(message)


class WebsiteAuditCancelled(WebsiteAuditError):
    def __init__(self):
        super().__init__("audit_cancelled", "بررسی سایت به درخواست شما متوقف شد.", 409)


def resolve_public_target(hostname):
    host = hostname.rstrip(".").encode("idna").decode("ascii").lower()
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise WebsiteAuditError("target_not_public", "Only public internet hosts are allowed.")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not literal.is_global:
            raise WebsiteAuditError("target_not_public", "Private, local, and reserved IP addresses are blocked.")
        return host, str(literal)
    try:
        records = socket.getaddrinfo(host, None, family=socket.AF_INET, type=socket.SOCK_STREAM)
    except OSError:
        raise WebsiteAuditError("dns_resolution_failed", "The target host could not be resolved.") from None
    addresses = sorted({record[4][0] for record in records})
    if not addresses:
        raise WebsiteAuditError("dns_resolution_failed", "The target host has no public IPv4 address.")
    parsed = [ipaddress.ip_address(address) for address in addresses]
    if any(not address.is_global for address in parsed):
        raise WebsiteAuditError("target_not_public", "The target resolves to a private or reserved address.")
    return host, str(parsed[0])


def validate_target_url(raw_url):
    if not isinstance(raw_url, str) or not raw_url.strip() or len(raw_url) > 1000:
        raise WebsiteAuditError("invalid_url", "A valid website URL is required.")
    try:
        parts = urlsplit(raw_url.strip())
        port = parts.port
    except ValueError:
        raise WebsiteAuditError("invalid_url", "The website URL is malformed.") from None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise WebsiteAuditError("invalid_url", "Only HTTP and HTTPS website URLs are supported.")
    if parts.username is not None or parts.password is not None:
        raise WebsiteAuditError("invalid_url", "URLs containing credentials are not allowed.")
    sensitive_keys = {"token", "access_token", "auth", "authorization", "api_key", "apikey", "key", "password", "passwd", "secret", "session", "sessionid", "code"}
    if any(key.lower() in sensitive_keys for key, _ in parse_qsl(parts.query, keep_blank_values=True)):
        raise WebsiteAuditError("sensitive_query_not_allowed", "URLs containing authentication or secret query parameters are not allowed.")
    expected_port = 443 if parts.scheme.lower() == "https" else 80
    if port not in (None, expected_port):
        raise WebsiteAuditError("port_not_allowed", "Only standard HTTP and HTTPS ports are allowed.")
    host, pinned_ip = resolve_public_target(parts.hostname)
    netloc = host
    if ":" in host:
        netloc = f"[{host}]"
    path = parts.path or "/"
    normalized = urlunsplit((parts.scheme.lower(), netloc, path, parts.query, ""))
    return {"url": normalized, "host": host, "ip": pinned_ip, "scheme": parts.scheme.lower()}


def build_findings(url, page_data, response_status, headers, observed_at):
    findings = []

    def add(category, severity, title, observation, impact, recommendation, confidence=0.98, evidence_detail=None):
        evidence = {"source_url": url, "observed_at": observed_at.isoformat(), "observation": observation}
        if evidence_detail:
            evidence["details"] = evidence_detail
        findings.append({
            "category": category, "severity": severity, "state": "observed",
            "title": title, "description": observation,
            "business_impact": impact, "recommendation": recommendation,
            "confidence": confidence, "evidence": evidence,
        })

    access_state = page_data.get("access_state") or {}
    if access_state.get("detected") or (response_status is not None and response_status >= 400):
        status = response_status if response_status is not None else access_state.get("http_status")
        kind = access_state.get("kind") or "http_error"
        title = (
            "صفحه پشت چالش امنیتی یا ضدربات قرار دارد"
            if kind == "security_challenge"
            else "دسترسی خزنده به صفحه رد شد"
            if kind == "access_denied"
            else "صفحه با خطای HTTP پاسخ داد"
        )
        detail = (
            f"نوع محدودیت: {kind}؛ ارائه‌دهنده: {access_state.get('provider') or 'نامشخص'}؛ "
            f"وضعیت HTTP: {status if status is not None else 'نامشخص'}."
        )
        add(
            "availability",
            "high" if status is not None and status >= 500 else "medium",
            title,
            detail,
            "خزنده نتوانست محتوای واقعی صفحه را دریافت کند؛ این مشاهده به‌تنهایی ثابت نمی‌کند بازدیدکنندگان انسانی نیز مسدود هستند.",
            "دسترسی خزنده را از طریق مدیر سایت یا فرایند رسمی مجاز بررسی کنید. چالش امنیتی را دور نزنید.",
            confidence=0.99,
            evidence_detail={"access_state": access_state, "http_status": status},
        )
        return findings


    if response_status is not None and response_status >= 400:
        add("availability", "high" if response_status >= 500 else "medium",
            "صفحه با خطای HTTP پاسخ داد", f"HTTP status: {response_status}.",
            "بازدیدکنندگان یا موتورهای جست‌وجو ممکن است نتوانند صفحه را دریافت کنند.",
            "علت پاسخ HTTP را بررسی و دسترسی پایدار صفحه را تأیید کنید.")
    if not page_data.get("title"):
        add("seo", "medium", "عنوان صفحه وجود ندارد", "عنصر title خالی یا غایب است.",
            "عنوان نامشخص می‌تواند فهم موضوع صفحه و نمایش آن در نتایج جست‌وجو را تضعیف کند.",
            "برای صفحه یک عنوان دقیق و منحصربه‌فرد تعریف کنید.")
    elif len(page_data["title"]) > 65:
        add("seo", "low", "عنوان صفحه طولانی است", f"طول عنوان {len(page_data['title'])} نویسه است.",
            "عنوان طولانی ممکن است در نتایج جست‌وجو ناقص نمایش داده شود.",
            "عنوان را کوتاه و متناسب با هدف صفحه بازنویسی کنید.")
    if not page_data.get("description"):
        add("seo", "medium", "توضیحات متا وجود ندارد", "meta description پیدا نشد.",
            "صفحه توضیح کنترل‌شده‌ای برای نمایش در نتایج جست‌وجو ندارد.",
            "یک توضیح روشن و اختصاصی برای صفحه اضافه کنید.")
    if page_data.get("h1_count", 0) == 0:
        add("seo", "medium", "عنوان اصلی H1 پیدا نشد", "هیچ عنصر H1 در صفحه مشاهده نشد.",
            "ساختار محتوایی صفحه برای کاربران و موتورهای جست‌وجو کمتر روشن است.",
            "یک عنوان H1 توصیفی و منطبق با محتوای اصلی اضافه کنید.")
    elif page_data.get("h1_count", 0) > 1:
        add("seo", "low", "چند عنوان H1 در صفحه وجود دارد", f"{page_data['h1_count']} عنصر H1 مشاهده شد.",
            "سلسله‌مراتب معنایی صفحه ممکن است مبهم شود.",
            "ساختار عنوان‌ها را بازبینی و یک H1 اصلی نگه دارید.")
    if not page_data.get("canonical"):
        add("seo", "low", "نشانی canonical مشخص نشده است", "پیوند canonical در سند پیدا نشد.",
            "در سایت‌هایی با URLهای تکراری، موتور جست‌وجو ممکن است نسخه اصلی صفحه را به‌درستی تشخیص ندهد.",
            "در صورت نیاز، canonical صحیح و مطلق را برای صفحه تعریف کنید.")
    if not page_data.get("lang"):
        add("accessibility", "medium", "زبان سند مشخص نشده است", "ویژگی lang روی عنصر html وجود ندارد.",
            "فناوری‌های کمکی ممکن است زبان محتوا را اشتباه تشخیص دهند.",
            "زبان اصلی صفحه را با ویژگی lang روی html مشخص کنید.")
    if not page_data.get("viewport"):
        add("mobile_ux", "medium", "تنظیم viewport موبایل وجود ندارد", "meta viewport پیدا نشد.",
            "نمایش صفحه روی دستگاه‌های موبایل ممکن است نامناسب باشد.",
            "meta viewport استاندارد را اضافه و چیدمان موبایل را بررسی کنید.")
    missing_alt = page_data.get("images_missing_alt", 0)
    if missing_alt:
        add("accessibility", "medium", "تصاویر بدون متن جایگزین", f"{missing_alt} تصویر از {page_data.get('images_total', 0)} تصویر فاقد alt است.",
            "کاربران صفحه‌خوان ممکن است اطلاعات تصویری مهم را دریافت نکنند.",
            "برای تصاویر معنادار alt توصیفی و برای تصاویر تزئینی alt خالی تعریف کنید.")
    unnamed_buttons = page_data.get("buttons_missing_name", 0)
    if unnamed_buttons:
        add("accessibility", "medium", "دکمه‌های بدون نام قابل‌دسترسی", f"{unnamed_buttons} دکمه نام قابل‌دسترسی ندارد.",
            "کاربران صفحه‌خوان و ابزارهای کنترل کمکی ممکن است عملکرد دکمه‌ها را تشخیص ندهند.",
            "برای هر دکمه نام قابل‌دسترسی واضح تعریف کنید.")
    unlabeled_inputs = page_data.get("inputs_missing_label", 0)
    if unlabeled_inputs:
        add("accessibility", "medium", "فیلدهای فرم بدون برچسب", f"{unlabeled_inputs} ورودی فرم برچسب یا نام قابل‌دسترسی ندارد.",
            "کاربران صفحه‌خوان ممکن است هدف فیلدهای فرم را تشخیص ندهند.",
            "برای هر ورودی label مرتبط یا نام قابل‌دسترسی تعریف کنید.")
    if not page_data.get("og_title"):
        add("seo", "low", "عنوان Open Graph صفحه تعریف نشده", "متادیتای og:title در صفحه وجود ندارد.",
            "هنگام اشتراک‌گذاری صفحه ممکن است عنوان نامناسب یا عنوان خودکار نمایش داده شود.",
            "یک og:title دقیق و متناسب با محتوای صفحه تعریف کنید.")
    if not page_data.get("og_description"):
        add("seo", "low", "توضیح Open Graph صفحه تعریف نشده", "متادیتای og:description در صفحه وجود ندارد.",
            "پیش‌نمایش شبکه‌های اجتماعی ممکن است توضیح مفیدی از صفحه نداشته باشد.",
            "یک og:description کوتاه و مرتبط با صفحه اضافه کنید.")
    if page_data.get("robots_noindex"):
        add("seo", "low", "صفحه دارای دستور noindex است",
            f"دستورهای robots ثبت‌شده: {page_data.get('robots_directives')}.",
            "موتورهای جست‌وجویی که این دستور را رعایت کنند ممکن است صفحه را ایندکس نکنند.",
            "بررسی کنید که noindex برای این صفحه عمدی باشد.")
    if page_data.get("headings_skipped_levels", 0):
        add("accessibility", "low", "در سلسله‌مراتب تیترها یک یا چند سطح رد شده است",
            f"در {page_data['headings_skipped_levels']} مورد، سطح تیتر یک یا چند پله جلو رفته است.",
            "پرش در ترتیب تیترها می‌تواند پیمایش ساختار سند را برای کاربران فناوری‌های کمکی دشوار کند.",
            "سطوح تیتر را به‌ترتیب منطقی و بدون پرش استفاده کنید.")
    if not page_data.get("main_landmark_count", 0):
        add("accessibility", "low", "نشانگر محتوای اصلی صفحه وجود ندارد",
            "عنصر main یا landmark با نقش main شناسایی نشد.",
            "دسترسی مستقیم کاربران فناوری‌های کمکی به محتوای اصلی صفحه دشوارتر می‌شود.",
            "محتوای اصلی صفحه را در یک landmark از نوع main قرار دهید.")
    if page_data.get("links_missing_name", 0):
        add("accessibility", "medium", "پیوندهای بدون نام دسترس‌پذیر شناسایی شدند",
            f"برای {page_data['links_missing_name']} پیوند، نام دسترس‌پذیر شناسایی نشد.",
            "کاربران صفحه‌خوان ممکن است هدف این پیوندها را متوجه نشوند.",
            "برای هر پیوند معنادار، متن توصیفی یا نام دسترس‌پذیر تعریف کنید.",
            evidence_detail={"affected_elements": page_data.get("links_missing_name_items", [])[:20], "total_affected": page_data.get("links_missing_name", 0)})
    if page_data.get("contrast_low_count", 0) >= 3 and page_data.get("contrast_sample_count", 0) >= 5:
        add("accessibility", "medium", "احتمال کنتراست پایین در بخشی از متن‌ها",
            f"در {page_data['contrast_low_count']} مورد از {page_data['contrast_sample_count']} نمونه، نسبت کنتراست محاسبه‌شده کمتر از آستانه متناسب با اندازه و وزن متن بود.",
            "کنتراست پایین می‌تواند خواندن محتوا را برای افراد کم‌بینا دشوار کند.",
            "موارد علامت‌گذاری‌شده را دستی بررسی و رنگ متن و پس‌زمینه را با معیار کنتراست متناسب WCAG اصلاح کنید.",
            confidence=0.72)
    if page_data.get("jsonld_invalid_count", 0):
        add("seo", "low", "ساختار JSON-LD نامعتبر شناسایی شد",
            f"محتوای {page_data['jsonld_invalid_count']} بلوک JSON-LD به‌عنوان JSON قابل‌تجزیه نبود.",
            "داده ساختاریافته نامعتبر ممکن است توسط موتورهای جست‌وجو و ابزارهای پردازش به‌درستی خوانده نشود.",
            "ساختار JSON هر بلوک JSON-LD را اعتبارسنجی و خطاهای نحوی آن را اصلاح کنید.")

    mobile = page_data.get("mobile_layout") or {}
    if mobile.get("horizontal_overflow"):
        add(
            "mobile_ux", "medium", "Horizontal overflow at mobile viewport",
            f"At a 390px viewport, document content extends to {mobile.get('scroll_width')}px, exceeding the viewport by {mobile.get('overflow_px')}px.",
            "Visitors on narrow screens may need unintended horizontal scrolling or may miss clipped content.",
            "Inspect the listed overflowing elements and adjust responsive widths, long labels, media, and container sizing.",
            confidence=0.94,
        )
    if mobile.get("small_tap_target_count", 0) >= 5:
        add(
            "mobile_ux", "low", "Several mobile controls have small touch targets",
            f"{mobile.get('small_tap_target_count')} visible interactive elements were smaller than 32 CSS pixels in at least one dimension.",
            "Small controls can be harder to activate accurately on touch screens, especially for users with motor impairments.",
            "Increase key interactive targets toward approximately 44x44 CSS pixels and provide adequate spacing.",
            confidence=0.78,
            evidence_detail={"viewport_width": mobile.get("viewport_width"), "affected_elements": mobile.get("small_tap_targets", [])[:12], "total_affected": mobile.get("small_tap_target_count", 0)},
        )

    canonical = page_data.get("canonical") or ""
    if canonical and not page_data.get("canonical_valid", False):
        add("seo", "medium", "Canonical URL uses an unsupported or invalid URL",
            f"The declared canonical URL could not be validated as HTTP or HTTPS: {canonical[:240]}.",
            "Search engines may receive an unusable canonical signal and choose a different preferred URL.",
            "Set the canonical link to a valid absolute HTTP or HTTPS URL.", confidence=0.90)
    elif canonical and not page_data.get("canonical_same_origin", True):
        add("seo", "low", "Canonical URL points to a different origin",
            f"The canonical URL is cross-origin: {canonical[:240]}. Cross-origin canonicals can be intentional, so this is a review signal.",
            "An unintended cross-origin canonical can consolidate search signals onto another site.",
            "Confirm that the cross-origin canonical is intentional and points to the preferred version.", confidence=0.72)
    og_url = page_data.get("og_url") or ""
    if og_url and not page_data.get("og_url_valid", False):
        add("seo", "low", "Open Graph URL is invalid",
            f"The declared og:url is not a valid HTTP or HTTPS URL: {og_url[:240]}.",
            "Social platforms may not resolve the intended page URL when generating link previews.",
            "Set og:url to a valid absolute page URL.", confidence=0.90)
    elif og_url and not page_data.get("og_url_same_origin", True):
        add("seo", "low", "Open Graph URL points to a different origin",
            f"The declared og:url is cross-origin: {og_url[:240]}.",
            "Social previews may reference a different website than the page being inspected.",
            "Verify that og:url matches the intended canonical page.", confidence=0.78)
    if not page_data.get("og_image_present", False):
        add("seo", "low", "Open Graph image is not declared",
            "No og:image metadata value was present in the inspected page.",
            "Shared links may render without a deliberate preview image on social platforms.",
            "Provide a representative og:image URL and verify the image dimensions and availability.")
    elif not page_data.get("og_image_valid", False):
        add("seo", "medium", "Open Graph image URL is invalid",
            "The declared og:image does not resolve to a valid HTTP or HTTPS URL.",
            "Social link previews may fail to display the intended image.",
            "Set og:image to a valid publicly accessible HTTP or HTTPS image URL.", confidence=0.90)
    if page_data.get("jsonld_count", 0) and page_data.get("jsonld_blocks_without_type", 0):
        add("seo", "low", "Some JSON-LD blocks have no detectable @type",
            f"{page_data['jsonld_blocks_without_type']} of {page_data['jsonld_count']} parsed JSON-LD blocks contained no detectable @type.",
            "Structured data without a recognizable type may provide limited or no useful entity information to search engines.",
            "Review the JSON-LD graph and ensure intended entity nodes declare appropriate @type values.", confidence=0.78)
    if page_data.get("resource_count", 0) >= 80:
        add("performance", "medium", "High number of page resource entries",
            f"The browser recorded {page_data['resource_count']} resource entries during this page load.",
            "A large resource set can increase connection overhead and page-loading work, especially on constrained devices.",
            "Review unnecessary scripts, stylesheets, fonts, and images; defer or consolidate resources where appropriate.",
            confidence=0.70)
    if page_data.get("resource_transfer_bytes", 0) >= 3 * 1024 * 1024:
        add("performance", "medium", "High known resource transfer volume",
            f"Known resource transfer sizes total {page_data['resource_transfer_bytes']} bytes; cross-origin timing restrictions may hide additional bytes.",
            "A heavier page can increase data usage and delay loading on slower connections.",
            "Compress and appropriately size images, reduce unused JavaScript, and inspect caching and lazy-loading behavior.",
            confidence=0.72)
    if page_data.get("ttfb_ms") is not None and page_data["ttfb_ms"] > 1000:
        add("performance", "low", "Slow sampled time to first byte",
            f"The browser recorded a navigation responseStart of {page_data['ttfb_ms']} ms in this single sample.",
            "A slow initial response can delay the start of page rendering.",
            "Measure server response time across repeated runs and review backend, caching, and network latency.",
            confidence=0.66)
    if page_data.get("fcp_ms") is not None and page_data["fcp_ms"] > 3000:
        add("performance", "low", "Slow sampled first contentful paint",
            f"The browser recorded First Contentful Paint at {page_data['fcp_ms']} ms in this single sample.",
            "Visitors may wait longer before seeing the first rendered content.",
            "Repeat measurements under controlled mobile and desktop conditions, then optimize critical CSS, fonts, and blocking resources.",
            confidence=0.66)

    keyboard = page_data.get("keyboard_focus") or {}
    missing_focus = keyboard.get("missing_indicator_count", 0)
    if missing_focus:
        examples = keyboard.get("missing_indicators", [])[:8]
        labels = [item.get("name") or item.get("tag") or "unnamed control" for item in examples]
        add(
            "accessibility", "medium",
            "Keyboard-focused elements may lack a visible focus indicator",
            f"Tab navigation focused {keyboard.get('focused_count', 0)} elements; "
            f"{missing_focus} sampled elements had no detectable outline or box-shadow while :focus-visible. "
            f"Examples: {', '.join(labels)}. This is a bounded visual-style signal, not a complete WCAG audit.",
            "Keyboard-only visitors may lose track of their current position and have difficulty operating the site.",
            "Provide a clearly visible :focus-visible style for interactive controls and verify contrast against adjacent colors.",
            confidence=0.76,
        )
    header_checks = [
        ("content-security-policy", "امنیت", "هدر Content-Security-Policy وجود ندارد", "medium",
         "نبود CSP یک لایه دفاعی مهم در برابر تزریق محتوای ناخواسته را حذف می‌کند.",
         "سیاست CSP متناسب با منابع واقعی سایت طراحی و به‌تدریج اعمال کنید."),
        ("x-content-type-options", "امنیت", "هدر X-Content-Type-Options وجود ندارد", "low",
         "مرورگر ممکن است نوع محتوای برخی پاسخ‌ها را حدس بزند.",
         "هدر X-Content-Type-Options: nosniff را تنظیم کنید."),
        ("referrer-policy", "امنیت", "هدر Referrer-Policy وجود ندارد", "low",
         "ممکن است اطلاعات URL در درخواست‌های ارجاعی بیش از نیاز منتقل شود.",
         "یک Referrer-Policy محدودکننده و سازگار با نیاز سایت انتخاب کنید."),
        ("strict-transport-security", "امنیت", "هدر HSTS وجود ندارد", "low",
         "مرورگرها الزام دائمی برای استفاده از HTTPS دریافت نمی‌کنند.",
         "در صورت پشتیبانی کامل HTTPS، HSTS را با تنظیمات امن فعال کنید."),
    ]
    for key, category, title, severity, impact, recommendation in header_checks:
        if key == "strict-transport-security" and not url.lower().startswith("https://"):
            continue
        if not headers.get(key):
            add(category, severity, title, f"هدر پاسخ {key} مشاهده نشد.", impact, recommendation)
    return findings



def inspect_keyboard_focus(page, max_steps=40, cancel_check=None):
    """Sample real Tab navigation without activating links, buttons, or form controls."""
    max_steps = max(1, min(int(max_steps), 60))
    candidate_count = page.evaluate(r"""() => {
      const selector = 'a[href],area[href],button,input:not([type="hidden"]),select,textarea,iframe,[tabindex],[contenteditable="true"],[role="button"],[role="link"],[role="checkbox"],[role="radio"],[role="menuitem"]';
      return [...document.querySelectorAll(selector)].filter(el => {
        const style = getComputedStyle(el);
        return el.tabIndex >= 0 && !el.matches(':disabled,[inert]') &&
          style.display !== 'none' && style.visibility !== 'hidden' && el.getClientRects().length > 0;
      }).length;
    }""")
    sequence = []
    seen = set()
    cycle_detected = False
    for step in range(max_steps):
        if cancel_check:
            cancel_check()
        page.keyboard.press("Tab")
        state = page.evaluate(r"""() => {
          const el = document.activeElement;
          if (!el || el === document.body || el === document.documentElement) return null;
          const selector = 'a[href],area[href],button,input:not([type="hidden"]),select,textarea,iframe,[tabindex],[contenteditable="true"],[role="button"],[role="link"],[role="checkbox"],[role="radio"],[role="menuitem"]';
          const candidates = [...document.querySelectorAll(selector)].filter(node => {
            const style = getComputedStyle(node);
            return node.tabIndex >= 0 && !node.matches(':disabled,[inert]') &&
              style.display !== 'none' && style.visibility !== 'hidden' && node.getClientRects().length > 0;
          });
          const style = getComputedStyle(el);
          const text = value => (value || '').replace(/\s+/g, ' ').trim();
          const labelledBy = text((el.getAttribute('aria-labelledby') || '').split(/\s+/)
            .map(id => document.getElementById(id)?.innerText || '').join(' '));
          const name = text(el.getAttribute('aria-label')) || labelledBy ||
            text(el.labels ? [...el.labels].map(label => label.innerText).join(' ') : '') ||
            text(el.innerText) || text(el.value) || text(el.getAttribute('title')) ||
            text(el.getAttribute('alt'));
          const outlineWidth = Number.parseFloat(style.outlineWidth) || 0;
          const outlineColor = style.outlineColor;
          const outlineVisible = style.outlineStyle !== 'none' && outlineWidth > 0 &&
            outlineColor !== 'transparent' && !/rgba\([^)]*,\s*0\s*\)/.test(outlineColor);
          const shadowVisible = style.boxShadow !== 'none';
          let safeHref = null;
          if (el.href) {
            try { const u = new URL(el.href); safeHref = u.origin + u.pathname; } catch {}
          }
          return {
            element_index: candidates.indexOf(el),
            tag: el.tagName.toLowerCase(),
            role: el.getAttribute('role') || '',
            type: el.getAttribute('type') || '',
            name: name.slice(0, 120),
            href: safeHref,
            tab_index: el.tabIndex,
            focus_visible: el.matches(':focus-visible'),
            focus_indicator_visible: (outlineVisible || shadowVisible) && el.matches(':focus-visible'),
            outline: (style.outlineStyle + ' ' + style.outlineWidth + ' ' + style.outlineColor).slice(0, 100),
            box_shadow: style.boxShadow === 'none' ? 'none' : style.boxShadow.slice(0, 100)
          };
        }""")
        if not state:
            break
        key = state.get("element_index")
        if key is not None and key in seen:
            cycle_detected = True
            break
        if key is not None:
            seen.add(key)
        state["order"] = len(sequence) + 1
        sequence.append(state)
    missing = [item for item in sequence if not item["focus_indicator_visible"]]
    return {
        "candidate_count": candidate_count,
        "focused_count": len(sequence),
        "missing_indicator_count": len(missing),
        "cycle_detected": cycle_detected,
        "truncated": len(sequence) >= max_steps and not cycle_detected,
        "sequence": sequence,
        "missing_indicators": [
            {"order": item["order"], "tag": item["tag"], "role": item["role"],
             "name": item["name"], "href": item["href"]}
            for item in missing[:20]
        ],
    }


def _browser_unavailable(exc):
    message = str(exc).lower()
    return any(value in message for value in ("executable doesn't exist", "executable does not exist", "browser was not found", "failed to launch", "missing dependencies", "shared libraries", "browser binary", "error while loading shared libraries"))


def _inspect_static(target, timeout_ms, cancel_check=None):
    from .website_static import PageParser

    url = target["url"]
    for _ in range(4):
        if cancel_check:
            cancel_check()
        try:
            fetched = _fetch_same_host_resource(
                url, target, max_bytes=2 * 1024 * 1024, timeout=max(1, min(12, timeout_ms / 1000)),
                accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
                user_agent="Mozilla/5.0 (compatible; VORNEX-SPECTRA/1.0; +passive website audit)",
            )
        except WebsiteAuditError as exc:
            if cancel_check:
                cancel_check()
            raise WebsiteAuditError("website_unreachable", "ارتباط با وب‌سایت برقرار نشد یا پاسخ آن در زمان مجاز دریافت نشد.", 502) from exc
        if cancel_check:
            cancel_check()
        if fetched.get("redirect_blocked") and fetched.get("location"):
            try:
                candidate = validate_target_url(urljoin(url, fetched["location"]))
            except WebsiteAuditError:
                break
            if candidate["host"] != target["host"] or candidate["scheme"] != target["scheme"] or candidate["url"] == url:
                break
            url = candidate["url"]
            continue
        break
    if fetched.get("redirect_blocked") or fetched.get("too_large"):
        raise WebsiteAuditError("website_response_unavailable", "وب‌سایت پاسخ HTML قابل بررسی برنگرداند.", 502)
    headers = {str(key).lower(): value for key, value in (fetched.get("headers") or {}).items()}
    content_type = headers.get("content-type", "").lower()
    if content_type and not any(value in content_type for value in ("text/html", "application/xhtml", "text/plain")):
        raise WebsiteAuditError("unsupported_content_type", "این نشانی HTML وب‌سایت نیست؛ یک صفحه عمومی سایت را وارد کن.", 422)
    encoding = "utf-8"
    match = re.search(r"charset\s*=\s*['\"]?([\w.-]+)", content_type)
    if match:
        encoding = match.group(1)
    try:
        html = fetched.get("body", b"").decode(encoding, errors="replace")
    except LookupError:
        html = fetched.get("body", b"").decode("utf-8", errors="replace")
    parser = PageParser(url)
    parser.feed(html)
    parser.close()
    page_data, body_text = parser.page_data()
    status = fetched.get("status")
    access = _detect_access_challenge(status, headers, page_data["title"], body_text)
    page_data["access_state"] = access
    if access["detected"] or (status is not None and status >= 400):
        page_data.update({"title": "", "description": "", "link_urls": [], "content_summary": {"headings": [], "paragraphs": [], "calls_to_action": [], "navigation_labels": []}})
    observed = timezone.now()
    findings = build_findings(url, page_data, status, headers, observed)
    return {"result": {
        "submitted_url": target["url"], "final_url": url, "http_status": status,
        "title": page_data["title"], "description": page_data["description"], "observed_at": observed.isoformat(),
        "page_data": page_data, "response_headers": headers, "request_count": 1, "findings": findings,
        "inspection_mode": "static_html", "scope": "Static public HTML fallback; JavaScript rendering, screenshots, mobile layout, performance timing and keyboard checks were not assessed; passive inspection only",
    }, "screenshot": None, "mobile_screenshot": None}


def _static_fallback(target, timeout_ms, cancel_check, browser_error):
    if cancel_check:
        cancel_check()
    try:
        return _inspect_static(target, timeout_ms, cancel_check)
    except WebsiteAuditError:
        raise
    except Exception as exc:
        logger.exception("Website static fallback failed (%s).", type(exc).__name__)
        raise WebsiteAuditError("inspection_failed", "بررسی مرورگر و HTML عمومی با خطا مواجه شد؛ دوباره تلاش کن.", 502) from browser_error


def inspect_website(raw_url, timeout_ms=20000, capture_screenshots=True, cancel_check=None):
    target = validate_target_url(raw_url)
    if cancel_check:
        cancel_check()
    request_counter = {"count": 0}
    browser = None
    try:
        with sync_playwright() as playwright:
            resolver_rules = []
            if target["host"] != target["ip"]:
                resolver_rules.append(f"MAP {target['host']} {target['ip']}")
            resolver_rules.append("MAP * ~NOTFOUND")
            launch_args = ["--disable-quic", "--disable-webrtc", "--host-resolver-rules=" + ", ".join(resolver_rules)]
            try:
                if os.name == "nt":
                    browser = playwright.chromium.launch(channel=os.getenv("SPECTRA_PLAYWRIGHT_CHANNEL", "msedge"), headless=True, args=launch_args)
                else:
                    executable = os.getenv("SPECTRA_CHROMIUM_EXECUTABLE", "") or next((path for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable") if (path := shutil.which(name))), None)
                    browser = playwright.chromium.launch(headless=True, args=launch_args, **({"executable_path": executable} if executable else {}))
            except PlaywrightError as exc:
                fallback_executable = os.getenv("SPECTRA_CHROMIUM_EXECUTABLE", "") or next((path for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable") if (path := shutil.which(name))), None)
                try:
                    browser = playwright.chromium.launch(headless=True, args=launch_args, **({"executable_path": fallback_executable} if fallback_executable else {}))
                except PlaywrightError as fallback_exc:
                    if cancel_check:
                        cancel_check()
                    raise fallback_exc from exc
            context = browser.new_context(
                viewport={"width": 1440, "height": 1000},
                accept_downloads=False,
                service_workers="block",
            )
            if hasattr(context, "route_web_socket"):
                context.route_web_socket("**/*", lambda websocket: websocket.close())
            page = context.new_page()

            def guard_request(route):
                request = route.request
                request_counter["count"] += 1
                try:
                    if cancel_check:
                        cancel_check()
                    parts = urlsplit(request.url)
                    if parts.scheme not in ("http", "https"):
                        route.abort()
                        return
                    if (parts.hostname or "").rstrip(".").encode("idna").decode("ascii").lower() != target["host"]:
                        route.abort()
                        return
                    expected_port = 443 if parts.scheme == "https" else 80
                    if parts.port not in (None, expected_port) or parts.username is not None or parts.password is not None:
                        route.abort()
                        return
                    if request.method not in ("GET", "HEAD") or request_counter["count"] > 80:
                        route.abort()
                        return
                    route.continue_()
                except WebsiteAuditCancelled:
                    route.abort()
                    raise
                except Exception:
                    route.abort()

            page.route("**/*", guard_request)
            if cancel_check:
                cancel_check()
            response = page.goto(target["url"], wait_until="domcontentloaded", timeout=timeout_ms)
            if cancel_check:
                cancel_check()
            page.wait_for_timeout(180 if not capture_screenshots else 300)
            if cancel_check:
                cancel_check()
            response_status = response.status if response else None
            raw_headers = response.headers if response else {}
            response_headers = {
                str(key).lower(): str(value) for key, value in raw_headers.items()
            } if isinstance(raw_headers, dict) else {}
            initial_title = page.title()
            try:
                initial_body_text = page.locator("body").inner_text(timeout=1500)
            except Exception:
                initial_body_text = ""
            access_state = _detect_access_challenge(
                response_status, response_headers, initial_title, initial_body_text
            )
            if access_state["detected"] or (
                response_status is not None and response_status >= 400
            ):
                observed_at = timezone.now()
                page_data = {
                    "title": "",
                    "description": "",
                    "access_state": access_state,
                    "content_summary": {
                        "headings": [], "paragraphs": [],
                        "calls_to_action": [], "navigation_labels": [],
                    },
                    "link_urls": [],
                    "links_count": 0,
                    "inspection_mode": "browser",
                }
                findings = build_findings(
                    page.url, page_data, response_status, response_headers, observed_at
                )
                result = {
                    "submitted_url": target["url"],
                    "final_url": page.url,
                    "http_status": response_status,
                    "title": "",
                    "description": "",
                    "observed_at": observed_at.isoformat(),
                    "page_data": page_data,
                    "response_headers": {
                        key: response_headers[key] for key in (
                            "content-security-policy", "x-content-type-options",
                            "referrer-policy", "strict-transport-security",
                            "x-frame-options", "permissions-policy",
                        ) if key in response_headers
                    },
                    "request_count": request_counter["count"],
                    "findings": findings,
                    "inspection_mode": "browser",
                    "scope": "access-restricted page; page content, SEO, accessibility, performance, and visual checks were not assessed; passive inspection only",
                }
                context.close()
                browser.close()
                browser = None
                return {"result": result, "screenshot": None, "mobile_screenshot": None}
            if cancel_check:
                cancel_check()
            page_data = page.evaluate(r"""() => {
              const text = (value) => (value || '').trim();
              const images = [...document.images];
              const buttons = [...document.querySelectorAll('button,[role="button"]')];
              const accessibleName = (el) => text(el.getAttribute('aria-label')) ||
                text((el.getAttribute('aria-labelledby') || '').split(/\s+/).map(id => document.getElementById(id)?.innerText || '').join(' ')) ||
                text(el.labels ? [...el.labels].map(label => label.innerText).join(' ') : '') ||
                text(el.innerText) || (el.namespaceURI === 'http://www.w3.org/2000/svg' ? text(el.textContent) : '') || text(el.value) || text(el.getAttribute('title')) || text(el.getAttribute('alt'));
              const hrefValue = (el) => el.getAttribute('href') || el.getAttributeNS('http://www.w3.org/1999/xlink', 'href') || '';
              const hasHref = (el) => el.hasAttribute('href') || el.hasAttributeNS('http://www.w3.org/1999/xlink', 'href');
              const hrefFor = (el) => {
                const raw = hrefValue(el);
                if (!raw && !hasHref(el)) return '';
                try { const u = new URL(raw, document.baseURI); return ['http:', 'https:'].includes(u.protocol) ? u.href : ''; } catch { return ''; }
              };
              const safeElementUrl = (el) => { try { const href = hrefFor(el); if (!href) return ''; const u = new URL(href); return u.origin + u.pathname; } catch { return ''; } };
              const elementSelector = (el) => el.id ? el.tagName.toLowerCase() + '#' + el.id :
                el.getAttribute('class') ? el.tagName.toLowerCase() + '.' + el.getAttribute('class').trim().split(/\s+/).slice(0, 2).join('.') : el.tagName.toLowerCase();
              const inputs = [...document.querySelectorAll('input:not([type="hidden"]),select,textarea')];
              const unlabeledInputs = inputs.filter(el => !el.labels?.length && !el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby'));
              const nav = performance.getEntriesByType('navigation')[0];
              const headings = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6')];
              let skippedHeadingLevels = 0;
              let previousHeadingLevel = 0;
              for (const heading of headings) {
                const level = Number(heading.tagName.slice(1));
                if (previousHeadingLevel && level > previousHeadingLevel + 1) skippedHeadingLevels += 1;
                previousHeadingLevel = level;
              }
              const links = [...document.querySelectorAll('a')].filter(hasHref);
              const unnamedLinks = links.filter(el => !accessibleName(el) &&
                ![...el.querySelectorAll('img')].some(img => text(img.getAttribute('alt'))));
              const linksMissingName = unnamedLinks.length;
              const linksMissingNameItems = unnamedLinks.slice(0, 20).map(el => ({selector: elementSelector(el), href: safeElementUrl(el), text: text(el.innerText).slice(0, 100), aria_label: text(el.getAttribute('aria-label')).slice(0, 100), title: text(el.getAttribute('title')).slice(0, 100), image_alt: text(el.querySelector('img')?.getAttribute('alt')).slice(0, 100)}));
              const robotsDirectives = [...document.querySelectorAll('meta[name="robots" i],meta[name="googlebot" i]')].map(el => text(el.content)).filter(Boolean).join(', ');
              const jsonld = [...document.querySelectorAll('script[type="application/ld+json"]')];
              let jsonldInvalidCount = 0;
              let jsonldTypeCount = 0;
              let jsonldBlocksWithoutType = 0;
              const countJsonLdTypes = value => {
                const pending = [value];
                let visited = 0;
                while (pending.length && visited++ < 2000) {
                  const item = pending.pop();
                  if (!item || typeof item !== 'object') continue;
                  if (!Array.isArray(item) && item['@type']) jsonldTypeCount += 1;
                  for (const child of Object.values(item)) if (child && typeof child === 'object') pending.push(child);
                }
              };
              for (const block of jsonld) {
                try {
                  const parsed = JSON.parse(block.textContent || '');
                  const before = jsonldTypeCount;
                  countJsonLdTypes(parsed);
                  if (jsonldTypeCount === before) jsonldBlocksWithoutType += 1;
                } catch { jsonldInvalidCount += 1; }
              }
              const readMetaUrl = (value) => {
                if (!value) return {url: '', valid: false, sameOrigin: false, secure: false};
                try {
                  const parsed = new URL(value, location.href);
                  const valid = parsed.protocol === 'http:' || parsed.protocol === 'https:';
                  return {url: valid ? parsed.href : '', valid, sameOrigin: valid && parsed.origin === location.origin,
                    secure: valid && parsed.protocol === 'https:'};
                } catch { return {url: '', valid: false, sameOrigin: false, secure: false}; }
              };
              const canonicalRaw = text(document.querySelector('link[rel="canonical"]')?.getAttribute('href'));
              const canonicalInfo = readMetaUrl(canonicalRaw);
              const ogUrlRaw = text(document.querySelector('meta[property="og:url"]')?.content);
              const ogUrlInfo = readMetaUrl(ogUrlRaw);
              const ogImageRaw = text(document.querySelector('meta[property="og:image"]')?.content);
              const ogImageInfo = readMetaUrl(ogImageRaw);
              const resources = performance.getEntriesByType('resource');
              const resourceBytes = resources.reduce((sum, item) => sum + (item.transferSize || 0), 0);
              const resourceByType = {};
              for (const item of resources) {
                const type = item.initiatorType || 'other';
                resourceByType[type] = (resourceByType[type] || 0) + 1;
              }
              const paint = performance.getEntriesByType('paint');
              const fcp = paint.find(item => item.name === 'first-contentful-paint');
              const textSamples = [...document.querySelectorAll('p,li,a,button,label,h1,h2,h3,h4,h5,h6,span')].filter(el => (el.innerText || '').trim().length > 0).slice(0, 100);
              const parseRgb = value => {
                if (!value.startsWith('rgb')) return null;
                const parts = value.replace('rgba(', '').replace('rgb(', '').replace(')', '').split(',').map(Number);
                return parts.length >= 3 && parts.slice(0,3).every(Number.isFinite)
                  ? [parts[0], parts[1], parts[2], parts.length > 3 ? parts[3] : 1] : null;
              };
              const luminance = rgb => {
                const channels = rgb.slice(0,3).map(v => {
                  const c = v / 255;
                  return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
                });
                return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
              };
              let contrastSampleCount = 0;
              let contrastLowCount = 0;
              for (const el of textSamples) {
                const style = getComputedStyle(el);
                const fg = parseRgb(style.color);
                const bg = parseRgb(style.backgroundColor);
                if (!fg || !bg || fg[3] < 0.95 || bg[3] < 0.95) continue;
                const l1 = luminance(fg), l2 = luminance(bg);
                const ratio = (Math.max(l1,l2) + 0.05) / (Math.min(l1,l2) + 0.05);
                const fontSize = Number.parseFloat(style.fontSize) || 16;
                const isBold = Number.parseInt(style.fontWeight, 10) >= 700;
                const requiredRatio = fontSize >= 24 || (fontSize >= 18.66 && isBold) ? 3 : 4.5;
                contrastSampleCount += 1;
                if (ratio < requiredRatio) contrastLowCount += 1;
              }
              return {
                title: text(document.title),
                description: text(document.querySelector('meta[name="description"]')?.content),
                canonical: canonicalInfo.valid ? canonicalInfo.url : canonicalRaw.slice(0, 500),
                canonical_valid: canonicalInfo.valid,
                canonical_same_origin: canonicalInfo.sameOrigin,
                lang: text(document.documentElement.lang),
                viewport: text(document.querySelector('meta[name="viewport"]')?.content),
                og_title: text(document.querySelector('meta[property="og:title"]')?.content),
                og_description: text(document.querySelector('meta[property="og:description"]')?.content),
                og_url: ogUrlInfo.valid ? ogUrlInfo.url : ogUrlRaw.slice(0, 500),
                og_url_valid: ogUrlInfo.valid,
                og_url_same_origin: ogUrlInfo.sameOrigin,
                og_image: ogImageInfo.url,
                og_image_present: Boolean(ogImageRaw),
                og_image_valid: ogImageInfo.valid,
                og_image_secure: ogImageInfo.secure,
                robots_directives: robotsDirectives,
                robots_noindex: /\bnoindex\b/i.test(robotsDirectives),
                jsonld_count: jsonld.length,
                jsonld_invalid_count: jsonldInvalidCount,
                jsonld_type_count: jsonldTypeCount,
                jsonld_blocks_without_type: jsonldBlocksWithoutType,
                main_landmark_count: document.querySelectorAll('main,[role="main"]').length,
                headings_skipped_levels: skippedHeadingLevels,
                links_missing_name: linksMissingName,
                links_missing_name_items: linksMissingNameItems,
                contrast_sample_count: contrastSampleCount,
                contrast_low_count: contrastLowCount,
                h1_count: document.querySelectorAll('h1').length,
                h1_text: text(document.querySelector('h1')?.innerText),
                content_summary: {
                  headings: headings.filter(el => el.getClientRects().length).slice(0, 15).map(el => text(el.innerText).slice(0, 160)).filter(Boolean),
                  paragraphs: [...document.querySelectorAll('main p,main li,article p,article li')].filter(el => el.getClientRects().length).slice(0, 20).map(el => text(el.innerText).replace(/\\s+/g, ' ').slice(0, 280)).filter(Boolean),
                  calls_to_action: [...document.querySelectorAll('a[href],button,[role="button"]')].filter(el => el.getClientRects().length).slice(0, 15).map(el => accessibleName(el).slice(0, 100)).filter(Boolean),
                  navigation_labels: [...document.querySelectorAll('nav a[href],header a[href]')].filter(el => el.getClientRects().length).slice(0, 12).map(el => accessibleName(el).slice(0, 80)).filter(Boolean),
                },
                images_total: images.length,
                images_missing_alt: images.filter(img => !img.hasAttribute('alt')).length,
                buttons_missing_name: buttons.filter(el => !accessibleName(el)).length,
                inputs_missing_label: unlabeledInputs.length,
                links_count: links.length,
                link_urls: [...new Set(links.map(hrefFor).filter(Boolean))].slice(0, 40),
                forms_count: document.forms.length,
                navigation_ms: nav && nav.domContentLoadedEventEnd ? Math.round(nav.domContentLoadedEventEnd) : null,
                ttfb_ms: nav && nav.responseStart ? Math.round(nav.responseStart) : null,
                load_event_ms: nav && nav.loadEventEnd ? Math.round(nav.loadEventEnd) : null,
                fcp_ms: fcp ? Math.round(fcp.startTime) : null,
                transfer_bytes: nav && nav.transferSize ? nav.transferSize : null,
                resource_count: resources.length,
                resource_transfer_bytes: resourceBytes,
                resource_types: resourceByType
              };
            }""")
            if cancel_check:
                cancel_check()
            if not isinstance(page_data, dict) or not isinstance(page_data.get("title"), str) or not isinstance(page_data.get("description"), str):
                raise ValueError("Browser returned invalid page data")
            page_data["inspection_mode"] = "browser"
            # Capture screenshots only for the crawl root; subpages still receive structural/mobile metrics.
            screenshot = None
            if capture_screenshots:
                try:
                    page.wait_for_timeout(650)
                    screenshot = page.screenshot(type="jpeg", quality=78, full_page=False, animations="disabled")
                except Exception as exc:
                    logger.warning("Desktop screenshot capture failed for %s: %s", page.url, type(exc).__name__)
                    screenshot = None
            if cancel_check:
                cancel_check()
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(60 if capture_screenshots else 0)
            mobile_screenshot = None
            if capture_screenshots:
                try:
                    page.wait_for_timeout(230)
                    mobile_screenshot = page.screenshot(type="jpeg", quality=78, full_page=False, animations="disabled")
                except Exception as exc:
                    logger.warning("Mobile screenshot capture failed for %s: %s", page.url, type(exc).__name__)
                    mobile_screenshot = None
            if cancel_check:
                cancel_check()
            try:
                mobile_layout = page.evaluate(r"""() => {
              const width = window.innerWidth;
              const hrefValue = (el) => el.getAttribute('href') || el.getAttributeNS('http://www.w3.org/1999/xlink', 'href') || '';
              const hasHref = (el) => el.hasAttribute('href') || el.hasAttributeNS('http://www.w3.org/1999/xlink', 'href');
              const safeElementUrl = (el) => { try { const raw = hrefValue(el); if (!raw && !hasHref(el)) return ''; const u = new URL(raw, document.baseURI); return ['http:', 'https:'].includes(u.protocol) ? u.origin + u.pathname : ''; } catch { return ''; } };
              const className = (el) => (el.getAttribute('class') || '').trim();
              const visible = [...document.querySelectorAll('body *')].filter(el => {
                const r = el.getBoundingClientRect();
                const s = getComputedStyle(el);
                return r.width > 0 && r.height > 0 && s.display !== 'none' &&
                  s.visibility !== 'hidden' && Number(s.opacity) > 0.05 &&
                  r.bottom > 0 && r.top < window.innerHeight;
              });
              const interactive = visible.filter(el => el.matches(
                'button,input:not([type=hidden]),select,textarea,[role=button],[role=link]'
              ) || (el.localName === 'a' && hasHref(el)));
              const smallTargets = interactive.filter(el => {
                const r = el.getBoundingClientRect();
                return r.width < 32 || r.height < 32;
              });
              const overflowers = visible.filter(el => {
                const r = el.getBoundingClientRect();
                return r.right > width + 8 || r.left < -8;
              }).slice(0, 12).map(el => ({
                tag: el.tagName.toLowerCase(),
                selector: el.id ? '#' + el.id : className(el)
                  ? el.tagName.toLowerCase() + '.' + className(el).split(/\s+/).slice(0,2).join('.')
                  : el.tagName.toLowerCase(),
                left: Math.round(el.getBoundingClientRect().left),
                right: Math.round(el.getBoundingClientRect().right),
                width: Math.round(el.getBoundingClientRect().width)
              }));
              const root = document.documentElement;
              const body = document.body;
              const scrollWidth = Math.max(root.scrollWidth, body ? body.scrollWidth : 0);
              return {
                viewport_width: width,
                viewport_height: window.innerHeight,
                scroll_width: scrollWidth,
                horizontal_overflow: scrollWidth > width + 8,
                overflow_px: Math.max(0, scrollWidth - width),
                visible_interactive_count: interactive.length,
                small_tap_target_count: smallTargets.length,
                small_tap_targets: smallTargets.slice(0, 12).map(el => ({
                  tag: el.tagName.toLowerCase(),
                  selector: el.id ? el.tagName.toLowerCase() + '#' + el.id : className(el) ? el.tagName.toLowerCase() + '.' + className(el).split(/\s+/).slice(0, 2).join('.') : el.tagName.toLowerCase(),
                  text: (el.innerText || (el.namespaceURI === 'http://www.w3.org/2000/svg' ? el.textContent : '') || el.getAttribute('aria-label') || el.getAttribute('title') || '').trim().slice(0, 70),
                  href: safeElementUrl(el),
                  width: Math.round(el.getBoundingClientRect().width), height: Math.round(el.getBoundingClientRect().height)
                })),
                overflow_elements: overflowers
              };
            }""")
                if isinstance(mobile_layout, dict):
                    page_data["mobile_layout"] = mobile_layout
                else:
                    page_data["mobile_layout_unavailable"] = True
            except Exception as exc:
                if cancel_check:
                    cancel_check()
                logger.warning("Mobile layout sampling failed for %s (%s).", page.url, type(exc).__name__)
                page_data["mobile_layout_unavailable"] = True
            if cancel_check:
                cancel_check()
            page.set_viewport_size({"width": 1440, "height": 1000})
            if capture_screenshots:
                try:
                    page_data["keyboard_focus"] = inspect_keyboard_focus(page, max_steps=30, **({"cancel_check": cancel_check} if cancel_check else {}))
                    page_data["keyboard_focus_candidate_count"] = page_data["keyboard_focus"]["candidate_count"]
                    page_data["keyboard_focus_focused_count"] = page_data["keyboard_focus"]["focused_count"]
                    page_data["keyboard_focus_missing_indicator_count"] = page_data["keyboard_focus"]["missing_indicator_count"]
                except WebsiteAuditCancelled:
                    raise
                except Exception as exc:
                    logger.warning("Keyboard focus sampling failed for %s: %s", page.url, type(exc).__name__)
                    page_data["keyboard_focus_unavailable"] = True
            if cancel_check:
                cancel_check()
            headers = response_headers
            status = response_status
            observed_at = timezone.now()
            findings = build_findings(page.url, page_data, status, headers, observed_at)
            result = {
                "submitted_url": target["url"], "final_url": page.url,
                "http_status": status, "title": page_data["title"],
                "description": page_data["description"], "observed_at": observed_at.isoformat(),
                "page_data": page_data, "response_headers": {
                    key: headers[key] for key in (
                        "content-security-policy", "x-content-type-options",
                        "referrer-policy", "strict-transport-security",
                        "x-frame-options", "permissions-policy",
                    ) if key in headers
                },
                "request_count": request_counter["count"], "findings": findings,
                "inspection_mode": "browser",
                "scope": "single public page; sampled SEO, accessibility, performance, and up to 40 keyboard Tab focus steps; no controls activated; not a full WCAG conformance audit or Lighthouse score; passive inspection only",
            }
            context.close()
            browser.close()
            browser = None
            return {"result": result, "screenshot": screenshot, "mobile_screenshot": mobile_screenshot}
    except WebsiteAuditError:
        raise
    except PlaywrightError as exc:
        if cancel_check:
            cancel_check()
        logger.warning("Website browser inspection failed; trying public HTML (%s, unavailable=%s).", type(exc).__name__, _browser_unavailable(exc))
        return _static_fallback(target, timeout_ms, cancel_check, exc)
    except Exception as exc:
        if cancel_check:
            cancel_check()
        logger.exception("Website browser inspection failed unexpectedly; trying public HTML (%s).", type(exc).__name__)
        return _static_fallback(target, timeout_ms, cancel_check, exc)
    finally:
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass


def _fetch_same_host_resource(raw_url, root_target, max_bytes=1024 * 1024, timeout=8, accept="text/plain, application/xml, text/xml, */*;q=0.1", user_agent="VORNEX-SPECTRA/1.0 (+passive website audit)"):
    """Fetch a small same-origin resource directly from its validated, pinned IPv4."""
    target = validate_target_url(raw_url)
    if target["host"] != root_target["host"] or target["scheme"] != root_target["scheme"]:
        raise WebsiteAuditError("resource_origin_not_allowed", "Robots and sitemap resources must use the exact target origin.")
    parts = urlsplit(target["url"])
    port = 443 if target["scheme"] == "https" else 80
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query

    class PinnedHTTPConnection(http.client.HTTPConnection):
        def connect(self):
            self.sock = socket.create_connection((target["ip"], port), timeout=timeout)

    class PinnedHTTPSConnection(http.client.HTTPSConnection):
        def connect(self):
            raw = socket.create_connection((target["ip"], port), timeout=timeout)
            self.sock = self._context.wrap_socket(raw, server_hostname=target["host"])

    connection = (PinnedHTTPSConnection if target["scheme"] == "https" else PinnedHTTPConnection)(
        target["host"], port=port, timeout=timeout
    )
    try:
        connection.request("GET", path, headers={
            "Host": target["host"],
            "User-Agent": user_agent,
            "Accept": accept,
            "Accept-Encoding": "identity",
            "Connection": "close",
        })
        response = connection.getresponse()
        headers = {key.lower(): value for key, value in response.getheaders()}
        if 300 <= response.status < 400:
            return {"status": response.status, "body": b"", "headers": headers, "location": headers.get("location", ""), "redirect_blocked": True}
        body = response.read(max_bytes + 1)
        if len(body) > max_bytes:
            return {"status": response.status, "body": b"", "headers": headers, "too_large": True}
        return {"status": response.status, "body": body, "headers": headers, "redirect_blocked": False}
    except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
        raise WebsiteAuditError("resource_fetch_failed", "A same-host robots or sitemap resource could not be fetched safely.", 502) from exc
    finally:
        connection.close()


def _fetch_following_same_origin(raw_url, root_target, max_bytes=1024 * 1024, cancel_check=None):
    url = raw_url
    for _ in range(4):
        if cancel_check:
            cancel_check()
        fetched = _fetch_same_host_resource(url, root_target, max_bytes=max_bytes)
        if cancel_check:
            cancel_check()
        if not fetched.get("redirect_blocked") or not fetched.get("location"):
            return fetched
        try:
            candidate = validate_target_url(urljoin(url, fetched["location"]))
        except WebsiteAuditError:
            return fetched
        if candidate["host"] != root_target["host"] or candidate["scheme"] != root_target["scheme"] or candidate["url"] == url:
            return fetched
        url = candidate["url"]
    return fetched


def _load_robots_policy(root_target, cancel_check=None):
    robots_url = urlunsplit((root_target["scheme"], root_target["host"], "/robots.txt", "", ""))
    try:
        fetched = _fetch_following_same_origin(robots_url, root_target, max_bytes=512 * 1024,
                                               **({"cancel_check": cancel_check} if cancel_check else {}))
    except WebsiteAuditCancelled:
        raise
    except WebsiteAuditError:
        return {"state": "unavailable_fail_closed", "status": None, "rules": [], "sitemaps": [], "error_code": "robots_unavailable"}
    status = fetched["status"]
    if fetched.get("redirect_blocked") or fetched.get("too_large"):
        return {"state": "unavailable_fail_closed", "status": status, "rules": [], "sitemaps": []}
    if 200 <= status < 300:
        try:
            text = fetched["body"].decode("utf-8-sig", errors="replace")
            rules = _parse_robots_rules(text)
            sitemap_directives = []
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.lower().startswith("sitemap:"):
                    value = stripped.split(":", 1)[1].strip()
                    if value:
                        sitemap_directives.append(value)
            return {"state": "loaded", "status": status, "rules": rules, "sitemaps": sitemap_directives[:5]}
        except Exception:
            return {"state": "invalid_fail_closed", "status": status, "rules": [], "sitemaps": []}
    if status in (404, 410):
        return {"state": "missing", "status": status, "rules": [], "sitemaps": []}
    if 400 <= status < 500 and status not in (401, 403):
        return {"state": "unavailable_fail_closed", "status": status, "rules": [], "sitemaps": []}
    return {"state": "unavailable_fail_closed", "status": status, "rules": [], "sitemaps": []}


def _parse_robots_rules(text):
    groups = []
    agents = []
    directives = []
    started_rules = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            if agents or directives:
                groups.append({"agents": agents, "directives": directives})
            agents, directives, started_rules = [], [], False
            continue
        if ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "user-agent" and not started_rules:
            agents.append(value.lower())
        elif key in ("allow", "disallow") and agents:
            started_rules = True
            if value:
                directives.append((key == "allow", value))
    if agents or directives:
        groups.append({"agents": agents, "directives": directives})
    return groups


def _robots_allows(policy, url):
    if policy["state"] == "missing":
        return True
    if policy["state"] != "loaded":
        return False
    agent = "vornex-spectra"
    applicable = []
    for group in policy.get("rules", []):
        specific = [item for item in group["agents"] if item != "*" and agent.startswith(item)]
        if specific:
            applicable.append((max(map(len, specific)), group["directives"]))
        elif "*" in group["agents"]:
            applicable.append((0, group["directives"]))
    if not applicable:
        return True
    best_agent = max(score for score, _ in applicable)
    directives = [item for score, rules in applicable if score == best_agent for item in rules]
    parts = urlsplit(url)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    best_rule = None
    for allow, pattern in directives:
        anchored = pattern.endswith("$")
        pattern = pattern[:-1] if anchored else pattern
        matcher = pattern if anchored else pattern + "*"
        if fnmatch.fnmatchcase(path, matcher):
            specificity = len(pattern.replace("*", ""))
            if best_rule is None or specificity > best_rule[0] or (specificity == best_rule[0] and allow):
                best_rule = (specificity, allow)
    return True if best_rule is None else best_rule[1]


def _parse_sitemap_document(body, max_urls=2000):
    if b"<!doctype" in body.lower() or b"<!entity" in body.lower():
        raise ValueError("DTD and entity declarations are not allowed")
    root = ET.fromstring(body)
    root_name = root.tag.rsplit("}", 1)[-1].lower()
    if root_name not in ("urlset", "sitemapindex"):
        raise ValueError("Unsupported sitemap XML root")
    locations = []
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1].lower() == "loc" and element.text:
            value = element.text.strip()
            if value:
                locations.append(value)
                if len(locations) >= max_urls:
                    break
    return root_name, locations


def _discover_sitemap_urls(root_target, policy, max_documents=3, max_urls=2000, cancel_check=None):
    base = urlunsplit((root_target["scheme"], root_target["host"], "/", "", ""))
    declared = policy.get("sitemaps") or [urljoin(base, "sitemap.xml")]
    pending = list(declared)
    seen_documents = set()
    documents = []
    candidates = []
    errors = []
    seen_candidates = set()
    while pending and len(documents) < max_documents and len(candidates) < max_urls:
        if cancel_check:
            cancel_check()
        raw = pending.pop(0)
        absolute = urljoin(base, raw)
        try:
            normalized = validate_target_url(absolute)
            if normalized["host"] != root_target["host"] or normalized["scheme"] != root_target["scheme"]:
                errors.append({"url": absolute[:500], "reason": "cross_origin_skipped"})
                continue
            url = normalized["url"]
            if url in seen_documents:
                continue
            seen_documents.add(url)
            if not _robots_allows(policy, url):
                errors.append({"url": url, "reason": "robots_disallowed"})
                continue
            fetched = _fetch_following_same_origin(url, root_target, max_bytes=1024 * 1024,
                                                   **({"cancel_check": cancel_check} if cancel_check else {}))
            if fetched.get("redirect_blocked") or fetched.get("too_large") or not 200 <= fetched["status"] < 300:
                errors.append({"url": url, "reason": "fetch_unavailable", "http_status": fetched["status"]})
                continue
            kind, locations = _parse_sitemap_document(fetched["body"], max_urls=max_urls - len(candidates))
            documents.append(url)
            if kind == "sitemapindex":
                for child in locations:
                    if len(pending) + len(documents) >= max_documents:
                        break
                    pending.append(child)
            else:
                for loc in locations:
                    if len(candidates) >= max_urls:
                        break
                    candidate_url = urljoin(url, loc)
                    try:
                        candidate = validate_target_url(candidate_url)
                    except WebsiteAuditError:
                        continue
                    if candidate["host"] != root_target["host"] or candidate["scheme"] != root_target["scheme"]:
                        continue
                    normalized_candidate = candidate["url"]
                    if normalized_candidate not in seen_candidates:
                        seen_candidates.add(normalized_candidate)
                        candidates.append({"url": normalized_candidate, "from_sitemap": url, "kind": kind})
        except WebsiteAuditCancelled:
            raise
        except (WebsiteAuditError, ValueError, ET.ParseError):
            errors.append({"url": absolute[:500], "reason": "invalid_or_unsafe_sitemap"})
    return {"documents": documents, "candidates": candidates, "errors": errors}


def _crawl_page_priority(raw_url):
    # Prefer commercially useful public pages when the crawl budget is limited.
    path = (urlsplit(raw_url).path or "/").lower().rstrip("/") or "/"
    priorities = (
        (("/contact", "/contact-us", "/get-in-touch"), 0),
        (("/services", "/service", "/what-we-do"), 1),
        (("/pricing", "/plans", "/packages"), 2),
        (("/about", "/about-us", "/company"), 3),
        (("/products", "/product", "/solutions"), 4),
        (("/portfolio", "/projects", "/case-studies", "/work"), 5),
        (("/team", "/leadership"), 6),
        (("/faq", "/frequently-asked"), 7),
        (("/blog", "/news", "/insights"), 8),
    )
    for fragments, score in priorities:
        if any(path == fragment or path.startswith(fragment + "/") for fragment in fragments):
            return score
    return 20


def inspect_website_crawl(raw_url, max_pages=5000, timeout_ms=15000, progress_callback=None, cancel_check=None):
    from collections import deque

    try:
        max_pages = int(max_pages)
    except (TypeError, ValueError):
        raise WebsiteAuditError("invalid_page_limit", "Page limit must be an integer.")
    if not 2 <= max_pages <= 5000:
        raise WebsiteAuditError("invalid_page_limit", "Page limit must be between 2 and 5000.")

    pages = []
    pages_total_estimate = 1
    deadline = time.monotonic() + 360
    time_budget_reached = False

    def emit_progress(stage, message, percent, current_url=None):
        if cancel_check:
            cancel_check()
        if not progress_callback:
            return
        payload = {
            "stage": stage, "message": message,
            "percent": max(0, min(84, int(percent))),
            "pages_completed": sum(1 for item in pages if item.get("status") == "completed"),
            "pages_failed": sum(1 for item in pages if item.get("status") == "failed"),
            "pages_attempted": len(pages),
            "pages_total": pages_total_estimate,
        }
        if current_url:
            payload["current_url"] = current_url[:500]
        try:
            progress_callback(payload)
        except Exception:
            logger.exception("Could not persist website crawl progress.")

    root_target = validate_target_url(raw_url)
    root_host = root_target["host"]
    emit_progress("preparing", "اعتبارسنجی دامنه و آماده‌سازی مرورگر", 3, root_target["url"])
    robots = _load_robots_policy(root_target, **({"cancel_check": cancel_check} if cancel_check else {}))
    emit_progress("robots", "بررسی robots.txt و محدوده مجاز خزش", 7, root_target["url"])
    root_url = root_target["url"]
    if not _robots_allows(robots, root_url):
        if robots.get("error_code") == "robots_unavailable":
            raise WebsiteAuditError("robots_unavailable", "فایل robots.txt در دسترس نبود؛ برای رعایت دسترسی سایت، خزش انجام نشد.", 502)
        if robots.get("state") == "unavailable_fail_closed":
            raise WebsiteAuditError("robots_unavailable", "فایل robots.txt پاسخ قابل اعتماد نداد؛ برای رعایت دسترسی سایت، خزش انجام نشد.", 502)
        raise WebsiteAuditError("robots_disallowed", "این وب‌سایت در robots.txt دسترسی خزنده به این صفحه را مسدود کرده است.", 403)

    sitemap = _discover_sitemap_urls(root_target, robots, max_documents=20, max_urls=10000,
                                     **({"cancel_check": cancel_check} if cancel_check else {}))
    emit_progress("discovery", "کشف صفحات از sitemap و پیوندهای داخلی", 11, root_url)
    queue = deque([root_url])
    queued = {root_url}
    queued_from = {root_url: root_url}
    queued_source_kind = {root_url: "root"}
    visited = set()
    broken_links = []
    page_findings = []
    page_summaries = []
    root_screenshot = None
    root_mobile_screenshot = None
    root_page_data = {}
    root_inspected = False
    discovered_link_count = 0
    skipped_robots_disallowed = {
        item["url"] for item in sitemap["errors"] if item.get("reason") == "robots_disallowed"
    }
    sitemap_urls_seen = 0
    page_budget_exhausted = False

    # Sitemap URLs are considered after the root page; every URL is independently validated.
    sitemap_candidates = sorted(sitemap["candidates"], key=lambda item: (_crawl_page_priority(item["url"]), item["url"]))
    for item in sitemap_candidates:
        if len(queued) >= max_pages:
            page_budget_exhausted = True
            break
        try:
            candidate = validate_target_url(item["url"])
        except WebsiteAuditError:
            continue
        if candidate["host"] != root_host or candidate["scheme"] != root_target["scheme"]:
            continue
        normalized = candidate["url"]
        if not _robots_allows(robots, normalized):
            skipped_robots_disallowed.add(normalized)
            continue
        sitemap_urls_seen += 1
        if normalized not in queued:
            queued.add(normalized)
            queued_from[normalized] = item["from_sitemap"]
            queued_source_kind[normalized] = "sitemap"
            if len(queue) < max_pages:
                queue.append(normalized)
    pages_total_estimate = len(queued)
    queue = deque(sorted(queue, key=lambda item: (0 if item == root_url else 1, _crawl_page_priority(item), item)))
    emit_progress("crawling", "شروع بررسی صفحات عمومی سایت", 14, root_url)

    while queue and len(visited) < max_pages:
        if cancel_check:
            cancel_check()
        if root_inspected and time.monotonic() >= deadline:
            time_budget_reached = True
            break
        current_url = queue.popleft()
        if current_url in visited:
            continue
        visited.add(current_url)
        page_number = len(pages) + 1
        emit_progress("crawling", f"در حال بررسی صفحه {page_number} از حدود {pages_total_estimate} صفحه کشف‌شده", 14 + (64 * (page_number - 1) // max(1, pages_total_estimate)), current_url)
        try:
            target = validate_target_url(current_url)
            if target["host"] != root_host or target["scheme"] != root_target["scheme"]:
                continue
            if not _robots_allows(robots, target["url"]):
                skipped_robots_disallowed.add(target["url"])
                continue
            inspection = inspect_website(
                target["url"], timeout_ms=timeout_ms, capture_screenshots=not root_inspected,
                **({"cancel_check": cancel_check} if cancel_check else {}),
            )
            result = inspection["result"]
            final = validate_target_url(result.get("final_url") or target["url"])
            if final["host"] != root_host or final["scheme"] != root_target["scheme"]:
                continue
            if cancel_check:
                cancel_check()
            if not root_inspected:
                root_inspected = True
                root_page_data = result.get("page_data", {})
                root_screenshot = inspection.get("screenshot")
                root_mobile_screenshot = inspection.get("mobile_screenshot")
            status = result.get("http_status")
            page_data = result.get("page_data", {})
            access_state = page_data.get("access_state") or {}
            page_failed = bool(access_state.get("detected") or (status is not None and status >= 400))
            if not page_failed:
                summary = page_data.get("content_summary", {})
                page_summaries.append({
                    "url": result.get("final_url") or target["url"],
                    "title": result.get("title", ""),
                    "headings": summary.get("headings", [])[:15],
                    "paragraphs": summary.get("paragraphs", [])[:20],
                    "calls_to_action": summary.get("calls_to_action", [])[:15],
                    "navigation_labels": summary.get("navigation_labels", [])[:12],
                    "mobile_layout": page_data.get("mobile_layout", {}),
                    "links_missing_name": page_data.get("links_missing_name", 0),
                    "links_missing_name_items": page_data.get("links_missing_name_items", [])[:20],
                    "keyboard_focus_missing_indicator_count": page_data.get("keyboard_focus_missing_indicator_count"),
                })
            pages.append({
                "url": target["url"], "final_url": result.get("final_url"),
                "http_status": status, "title": result.get("title", ""),
                "finding_count": len(result.get("findings", [])),
                "status": "failed" if page_failed else "completed",
                "inspection_mode": result.get("inspection_mode") or page_data.get("inspection_mode") or "browser",
                **({"error_code": "access_restricted" if access_state.get("detected") else "http_error"} if page_failed else {}),
            })
            for finding in result.get("findings", []):
                item = dict(finding)
                item["evidence"]["source_url"] = result.get("final_url") or target["url"]
                page_findings.append(item)
            completed_count = sum(1 for item in pages if item.get("status") == "completed")
            emit_progress("crawling", f"بررسی {completed_count} صفحه انجام شد", 14 + (64 * len(pages) // max(1, pages_total_estimate)), target["url"])
            if (
                page_failed
                and not access_state.get("detected")
                and target["url"] != root_url
                and queued_source_kind.get(target["url"]) == "internal_link"
                and status is not None
            ):
                broken_links.append({
                    "url": target["url"], "http_status": status,
                    "source_page": queued_from.get(target["url"], root_url),
                    "reason": "Internal link destination returned an HTTP error",
                })
            links = page_data.get("link_urls", [])

            for link in links:
                absolute = urldefrag(urljoin(result.get("final_url") or target["url"], link))[0]
                try:
                    candidate = validate_target_url(absolute)
                except WebsiteAuditError:
                    continue
                if candidate["host"] != root_host or candidate["scheme"] != root_target["scheme"]:
                    continue
                if discovered_link_count >= max_pages * 20:
                    break
                discovered_link_count += 1
                normalized = candidate["url"]
                if not _robots_allows(robots, normalized):
                    skipped_robots_disallowed.add(normalized)
                    continue
                if normalized not in queued:
                    if len(queued) < max_pages:
                        queued.add(normalized)
                        pages_total_estimate = len(queued)
                        queued_from[normalized] = target["url"]
                        queued_source_kind[normalized] = "internal_link"
                        if len(visited) + len(queue) < max_pages:
                            queue.append(normalized)
                    else:
                        page_budget_exhausted = True
            queue = deque(sorted(queue, key=lambda item: (0 if item == root_url else 1, _crawl_page_priority(item), item)))
        except WebsiteAuditCancelled:
            raise
        except WebsiteAuditError as exc:
            logger.exception("Website page inspection failed (%s)", exc.code)
            pages.append({
                "url": current_url, "final_url": None, "http_status": None,
                "title": "", "finding_count": 0, "status": "failed",
                "error_code": exc.code, "error_message": exc.message,
            })
            emit_progress("crawling", f"بررسی صفحه با خطا مواجه شد؛ ادامهٔ صفحات مجاز", 14 + (64 * len(pages) // max(1, pages_total_estimate)), current_url)

    if not root_inspected:
        root_failure = next((item for item in pages if item.get("url") == root_url), {})
        raise WebsiteAuditError(
            root_failure.get("error_code", "crawl_failed"),
            root_failure.get("error_message") or "The root page could not be inspected.",
            502,
        )

    if cancel_check:
        cancel_check()
    emit_progress("consolidating", "تجمیع شواهد، خطاها و یافته‌های صفحات", 82, root_url)
    observed_at = timezone.now().isoformat()
    unique_findings = []
    seen_findings = set()
    for finding in page_findings:
        key = (finding.get("evidence", {}).get("source_url"), finding.get("title"))
        if key not in seen_findings:
            seen_findings.add(key)
            unique_findings.append(finding)

    for broken in broken_links:
        unique_findings.append({
            "category": "broken_link",
            "severity": "medium" if broken["http_status"] < 500 else "high",
            "state": "observed", "title": "پیوند داخلی به صفحه‌ای با خطای HTTP می‌رسد",
            "description": f"نشانی {broken['url']} با وضعیت HTTP {broken['http_status']} پاسخ داد.",
            "business_impact": "کاربرانی که این پیوند داخلی را دنبال می‌کنند ممکن است به صفحه‌ای در دسترس‌نباشند.",
            "recommendation": "نشانی مقصد را بررسی کنید و در صورت حذف یا جابه‌جایی صفحه، پیوند را اصلاح یا حذف کنید.",
            "confidence": 0.99,
            "evidence": {
                "source_url": broken["source_page"], "observed_at": observed_at,
                "observation": f"HTTP {broken['http_status']} at {broken['url']}",
            },
        })

    category_order = {"mobile_ux": 0, "accessibility": 1, "availability": 2, "broken_link": 3, "performance": 4, "security": 5, "seo": 6}
    severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    unique_findings.sort(key=lambda item: (category_order.get(item.get("category"), 7), severity_order.get(item.get("severity"), 5), -float(item.get("confidence") or 0)))

    completed_pages = [page for page in pages if page["status"] == "completed"]
    return {
        "result": {
            "submitted_url": root_url,
            "final_url": pages[0]["final_url"] if pages else root_url,
            "http_status": pages[0]["http_status"] if pages else None,
            "title": pages[0]["title"] if pages else "",
            "observed_at": observed_at,
            "page_data": root_page_data,
            "inspection_mode": root_page_data.get("inspection_mode", "browser"),
            "page_summaries": page_summaries,
            "scope": f"same-host crawl; {len(completed_pages)} pages inspected; max_pages={max_pages}; robots policy applied; passive inspection only",
            "crawl": {
                "max_pages": max_pages,
                "pages_inspected": len(completed_pages),
                "pages_failed": len(pages) - len(completed_pages),
                "internal_links_discovered": discovered_link_count,
                "discovered_urls_total": len(queued),
                "crawl_limit_reached": bool(queue) or page_budget_exhausted,
                "time_budget_reached": time_budget_reached,
                "inspection_modes": {mode: sum(page.get("inspection_mode") == mode for page in pages) for mode in ("static_html", "browser")},
                "broken_links": broken_links,
                "pages": pages,
                "robots": {"state": robots["state"], "http_status": robots["status"]},
                "sitemaps": {
                    "documents_fetched": sitemap["documents"],
                    "candidate_urls": len(sitemap["candidates"]),
                    "eligible_urls": sitemap_urls_seen,
                    "errors": sitemap["errors"],
                },
                "skipped_robots_disallowed": len(skipped_robots_disallowed),
            },
            "findings": unique_findings,
        },
        "screenshot": root_screenshot,
        "mobile_screenshot": root_mobile_screenshot,
    }
