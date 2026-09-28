import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ProductExperience } from "@/components/product-experience";
import type { PublicProductDetail } from "@/storefront/types";

const media = {
  url: "/demo/electronics-axis.svg",
  alt_text: "Headphones",
  width: 1200,
  height: 1400,
  mime_type: "image/svg+xml",
  is_primary: true,
};
const detailMedia = {
  ...media,
  url: "/demo/electronics-camera.svg",
  alt_text: "Headphones controls",
  is_primary: false,
};
const product: PublicProductDetail = {
  name: "Axis Headphones",
  slug: "axis-headphones",
  short_description: "Precise listening.",
  description: {
    document: { type: "doc", content: [] },
    plain_text: "Precise listening.",
  },
  categories: [{ name: "Audio", slug: "audio", parent_slug: null }],
  collections: [],
  attributes: [],
  primary_image: media,
  gallery: [media, detailMedia],
  availability: "in_stock",
  related_products: [],
  price: { amount_minor: 34900, currency_code: "USD", minor_unit_count: 2 },
  variants: [
    {
      id: "01990000-0000-7000-8000-000000000001",
      selections: [
        {
          option_code: "finish",
          option_name: "Finish",
          value_code: "black",
          value_name: "Graphite",
        },
      ],
      price: { amount_minor: 34900, currency_code: "USD", minor_unit_count: 2 },
      selling_unit_code: "each",
      minimum_quantity: "1",
      quantity_step: "1",
      quantity_scale: 0,
      availability: "in_stock",
      gallery: [media, detailMedia],
    },
    {
      id: "01990000-0000-7000-8000-000000000002",
      selections: [
        {
          option_code: "finish",
          option_name: "Finish",
          value_code: "white",
          value_name: "White",
        },
      ],
      price: { amount_minor: 36900, currency_code: "USD", minor_unit_count: 2 },
      selling_unit_code: "each",
      minimum_quantity: "1",
      quantity_step: "1",
      quantity_scale: 0,
      availability: "backorder",
      gallery: [media],
    },
  ],
};

describe("ProductExperience", () => {
  it("updates authoritative variant price and availability", () => {
    render(<ProductExperience product={product} />);
    fireEvent.click(screen.getByRole("button", { name: /White/ }));
    expect(document.querySelector(".product-price")).toHaveTextContent(
      "$369.00",
    );
    expect(screen.getByText("Available to order")).toBeInTheDocument();
  });

  it("keeps quantity presentation bounded and cart unavailable", () => {
    render(<ProductExperience product={product} />);
    fireEvent.click(screen.getByRole("button", { name: "Increase quantity" }));
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Cart coming soon" }),
    ).toBeDisabled();
  });

  it("switches between authoritative gallery images", () => {
    render(<ProductExperience product={product} />);
    fireEvent.click(screen.getByRole("button", { name: "Show image 2" }));
    expect(
      screen.getByRole("img", { name: "Headphones controls" }),
    ).toHaveAttribute("src", expect.stringContaining("electronics-camera.svg"));
  });
});
