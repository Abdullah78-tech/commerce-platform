import { afterEach, describe, expect, it, vi } from "vitest";

import { StorefrontConfigurationError } from "@/storefront/errors";
import { getFixtureClient } from "@/storefront/fixtures";

describe("development fixtures", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("are unavailable unless explicitly enabled", () => {
    vi.stubEnv("STOREFRONT_DEMO_MODE", "false");
    expect(getFixtureClient("electronics.localhost:3000")).toBeNull();
  });

  it("resolve only explicit local preview hosts", () => {
    vi.stubEnv("STOREFRONT_DEMO_MODE", "true");
    vi.stubEnv("NODE_ENV", "development");
    expect(getFixtureClient("electronics.localhost:3000")).not.toBeNull();
    expect(getFixtureClient("customer.example.com")).toBeNull();
    expect(() => getFixtureClient("unknown.localhost:3000")).toThrow();
  });

  it("fails closed in production", () => {
    vi.stubEnv("STOREFRONT_DEMO_MODE", "true");
    vi.stubEnv("NODE_ENV", "production");
    expect(() => getFixtureClient("electronics.localhost")).toThrow(
      StorefrontConfigurationError,
    );
  });
});
