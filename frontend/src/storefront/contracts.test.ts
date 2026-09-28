import { describe, expect, it } from "vitest";

import {
  parseDescriptionDocument,
  parseConfiguration,
  parsePublicDescription,
  parsePublicMedia,
  parseProductPage,
  StorefrontContractError,
} from "@/storefront/contracts";

const MEDIA_URL =
  "/api/v1/storefront/media/01990000-0000-7000-8000-000000000001";

describe("public API contracts", () => {
  it("accepts the exact public configuration contract", () => {
    expect(
      parseConfiguration({
        name: "Store",
        slug: "store",
        canonical_hostname: "store.example",
        currency: { code: "USD", minor_unit_count: 2 },
      }),
    ).toEqual({
      name: "Store",
      slug: "store",
      canonical_hostname: "store.example",
      currency: { code: "USD", minor_unit_count: 2 },
    });
  });

  it.each([
    "store_id",
    "user_id",
    "version",
    "storage_key",
    "database_url",
    "audit_log",
  ])("rejects the administrative field %s", (field) => {
    expect(() =>
      parseConfiguration({
        name: "Store",
        slug: "store",
        canonical_hostname: "store.example",
        currency: { code: "USD", minor_unit_count: 2 },
        [field]: "secret",
      }),
    ).toThrow(StorefrontContractError);
  });

  it("rejects nested fields outside the public product projection", () => {
    expect(() =>
      parseProductPage({
        items: [
          {
            name: "Camera",
            slug: "camera",
            short_description: null,
            price: {
              amount_minor: 100,
              currency_code: "USD",
              minor_unit_count: 2,
              cost: 1,
            },
            primary_image: {},
            availability: "in_stock",
          },
        ],
        next_cursor: null,
      }),
    ).toThrow(StorefrontContractError);
  });

  it.each(["image/jpeg", "image/png", "image/webp"])(
    "accepts the public raster media type %s",
    (mimeType) => {
      expect(
        parsePublicMedia({
          url: MEDIA_URL,
          alt_text: "Product view",
          width: 4096,
          height: 1,
          mime_type: mimeType,
          is_primary: true,
        }),
      ).toMatchObject({ url: MEDIA_URL, mime_type: mimeType });
    },
  );

  it.each([
    ["external URL", "https://example.com/image.jpg", "image/jpeg", 100, 100],
    ["administrative URL", "/admin/media/secret", "image/jpeg", 100, 100],
    ["SVG MIME", MEDIA_URL, "image/svg+xml", 100, 100],
    ["MIME parameters", MEDIA_URL, "image/png; charset=binary", 100, 100],
    ["zero width", MEDIA_URL, "image/png", 0, 100],
    ["oversized width", MEDIA_URL, "image/png", 4097, 100],
    ["oversized height", MEDIA_URL, "image/png", 100, 4097],
  ])(
    "rejects invalid public media: %s",
    (_label, url, mimeType, width, height) => {
      expect(() =>
        parsePublicMedia({
          url,
          alt_text: "Product view",
          width,
          height,
          mime_type: mimeType,
          is_primary: false,
        }),
      ).toThrow(StorefrontContractError);
    },
  );

  it("parses the complete backend description document contract", () => {
    expect(
      parseDescriptionDocument({
        type: "doc",
        content: [
          {
            type: "heading",
            attrs: { level: 2 },
            content: [{ type: "text", text: "Heading" }],
          },
          {
            type: "paragraph",
            content: [
              {
                type: "text",
                text: "Marked",
                marks: [
                  { type: "underline" },
                  { type: "italic" },
                  { type: "bold" },
                  {
                    type: "link",
                    attrs: { href: "https://example.com/details" },
                  },
                ],
              },
              { type: "hard_break" },
            ],
          },
          {
            type: "ordered_list",
            content: [
              {
                type: "list_item",
                content: [
                  {
                    type: "paragraph",
                    content: [{ type: "text", text: "Item" }],
                  },
                  {
                    type: "bullet_list",
                    content: [
                      {
                        type: "list_item",
                        content: [
                          {
                            type: "paragraph",
                            content: [{ type: "text", text: "Nested" }],
                          },
                        ],
                      },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      }).content,
    ).toHaveLength(3);
  });

  it.each([
    { type: "doc", content: [], store_id: "secret" },
    {
      type: "doc",
      content: [
        {
          type: "paragraph",
          content: [{ type: "text", text: "value", actor_id: "secret" }],
        },
      ],
    },
    {
      type: "doc",
      content: [
        {
          type: "paragraph",
          content: [
            {
              type: "text",
              text: "value",
              marks: [{ type: "bold", attrs: { class: "secret" } }],
            },
          ],
        },
      ],
    },
  ])("rejects unexpected description fields", (document) => {
    expect(() =>
      parsePublicDescription({ document, plain_text: "value" }),
    ).toThrow(StorefrontContractError);
  });

  it("rejects documents above the backend text and byte limits", () => {
    const oversizedText = "x".repeat(50_001);
    expect(() =>
      parseDescriptionDocument({
        type: "doc",
        content: [
          {
            type: "paragraph",
            content: [{ type: "text", text: oversizedText }],
          },
        ],
      }),
    ).toThrow(StorefrontContractError);

    const oversizedBytes = "é".repeat(33_000);
    expect(() =>
      parseDescriptionDocument({
        type: "doc",
        content: [
          {
            type: "paragraph",
            content: [{ type: "text", text: oversizedBytes }],
          },
        ],
      }),
    ).toThrow(StorefrontContractError);
  });
});
