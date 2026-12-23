const DEFAULT_API_ORIGIN = "https://vornex-spectra.ethiodeploy.app";
const HOP_BY_HOP = new Set([
  "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
  "transfer-encoding", "upgrade",
]);

function copyHeaders(headers) {
  const result = new Headers(headers);
  for (const name of HOP_BY_HOP) result.delete(name);
  for (const name of (headers.get("connection") || "").split(",")) {
    if (name.trim()) result.delete(name.trim());
  }
  return result;
}

function apiUnavailable(status = 503, retryAfter = null) {
  const headers = { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" };
  if (retryAfter) headers["Retry-After"] = retryAfter;
  return new Response(JSON.stringify({ error: "api_unavailable" }), { status, headers });
}

function publicLocation(location, publicOrigin, apiOrigin) {
  if (!location) return null;
  try {
    const resolved = new URL(location, apiOrigin);
    if (resolved.origin === apiOrigin) return `${publicOrigin}${resolved.pathname}${resolved.search}${resolved.hash}`;
  } catch {
    // Keep a relative Location value if it cannot be parsed as a URL.
  }
  return location;
}

async function proxyApi(request, env) {
  const publicUrl = new URL(request.url);
  let apiUrl;
  try {
    apiUrl = new URL(env.SPECTRA_API_ORIGIN || DEFAULT_API_ORIGIN);
    if (apiUrl.protocol !== "https:" || apiUrl.username || apiUrl.password || apiUrl.pathname !== "/" || apiUrl.search || apiUrl.hash) {
      return apiUnavailable();
    }
  } catch {
    return apiUnavailable();
  }
  apiUrl.pathname = publicUrl.pathname;
  apiUrl.search = publicUrl.search;

  const headers = copyHeaders(request.headers);
  headers.delete("host");
  headers.delete("content-length");
  headers.set("X-Forwarded-Host", publicUrl.host);
  headers.set("X-Forwarded-Proto", publicUrl.protocol.slice(0, -1));
  if (request.headers.get("cf-connecting-ip")) headers.set("CF-Connecting-IP", request.headers.get("cf-connecting-ip"));

  let upstream;
  try {
    upstream = await fetch(apiUrl.toString(), {
      method: request.method,
      headers,
      ...(request.method !== "GET" && request.method !== "HEAD" ? { body: request.body, duplex: "half" } : {}),
      redirect: "manual",
      cf: { cacheTtl: 0, cacheEverything: false },
    });
  } catch {
    return apiUnavailable();
  }

  const responseHeaders = copyHeaders(upstream.headers);
  if (responseHeaders.has("location")) {
    responseHeaders.set("Location", publicLocation(responseHeaders.get("location"), publicUrl.origin, apiUrl.origin));
  }
  responseHeaders.set("Cache-Control", "no-store");
  if (upstream.status >= 500 && !(responseHeaders.get("content-type") || "").includes("json")) {
    const retryAfter = responseHeaders.get("retry-after");
    await upstream.body?.cancel();
    return apiUnavailable(upstream.status, retryAfter);
  }
  return new Response(upstream.body, { status: upstream.status, statusText: upstream.statusText, headers: responseHeaders });
}

export default {
  async fetch(request, env = {}) {
    const url = new URL(request.url);
    if (url.pathname === "/api" || url.pathname.startsWith("/api/")) return proxyApi(request, env);

    const asset = await env.ASSETS.fetch(request);
    if (asset.status === 404 && (request.method === "GET" || request.method === "HEAD") &&
        (request.headers.get("sec-fetch-mode") === "navigate" || (request.headers.get("accept") || "").includes("text/html")) &&
        !url.pathname.split("/").at(-1).includes(".")) {
      return env.ASSETS.fetch(new Request(new URL("/index.html", url.origin), { method: request.method, headers: request.headers }));
    }
    return asset;
  },
};
