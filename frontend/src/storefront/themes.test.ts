import { describe, expect, it } from "vitest";

import { selectStorefrontTheme } from "@/storefront/themes";
import type { StorefrontConfiguration } from "@/storefront/types";

const configuration = (
  slug: string,
  hostname: string,
): StorefrontConfiguration => ({
  name: "Test store",
  slug,
  canonical_hostname: hostname,
  currency: { code: "USD", minor_unit_count: 2 },
  presentation: null,
});

describe("storefront theme isolation", () => {
  it.each([
    ["electronics.localhost", "electronics"],
    ["beauty.localhost", "beauty"],
    ["furniture.localhost", "furniture"],
  ] as const)("selects an isolated theme for %s", (hostname, expected) => {
    expect(
      selectStorefrontTheme(configuration("unknown", "store.example"), hostname)
        .id,
    ).toBe(expected);
  });

  it("uses the typed store slug adapter and a deterministic safe fallback", () => {
    expect(
      selectStorefrontTheme(configuration("furniture", "store.example")).id,
    ).toBe("furniture");
    expect(
      selectStorefrontTheme(configuration("unmapped", "store.example")).id,
    ).toBe("electronics");
  });
});
