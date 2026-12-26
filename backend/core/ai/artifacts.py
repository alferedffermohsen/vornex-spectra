"""Real, local PDFs/simple graphics and explicit provider-backed image generation."""

import io
import os
import re
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from .catalogue import IMAGE_MODELS, candidate_image_models, image_model as supported_image_model, provider_for_model

FONT_PATH = Path(__file__).parent / "assets" / "Vazirmatn-Regular.ttf"
PERSIAN = re.compile(r"[\u0600-\u06ff]")
PDF_WORD = re.compile(r"\bpdf\b|پی[\s‌-]*دی[\s‌-]*اف|فایل\s+پی", re.I)
IMAGE_WORD = re.compile(r"\b(?:image|picture|photo|png|jpg|jpeg|poster|banner|card|chart|graph|diagram|flowchart)\b|تصویر|عکس|پوستر|کارت|بنر|نمودار|دیاگرام|فلوچارت", re.I)
ACTION = re.compile(r"(?:بساز|ساخت|تولید|ایجاد|طراحی|رسم|تهیه|دریافت|خروجی|generate|create|make|render|draw|design|produce|build|export|convert)", re.I)
QUESTION = re.compile(r"(?:می[\s‌-]*توانی|می[\s‌-]*تونی|آیا|قابلیت|can you|could you|do you|are you able|is it possible)", re.I)
ARTISTIC = re.compile(r"(?:photoreal|realistic|portrait|landscape|sunset|sunrise|cat|dog|animal|photo|عکس|واقعی|پرتره|منظره|غروب|طلوع|حیوان|گربه|سگ|تصویر از)", re.I)


def artifact_intent(prompt):
    prompt = (prompt or "").strip()
    if not prompt or not ACTION.search(prompt):
        return None
    if QUESTION.search(prompt) and not re.search(r"لطفاً|لطفا|please", prompt, re.I):
        return None
    if PDF_WORD.search(prompt):
        return "pdf"
    if IMAGE_WORD.search(prompt):
        return "image"
    return None


