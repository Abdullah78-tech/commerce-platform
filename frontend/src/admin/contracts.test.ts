import { describe, expect, it } from "vitest";

import {
  AdminContractError,
  parseDraftDocument,
  parseEditorContext,
  parseResourcePage,
  validateExternalUrl,
} from "@/admin/contracts";
import { buildDraftPreview } from "@/admin/preview";
import { copyThemePreset } from "@/admin/presets";
import type {
  AdminStorefrontClient,
  StorefrontDraftDocument,
  StorefrontEditorContext,
} from "@/admin/types";

const MEDIA_ID = "01990000-0000-7000-8000-000000000001";
const PRODUCT_ID = "01990000-0000-7000-8000-000000000002";
const CATEGORY_ID = "01990000-0000-7000-8000-000000000003";
const COLLECTION_ID = "01990000-0000-7000-8000-000000000004";

function context(): StorefrontEditorContext {
  return {
    store_name: "Example Store",
    authorization_scope: "store",
    role: "store_admin",
    can_manage: true,
    media: [
      {
        id: MEDIA_ID,
        mime_type: "image/webp",
        width: 1200,
        height: 800,
        created_at: "2026-09-30T12:00:00Z",
      },
    ],
    products: [{ id: PRODUCT_ID, name: "Chair", slug: "chair" }],
    categories: [{ id: CATEGORY_ID, name: "Seating", slug: "seating" }],
    collections: [
      { id: COLLECTION_ID, name: "Quiet Room", slug: "quiet-room" },
    ],
  };
}

function document(): StorefrontDraftDocument {
  return {
    branding: {
      display_name: "Example Store",
      tagline: "Considered goods",
      announcement_text: "Complimentary delivery",
      announcement_enabled: true,
      logo_asset_id: MEDIA_ID,
      favicon_asset_id: null,
      social_image_asset_id: null,
      support_email: "support@example.com",
      support_phone: "+12065550100",
      social_links: [
        { platform: "instagram", url: "https://example.com/store" },
      ],
    },
    theme: copyThemePreset("electronics"),
    navigation: {
      header: [
        {
          key: "shop",
          label: "Shop",
          enabled: true,
          link: {
            kind: "internal",
            destination: "products",
            target_id: null,
            query: null,
            url: null,
          },
          children: [
            {
              key: "chair",
              label: "Chair",
              enabled: true,
              link: {
                kind: "internal",
                destination: "product",
                target_id: PRODUCT_ID,
                query: null,
                url: null,
              },
              children: [],
            },
          ],
        },
      ],
      footer: [],
    },
    homepage: {
      sections: [
        {
          type: "hero",
          key: "hero",
          enabled: true,
          title: "Welcome",
          body: "A considered collection.",
          media_asset_id: MEDIA_ID,
          media_alt_text: "A chair in a sunlit room",
          decorative: false,
          call_to_action_label: "Shop",
          call_to_action_link: {
            kind: "internal",
            destination: "products",
            target_id: null,
            query: null,
            url: null,
          },
        },
        {
          type: "announcement",
          key: "announcement",
          enabled: true,
          text: "New collection",
          link: null,
        },
        {
          type: "featured_products",
          key: "products",
          enabled: true,
          title: "Products",
          product_ids: [PRODUCT_ID],
        },
        {
          type: "featured_categories",
          key: "categories",
          enabled: true,
          title: "Categories",
          category_ids: [CATEGORY_ID],
        },
        {
          type: "featured_collections",
          key: "collections",
          enabled: true,
          title: "Collections",
          collection_ids: [COLLECTION_ID],
        },
        {
          type: "image_with_text",
          key: "story",
          enabled: true,
          title: "Our story",
          body: "Made carefully.",
          media_asset_id: MEDIA_ID,
          media_alt_text: "An artisan finishing a chair",
          image_position: "start",
          link_label: null,
          link: null,
        },
        {
          type: "trust_features",
          key: "trust",
          enabled: true,
          title: "Why us",
          features: [
            { icon: "quality", title: "Quality", body: "Made with care." },
          ],
        },
        {
          type: "newsletter",
          key: "newsletter",
          enabled: false,
          title: "Stay informed",
          body: "Subscriptions are coming soon.",
        },
      ],
    },
  };
}

const client = {
  mediaUrl: (id: string) => `/api/admin/media/${id}`,
} as AdminStorefrontClient;

