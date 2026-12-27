import assert from 'node:assert/strict';
import { test } from 'node:test';
import { artifactIntent, chatIdFromPath, chatPath, fallbackImageModels, fallbackModels, formatMessageTime, isChatRoute, isImageModel, isWebsiteAnalysisRequest, mergeModels, modelFromId, modelName, modelSelectable, modelVerificationLabel, nextChatModel, nextImageModel, parseSseFrame, providerForModel, providerStatusMessage, safeSourceUrl, sectionForModel, sortConversations, sourceEvidenceLabel, sourceHost, websiteUrl } from '../src/chatState.ts';

const model = (id, provider, available = true) => ({ id, name: id.toUpperCase(), provider, available, group: 'general' });

test('pinning sorts first without changing the original conversation list', () => {
  const items = [{ id: 'a', title: 'A', model: 'x', pinned: false, updated_at: '2026-12-23T12:00:00Z' }, { id: 'b', title: 'B', model: 'x', pinned: true, updated_at: '2026-12-20T12:00:00Z' }];
  assert.deepEqual(sortConversations(items).map(item => item.id), ['b', 'a']);
  assert.deepEqual(items.map(item => item.id), ['a', 'b']);
});

test('curated models never override a live entry and all listed models are selectable', () => {
  const live = [model('gemini-4-hydrogen', 'gemini')];
  const curated = [{ ...model('gemini-4-hydrogen', 'gemini', false), catalogue_source: 'curated_candidate' }, model('gemini-3.8-flash', 'gemini', false)];
  const merged = mergeModels(live, curated);
  assert.equal(merged.length, 2);
  assert.ok(merged.every(item => item.available && modelSelectable(item)));
});

test('GPT and Grok remain selectable without entitlement or pricing labels', () => {
  const paid = { ...model('gpt-6-luna', 'openai'), pricing: 'paid_api' };
  const grok = { ...model('grok-4.7', 'xai'), pricing: 'paid_api' };
  const merged = mergeModels([paid, grok], []);
  assert.deepEqual(merged.map(item => item.id), [paid.id, grok.id]);
  assert.ok(merged.every(modelSelectable));
  assert.equal(nextChatModel(paid.id, paid.id, merged), paid.id);
  assert.equal(modelVerificationLabel(paid), '');
});

test('source evidence labels distinguish page text from a search snippet', () => {
  assert.equal(sourceEvidenceLabel({ title: 'A', url: 'https://example.com', evidence_type: 'page_excerpt' }), 'متن صفحه دریافت شد');
  assert.equal(sourceEvidenceLabel({ title: 'A', url: 'https://example.com', evidence_type: 'search_snippet' }), 'خلاصه موتور جست‌وجو');
});

test('model labels and provider detection are stable', () => {
  assert.equal(providerForModel('gpt-6-luna'), 'openai');
  assert.equal(providerForModel('gemini-3.8-flash'), 'gemini');
  assert.equal(modelName('gpt-6-luna', [model('gpt-6-luna', 'openai')]), 'GPT-6-LUNA');
  assert.equal(modelName('', []), 'انتخاب مدل');
});

test('new chats retain an available selection or recover to the available default', () => {
  const live = [model('gemini-3.8-flash', 'gemini'), model('gemini-4-hydrogen', 'gemini')];
  const listed = model('gemini-3.5-flash-lite', 'gemini', false);
  assert.equal(nextChatModel('gemini-4-hydrogen', 'gemini-3.8-flash', [...live, listed]), 'gemini-4-hydrogen');
  assert.equal(nextChatModel('gemini-3.5-flash-lite', 'gemini-3.8-flash', [...live, listed]), listed.id);
  assert.equal(nextChatModel('missing', 'gemini-3.8-flash', live), 'gemini-3.8-flash');
  assert.equal(nextChatModel('', 'missing', live), 'gemini-3.8-flash');
  assert.equal(nextChatModel('', '', [listed]), listed.id);
});

test('source links are restricted to safe HTTP URLs', () => {
  assert.equal(safeSourceUrl('javascript:alert(1)'), '');
  assert.equal(safeSourceUrl('https://example.com/news'), 'https://example.com/news');
  assert.equal(sourceHost('https://www.example.com/news'), 'example.com');
});

test('SSE parser handles multiline data and malformed frames', () => {
  assert.deepEqual(parseSseFrame('event: message\ndata: {"type":"delta",\ndata: "text":"hello"}'), { type: 'delta', text: 'hello' });
  assert.equal(parseSseFrame('data: broken'), null);
  assert.equal(parseSseFrame(': heartbeat'), null);
});