def _clean_prompt(prompt):
    text = re.sub(r"https?://\S+", "", prompt or "").strip()
    text = re.sub(r"^(?:لطفاً|لطفا|please)\s*[,،:]?\s*", "", text, flags=re.I)
    text = re.sub(r"(?:یک|یه|یک عدد|a|an|the)\s+", "", text, flags=re.I)
    text = re.sub(r"(?:فایل\s+)?(?:پی[\s‌-]*دی[\s‌-]*اف|pdf|تصویر|عکس|پوستر|کارت|بنر|نمودار|دیاگرام|فلوچارت|image|picture|photo|png|jpg|jpeg|poster|banner|card|chart|graph|diagram|flowchart)\s*", "", text, flags=re.I)
    text = re.sub(r"(?:بساز|ساخت|تولید|ایجاد|طراحی|رسم|تهیه|دریافت|خروجی|generate|create|make|render|draw|design|produce|build|export|convert)\s*", "", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip(" :؛،.,!?؟\n")


def _title(prompt, kind):
    cleaned = _clean_prompt(prompt)
    if not cleaned:
        return "گزارش SPECTRA" if kind == "pdf" else "تصویر SPECTRA"
    first = re.split(r"[\n.:؛؛!?؟]", cleaned, maxsplit=1)[0].strip()
    return first[:85] or ("گزارش SPECTRA" if kind == "pdf" else "تصویر SPECTRA")


def _source_content(prompt, source_text="", model_text=""):
    cleaned = _clean_prompt(prompt)
    explicit = ""
    if ":" in prompt or "：" in prompt or "\n" in prompt:
        explicit = re.split(r"[:：\n]", prompt, maxsplit=1)[1].strip()
    if source_text.strip():
        return source_text.strip()[:40000]
    if explicit and len(explicit) >= 4:
        return explicit[:40000]
    if model_text.strip() and len(model_text.strip()) > 20 and not re.search(r"[?؟]|چه متنی|کدام متن|برای ساخت.*(?:لازم|نیاز)|متن.*(?:بفرست|ارسال|مشخص)|please provide|what content|need.*(?:text|content)|send.*(?:text|content)", model_text, re.I):
        return model_text.strip()[:40000]
    if len(cleaned) >= 15 and not re.fullmatch(r"(?:برای من|از این متن|از فایل|از متن|با محتوا|برای این موضوع|for me|from this|from file)", cleaned, re.I):
        return cleaned[:40000]
    return ""


def _shape(text):
    if not PERSIAN.search(text):
        return text
    return get_display(arabic_reshaper.reshape(text), base_dir="R")


def _wrap(text, font_name, size, width):
    result = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            result.append("")
            continue
        words = line.split()
        current = ""
        for word in words:
            candidate = (current + " " + word).strip()
            if pdfmetrics.stringWidth(_shape(candidate), font_name, size) <= width or not current:
                current = candidate
            else:
                result.append(current)
                current = word
        if current:
            result.append(current)
    return result


def pdf_bytes(title, content):
    pdfmetrics.registerFont(TTFont("Vazirmatn", str(FONT_PATH)))
    output = io.BytesIO()
    document = canvas.Canvas(output, pagesize=(595.28, 841.89), pageCompression=1)
    document.setTitle(title)
    document.setAuthor("VORNEX SPECTRA")
    width, height = 595.28, 841.89
    left, right, top = 56, width - 56, height - 64
    content = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", content)
    content = re.sub(r"\*\*(.+?)\*\*", r"\1", content)
    body = _wrap(content, "Vazirmatn", 12, right - left)
    pages = []
    current = []
    for line in body:
        if len(current) >= 37:
            pages.append(current)
            current = []
        current.append(line)
    if current or not pages:
        pages.append(current)
    for page_number, lines in enumerate(pages, 1):
        document.setFillColor(HexColor("#101827"))
        document.rect(0, height - 24, width, 24, fill=1, stroke=0)
        document.setFillColor(HexColor("#e2e8f0"))
        document.setFont("Vazirmatn", 9)
        document.drawString(left, height - 16, "VORNEX / SPECTRA")
        document.setFillColor(HexColor("#111827"))
        document.setFont("Vazirmatn", 21)
        title_lines = _wrap(title, "Vazirmatn", 21, right - left)[:2]
        y = top
        for title_line in title_lines:
            if PERSIAN.search(title_line):
                document.drawRightString(right, y, _shape(title_line))
            else:
                document.drawString(left, y, title_line)
            y -= 29
        document.setStrokeColor(HexColor("#d8dee9"))
        document.line(left, y - 3, right, y - 3)
        y -= 27
        document.setFont("Vazirmatn", 12)
        for line in lines:
            if not line:
                y -= 12
                continue
            if PERSIAN.search(line):
                document.drawRightString(right, y, _shape(line))
            else:
                document.drawString(left, y, line)
            y -= 17
        document.setStrokeColor(HexColor("#e2e8f0"))
        document.line(left, 48, right, 48)
        document.setFillColor(HexColor("#64748b"))
        document.setFont("Vazirmatn", 9)
        document.drawString(left, 32, f"SPECTRA / {page_number} / {len(pages)}")
        document.showPage()
    document.save()
    return output.getvalue()


def _image_font(size):
    return ImageFont.truetype(str(FONT_PATH), size=size)


def _image_wrap(text, font, width):
    result = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        current = ""
        for word in raw.split():
            candidate = (current + " " + word).strip()
            if font.getlength(_shape(candidate)) <= width or not current:
                current = candidate
            else:
                result.append(current)
                current = word
        if current:
            result.append(current)
    return result


def _chart_data(text):
    data = []
    for match in re.finditer(r"(?:^|[\n,،;])\s*([^:\n,،;]{1,35})\s*[:=]\s*([+-]?\d+(?:\.\d+)?)\s*(?=$|[\n,،;])", text):
        label = match.group(1).strip()
        if label and len(data) < 6:
            data.append((label, float(match.group(2))))
    return data if len(data) >= 2 else []


def image_bytes(title, content):
    image = Image.new("RGB", (1200, 760), "#0b1120")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((32, 32, 1168, 728), radius=30, fill="#111b2d", outline="#334155", width=2)
    draw.rounded_rectangle((64, 64, 76, 112), radius=6, fill="#60a5fa")
    draw.text((94, 70), "VORNEX / SPECTRA", font=_image_font(22), fill="#93c5fd")
    title_font = _image_font(44)
    title_lines = _image_wrap(title, title_font, 1000)[:2]
    y = 145
    for line in title_lines:
        draw.text((1100 if PERSIAN.search(line) else 100, y), _shape(line), font=title_font, fill="#f1f5f9", anchor="ra" if PERSIAN.search(line) else "la")
        y += 60
    data = _chart_data(content)
    if data:
        maximum = max(abs(value) for _, value in data) or 1
        base = 600
        for index, (label, value) in enumerate(data):
            x = 140 + index * int(900 / len(data))
            bar_width = min(95, int(620 / len(data)))
            bar_height = max(4, int(abs(value) / maximum * 260))
            draw.rounded_rectangle((x, base - bar_height, x + bar_width, base), radius=8, fill="#60a5fa")
            draw.text((x + bar_width / 2, base - bar_height - 28), str(int(value) if value.is_integer() else value), font=_image_font(22), fill="#e2e8f0", anchor="ma")
            draw.text((x + bar_width / 2, base + 25), _shape(label), font=_image_font(20), fill="#cbd5e1", anchor="ma")
    else:
        body_font = _image_font(26)
        for line in _image_wrap(content, body_font, 960)[:9]:
            draw.text((1100 if PERSIAN.search(line) else 100, y), _shape(line), font=body_font, fill="#cbd5e1", anchor="ra" if PERSIAN.search(line) else "la")
            y += 43
    draw.text((100, 680), "SPECTRA / LOCAL OUTPUT", font=_image_font(15), fill="#64748b")
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def image_model(provider=None):
    for name in (provider,) if provider else ("xai", "openai", "gemini"):
        requested = os.getenv(name.upper() + "_IMAGE_MODEL", "").strip()
        if requested and supported_image_model(name, requested):
            return requested
        if os.getenv(name.upper() + "_API_KEY", "").strip() and IMAGE_MODELS.get(name):
            return IMAGE_MODELS[name][0][0]
    return ""


def image_capability():
    model = image_model()
    return {"available": True, "local": True, "external": bool(model and os.getenv(provider_for_model(model).upper() + "_API_KEY", "").strip()),
            "external_model": model if model and os.getenv(provider_for_model(model).upper() + "_API_KEY", "").strip() else None,
            "models": candidate_image_models(),
            "limitations": "Local output supports simple graphics and charts; AI image generation requires a configured provider API key."}


def _external_image(prompt, model):
    from .exceptions import ProviderNotConfigured, ProviderRequestError, ProviderUnavailableError
    from .providers.gemini import GeminiProvider
    from .providers.openai import OpenAIProvider
    from .providers.xai import XAIProvider
    provider = provider_for_model(model)
    if not provider or not supported_image_model(provider, model):
        raise ProviderRequestError("این مدل تصویری پشتیبانی نمی‌شود.")
    client = {"gemini": GeminiProvider, "openai": OpenAIProvider, "xai": XAIProvider}[provider]()
    if not client.is_configured():
        raise ProviderNotConfigured("کلید ارائه‌دهنده این مدل تصویری تنظیم نشده است.")
    data = client.generate_image(prompt, model)
    if not isinstance(data, bytes) or not data:
        raise ProviderUnavailableError("مدل تصویری خروجی قابل دریافت برنگرداند.")
    if len(data) > 12 * 1024 * 1024:
        raise ProviderUnavailableError("تصویر برگشتی بیش از حد مجاز است.")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > 40_000_000:
                raise ProviderUnavailableError("ابعاد تصویر برگشتی بیش از حد مجاز است.")
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            output = io.BytesIO()
            image.convert("RGB").save(output, format="PNG", optimize=True)
            return output.getvalue()
    except (OSError, ValueError) as exc:
        raise ProviderUnavailableError("تصویر برگشتی مدل معتبر نبود.") from exc


def create_artifact(kind, prompt, source_text="", model_text="", image_model_id=""):
    title = _title(prompt, kind)
    content = _source_content(prompt, source_text, model_text)
    if kind == "pdf":
        if not content:
            return None, "برای ساخت PDF، متن موردنظر را بعد از دو نقطه بنویس یا فایل مبدا را پیوست کن."
        return {"name": "spectra-report.pdf", "mime_type": "application/pdf", "data": pdf_bytes(title, content), "kind": "pdf", "source": "local"}, "فایل PDF آماده شد و می‌توانی آن را دانلود کنی."
    if kind == "image":
        if image_model_id:
            data = _external_image(prompt, image_model_id)
            return {"name": "spectra-image.png", "mime_type": "image/png", "data": data, "kind": "image", "source": image_model_id}, "تصویر آماده شد و می‌توانی آن را دانلود کنی."
        if ARTISTIC.search(prompt) and not re.search(r"از (?:این )?(?:متن|داده|فایل)|from (?:this )?(?:text|data|file)", prompt, re.I):
            return None, "برای ساخت تصویر هنری یا واقع‌گرایانه، از بخش «تولید تصویر» یک مدل تصویری انتخاب کن. برای کارت متنی، پوستر ساده یا نمودار هم می‌توانی همین‌جا درخواست بدهی."
        if not content:
            return None, "برای ساخت تصویر ساده، موضوع یا متن کارت را بنویس؛ برای نمودار هم نام هر بخش و عدد آن را بده."
        return {"name": "spectra-image.png", "mime_type": "image/png", "data": image_bytes(title, content), "kind": "image", "source": "local"}, "تصویر ساده آماده شد و می‌توانی آن را دانلود کنی."
    return None, "این نوع خروجی پشتیبانی نمی‌شود."
