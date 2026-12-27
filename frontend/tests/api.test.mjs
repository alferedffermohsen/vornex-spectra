import assert from 'node:assert/strict';
import { test } from 'node:test';

const session = '/api/auth/session/';
const json = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

async function client(t, hostname = 'vornex-spectra.pages.dev') {
  const previous = globalThis.window;
  globalThis.window = { location: { hostname } };
  t.after(() => { if (previous === undefined) delete globalThis.window; else globalThis.window = previous; });
  return import(`../src/api.ts?test=${encodeURIComponent(t.name)}`);
}

test('uses the same-origin Pages worker and includes credentials', async t => {
  const { apiFetch } = await client(t);
  const fetch = t.mock.method(globalThis, 'fetch', async () => json({ authenticated: false, csrf_token: 'token' }));
  const response = await apiFetch(session);
  assert.equal(fetch.mock.calls[0].arguments[0], session);
  assert.equal(fetch.mock.calls[0].arguments[1].credentials, 'include');
  assert.equal((await response.json()).csrf_token, 'token');
});

test('keeps project preview deployments on their own origin', async t => {
  const { apiFetch } = await client(t, 'branch.vornex-spectra.pages.dev');
  const fetch = t.mock.method(globalThis, 'fetch', async () => json({ authenticated: false }));
  await apiFetch(session);
  assert.equal(fetch.mock.calls[0].arguments[0], session);
});

test('fetches a missing CSRF token before a mutation', async t => {
  const { apiFetch } = await client(t);
  const fetch = t.mock.method(globalThis, 'fetch', async (url) => url === session ? json({ csrf_token: 'fresh' }) : json({ ok: true }));
  await apiFetch('/api/personalization/', { method: 'PATCH', body: '{}' });
  assert.equal(fetch.mock.callCount(), 2);
  assert.equal(fetch.mock.calls[0].arguments[0], session);
  assert.equal(fetch.mock.calls[1].arguments[1].headers.get('X-CSRFToken'), 'fresh');
});

test('uses the rotated token returned by login and logout', async t => {
  const { apiFetch } = await client(t);
  const fetch = t.mock.method(globalThis, 'fetch', async url => {
    if (url === session) return json({ csrf_token: 'initial' });
    if (url === '/api/auth/login/') return json({ csrf_token: 'after-login' });
    if (url === '/api/auth/logout/') return json({ csrf_token: 'after-logout' });
    return json({ ok: true });
  });
  await apiFetch(session);
  await apiFetch('/api/auth/login/', { method: 'POST', body: '{}' });
  await apiFetch('/api/personalization/', { method: 'PATCH', body: '{}' });
  assert.equal(fetch.mock.calls[2].arguments[1].headers.get('X-CSRFToken'), 'after-login');
  await apiFetch('/api/auth/logout/', { method: 'POST' });
  await apiFetch('/api/personalization/', { method: 'PATCH', body: '{}' });
  assert.equal(fetch.mock.calls[4].arguments[1].headers.get('X-CSRFToken'), 'after-logout');
});

test('refreshes and retries once for CSRF failures only', async t => {
  const { apiFetch } = await client(t);
  let attempts = 0;
  const fetch = t.mock.method(globalThis, 'fetch', async url => {
    if (url === session) return json({ csrf_token: 'refreshed' });
    attempts += 1;
    return attempts === 1 ? json({ error: 'csrf_failed' }, 403) : json({ ok: true });
  });
  const response = await apiFetch('/api/personalization/', { method: 'PATCH', body: '{}' });
  assert.equal(response.status, 200);
  assert.equal(fetch.mock.callCount(), 4);
  assert.equal(fetch.mock.calls[3].arguments[1].headers.get('X-CSRFToken'), 'refreshed');
});

test('does not retry permission failures', async t => {
  const { apiFetch } = await client(t);
  const fetch = t.mock.method(globalThis, 'fetch', async url => url === session ? json({ csrf_token: 'token' }) : json({ error: 'authentication_required' }, 403));
  const response = await apiFetch('/api/personalization/', { method: 'PATCH', body: '{}' });
  assert.equal(response.status, 403);
  assert.equal(fetch.mock.callCount(), 2);
});

test('reports a Persian network error instead of raw browser text', async t => {
  const { apiFetch } = await client(t);
  t.mock.method(globalThis, 'fetch', async () => { throw new TypeError('NetworkError when attempting to fetch resource.'); });
  await assert.rejects(apiFetch(session), /ارتباط با سرور برقرار نشد/);
});
