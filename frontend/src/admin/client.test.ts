import { describe, expect, it, vi } from "vitest";

import { AdminApiError, HttpAdminStorefrontClient } from "@/admin/client";
import {
  adminContextFixture,
  adminDocumentFixture,
} from "@/admin/test-fixtures";

const STORE_ID = "01990000-0000-7000-8000-000000000010";
const CSRF = "abcdefghijklmnopqrstuvwxyz0123456789_TOKEN";

function responseFor(url: string, version = 3): Response {
  const document = adminDocumentFixture();
  if (url.endsWith("/editor-context"))
    return Response.json({
      store_name: "Example Store",
      authorization_scope: "store",
      role: "store_admin",
      can_manage: true,
    });
  if (url.includes("/resources?")) {
    const resourceType = new URL(url, "http://local").searchParams.get(
      "resource_type",
    )!;
    const context = adminContextFixture();
    const items =
      resourceType === "media"
        ? context.media
        : resourceType === "product"
          ? context.products
          : resourceType === "category"
            ? context.categories
            : context.collections;
    return Response.json({
      resource_type: resourceType,
      items,
      selected: items,
      next_cursor: null,
    });
  }
  if (url.endsWith("/branding/draft"))
    return Response.json({ version, branding: document.branding });
  if (url.endsWith("/theme/draft"))
    return Response.json({ version, theme: document.theme });
  if (url.endsWith("/navigation/draft"))
    return Response.json({ version, navigation: document.navigation });
  if (url.endsWith("/homepage/draft"))
    return Response.json({ version, homepage: document.homepage });
  if (url.endsWith("/published")) return new Response(null, { status: 404 });
  return Response.json({ detail: "Not found" }, { status: 404 });
}

describe("administrator storefront client", () => {
  it("loads one consistent strict draft through same-origin routes", async () => {
    const request = vi.fn((input: RequestInfo | URL) =>
      Promise.resolve(responseFor(String(input))),
    );
    const client = new HttpAdminStorefrontClient(
      STORE_ID,
      request as typeof fetch,
    );
    const result = await client.load();
    expect(result.version).toBe(3);
    expect(result.published).toBeNull();
    expect(result.context.store_name).toBe("Example Store");
    expect(request).toHaveBeenCalledTimes(10);
    expect(
      request.mock.calls.every(([url]) =>
        String(url).startsWith("/api/admin/"),
      ),
    ).toBe(true);
  });

  it("invokes the browser fetch function without rebinding its receiver", async () => {
    let client: HttpAdminStorefrontClient | undefined;
    const request = vi.fn(function (this: unknown, input: RequestInfo | URL) {
      expect(this).not.toBe(client);
      return Promise.resolve(responseFor(String(input)));
    });
    vi.stubGlobal("fetch", request);
    try {
      client = new HttpAdminStorefrontClient(STORE_ID);
      await expect(client.load()).resolves.toMatchObject({ version: 3 });
      expect(request).toHaveBeenCalledTimes(10);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("does not silently treat a published-state network failure as unpublished", async () => {
    const request = vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/published"))
        return Promise.reject(new Error("offline"));
      return Promise.resolve(responseFor(url));
    });
    const client = new HttpAdminStorefrontClient(
      STORE_ID,
      request as typeof fetch,
    );
    await expect(client.load()).rejects.toMatchObject({ kind: "network" });
  });

  it("fails if sectional versions changed during a parallel load", async () => {
    const request = vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      return Promise.resolve(
        responseFor(url, url.endsWith("/theme/draft") ? 4 : 3),
      );
    });
    const client = new HttpAdminStorefrontClient(
      STORE_ID,
      request as typeof fetch,
    );
    await expect(client.load()).rejects.toMatchObject({
      kind: "stale",
      status: 409,
    });
  });

  it.each([
    [401, "authentication"],
    [403, "forbidden"],
    [409, "stale"],
    [422, "validation"],
  ] as const)("maps HTTP %i to a safe %s error", async (status, kind) => {
    const request = vi.fn().mockResolvedValue(
      Response.json(
        {
          detail: {
            code: "stale_version",
            message: "Safe validation message",
          },
        },
        { status },
      ),
    );
    const client = new HttpAdminStorefrontClient(
      STORE_ID,
      request as typeof fetch,
    );
    await expect(client.load()).rejects.toEqual(
      expect.objectContaining<Partial<AdminApiError>>({ kind }),
    );
  });

  it("rejects malformed store identifiers before any request", () => {
    const request = vi.fn();
    expect(
      () => new HttpAdminStorefrontClient("../other-store", request),
    ).toThrow(AdminApiError);
    expect(request).not.toHaveBeenCalled();
  });

  it("strictly validates complete save responses and sends the browser CSRF proof", async () => {
    document.cookie = `commerce_admin_csrf=${CSRF}; path=/`;
    const branding = adminDocumentFixture().branding;
    const request = vi
      .fn()
      .mockResolvedValueOnce(
        Response.json({ version: 4, branding, internal_actor_id: STORE_ID }),
      )
      .mockResolvedValueOnce(Response.json({ version: 4, branding }));
    const client = new HttpAdminStorefrontClient(
      STORE_ID,
      request as typeof fetch,
    );
    await expect(client.saveBranding(3, branding)).rejects.toMatchObject({
      kind: "service",
    });
    await expect(client.saveBranding(3, branding)).resolves.toBe(4);
    const headers = request.mock.calls[1]![1]!.headers as Record<
      string,
      string
    >;
    expect(headers["X-CSRF-Token"]).toBe(CSRF);
    document.cookie = "commerce_admin_csrf=; Max-Age=0; path=/";
  });
});
