# VORNEX SPECTRA

SPECTRA یک دستیار هوشمند خصوصی برای مالک VORNEX است. فضای کاری فقط شامل «دستیار هوشمند» و «شخصی‌سازی» است.

## امکانات

- گفت‌وگوی فارسی و انگلیسی با Gemini، OpenAI و Grok/xAI؛ انتخاب مدل، پاسخ جریانی و توقف درخواست.
- تاریخچهٔ گفتگو، جست‌وجو، تغییر نام، سنجاق و حذف؛ فایل‌ها و پیام‌ها فقط برای مالک حساب قابل دسترسی‌اند.
- جست‌وجوی وب با منابع عمومی، تحلیل غیرفعال وب‌سایت، خزش محدود و گزارش‌های ذخیره‌شده.
- پیوست تا پنج فایل (مجموعاً تا ۲۰ مگابایت)، ساخت PDF محلی و تولید تصویر با ارائه‌دهندهٔ پیکربندی‌شده.
- شخصی‌سازی مالک: نام، زمینه، هدف‌ها، ترجیحات، خدمات، مهارت‌ها و یادداشت‌های دائمی. استفاده از این اطلاعات قابل خاموش‌کردن است.
- انتقال یادداشت‌های راهبردی قبلی و خلاصهٔ نتایج ثبت‌شده به شخصی‌سازی؛ بخش‌ها و داده‌های مشتریان بالقوه حذف می‌شوند.

## توسعهٔ محلی

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
npm --prefix frontend ci
DJANGO_DEBUG=true .venv/bin/python backend/manage.py migrate
DJANGO_DEBUG=true .venv/bin/python backend/manage.py runserver 0.0.0.0:8000
npm --prefix frontend run dev -- --host 0.0.0.0
```

برای حساب مالک، `DJANGO_DEBUG=true .venv/bin/python backend/manage.py createsuperuser` را اجرا کنید. تنظیمات و کلیدهای واقعی فقط در محیط سرور قرار می‌گیرند؛ نمونه‌ها در `.env.example` و `.env.production.example` هستند.

## تست

```bash
DJANGO_DEBUG=true .venv/bin/python backend/manage.py test core --noinput
DJANGO_DEBUG=true .venv/bin/python backend/manage.py makemigrations --check --dry-run
npm --prefix frontend test
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run build
```

برای اجرای تست‌های واقعی مرورگر، Chromium را نصب کنید یا `SPECTRA_CHROMIUM_EXECUTABLE` را تنظیم کنید. بدون Chromium، فقط دو تست مرورگر رد می‌شوند.

## دیپلوی

`Procfile`، `nixpacks.toml`، `scripts/start_backend.sh`، تنظیمات Django، Cloudflare worker و پیکربندی Vite برای دیپلوی حفظ شده‌اند. مهاجرت‌ها افزایشی‌اند و برای دیتابیس موجود اجرا می‌شوند؛ هیچ تنظیم یا کلید پروداکشن در این بازسازی تغییر نکرده است. جزئیات بیشتر: [Deployment readiness](docs/DEPLOYMENT_READINESS.md).
