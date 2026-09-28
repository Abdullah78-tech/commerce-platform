import { describe, expect, it } from "vitest";

import { parseProductQuery, productQueryParameters } from "@/storefront/query";

describe("storefront query bounds", () => {
  it("accepts shareable filters and converts prices to minor units", () => {
    expect(
      parseProductQuery(
        {
          q: "chair",
          min: "10.50",
          max: "20",
          available: "true",
          sort: "price_asc",
          attribute: ["material:walnut"],
        },
        2,
      ),
    ).toMatchObject({
      search: "chair",
      minimumPrice: 1050,
      maximumPrice: 2000,
      availableOnly: true,
      sort: "price_asc",
      attributes: ["material:walnut"],
    });
  });

  it("drops malformed and overlong input", () => {
    const query = parseProductQuery(
      {
        q: "x".repeat(101),
        category: "../admin",
        attribute: Array.from(
          { length: 12 },
          (_, index) => `field:value-${index}`,
        ),
        sort: "invalid",
      },
      2,
    );
    expect(query.search).toBeUndefined();
    expect(query.category).toBeUndefined();
    expect(query.attributes).toHaveLength(10);
    expect(query.sort).toBe("newest");
  });

  it("encodes dynamic query paths without concatenating raw values", () => {
    expect(
      productQueryParameters({
        search: "a&collection=foreign",
        attributes: ["material:wool"],
      }).toString(),
    ).toBe("search=a%26collection%3Dforeign&attribute=material%3Awool");
  });
});
