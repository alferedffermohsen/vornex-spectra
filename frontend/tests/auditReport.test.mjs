import assert from 'node:assert/strict';
import { test } from 'node:test';
import { buildAuditMarkdown } from '../src/auditReport.ts';

const audit = (overrides = {}) => ({ submitted_url: 'https://example.test/', final_url: 'https://example.test/', result: { crawl: { pages_inspected: 2, pages_failed: 3, pages: [], max_pages: 250 } }, ...overrides });

test('failed pages are not counted as inspected', () => {
  const report = buildAuditMarkdown(audit(), {});
  assert.match(report, /صفحات بررسی‌شده:\*\* 2/);
  assert.match(report, /صفحات ناموفق: 3/);
});

test('static fallback does not claim screenshots or visual observations', () => {
  const report = buildAuditMarkdown(audit({ result: { inspection_mode: 'static_html', page_data: { inspection_mode: 'static_html' }, crawl: { pages_inspected: 1, pages_failed: 0, inspection_modes: { static_html: 1, browser: 0 } } } }), { visual_summary: 'not observed', visual_review: [{ observation: 'not observed' }], visual_scope: 'incorrect' });
  assert.match(report, /HTML عمومی بررسی شد/);
  assert.match(report, /بررسی مرورگر در این نوبت کامل نشد/);
  assert.match(report, /بررسی بصری انجام نشد/);
  assert.doesNotMatch(report, /not observed|incorrect/);
});

test('mobile sampling failure preserves desktop evidence and states the limitation', () => {
  const report = buildAuditMarkdown(audit({ result: { inspection_mode: 'browser', page_data: { mobile_layout_unavailable: true }, crawl: { pages_inspected: 1 } } }), {});
  assert.match(report, /بررسی چیدمان موبایل در این نوبت کامل نشد/);
  assert.match(report, /یافته‌های دسکتاپ همچنان/);
});

test('available screenshots retain the actual visual scope', () => {
  const report = buildAuditMarkdown(audit({ screenshot_available: true, mobile_screenshot_available: true }), { visual_scope: 'بررسی تصاویر موجود', visual_review_status: 'completed', visual_review: [{ observation: 'مشاهده مستند', viewport: 'both' }] });
  assert.match(report, /بررسی تصاویر موجود/);
  assert.match(report, /مشاهده مستند/);
});