test('message timestamps are formatted without throwing on invalid values', () => {
  assert.equal(formatMessageTime('invalid'), '');
  assert.equal(formatMessageTime(''), '');
  assert.notEqual(formatMessageTime('2026-12-23T18:30:00Z'), '');
});

test('Grok is identified and curated entries remain selectable', () => {
  assert.equal(providerForModel('grok-4.7'), 'xai');
  const curated = { ...model('grok-4.7', 'xai', false), pricing: 'paid_api', catalogue_source: 'curated_candidate' };
  assert.equal(mergeModels([], [curated])[0].available, true);
  assert.equal(nextChatModel(curated.id, curated.id, [curated]), curated.id);
});

test('fallback catalogue keeps all three providers visible even without a live response', () => {
  assert.deepEqual(new Set(fallbackModels.map(item => item.provider)), new Set(['gemini', 'openai', 'xai']));
  assert.ok(fallbackModels.filter(item => item.provider === 'openai').length >= 3);
  assert.ok(fallbackModels.filter(item => item.provider === 'xai').length >= 3);
  assert.ok(fallbackModels.every(item => item.available === true));
  assert.equal(nextChatModel('', '', fallbackModels), fallbackModels[0].id);
});

test('live and unknown provider models remain visible and selectable', () => {
  const dynamic = { ...model('gpt-6-astra', 'openai'), pricing: 'paid_api', catalogue_source: 'live_api' };
  const xai = { ...model('grok-3', 'xai'), pricing: 'paid_api', catalogue_source: 'live_api' };
  const merged = mergeModels([dynamic, xai], []);
  assert.equal(merged.length, 2);
  assert.ok(merged.every(item => item.available && modelSelectable(item)));
  assert.equal(modelVerificationLabel(merged[0]), '');
  assert.equal(modelVerificationLabel(fallbackModels.find(item => item.id === 'gpt-6-luna')), '');
});

test('account metadata does not affect model selection', () => {
  const luna = { ...model('gpt-6-luna', 'openai'), pricing: 'account_entitlement', account_entitlement: true };
  assert.equal(nextChatModel('', luna.id, [luna]), luna.id);
  assert.equal(mergeModels([luna], [])[0].id, luna.id);
});

test('image models are separate from chat and retain provider identity', () => {
  assert.ok(fallbackImageModels.some(item => item.provider === 'xai'));
  assert.ok(fallbackImageModels.some(item => item.provider === 'openai'));
  assert.ok(fallbackImageModels.some(item => item.provider === 'gemini'));
  assert.ok(fallbackImageModels.every(isImageModel));
  assert.equal(sectionForModel('gpt-image-2.6-sunburst'), 'image');
  assert.equal(providerForModel('gpt-image-2.6-sunburst'), 'openai');
  assert.equal(nextChatModel('', '', [...fallbackImageModels, ...fallbackModels]), fallbackModels[0].id);
  assert.equal(nextImageModel('', '', [...fallbackModels, ...fallbackImageModels]), fallbackImageModels[0].id);
});

test('chat URLs require a UUID and preserve direct links', () => {
  const id = 'a9f3e6c1-1234-4abc-8def-001122334455';
  assert.equal(chatPath(id), '/chat/' + id);
  assert.equal(chatIdFromPath('/chat/' + id + '/?tab=2'), id);
  assert.equal(chatIdFromPath('/chat/not-a-uuid'), null);
  assert.equal(chatIdFromPath('/'), null);
  assert.equal(isChatRoute('/chat/not-a-uuid'), true);
  assert.equal(isChatRoute('/workspace'), false);
});

test('artifact intent is explicit and allows local generation without a chat model', () => {
  assert.equal(artifactIntent('یک PDF بساز: گزارش فروش'), 'pdf');
  assert.equal(artifactIntent('Generate an image: VORNEX'), 'image');
  assert.equal(artifactIntent('آیا می‌توانی PDF بسازی؟'), null);
  assert.equal(artifactIntent('این فایل را تحلیل کن'), null);
});

test('provider diagnostics distinguish a configured but unavailable Grok catalogue', () => {
  assert.equal(providerStatusMessage({ configured: true, catalogue_status: 'unavailable', catalogue_message: 'فهرست Grok در دسترس نیست.' }), 'فهرست Grok در دسترس نیست.');
  assert.equal(providerStatusMessage({ configured: false, catalogue_status: 'not_configured' }), 'کلید این ارائه‌دهنده در بک‌اند تنظیم نشده است.');
  assert.equal(providerStatusMessage({ configured: true, catalogue_status: 'available' }), '');
  assert.match(providerStatusMessage({ configured: true, catalogue_status: 'partial' }), /بخشی/);
});

