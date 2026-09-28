import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  fetchStorefrontMedia: vi.fn(),
}));

vi.mock("next/headers", () => ({
  headers: vi.fn(async () => new Headers({ Host: "store.example" })),
}));
vi.mock("@/storefront/client", () => ({
  fetchStorefrontMedia: mocks.fetchStorefrontMedia,
}));

import { GET, HEAD } from "@/app/media/[assetId]/route";

const ASSET_ID = "01990000-0000-7000-8000-000000000001";
const context = {
  params: Promise.resolve({ assetId: ASSET_ID }),
} as Parameters<typeof GET>[1];

function upstream(contentType?: string, body = "upstream bytes") {
  return new Response(body, {
    status: 200,
    headers: {
      ...(contentType ? { "Content-Type": contentType } : {}),
      "Cache-Control": "public, max-age=300",
      ETag: '"media"',
    },
  });
}

describe("storefront media proxy", () => {
  beforeEach(() => mocks.fetchStorefrontMedia.mockReset());

  it("uses upstream GET and returns its accepted body", async () => {
    mocks.fetchStorefrontMedia.mockResolvedValue(upstream("image/png"));

    const response = await GET(
      new Request(`http://store.example/media/${ASSET_ID}`),
      context,
    );

    expect(mocks.fetchStorefrontMedia).toHaveBeenCalledWith(
      "store.example",
      ASSET_ID,
      null,
      "GET",
    );
    expect(await response.text()).toBe("upstream bytes");
  });

  it("uses upstream HEAD and never returns a body", async () => {
    mocks.fetchStorefrontMedia.mockResolvedValue(
      upstream("image/jpeg", "body that must be discarded"),
    );

    const response = await HEAD(
      new Request(`http://store.example/media/${ASSET_ID}`, {
        method: "HEAD",
      }),
      context,
    );

    expect(mocks.fetchStorefrontMedia).toHaveBeenCalledWith(
      "store.example",
      ASSET_ID,
      null,
      "HEAD",
    );
    expect(response.body).toBeNull();
    expect(await response.text()).toBe("");
  });

  it("keeps rejected HEAD responses bodyless", async () => {
    mocks.fetchStorefrontMedia.mockResolvedValue(
      upstream("image/svg+xml", "unsafe SVG body"),
    );

    const response = await HEAD(
      new Request(`http://store.example/media/${ASSET_ID}`, {
        method: "HEAD",
      }),
      context,
    );

    expect(response.status).toBe(404);
    expect(response.body).toBeNull();
    expect(await response.text()).toBe("");
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(response.headers.get("vary")).toBe("Host");
    expect(response.headers.get("x-content-type-options")).toBe("nosniff");
  });

  it.each([
    ["JPEG", "image/jpeg", "image/jpeg"],
    ["PNG", "IMAGE/PNG; charset=binary", "image/png"],
    ["WebP", "image/webp; quality=90", "image/webp"],
  ])(
    "accepts %s and safely normalizes MIME parameters",
    async (_name, mime, expected) => {
      mocks.fetchStorefrontMedia.mockResolvedValue(upstream(mime));

      const response = await GET(
        new Request(`http://store.example/media/${ASSET_ID}`),
        context,
      );

      expect(response.status).toBe(200);
      expect(response.headers.get("content-type")).toBe(expected);
      expect(response.headers.get("x-content-type-options")).toBe("nosniff");
    },
  );

  it.each([
    ["HTML", "text/html"],
    ["SVG", "image/svg+xml"],
    ["JSON", "application/json"],
    ["JavaScript", "text/javascript"],
    ["text", "text/plain"],
    ["binary", "application/octet-stream"],
    ["missing", undefined],
  ])("rejects %s without leaking upstream content", async (_name, mime) => {
    mocks.fetchStorefrontMedia.mockResolvedValue(
      upstream(mime, "secret upstream body /private/media/original.svg"),
    );

    const response = await GET(
      new Request(`http://store.example/media/${ASSET_ID}`),
      context,
    );
    const body = await response.text();

    expect(response.status).toBe(404);
    expect(body).toBe('{"detail":"not_found"}');
    expect(body).not.toContain("secret upstream body");
    expect(body).not.toContain("/private/media");
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(response.headers.get("vary")).toBe("Host");
    expect(response.headers.get("x-content-type-options")).toBe("nosniff");
  });
});