describe("administrator storefront contracts", () => {
  it("strictly accepts all eight bounded homepage section types", () => {
    const parsed = parseDraftDocument(document());
    expect(parsed.homepage.sections.map((section) => section.type)).toEqual([
      "hero",
      "announcement",
      "featured_products",
      "featured_categories",
      "featured_collections",
      "image_with_text",
      "trust_features",
      "newsletter",
    ]);
  });

  it("rejects administrative and executable fields", () => {
    const unsafe = structuredClone(document()) as StorefrontDraftDocument & {
      store_id: string;
    };
    unsafe.store_id = PRODUCT_ID;
    expect(() => parseDraftDocument(unsafe)).toThrow(AdminContractError);
    const section = structuredClone(document());
    Object.assign(section.homepage.sections[0]!, {
      custom_html: "<script>alert(1)</script>",
    });
    expect(() => parseDraftDocument(section)).toThrow(/Unexpected field/);
  });

  it.each([
    "http://example.com",
    "//example.com/path",
    "https://user:secret@example.com",
    "https://example.com/#fragment",
    "https://example.com:444/path",
    "https://example.com/bad path",
    "https://example.com\\@evil.example",
    "https://example.com\\path",
    "https://example.com/%0Apath",
    "https://example.com/%5cpath",
    "https://[::1",
    "https://example.com:99999/path",
    "javascript:alert(1)",
    "data:text/html,bad",
    "file:///secret",
  ])("rejects adversarial external destination %s", (url) => {
    expect(() => validateExternalUrl(url)).toThrow(AdminContractError);
  });

  it("accepts only credential-free HTTPS links", () => {
    expect(validateExternalUrl("https://example.com:443/path?q=one")).toBe(
      "https://example.com:443/path?q=one",
    );
  });

  it("enforces meaningful or explicit decorative media semantics", () => {
    const missingAlt = structuredClone(document());
    Object.assign(missingAlt.homepage.sections[0]!, {
      media_alt_text: null,
      decorative: false,
    });
    expect(() => parseDraftDocument(missingAlt)).toThrow(/alt text/);
    const decorative = structuredClone(document());
    Object.assign(decorative.homepage.sections[0]!, {
      media_alt_text: null,
      decorative: true,
    });
    expect(parseDraftDocument(decorative).homepage.sections[0]).toMatchObject({
      decorative: true,
      media_alt_text: null,
    });
    const blankStory = structuredClone(document());
    Object.assign(blankStory.homepage.sections[5]!, { media_alt_text: " " });
    expect(() => parseDraftDocument(blankStory)).toThrow(/trimmed/);
  });

  it("bounds safe editor resources and rejects internal response fields", () => {
    const source = context();
    const payload = {
      store_name: source.store_name,
      authorization_scope: source.authorization_scope,
      role: source.role,
      can_manage: source.can_manage,
    };
    expect(parseEditorContext(payload).media).toEqual([]);
    expect(
      parseResourcePage({
        resource_type: "media",
        items: source.media,
        selected: source.media,
        next_cursor: null,
      }).items[0],
    ).toMatchObject({ width: 1200 });
    expect(() =>
      parseEditorContext({
        ...payload,
        database_role: "commerce_runtime",
      }),
    ).toThrow(/Unexpected field/);
    expect(() =>
      parseResourcePage({
        resource_type: "media",
        items: [{ ...source.media[0], width: 4097 }],
        selected: [],
        next_cursor: null,
      }),
    ).toThrow(/dimensions/);
  });

  it("builds an authenticated local preview and filters disabled content", () => {
    const draft = document();
    draft.navigation.header.push({
      ...structuredClone(draft.navigation.header[0]!),
      key: "hidden",
      enabled: false,
      children: [],
    });
    const preview = buildDraftPreview(draft, context(), client);
    expect(preview.branding.logo?.url).toBe(`/api/admin/media/${MEDIA_ID}`);
    expect(preview.navigation.header).toHaveLength(1);
    expect(preview.navigation.header[0]?.children[0]?.href).toBe(
      "/products/chair",
    );
    expect(preview.homepage).toHaveLength(7);
    expect(preview.homepage[0]?.content.media_alt_text).toBe(
      "A chair in a sunlit room",
    );
  });
});

export { context as adminContextFixture, document as adminDocumentFixture };
