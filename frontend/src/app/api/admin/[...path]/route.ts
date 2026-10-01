const UUID =
  "[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}";
const STOREFRONT = new RegExp(
  `^stores/${UUID}/storefront/(?:editor-context|resources|branding/draft|theme/draft|navigation/draft|homepage/draft|validate|preview|publish|published)$`,
  "i",
);
const MEDIA = new RegExp(`^stores/${UUID}/media/${UUID}/content$`, "i");
const SAFE_MEDIA_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);
const SECURITY_COOKIES = new Set([
  "commerce_admin_session",
  "commerce_admin_csrf",
]);
const MAX_BODY_BYTES = 1_000_000;
const MAX_JSON_RESPONSE_BYTES = 2_000_000;
const CSRF_TOKEN = /^[A-Za-z0-9_-]{32,128}$/;

function apiBaseUrl(): string {
  const configured = process.env.API_BASE_URL;
  if (!configured && process.env.NODE_ENV === "production")
    throw new Error("API unavailable");
  const url = new URL(configured ?? "http://127.0.0.1:8000");
  if (
    !/^https?:$/.test(url.protocol) ||
    url.username ||
    url.password ||
    url.search ||
    url.hash
  )
    throw new Error("API unavailable");
  return url.href.replace(/\/$/, "");
}

function allowed(path: string, method: string): boolean {
  if (path === "auth/login" || path === "auth/logout") return method === "POST";
  if (path === "stores") return method === "GET";
  if (MEDIA.test(path)) return method === "GET" || method === "HEAD";
  if (!STOREFRONT.test(path)) return false;
  if (/\/(?:branding|theme|navigation|homepage)\/draft$/i.test(path))
    return method === "GET" || method === "PUT";
  if (/\/(?:publish|validate)$/i.test(path)) return method === "POST";
  return method === "GET";
}

