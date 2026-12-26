import assert from 'node:assert/strict';
import { test } from 'node:test';
import { artifactIntent, fallbackModels, formatMessageTime, mergeModels, modelName, modelSelectable, modelVerificationLabel, nextChatModel, parseSseFrame, providerForModel, safeSourceUrl, sortConversations, sourceEvidenceLabel, sourceHost } from '../src/chatState.ts';

const model = (id, provider, available = true) => ({ id, name: id.toUpperCase(), provider, available, group: 'general' });

test('pinning sorts first without changing the original conversation list', () => {
  const items = [{ id: 'a', title: 'A', model: 'x', pinned: false, updated_at: '2026-12-23T12:00:00Z' }, { id: 'b', title: 'B', model: 'x', pinned: true, updated_at: '2026-12-20T12:00:00Z' }];
  assert.deepEqual(sortConversations(items).map(item => item.id), ['b', 'a']);
  assert.deepEqual(items.map(item => item.id), ['a', 'b']);
});

test('curated unavailable models never override a live entry', () => {
  const live = [model('gemini-4-hydrogen', 'gemini')];
  const curated = [model('gemini-4-hydrogen', 'gemini', false), model('gemini-3.8-flash', 'gemini', false)];
  const merged = mergeModels(live, curated);
  assert.equal(merged.length, 2);
  assert.equal(merged[0].available, true);
  assert.equal(merged[1].available, false);
});

test('paid models stay visible but are disabled and never selected as a fallback', () => {
  const paid = { ...model('gpt-6-luna', 'openai'), pricing: 'paid_api' };
  const free = { ...model('gemini-4-hydrogen', 'gemini'), pricing: 'free_tier', pricing_verified: true };
  const merged = mergeModels([paid, free], []);
  assert.deepEqual(merged.map(item => item.id), [free.id, paid.id]);
  assert.equal(merged[1].available, false);
  assert.equal(modelSelectable(merged[1]), false);
  assert.equal(nextChatModel(paid.id, paid.id, merged), free.id);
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
  const unavailable = model('gemini-3.5-flash-lite', 'gemini', false);
  assert.equal(nextChatModel('gemini-4-hydrogen', 'gemini-3.8-flash', [...live, unavailable]), 'gemini-4-hydrogen');
  assert.equal(nextChatModel('gemini-3.5-flash-lite', 'gemini-3.8-flash', [...live, unavailable]), 'gemini-3.8-flash');
  assert.equal(nextChatModel('', 'missing', live), 'gemini-3.8-flash');
  assert.equal(nextChatModel('', '', [unavailable]), '');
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

test('Grok is identified and paid curated entries remain informational only', () => {
  assert.equal(providerForModel('grok-4.7'), 'xai');
  const curated = { ...model('grok-4.7', 'xai', false), pricing: 'paid_api', catalogue_source: 'curated_candidate' };
  assert.deepEqual(mergeModels([], [curated]), [curated]);
  assert.equal(nextChatModel(curated.id, curated.id, [curated]), '');
  assert.deepEqual(mergeModels([{ ...curated, available: true }], []), [{ ...curated, available: false, availability: 'catalogue_listed_paid', verification_status: 'catalogue_listed' }]);
});

test('fallback catalogue keeps all three providers visible even without a live response', () => {
  assert.deepEqual(new Set(fallbackModels.map(item => item.provider)), new Set(['gemini', 'openai', 'xai']));
  assert.ok(fallbackModels.filter(item => item.provider === 'openai').length >= 3);
  assert.ok(fallbackModels.filter(item => item.provider === 'xai').length >= 3);
  assert.ok(fallbackModels.every(item => item.available === false));
  assert.equal(nextChatModel('', '', fallbackModels), '');
});

test('live paid and unknown provider models remain visible without becoming selectable', () => {
  const dynamic = { ...model('gpt-6-astra', 'openai'), pricing: 'paid_api', catalogue_source: 'live_api' };
  const xai = { ...model('grok-3', 'xai'), pricing: 'paid_api', catalogue_source: 'live_api' };
  const merged = mergeModels([dynamic, xai], []);
  assert.equal(merged.length, 2);
  assert.ok(merged.every(item => item.available === false));
  assert.equal(modelVerificationLabel(merged[0]), 'در فهرست API؛ قابل انتخاب نیست');
  assert.equal(modelVerificationLabel(fallbackModels.find(item => item.id === 'gpt-6-luna')), 'مدل شناخته‌شده؛ دسترسی تأیید نشده');
});

test('account-verified models are selectable without relabeling the public API as free', () => {
  const luna = { ...model('gpt-6-luna', 'openai'), pricing: 'account_entitlement', account_entitlement: true };
  assert.equal(nextChatModel('', luna.id, [luna]), luna.id);
  assert.deepEqual(mergeModels([luna], []), [luna]);
});

test('artifact intent is explicit and allows local generation without a chat model', () => {
  assert.equal(artifactIntent('یک PDF بساز: گزارش فروش'), 'pdf');
  assert.equal(artifactIntent('Generate an image: VORNEX'), 'image');
  assert.equal(artifactIntent('آیا می‌توانی PDF بسازی؟'), null);
  assert.equal(artifactIntent('این فایل را تحلیل کن'), null);
});
