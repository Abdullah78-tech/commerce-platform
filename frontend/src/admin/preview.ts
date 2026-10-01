import { AdminContractError, parseDraftDocument } from "@/admin/contracts";
import type {
  AdminNamedResource,
  AdminStorefrontClient,
  HomepageSection,
  NavigationItem,
  StorefrontDraftDocument,
  StorefrontEditorContext,
  StorefrontLink,
} from "@/admin/types";
import type {
  PublicBrandAsset,
  PublicHomepageSection,
  PublicNavigationItem,
  PublicStorefrontPresentation,
} from "@/storefront/types";

function resource(
  values: AdminNamedResource[],
  identifier: string,
  label: string,
): AdminNamedResource {
  const result = values.find((value) => value.id === identifier);
  if (!result)
    throw new AdminContractError(`Selected ${label} is unavailable`, label);
  return result;
}

function publicLink(
  link: StorefrontLink,
  context: StorefrontEditorContext,
): { href: string; external: boolean } {
  if (link.kind === "external") return { href: link.url, external: true };
  if (link.destination === "home") return { href: "/", external: false };
  if (link.destination === "products")
    return { href: "/products", external: false };
  if (link.destination === "search") {
    return {
      href: link.query
        ? `/search?q=${encodeURIComponent(link.query)}`
        : "/search",
      external: false,
    };
  }
  if (!link.target_id)
    throw new AdminContractError(
      "Internal resource is missing",
      "link.target_id",
    );
  const values =
    link.destination === "product"
      ? context.products
      : link.destination === "category"
        ? context.categories
        : context.collections;
  const selected = resource(values, link.target_id, link.destination);
  return {
    href: `/${link.destination}s/${encodeURIComponent(selected.slug)}`,
    external: false,
  };
}

function navigationItem(
  item: NavigationItem,
  context: StorefrontEditorContext,
): PublicNavigationItem {
  const link = publicLink(item.link, context);
  return {
    label: item.label,
    ...link,
    children: item.children
      .filter((child) => child.enabled)
      .map((child) => navigationItem(child, context)),
  };
}

function asset(
  identifier: string | null,
  context: StorefrontEditorContext,
  client: AdminStorefrontClient,
): PublicBrandAsset | null {
  if (!identifier) return null;
  const media = context.media.find((item) => item.id === identifier);
  if (!media)
    throw new AdminContractError(
      "Selected media is unavailable",
      "media_asset_id",
    );
  return {
    url: client.mediaUrl(media.id),
    mime_type: media.mime_type,
    width: media.width,
    height: media.height,
  };
}

function sectionContent(
  section: HomepageSection,
  context: StorefrontEditorContext,
  client: AdminStorefrontClient,
): Record<string, unknown> {
  const content = structuredClone(section) as unknown as Record<
    string,
    unknown
  >;
  delete content.type;
  delete content.key;
  delete content.enabled;
  if ("media_asset_id" in section) {
    content.media = asset(section.media_asset_id, context, client);
    delete content.media_asset_id;
  }
  if (section.type === "featured_products") {
    content.product_slugs = section.product_ids.map(
      (id) => resource(context.products, id, "product").slug,
    );
    delete content.product_ids;
  }
  if (section.type === "featured_categories") {
    content.category_slugs = section.category_ids.map(
      (id) => resource(context.categories, id, "category").slug,
    );
    delete content.category_ids;
  }
  if (section.type === "featured_collections") {
    content.collection_slugs = section.collection_ids.map(
      (id) => resource(context.collections, id, "collection").slug,
    );
    delete content.collection_ids;
  }
  if ("link" in section)
    content.link = section.link ? publicLink(section.link, context) : null;
  if ("call_to_action_link" in section)
    content.call_to_action_link = section.call_to_action_link
      ? publicLink(section.call_to_action_link, context)
      : null;
  return content;
}

export function buildDraftPreview(
  document: StorefrontDraftDocument,
  context: StorefrontEditorContext,
  client: AdminStorefrontClient,
): PublicStorefrontPresentation {
  const safe = parseDraftDocument(document);
  const homepage: PublicHomepageSection[] = safe.homepage.sections
    .filter((section) => section.enabled)
    .map((section) => ({
      type: section.type,
      key: section.key,
      content: sectionContent(section, context, client),
    }));
  return {
    branding: {
      display_name: safe.branding.display_name,
      tagline: safe.branding.tagline,
      announcement_text: safe.branding.announcement_text,
      announcement_enabled: safe.branding.announcement_enabled,
      logo: asset(safe.branding.logo_asset_id, context, client),
      favicon: asset(safe.branding.favicon_asset_id, context, client),
      social_image: asset(safe.branding.social_image_asset_id, context, client),
      support_email: safe.branding.support_email,
      support_phone: safe.branding.support_phone,
      social_links: safe.branding.social_links,
    },
    theme: safe.theme,
    navigation: {
      header: safe.navigation.header
        .filter((item) => item.enabled)
        .map((item) => navigationItem(item, context)),
      footer: safe.navigation.footer
        .filter((item) => item.enabled)
        .map((item) => navigationItem(item, context)),
    },
    homepage,
  };
}
