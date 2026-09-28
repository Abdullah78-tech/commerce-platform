import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { EmptyState } from "@/components/empty-state";
import { ProductGrid } from "@/components/product-card";
import type { PublicProductSummary } from "@/storefront/types";

const product: PublicProductSummary = {
  name: "Axis Headphones",
  slug: "axis-headphones",
  short_description: "Precise listening.",
  price: { amount_minor: 34900, currency_code: "USD", minor_unit_count: 2 },
  primary_image: {
    url: "/demo/electronics-axis.svg",
    alt_text: "Axis Headphones",
    width: 1200,
    height: 1400,
    mime_type: "image/svg+xml",
    is_primary: true,
  },
  availability: "in_stock",
};

describe("storefront product results", () => {
  it("renders related product links, authoritative prices, and availability", () => {
    render(<ProductGrid products={[product]} />);
    expect(
      screen.getByRole("link", { name: "Axis Headphones" }),
    ).toHaveAttribute("href", "/products/axis-headphones");
    expect(screen.getByText("$349.00")).toBeInTheDocument();
    expect(screen.getByText("Available")).toBeInTheDocument();
  });

  it("offers a deterministic way out of an empty result set", () => {
    render(<EmptyState />);
    expect(screen.getByRole("link", { name: "Clear" })).toHaveAttribute(
      "href",
      "/products",
    );
  });
});
