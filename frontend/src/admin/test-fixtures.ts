import { copyThemePreset } from "@/admin/presets";
import type {
  StorefrontDraftDocument,
  StorefrontEditorContext,
} from "@/admin/types";

export const ADMIN_MEDIA_ID = "01990000-0000-7000-8000-000000000001";
export const ADMIN_PRODUCT_ID = "01990000-0000-7000-8000-000000000002";
export const ADMIN_CATEGORY_ID = "01990000-0000-7000-8000-000000000003";
export const ADMIN_COLLECTION_ID = "01990000-0000-7000-8000-000000000004";

export function adminContextFixture(): StorefrontEditorContext {
  return {
    store_name: "Example Store",
    authorization_scope: "store",
    role: "store_admin",
    can_manage: true,
    media: [
      {
        id: ADMIN_MEDIA_ID,
        mime_type: "image/webp",
        width: 1200,
        height: 800,
        created_at: "2026-09-30T12:00:00Z",
      },
    ],
    products: [{ id: ADMIN_PRODUCT_ID, name: "Chair", slug: "chair" }],
    categories: [{ id: ADMIN_CATEGORY_ID, name: "Seating", slug: "seating" }],
    collections: [
      {
        id: ADMIN_COLLECTION_ID,
        name: "Quiet Room",
        slug: "quiet-room",
      },
    ],
  };
}

export function adminDocumentFixture(): StorefrontDraftDocument {
  return {
    branding: {
      display_name: "Example Store",
      tagline: "Considered goods",
      announcement_text: "Complimentary delivery",
      announcement_enabled: true,
      logo_asset_id: ADMIN_MEDIA_ID,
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
                target_id: ADMIN_PRODUCT_ID,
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
          media_asset_id: ADMIN_MEDIA_ID,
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
          product_ids: [ADMIN_PRODUCT_ID],
        },
        {
          type: "featured_categories",
          key: "categories",
          enabled: true,
          title: "Categories",
          category_ids: [ADMIN_CATEGORY_ID],
        },
        {
          type: "featured_collections",
          key: "collections",
          enabled: true,
          title: "Collections",
          collection_ids: [ADMIN_COLLECTION_ID],
        },
        {
          type: "image_with_text",
          key: "story",
          enabled: true,
          title: "Our story",
          body: "Made carefully.",
          media_asset_id: ADMIN_MEDIA_ID,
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