test('live model metadata takes precedence over curated and dynamic metadata', () => {
  const live = { ...model('grok-4.7', 'xai'), catalogue_source: 'live_api', name: 'Live Grok' };
  const curated = { ...model('grok-4.7', 'xai'), catalogue_source: 'curated_candidate', name: 'Curated Grok' };
  assert.equal(mergeModels([live], [curated])[0].name, 'Live Grok');
  assert.equal(mergeModels([model('grok-4.7', 'xai')], [curated])[0].name, 'GROK-4.7');
  assert.equal(mergeModels([curated], [live])[0].name, 'Live Grok');
});

test('stored dynamic Grok models can be restored without losing provider identity', () => {
  assert.equal(modelFromId('grok-9-preview').provider, 'xai');
  assert.equal(modelFromId('grok-imagine-image-9').capability, 'image');
  assert.equal(modelFromId('unknown'), null);
  assert.equal(modelFromId('grok-4.5').thinking_supported, true);
  assert.equal(modelFromId('grok-4.5-latest').thinking_supported, true);
  assert.equal(modelFromId('grok-4.7-2026-12-23').thinking_supported, true);
  assert.equal(modelFromId('grok-9-preview').thinking_supported, false);
  assert.equal(nextChatModel('grok-9-preview', 'gemini-3.8-flash', fallbackModels), 'grok-9-preview');
  assert.equal(nextImageModel('grok-imagine-image-9', '', fallbackImageModels), 'grok-imagine-image-9');
});

test('website URLs normalize bare hosts, Persian punctuation and explicit links', () => {
  assert.equal(websiteUrl('https://alsalibiconnect.com/applications/connect-device-status-permissions.html'), 'https://alsalibiconnect.com/applications/connect-device-status-permissions.html');
  assert.equal(websiteUrl('example.com'), 'https://example.com/');
  assert.equal(websiteUrl('لینک:example.com/contact'), 'https://example.com/contact');
  assert.equal(websiteUrl('این لینک را بررسی کن: (www.example.com/about).'), 'https://www.example.com/about');
  assert.equal(websiteUrl('«example.com»'), 'https://example.com/');
  assert.equal(websiteUrl('https://example.com/path?x=1#part'), 'https://example.com/path?x=1#part');
  assert.equal(websiteUrl('user@example.com'), '');
  assert.equal(websiteUrl('https://user:pass@example.com'), '');
  assert.equal(websiteUrl('ftp://example.com'), '');
});

test('explicit Persian and English website review requests route to the audit', () => {
  assert.equal(isWebsiteAnalysisRequest('https://example.com'), true);
  assert.equal(isWebsiteAnalysisRequest('example.com'), true);
  assert.equal(isWebsiteAnalysisRequest('این سایت را بررسی کن: https://example.com/about'), true);
  assert.equal(isWebsiteAnalysisRequest('این لینک رو چک کن: example.com'), true);
  assert.equal(isWebsiteAnalysisRequest('Please audit https://example.com'), true);
  assert.equal(isWebsiteAnalysisRequest('این لینک را برای من بفرست: https://example.com'), false);
  assert.equal(isWebsiteAnalysisRequest('سلام'), false);
});

test('Grok diagnostics are capability-specific and do not hide working chat', () => {
  const status = { configured: true, catalogue_status: 'partial', chat_catalogue_status: 'available', image_catalogue_status: 'unavailable', catalogue_message: 'فهرست تصویر در دسترس نیست.' };
  assert.equal(providerStatusMessage(status, 'chat'), '');
  assert.equal(providerStatusMessage(status, 'image'), 'فهرست تصویر در دسترس نیست.');
});

test('Grok network diagnostics preserve HTTP status without claiming an invalid key', () => {
  const status = { configured: true, catalogue_status: 'unavailable', catalogue_error: 'network_blocked', catalogue_http_status: 403, catalogue_message: 'پاسخ HTML از شبکه؛ اعتبار کلید تأیید نشد (HTTP 403).' };
  assert.equal(providerStatusMessage(status, 'chat'), status.catalogue_message);
  assert.match(providerStatusMessage(status, 'chat'), /HTTP 403/);
  assert.doesNotMatch(providerStatusMessage(status, 'chat'), /کلید.*نامعتبر/);
});
