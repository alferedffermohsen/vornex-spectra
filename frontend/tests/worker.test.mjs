import assert from 'node:assert/strict';
import { test } from 'node:test';
import worker from '../public/_worker.js';

const origin = 'https://vornex-spectra.pages.dev';
const apiOrigin = 'https://vornex-spectra.ethiodeploy.app';

function assets(t, response = new Response('index')) {
  return { fetch: t.mock.fn(async () => response) };
}

test('serves static assets without contacting the API', async t => {
  const asset = new Response('static');
  const env = { ASSETS: assets(t, asset) };
  const fetch = t.mock.method(globalThis, 'fetch', () => { throw new Error('unexpected API request'); });
  const request = new Request(`${origin}/assets/app.js`);
  assert.equal(await worker.fetch(request, env), asset);
  assert.equal(fetch.mock.callCount(), 0);
});

test('proxies API queries, cookies and CSRF headers on the public origin', async t => {
  const upstream = new Response(JSON.stringify({ authenticated: false, csrf_token: 'token' }), {
    headers: { 'Content-Type': 'application/json', 'Set-Cookie': 'csrftoken=secret; Path=/; Secure; HttpOnly; SameSite=None' },
  });
  const fetch = t.mock.method(globalThis, 'fetch', async () => upstream);
  const request = new Request(`${origin}/api/auth/session/?next=1`, {
    headers: { Origin: origin, Cookie: 'sessionid=private', 'X-CSRFToken': 'token' },
  });
  const response = await worker.fetch(request, { ASSETS: assets(t) });
  const [url, init] = fetch.mock.calls[0].arguments;
  assert.equal(url, `${apiOrigin}/api/auth/session/?next=1`);
  assert.equal(init.headers.get('origin'), origin);
  assert.equal(init.headers.get('cookie'), 'sessionid=private');
  assert.equal(init.headers.get('x-csrftoken'), 'token');
  assert.equal(init.headers.get('x-forwarded-host'), 'vornex-spectra.pages.dev');
  assert.equal(init.headers.get('x-forwarded-proto'), 'https');
  assert.equal(init.headers.get('host'), null);
  assert.equal(response.headers.get('set-cookie'), 'csrftoken=secret; Path=/; Secure; HttpOnly; SameSite=None');
  assert.equal(response.headers.get('cache-control'), 'no-store');
  assert.equal((await response.json()).csrf_token, 'token');
});

test('preserves POST bodies and does not follow upstream redirects', async t => {
  const upstream = new Response(null, { status: 307, headers: { Location: `${apiOrigin}/api/auth/login/` } });
  const fetch = t.mock.method(globalThis, 'fetch', async () => upstream);
  const request = new Request(`${origin}/api/auth/login`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: 'owner' }),
  });
  const response = await worker.fetch(request, { ASSETS: assets(t) });
  const [, init] = fetch.mock.calls[0].arguments;
  assert.equal(init.method, 'POST');
  assert.equal(init.redirect, 'manual');
  assert.equal(await new Response(init.body).text(), '{"username":"owner"}');
  assert.equal(response.status, 307);
  assert.equal(response.headers.get('location'), `${origin}/api/auth/login/`);
});

test('normalizes platform 503 HTML to JSON and preserves retry information', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response('<html>Service unavailable</html>', {
    status: 503, headers: { 'Content-Type': 'text/html', 'Retry-After': '30' },
  }));
  const response = await worker.fetch(new Request(`${origin}/api/auth/login/`), { ASSETS: assets(t) });
  assert.equal(response.status, 503);
  assert.equal(response.headers.get('retry-after'), '30');
  assert.deepEqual(await response.json(), { error: 'api_unavailable' });
});

test('returns a same-origin JSON 503 when the upstream cannot be reached', async t => {
  t.mock.method(globalThis, 'fetch', async () => { throw new TypeError('fetch failed'); });
  const response = await worker.fetch(new Request(`${origin}/api/health/`), { ASSETS: assets(t) });
  assert.equal(response.status, 503);
  assert.deepEqual(await response.json(), { error: 'api_unavailable' });
});

test('supports an explicit HTTPS upstream and rejects invalid upstream configuration', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => new Response('{}', { headers: { 'Content-Type': 'application/json' } }));
  const request = new Request(`${origin}/api/health/`);
  await worker.fetch(request, { ASSETS: assets(t), SPECTRA_API_ORIGIN: 'https://api.example.test' });
  assert.equal(fetch.mock.calls[0].arguments[0], 'https://api.example.test/api/health/');
  const invalid = await worker.fetch(request, { ASSETS: assets(t), SPECTRA_API_ORIGIN: 'https://api.example.test/not-an-origin' });
  assert.equal(invalid.status, 503);
  assert.equal(fetch.mock.callCount(), 1);
});

test('passes streaming responses through without buffering', async t => {
  const body = new ReadableStream({ start(controller) { controller.enqueue(new TextEncoder().encode('data: chunk\n\n')); controller.close(); } });
  t.mock.method(globalThis, 'fetch', async () => new Response(body, { headers: { 'Content-Type': 'text/event-stream' } }));
  const response = await worker.fetch(new Request(`${origin}/api/ai/chat/stream/`), { ASSETS: assets(t) });
  assert.equal(response.headers.get('content-type'), 'text/event-stream');
  assert.equal(await response.text(), 'data: chunk\n\n');
});

test('falls back to index.html for SPA navigation only', async t => {
  const env = { ASSETS: { fetch: t.mock.fn(async request => request instanceof Request && new URL(request.url).pathname === '/index.html'
    ? new Response('index') : new Response('missing', { status: 404 })) } };
  const navigation = await worker.fetch(new Request(`${origin}/workspace`, { headers: { 'Sec-Fetch-Mode': 'navigate' } }), env);
  assert.equal(await navigation.text(), 'index');
  const chat = await worker.fetch(new Request(`${origin}/chat/a9f3e6c1-1234-4abc-8def-001122334455`, { headers: { 'Sec-Fetch-Mode': 'navigate' } }), env);
  assert.equal(await chat.text(), 'index');
  const asset = await worker.fetch(new Request(`${origin}/missing.js`, { headers: { Accept: 'text/html' } }), env);
  assert.equal(asset.status, 404);
});
