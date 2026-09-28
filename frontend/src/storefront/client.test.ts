import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  getStorefrontClient,
  HttpStorefrontClient,
  normalizeRequestHostname,
  resetStorefrontResponseCache,
} from "@/storefront/client";
import {
  StorefrontConfigurationError,
  StorefrontNotFoundError,
} from "@/storefront/errors";

const payload = {
  name: "Volt & Form",
  slug: "electronics",
  canonical_hostname: "electronics.example",
  currency: { code: "USD", minor_unit_count: 2 },
};

describe("HttpStorefrontClient", () => {
  beforeEach(resetStorefrontResponseCache);
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
  });

  it("keys conditional ETags by hostname", async () => {
    const request = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(JSON.stringify(payload), {
          status: 200,
          headers: { ETag: '"electronics"' },
        }),
      )
      .mockResolvedValueOnce(new Response(null, { status: 304 }))
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            ...payload,
            name: "Still House",
            slug: "furniture",
            canonical_hostname: "furniture.example",
          }),
          { status: 200, headers: { ETag: '"furniture"' } },
        ),
      );
    const electronics = new HttpStorefrontClient(
      "electronics.example",
      request,
      "http://api.test",
    );
    await electronics.configuration();
    await electronics.configuration();
    const furniture = new HttpStorefrontClient(
      "furniture.example",
      request,
      "http://api.test",
    );
    await furniture.configuration();

    expect(request.mock.calls[1]?.[1]?.headers).toMatchObject({
      Host: "electronics.example",
      "If-None-Match": '"electronics"',
    });
    expect(request.mock.calls[2]?.[1]?.headers).not.toHaveProperty(
      "If-None-Match",
    );
  });

  it("fails closed when the production API origin is missing", () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("API_BASE_URL", "");
    expect(() => new HttpStorefrontClient("store.example")).toThrow(
      StorefrontConfigurationError,
    );
  });

  it.each([
    "electronics.localhost:3000",
    "beauty.localhost:3000",
    "furniture.localhost:3000",
  ])("never calls the real API for approved demo host %s", async (hostname) => {
    vi.stubEnv("STOREFRONT_DEMO_MODE", "true");
    vi.stubEnv("NODE_ENV", "development");
    const request = vi.spyOn(globalThis, "fetch");

    const client = getStorefrontClient(hostname);
    await client.configuration();
    await client.categories();
    await client.collections();
    await client.products();

    expect(request).not.toHaveBeenCalled();
  });
});

describe("normalizeRequestHostname", () => {
  it("normalizes case while preserving a development port", () => {
    expect(normalizeRequestHostname("Electronics.Localhost:3000")).toBe(
      "electronics.localhost:3000",
    );
  });

  it.each([
    "good.example,bad.example",
    "user@good.example",
    "good.example/path",
    "good.example?admin=true",
    "bad host.example",
  ])("rejects malformed or ambiguous host input: %s", (hostname) => {
    expect(() => normalizeRequestHostname(hostname)).toThrow(
      StorefrontNotFoundError,
    );
  });
});