function mediaType(value: string | null): string | null {
  if (!value) return null;
  const type = value.split(";", 1)[0]?.trim().toLowerCase();
  return type && /^[a-z0-9!#$&^_.+-]+\/[a-z0-9!#$&^_.+-]+$/.test(type)
    ? type
    : null;
}

function generic(
  status: number,
  detail: string,
  retryAfter?: string,
): Response {
  const headers = new Headers({
    "Cache-Control": "private, no-store",
    "Content-Type": "application/json",
    "X-Content-Type-Options": "nosniff",
    Vary: "Cookie",
  });
  if (retryAfter) headers.set("Retry-After", retryAfter);
  return Response.json({ detail }, { status, headers });
}

function cookieBoundary(
  header: string | null,
):
  | { valid: true; values: Map<string, string>; outgoing: string | null }
  | { valid: false } {
  const values = new Map<string, string>();
  if (header) {
    for (const rawPart of header.split(";")) {
      const part = rawPart.trim();
      const separator = part.indexOf("=");
      if (separator < 1) continue;
      const name = part.slice(0, separator);
      if (!SECURITY_COOKIES.has(name)) continue;
      const value = part.slice(separator + 1);
      if (
        values.has(name) ||
        value.length < 1 ||
        value.length > 512 ||
        /[\x00-\x20\x7f;,]/.test(value)
      )
        return { valid: false };
      values.set(name, value);
    }
  }
  const outgoing = [...values]
    .map(([name, value]) => `${name}=${value}`)
    .join("; ");
  const csrf = values.get("commerce_admin_csrf");
  if (csrf !== undefined && !CSRF_TOKEN.test(csrf)) return { valid: false };
  return { valid: true, values, outgoing: outgoing || null };
}

function constantTimeEqual(left: string, right: string): boolean {
  const encoder = new TextEncoder();
  const a = encoder.encode(left);
  const b = encoder.encode(right);
  let different = a.length ^ b.length;
  for (let index = 0; index < Math.max(a.length, b.length); index += 1)
    different |= (a[index] ?? 0) ^ (b[index] ?? 0);
  return different === 0;
}

function sameOriginMutation(request: Request): boolean {
  const origin = request.headers.get("origin");
  if (!origin) return false;
  try {
    if (new URL(origin).origin !== new URL(request.url).origin) return false;
  } catch {
    return false;
  }
  const fetchSite = request.headers.get("sec-fetch-site");
  return fetchSite === null || fetchSite === "same-origin";
}

function validateQuery(path: string, incoming: URL): string | null {
  const keys =
    path === "stores"
      ? ["search", "limit", "cursor"]
      : path.endsWith("/resources")
        ? ["resource_type", "search", "limit", "cursor", "selected"]
        : path.endsWith("/preview")
          ? ["expected_version"]
          : [];
  const allowedKeys = new Set(keys);
  for (const key of incoming.searchParams.keys())
    if (!allowedKeys.has(key)) return null;
  for (const key of keys)
    if (key !== "selected" && incoming.searchParams.getAll(key).length > 1)
      return null;
  const limit = incoming.searchParams.get("limit");
  if (limit && !/^(?:[1-9]|[1-4][0-9]|50)$/.test(limit)) return null;
  const search = incoming.searchParams.get("search");
  if (
    search !== null &&
    (search.length > 100 ||
      search.trim() !== search ||
      /[\x00-\x1f\x7f]/.test(search))
  )
    return null;
  const cursor = incoming.searchParams.get("cursor");
  if (cursor !== null && !/^[A-Za-z0-9_-]{1,512}$/.test(cursor)) return null;
  const resource = incoming.searchParams.get("resource_type");
  if (
    path.endsWith("/resources") &&
    !["media", "product", "category", "collection"].includes(resource ?? "")
  )
    return null;
  const selected = incoming.searchParams.getAll("selected");
  const uuid = new RegExp(`^${UUID}$`, "i");
  if (selected.length > 30 || selected.some((value) => !uuid.test(value)))
    return null;
  const version = incoming.searchParams.get("expected_version");
  if (path.endsWith("/preview") && version === null) return null;
  if (version !== null && !/^(?:0|[1-9][0-9]{0,9})$/.test(version)) return null;
  return incoming.search;
}

async function limitedBody(request: Request): Promise<ArrayBuffer> {
  const declared = request.headers.get("content-length");
  if (declared !== null) {
    if (
      !/^(?:0|[1-9][0-9]*)$/.test(declared) ||
      !Number.isSafeInteger(Number(declared))
    )
      throw new RangeError("invalid");
    if (Number(declared) > MAX_BODY_BYTES) throw new RangeError("large");
  }
  if (!request.body) return new ArrayBuffer(0);
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > MAX_BODY_BYTES) {
        await reader.cancel();
        throw new RangeError("large");
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const body = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    body.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return body.buffer;
}

async function discard(response: Response): Promise<void> {
  try {
    await response.body?.cancel();
  } catch {
    /* intentionally discarded */
  }
}

function approvedSetCookies(upstream: Response): string[] | null {
  const source = upstream.headers as Headers & {
    getSetCookie?: () => string[];
  };
  const cookies = source.getSetCookie?.() ?? [];
  const seen = new Set<string>();
  for (const cookie of cookies) {
    const name = cookie.slice(0, cookie.indexOf("="));
    if (!SECURITY_COOKIES.has(name) || seen.has(name) || /[\r\n]/.test(cookie))
      return null;
    seen.add(name);
  }
  return cookies;
}

function safeHeaders(upstream: Response, cookies: string[] = []): Headers {
  const headers = new Headers({
    "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
    Vary: "Cookie",
  });
  const retry = upstream.headers.get("retry-after");
  if (retry && /^\d{1,6}$/.test(retry)) headers.set("Retry-After", retry);
  for (const cookie of cookies) headers.append("Set-Cookie", cookie);
  return headers;
}

async function jsonResponse(
  upstream: Response,
  path: string,
): Promise<Response> {
  if (upstream.status >= 300 && upstream.status < 400) {
    await discard(upstream);
    return generic(502, "Administration service unavailable");
  }
  if (mediaType(upstream.headers.get("content-type")) !== "application/json") {
    await discard(upstream);
    return generic(502, "Administration service unavailable");
  }
  let payload: unknown;
  try {
    const bytes = new Uint8Array(await upstream.arrayBuffer());
    if (bytes.byteLength > MAX_JSON_RESPONSE_BYTES)
      return generic(502, "Administration service unavailable");
    payload = JSON.parse(
      new TextDecoder("utf-8", { fatal: true }).decode(bytes),
    );
  } catch {
    return generic(502, "Administration service unavailable");
  }
  const cookies = approvedSetCookies(upstream);
  if (cookies === null)
    return generic(502, "Administration service unavailable");
  if (path === "auth/login" && upstream.ok)
    payload = { status: "authenticated" };
  if (path === "auth/logout" && upstream.ok) payload = { status: "logged_out" };
  if (!upstream.ok) {
    const source =
      payload && typeof payload === "object" && !Array.isArray(payload)
        ? (payload as Record<string, unknown>)
        : {};
    const detail =
      source.detail &&
      typeof source.detail === "object" &&
      !Array.isArray(source.detail)
        ? (source.detail as Record<string, unknown>)
        : {};
    const code =
      typeof detail.code === "string" && /^[a-z0-9_]{1,80}$/.test(detail.code)
        ? detail.code
        : undefined;
    const message =
      typeof detail.message === "string" &&
      detail.message.length <= 500 &&
      !/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(detail.message)
        ? detail.message
        : undefined;
    payload = code
      ? { detail: { code, ...(message ? { message } : {}) } }
      : {
          detail:
            upstream.status === 401
              ? "Authentication required"
              : upstream.status === 403
                ? "Access denied"
                : upstream.status === 404
                  ? "Not found"
                  : "Request failed",
        };
  }
  const headers = safeHeaders(upstream, cookies);
  headers.set("Content-Type", "application/json");
  return new Response(JSON.stringify(payload), {
    status: upstream.status,
    headers,
  });
}

async function proxy(
  request: Request,
  context: { params: Promise<{ path: string[] }> },
) {
  const path = (await context.params).path.join("/");
  if (!allowed(path, request.method)) return generic(404, "Not found");
  const query = validateQuery(path, new URL(request.url));
  if (query === null) return generic(400, "Invalid request");
  const mutation = request.method !== "GET" && request.method !== "HEAD";
  if (mutation && !sameOriginMutation(request))
    return generic(403, "Request denied");
  const cookies = cookieBoundary(request.headers.get("cookie"));
  if (!cookies.valid) return generic(403, "Request denied");
  if (mutation && path !== "auth/login") {
    const header = request.headers.get("x-csrf-token");
    const cookie = cookies.values.get("commerce_admin_csrf");
    if (
      !header ||
      !CSRF_TOKEN.test(header) ||
      !cookie ||
      !constantTimeEqual(header, cookie)
    )
      return generic(403, "Request denied");
  }
  let body: ArrayBuffer | undefined;
  if (mutation) {
    if (mediaType(request.headers.get("content-type")) !== "application/json")
      return generic(415, "Unsupported media type");
    try {
      body = await limitedBody(request);
    } catch (error) {
      return generic(
        error instanceof RangeError && error.message === "large" ? 413 : 400,
        "Invalid request",
      );
    }
  }
  const headers = new Headers({ Accept: "application/json" });
  if (cookies.outgoing && path !== "auth/login")
    headers.set("Cookie", cookies.outgoing);
  if (body !== undefined) headers.set("Content-Type", "application/json");
  const csrf = request.headers.get("x-csrf-token");
  if (csrf && path !== "auth/login") headers.set("X-CSRF-Token", csrf);
  let upstream: Response;
  try {
    upstream = await fetch(`${apiBaseUrl()}/api/v1/admin/${path}${query}`, {
      method: request.method,
      cache: "no-store",
      redirect: "manual",
      headers,
      body,
    });
  } catch {
    return generic(503, "Administration service unavailable", "5");
  }
  if (!MEDIA.test(path)) return jsonResponse(upstream, path);
  if (upstream.status >= 300 && upstream.status < 400) {
    await discard(upstream);
    return generic(502, "Administration service unavailable");
  }
  const outgoing = safeHeaders(upstream);
  if (!upstream.ok) {
    await discard(upstream);
    return new Response(null, { status: upstream.status, headers: outgoing });
  }
  const mime = mediaType(upstream.headers.get("content-type"));
  if (!mime || !SAFE_MEDIA_TYPES.has(mime)) {
    await discard(upstream);
    return new Response(null, { status: 502, headers: outgoing });
  }
  outgoing.set("Content-Type", mime);
  return new Response(request.method === "HEAD" ? null : upstream.body, {
    status: upstream.status,
    headers: outgoing,
  });
}

export const GET = proxy;
export const HEAD = proxy;
export const POST = proxy;
export const PUT = proxy;
