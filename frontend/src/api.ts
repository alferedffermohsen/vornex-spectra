let csrfToken = "";
let csrfRefresh: Promise<void> | null = null;

const SESSION_URL = "/api/auth/session/";
const AUTH_URLS = new Set([SESSION_URL, "/api/auth/login/", "/api/auth/logout/"]);
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS", "TRACE"]);
const PAGES_HOST = "vornex-spectra.pages.dev";
const API_BASE_URL = (import.meta.env?.VITE_API_BASE_URL || "").replace(/\/+$/, "");

function apiBaseUrl() {
  if (typeof window !== "undefined") {
    const hostname = window.location.hostname.toLowerCase();
    // The Pages worker proxies /api on the same origin. This keeps session
    // cookies first-party even if an older build setting points at the API.
    if (hostname === PAGES_HOST || hostname.endsWith(`.${PAGES_HOST}`)) return "";
  }
  return API_BASE_URL;
}

function resolveApiUrl(input: RequestInfo | URL): RequestInfo | URL {
  if (typeof input !== "string" || !(input === "/api" || input.startsWith("/api/"))) return input;
  const base = apiBaseUrl();
  return base ? `${base}${input}` : input;
}

function isAuthUrl(input: RequestInfo | URL) {
  if (typeof input !== "string") return false;
  try {
    return AUTH_URLS.has(new URL(input, "https://spectra.invalid").pathname);
  } catch {
    return false;
  }
}

async function fetchApi(input: RequestInfo | URL, init: RequestInit) {
  try {
    return await fetch(resolveApiUrl(input), init);
  } catch (error) {
    if (init.signal?.aborted || (error instanceof DOMException && error.name === 'AbortError')) throw error;
    if (error instanceof TypeError) {
      throw new Error("ارتباط با سرور برقرار نشد؛ اتصال اینترنت را بررسی کن و دوباره تلاش کن.");
    }
    throw error;
  }
}

async function rememberToken(response: Response, input: RequestInfo | URL) {
  if (!response.ok || !isAuthUrl(input)) return;
  try {
    const data = await response.clone().json();
    if (typeof data.csrf_token === "string") csrfToken = data.csrf_token;
  } catch {
    // Leave the token unchanged if the response is not valid JSON.
  }
}

async function refreshCsrf() {
  if (!csrfRefresh) {
    csrfRefresh = (async () => {
      const response = await fetchApi(SESSION_URL, { credentials: "include" });
      if (!response.ok) throw new Error("سرویس در حال حاضر در دسترس نیست؛ لطفاً کمی بعد دوباره تلاش کن.");
      await rememberToken(response, SESSION_URL);
      if (!csrfToken) throw new Error("نشست امن دریافت نشد؛ صفحه را دوباره بارگذاری کن.");
    })().finally(() => { csrfRefresh = null; });
  }
  return csrfRefresh;
}

async function isCsrfFailure(response: Response) {
  if (response.status !== 403) return false;
  try {
    return (await response.clone().json()).error === "csrf_failed";
  } catch {
    return false;
  }
}

export async function apiFetch(input: RequestInfo | URL, init: RequestInit = {}) {
  const method = (init.method || "GET").toUpperCase();
  const headers = new Headers(init.headers || {});
  const unsafe = !SAFE_METHODS.has(method);

  if (unsafe && !csrfToken && !headers.has("X-CSRFToken")) await refreshCsrf();
  if (unsafe && csrfToken && !headers.has("X-CSRFToken")) headers.set("X-CSRFToken", csrfToken);

  let response = await fetchApi(input, { ...init, headers, credentials: "include" });
  if (unsafe && await isCsrfFailure(response)) {
    csrfToken = "";
    await refreshCsrf();
    headers.set("X-CSRFToken", csrfToken);
    response = await fetchApi(input, { ...init, headers, credentials: "include" });
  }
  await rememberToken(response, input);
  return response;
}
