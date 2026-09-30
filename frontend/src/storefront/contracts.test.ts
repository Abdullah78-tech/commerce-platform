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

const presentation = {
  branding: {
    display_name: "Store",
    tagline: "Considered goods",
    announcement_text: "Complimentary delivery",
    announcement_enabled: true,
    logo: { url: MEDIA_URL, mime_type: "image/png", width: 600, height: 200 },
    favicon: null,
    social_image: null,
    support_email: "support@example.com",
    support_phone: "+12065550100",
    social_links: [{ platform: "instagram", url: "https://example.com/store" }],
  },
  theme: {
    preset: "electronics",
    palette: {
      background: "#FFFFFF",
      surface: "#F3F4F6",
      text: "#111827",
      muted_text: "#4B5563",
      primary: "#1D4ED8",
      primary_text: "#FFFFFF",
      border: "#D1D5DB",
    },
    typography: "modern",
    button_style: "solid",
    corner_radius: "subtle",
    spacing_density: "comfortable",
    product_card_style: "bordered",
    header_style: "minimal",
    footer_style: "columns",
  },
  navigation: {
    header: [
      { label: "Shop", href: "/products", external: false, children: [] },
    ],
    footer: [],
  },
  homepage: [
    {
      type: "hero",
      key: "hero",
      content: {
        title: "Built to last",
        body: null,
        media: null,
        media_alt_text: null,
        decorative: false,
        call_to_action_label: "Shop",
        call_to_action_link: { href: "/products", external: false },
      },
    },
  ],
};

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
      presentation: null,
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

  it("accepts only the controlled published presentation projection", () => {
    const parsed = parseConfiguration({
      name: "Store",
      slug: "store",
      canonical_hostname: "store.example",
      currency: { code: "USD", minor_unit_count: 2 },
      presentation,
    });
    expect(parsed.presentation?.branding.display_name).toBe("Store");
    expect(parsed.presentation?.homepage[0]?.content).not.toHaveProperty(
      "media_asset_id",
    );
  });

  it.each([
    String.raw`https://example.com\@evil.example`,
    String.raw`https://example.com\path`,
    "https://example.com/%0Apath",
    "https://example.com/%5cpath",
    "https://example.com/\u0001path",
    "https://[::1",
    "https://example.com:99999/path",
  ])("rejects adversarial external navigation URL %s", (href) => {
    expect(() =>
      parseConfiguration({
        name: "Store",
        slug: "store",
        canonical_hostname: "store.example",
        currency: { code: "USD", minor_unit_count: 2 },
        presentation: {
          ...presentation,
          navigation: {
            header: [{ label: "Unsafe", href, external: true, children: [] }],
            footer: [],
          },
        },
      }),
    ).toThrow(StorefrontContractError);
  });

  it("enforces explicit accessible media semantics", () => {
    const media = {
      url: MEDIA_URL,
      mime_type: "image/webp",
      width: 1200,
      height: 800,
    };
    const configured = {
      ...presentation,
      homepage: [
        {
          type: "hero",
          key: "hero",
          content: {
            ...presentation.homepage[0]!.content,
            media,
            media_alt_text: "Store collection arranged on a table",
            decorative: false,
          },
        },
        {
          type: "image_with_text",
          key: "story",
          content: {
            title: "Our story",
            body: "Made carefully.",
            media,
            media_alt_text: "An artisan finishing a chair",
            image_position: "start",
            link_label: null,
            link: null,
          },
        },
      ],
    };
    const parsed = parseConfiguration({
      name: "Store",
      slug: "store",
      canonical_hostname: "store.example",
      currency: { code: "USD", minor_unit_count: 2 },
      presentation: configured,
    });
    expect(parsed.presentation?.homepage[0]?.content.media_alt_text).toBe(
      "Store collection arranged on a table",
    );
    expect(parsed.presentation?.homepage[1]?.content.media_alt_text).toBe(
      "An artisan finishing a chair",
    );

    for (const invalid of [
      {
        type: "hero",
        content: { ...configured.homepage[0]!.content, media_alt_text: null },
      },
      {
        type: "hero",
        content: {
          ...configured.homepage[0]!.content,
          decorative: true,
          media_alt_text: "Conflicting alt",
        },
      },
      {
        type: "image_with_text",
        content: { ...configured.homepage[1]!.content, media_alt_text: "   " },
      },
    ]) {
      expect(() =>
        parseConfiguration({
          name: "Store",
          slug: "store",
          canonical_hostname: "store.example",
          currency: { code: "USD", minor_unit_count: 2 },
          presentation: {
            ...presentation,
            homepage: [
              {
                type: invalid.type,
                key: "invalid",
                content: invalid.content,
              },
            ],
          },
        }),
      ).toThrow(StorefrontContractError);
    }
  });

  it.each([
    {
      ...presentation,
      navigation: {
        header: [
          {
            label: "Unsafe",
            href: "javascript:alert(1)",
            external: true,
            children: [],
          },
        ],
        footer: [],
      },
    },
    {
      ...presentation,
      homepage: [
        {
          type: "featured_products",
          key: "featured",
          content: {
            title: "Featured",
            product_slugs: ["safe-product"],
            product_ids: ["internal-id"],
          },
        },
      ],
    },
    {
      ...presentation,
      theme: { ...presentation.theme, custom_css: "body { display: none }" },
    },
  ])("rejects unsafe or administrative presentation content", (unsafe) => {
    expect(() =>
      parseConfiguration({
        name: "Store",
        slug: "store",
        canonical_hostname: "store.example",
        currency: { code: "USD", minor_unit_count: 2 },
        presentation: unsafe,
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
