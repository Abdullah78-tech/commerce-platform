import { describe, expect, it, vi } from "vitest";

import { storefrontMediaSource } from "@/storefront/media";

describe("storefrontMediaSource", () => {
  it("proxies only opaque public media identifiers", () => {
    expect(
      storefrontMediaSource(
        "/api/v1/storefront/media/01990000-0000-7000-8000-000000000001",
      ),
    ).toBe("/media/01990000-0000-7000-8000-000000000001");
    expect(
      storefrontMediaSource("https://tracker.example/image.jpg"),
    ).toBeNull();
    expect(storefrontMediaSource("/admin/media/secret")).toBeNull();
    expect(
      storefrontMediaSource(
        "/api/v1/storefront/media/------------------------------------",
      ),
    ).toBeNull();
  });

  it("denies demo media in production", () => {
    vi.stubEnv("NODE_ENV", "production");
    expect(storefrontMediaSource("/demo/electronics-axis.svg")).toBeNull();
    vi.unstubAllEnvs();
  });
});
