import assert from 'node:assert/strict';
import { test } from 'node:test';
import { formatMessageTime, mergeModels, modelName, nextChatModel, parseSseFrame, providerForModel, safeSourceUrl, sortConversations, sourceHost } from '../src/chatState.ts';

const model = (id, provider, available = true) => ({ id, name: id.toUpperCase(), provider, available, group: 'general' });

test('pinning sorts first without changing the original conversation list', () => {
  const items = [{ id: 'a', title: 'A', model: 'x', pinned: false, updated_at: '2026-12-23T12:00:00Z' }, { id: 'b', title: 'B', model: 'x', pinned: true, updated_at: '2026-12-20T12:00:00Z' }];
  assert.deepEqual(sortConversations(items).map(item => item.id), ['b', 'a']);
  assert.deepEqual(items.map(item => item.id), ['a', 'b']);
});

test('curated unavailable models never override a live entry', () => {
  const live = [model('gpt-6-luna', 'openai')];
  const curated = [model('gpt-6-luna', 'openai', false), model('gpt-6.1-terra', 'openai', false)];
  const merged = mergeModels(live, curated);
  assert.equal(merged.length, 2);
  assert.equal(merged[0].available, true);
  assert.equal(merged[1].available, false);
});

test('model labels and provider detection are stable', () => {
  assert.equal(providerForModel('gpt-6-luna'), 'openai');
  assert.equal(providerForModel('gemini-3.8-flash'), 'gemini');
  assert.equal(modelName('gpt-6-luna', [model('gpt-6-luna', 'openai')]), 'GPT-6-LUNA');
  assert.equal(modelName('', []), 'انتخاب مدل');
});

test('new chats retain an available selection or recover to the available default', () => {
  const live = [model('gemini-3.8-flash', 'gemini'), model('gpt-6-luna', 'openai')];
  const unavailable = model('gemini-3.5-flash-lite', 'gemini', false);
  assert.equal(nextChatModel('gpt-6-luna', 'gemini-3.8-flash', [...live, unavailable]), 'gpt-6-luna');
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
