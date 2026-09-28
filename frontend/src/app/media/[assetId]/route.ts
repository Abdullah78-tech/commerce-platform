import { headers } from "next/headers";

import { fetchStorefrontMedia } from "@/storefront/client";

const ALLOWED_MEDIA_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);

function securityHeaders(): Headers {
  return new Headers({
    "Cache-Control": "no-store",
    Vary: "Host",
    "X-Content-Type-Options": "nosniff",
  });
}

function genericResponse(status: number, head: boolean): Response {
  const responseHeaders = securityHeaders();
  responseHeaders.set("Content-Type", "application/json");
  return new Response(head ? null : JSON.stringify({ detail: "not_found" }), {
    status,
    headers: responseHeaders,
  });
}

function normalizedMediaType(response: Response): string | null {
  const value = response.headers.get("content-type");
  if (!value) return null;
  const normalized = value.split(";", 1)[0]?.trim().toLowerCase() ?? "";
  return ALLOWED_MEDIA_TYPES.has(normalized) ? normalized : null;
}

async function proxy(
  request: Request,
  assetId: string,
  head: boolean,
): Promise<Response> {
  const requestHeaders = await headers();
  const hostname = requestHeaders.get("host");
  if (!hostname) return genericResponse(404, head);
  try {
    const upstream = await fetchStorefrontMedia(
      hostname,
      assetId,
      request.headers.get("if-none-match"),
      head ? "HEAD" : "GET",
    );
    if (upstream.status === 304)
      return new Response(null, {
        status: 304,
        headers: notModifiedHeaders(upstream),
      });
    if (!upstream.ok) return genericResponse(404, head);
    const mediaType = normalizedMediaType(upstream);
    if (!mediaType) return genericResponse(404, head);
    return new Response(head ? null : upstream.body, {
      status: 200,
      headers: mediaHeaders(upstream, mediaType),
    });
  } catch {
    return genericResponse(503, head);
  }
}

function mediaHeaders(response: Response, mediaType: string): Headers {
  const result = new Headers({
    "Cache-Control":
      response.headers.get("cache-control") ??
      "public, max-age=60, s-maxage=300",
    "Content-Type": mediaType,
    Vary: "Host",
    "X-Content-Type-Options": "nosniff",
  });
  const etag = response.headers.get("etag");
  if (etag) result.set("ETag", etag);
  return result;
}

function notModifiedHeaders(response: Response): Headers {
  const result = new Headers({
    "Cache-Control":
      response.headers.get("cache-control") ??
      "public, max-age=60, s-maxage=300",
    Vary: "Host",
    "X-Content-Type-Options": "nosniff",
  });
  const etag = response.headers.get("etag");
  if (etag) result.set("ETag", etag);
  return result;
}

export async function GET(
  request: Request,
  { params }: RouteContext<"/media/[assetId]">,
) {
  return proxy(request, (await params).assetId, false);
}

export async function HEAD(
  request: Request,
  { params }: RouteContext<"/media/[assetId]">,
) {
  return proxy(request, (await params).assetId, true);
}
