import type {
  Availability,
  PublicAttribute,
  PublicAttributeValue,
  PublicCategory,
  PublicCategoryDetail,
  PublicCategoryPage,
  PublicCollection,
  PublicCollectionDetail,
  PublicCollectionPage,
  PublicCurrency,
  PublicDescription,
  PublicDescriptionBlock,
  PublicDescriptionBulletList,
  PublicDescriptionDocument,
  PublicDescriptionHeading,
  PublicDescriptionInline,
  PublicDescriptionListItem,
  PublicDescriptionMark,
  PublicDescriptionNode,
  PublicDescriptionOrderedList,
  PublicDescriptionParagraph,
  PublicMedia,
  PublicBrandAsset,
  PublicHomepageSection,
  PublicNavigationItem,
  PublicStorefrontPresentation,
  PublicTheme,
  PublicOptionSelection,
  PublicPrice,
  PublicProductDetail,
  PublicProductPage,
  PublicProductSummary,
  PublicVariant,
  StorefrontConfiguration,
} from "@/storefront/types";

export class StorefrontContractError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "StorefrontContractError";
  }
}

type JsonObject = Record<string, unknown>;

const DESCRIPTION_MAX_BYTES = 65_536;
const DESCRIPTION_MAX_NODES = 1_000;
const DESCRIPTION_MAX_DEPTH = 8;
const DESCRIPTION_MAX_TEXT = 50_000;
const MEDIA_MAX_DIMENSION = 4_096;
const PUBLIC_MEDIA_URL =
  /^\/api\/v1\/storefront\/media\/[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const PUBLIC_MEDIA_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);

function object(
  value: unknown,
  keys: readonly string[],
  label: string,
): JsonObject {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new StorefrontContractError(`${label} must be an object`);
  }
  const record = value as JsonObject;
  const unexpected = Object.keys(record).find((key) => !keys.includes(key));
  if (unexpected) {
    throw new StorefrontContractError(`${label} contains an unexpected field`);
  }
  return record;
}

function string(value: unknown, label: string, maximum = 5000): string {
  if (typeof value !== "string" || value.length > maximum) {
    throw new StorefrontContractError(`${label} must be a bounded string`);
  }
  return value;
}

function nullableString(value: unknown, label: string): string | null {
  return value === null ? null : string(value, label);
}

function integer(value: unknown, label: string, minimum = 0): number {
  if (!Number.isSafeInteger(value) || (value as number) < minimum) {
    throw new StorefrontContractError(`${label} must be a safe integer`);
  }
  return value as number;
}

function boolean(value: unknown, label: string): boolean {
  if (typeof value !== "boolean") {
    throw new StorefrontContractError(`${label} must be a boolean`);
  }
  return value;
}

function array<T>(
  value: unknown,
  label: string,
  parser: (item: unknown) => T,
  maximum = 100,
): T[] {
  if (!Array.isArray(value) || value.length > maximum) {
    throw new StorefrontContractError(`${label} must be a bounded array`);
  }
  return value.map(parser);
}

function availability(value: unknown): Availability {
  if (
    value !== "in_stock" &&
    value !== "backorder" &&
    value !== "out_of_stock"
  ) {
    throw new StorefrontContractError("availability is invalid");
  }
  return value;
}

function cursor(value: unknown): string | null {
  if (value === null) return null;
  return string(value, "next_cursor", 512);
}

function parseCurrency(value: unknown): PublicCurrency {
  const item = object(value, ["code", "minor_unit_count"], "currency");
  const code = string(item.code, "currency.code", 3);
  if (!/^[A-Z]{3}$/.test(code))
    throw new StorefrontContractError("currency.code is invalid");
  return {
    code,
    minor_unit_count: integer(item.minor_unit_count, "minor_unit_count"),
  };
}

function oneOf<T extends string>(
  value: unknown,
  values: readonly T[],
  label: string,
): T {
  if (typeof value !== "string" || !values.includes(value as T)) {
    throw new StorefrontContractError(`${label} is invalid`);
  }
  return value as T;
}

function parseBrandAsset(value: unknown): PublicBrandAsset {
  const item = object(
    value,
    ["url", "mime_type", "width", "height"],
    "brand asset",
  );
  const url = string(item.url, "brand asset.url", 100);
  if (!PUBLIC_MEDIA_URL.test(url)) {
    throw new StorefrontContractError("brand asset URL is invalid");
  }
  const width = integer(item.width, "brand asset.width", 1);
  const height = integer(item.height, "brand asset.height", 1);
  if (width > MEDIA_MAX_DIMENSION || height > MEDIA_MAX_DIMENSION) {
    throw new StorefrontContractError("brand asset dimensions are invalid");
  }
  return {
    url,
    mime_type: oneOf(
      item.mime_type,
      ["image/jpeg", "image/png", "image/webp"] as const,
      "brand asset MIME type",
    ),
    width,
    height,
  };
}

function parseTheme(value: unknown): PublicTheme {
  const item = object(
    value,
    [
      "preset",
      "palette",
      "typography",
      "button_style",
      "corner_radius",
      "spacing_density",
      "product_card_style",
      "header_style",
      "footer_style",
    ],
    "theme",
  );
  const rawPalette = object(
    item.palette,
    [
      "background",
      "surface",
      "text",
      "muted_text",
      "primary",
      "primary_text",
      "border",
    ],
    "theme palette",
  );
  const color = (name: string): string => {
    const value = string(rawPalette[name], `theme palette ${name}`, 7);
    if (!/^#[0-9A-F]{6}$/.test(value)) {
      throw new StorefrontContractError("theme color is invalid");
    }
    return value;
  };
  return {
    preset: oneOf(
      item.preset,
      ["electronics", "beauty", "furniture", "custom"] as const,
      "theme preset",
    ),
    palette: {
      background: color("background"),
      surface: color("surface"),
      text: color("text"),
      muted_text: color("muted_text"),
      primary: color("primary"),
      primary_text: color("primary_text"),
      border: color("border"),
    },
    typography: oneOf(
      item.typography,
      ["modern", "editorial", "geometric"] as const,
      "theme typography",
    ),
    button_style: oneOf(
      item.button_style,
      ["solid", "outline", "soft"] as const,
      "theme button style",
    ),
    corner_radius: oneOf(
      item.corner_radius,
      ["sharp", "subtle", "rounded", "pill"] as const,
      "theme corner radius",
    ),
    spacing_density: oneOf(
      item.spacing_density,
      ["compact", "comfortable", "spacious"] as const,
      "theme spacing density",
    ),
    product_card_style: oneOf(
      item.product_card_style,
      ["minimal", "bordered", "elevated"] as const,
      "theme product card style",
    ),
    header_style: oneOf(
      item.header_style,
      ["minimal", "centered", "utility"] as const,
      "theme header style",
    ),
    footer_style: oneOf(
      item.footer_style,
      ["compact", "columns", "editorial"] as const,
      "theme footer style",
    ),
  };
}

function safeHref(value: unknown, external: boolean): string {
  const href = string(value, "navigation href", 500);
  if (
    href !== href.trim() ||
    /[\s\\\u0000-\u001f\u007f]/.test(href) ||
    /%(?:0[0-9a-f]|1[0-9a-f]|5c|7f)/i.test(href)
  ) {
    throw new StorefrontContractError("navigation href is invalid");
  }
  if (!external) {
    if (!href.startsWith("/") || href.startsWith("//") || href.includes("\\")) {
      throw new StorefrontContractError("internal navigation href is invalid");
    }
    return href;
  }
  try {
    const parsed = new URL(href);
    if (
      parsed.protocol !== "https:" ||
      parsed.username ||
      parsed.password ||
      parsed.hash ||
      (parsed.port && parsed.port !== "443")
    ) {
      throw new Error();
    }
  } catch {
    throw new StorefrontContractError("external navigation href is invalid");
  }
  return href;
}

function parseNavigationItem(value: unknown, depth = 1): PublicNavigationItem {
  if (depth > 2) {
    throw new StorefrontContractError("navigation nesting is invalid");
  }
  const item = object(
    value,
    ["label", "href", "external", "children"],
    "navigation item",
  );
  const external = boolean(item.external, "navigation external flag");
  return {
    label: string(item.label, "navigation label", 80),
    href: safeHref(item.href, external),
    external,
    children: array(
      item.children,
      "navigation children",
      (child) => parseNavigationItem(child, depth + 1),
      10,
    ),
  };
}

function parsePublicActionLink(value: unknown): Record<string, unknown> | null {
  if (value === null) return null;
  const item = object(value, ["href", "external"], "homepage link");
  const external = boolean(item.external, "homepage external flag");
  return { href: safeHref(item.href, external), external };
}

function parseSlugList(value: unknown, label: string): string[] {
  return array(
    value,
    label,
    (item) => {
      const slug = string(item, label, 160);
      if (!/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug)) {
        throw new StorefrontContractError(`${label} contains an invalid slug`);
      }
      return slug;
    },
    12,
  );
}

function parseHomepageSection(value: unknown): PublicHomepageSection {
  const item = object(value, ["type", "key", "content"], "homepage section");
  const type = oneOf(
    item.type,
    [
      "hero",
      "announcement",
      "featured_products",
      "featured_categories",
      "featured_collections",
      "image_with_text",
      "trust_features",
      "newsletter",
    ] as const,
    "homepage section type",
  );
  const allowedContent: Record<typeof type, readonly string[]> = {
    hero: [
      "title",
      "body",
      "media",
      "media_alt_text",
      "decorative",
      "call_to_action_label",
      "call_to_action_link",
    ],
    announcement: ["text", "link"],
    featured_products: ["title", "product_slugs"],
    featured_categories: ["title", "category_slugs"],
    featured_collections: ["title", "collection_slugs"],
    image_with_text: [
      "title",
      "body",
      "media",
      "media_alt_text",
      "image_position",
      "link_label",
      "link",
    ],
    trust_features: ["title", "features"],
    newsletter: ["title", "body"],
  };
  const content = object(
    item.content,
    allowedContent[type],
    "homepage content",
  );
  let parsedContent: Record<string, unknown>;
  if (type === "hero") {
    const media =
      content.media === null ? null : parseBrandAsset(content.media);
    const mediaAltText = nullableString(
      content.media_alt_text,
      "hero media alt text",
    );
    const decorative = boolean(content.decorative, "hero decorative flag");
    if (
      (media === null && (mediaAltText !== null || decorative)) ||
      (media !== null && decorative === (mediaAltText !== null)) ||
      (mediaAltText !== null &&
        (mediaAltText !== mediaAltText.trim() ||
          mediaAltText.length === 0 ||
          mediaAltText.length > 300))
    ) {
      throw new StorefrontContractError("hero media accessibility is invalid");
    }
    parsedContent = {
      title: string(content.title, "hero title", 160),
      body: nullableString(content.body, "hero body"),
      media,
      media_alt_text: mediaAltText,
      decorative,
      call_to_action_label: nullableString(
        content.call_to_action_label,
        "hero call to action label",
      ),
      call_to_action_link: parsePublicActionLink(content.call_to_action_link),
    };
  } else if (type === "announcement") {
    parsedContent = {
      text: string(content.text, "announcement text", 300),
      link: parsePublicActionLink(content.link),
    };
  } else if (type === "featured_products") {
    parsedContent = {
      title: string(content.title, "featured products title", 120),
      product_slugs: parseSlugList(content.product_slugs, "product slugs"),
    };
  } else if (type === "featured_categories") {
    parsedContent = {
      title: string(content.title, "featured categories title", 120),
      category_slugs: parseSlugList(content.category_slugs, "category slugs"),
    };
  } else if (type === "featured_collections") {
    parsedContent = {
      title: string(content.title, "featured collections title", 120),
      collection_slugs: parseSlugList(
        content.collection_slugs,
        "collection slugs",
      ),
    };
  } else if (type === "image_with_text") {
    const mediaAltText = string(
      content.media_alt_text,
      "image section media alt text",
      300,
    );
    if (mediaAltText !== mediaAltText.trim() || mediaAltText.length === 0) {
      throw new StorefrontContractError(
        "image section media alt text is invalid",
      );
    }
    parsedContent = {
      title: string(content.title, "image section title", 160),
      body: string(content.body, "image section body", 1000),
      media: parseBrandAsset(content.media),
      media_alt_text: mediaAltText,
      image_position: oneOf(
        content.image_position,
        ["start", "end"] as const,
        "image position",
      ),
      link_label: nullableString(
        content.link_label,
        "image section link label",
      ),
      link: parsePublicActionLink(content.link),
    };
  } else if (type === "trust_features") {
    parsedContent = {
      title: nullableString(content.title, "trust features title"),
      features: array(
        content.features,
        "trust features",
        (value) => {
          const feature = object(
            value,
            ["icon", "title", "body"],
            "trust feature",
          );
          return {
            icon: oneOf(
              feature.icon,
              [
                "delivery",
                "quality",
                "returns",
                "secure",
                "support",
                "warranty",
              ] as const,
              "trust feature icon",
            ),
            title: string(feature.title, "trust feature title", 80),
            body: string(feature.body, "trust feature body", 200),
          };
        },
        6,
      ),
    };
  } else {
    parsedContent = {
      title: string(content.title, "newsletter title", 120),
      body: nullableString(content.body, "newsletter body"),
    };
  }
  return {
    type,
    key: string(item.key, "homepage section key", 64),
    content: parsedContent,
  };
}

export function parsePresentation(
  value: unknown,
): PublicStorefrontPresentation {
  const item = object(
    value,
    ["branding", "theme", "navigation", "homepage"],
    "presentation",
  );
  const branding = object(
    item.branding,
    [
      "display_name",
      "tagline",
      "announcement_text",
      "announcement_enabled",
      "logo",
      "favicon",
      "social_image",
      "support_email",
      "support_phone",
      "social_links",
    ],
    "branding",
  );
  const navigation = object(
    item.navigation,
    ["header", "footer"],
    "navigation",
  );
  return {
    branding: {
      display_name: string(branding.display_name, "branding display name", 200),
      tagline: nullableString(branding.tagline, "branding tagline"),
      announcement_text: nullableString(
        branding.announcement_text,
        "branding announcement",
      ),
      announcement_enabled: boolean(
        branding.announcement_enabled,
        "branding announcement state",
      ),
      logo: branding.logo === null ? null : parseBrandAsset(branding.logo),
      favicon:
        branding.favicon === null ? null : parseBrandAsset(branding.favicon),
      social_image:
        branding.social_image === null
          ? null
          : parseBrandAsset(branding.social_image),
      support_email: nullableString(
        branding.support_email,
        "branding support email",
      ),
      support_phone: nullableString(
        branding.support_phone,
        "branding support phone",
      ),
      social_links: array(
        branding.social_links,
        "branding social links",
        (value) => {
          const link = object(value, ["platform", "url"], "social link");
          return {
            platform: oneOf(
              link.platform,
              [
                "facebook",
                "instagram",
                "linkedin",
                "pinterest",
                "tiktok",
                "x",
                "youtube",
              ] as const,
              "social platform",
            ),
            url: safeHref(link.url, true),
          };
        },
        10,
      ),
    },
    theme: parseTheme(item.theme),
    navigation: {
      header: array(
        navigation.header,
        "header navigation",
        parseNavigationItem,
        20,
      ),
      footer: array(
        navigation.footer,
        "footer navigation",
        parseNavigationItem,
        20,
      ),
    },
    homepage: array(
      item.homepage,
      "homepage sections",
      parseHomepageSection,
      30,
    ),
  };
}

export function parseConfiguration(value: unknown): StorefrontConfiguration {
  const item = object(
    value,
    ["name", "slug", "canonical_hostname", "currency", "presentation"],
    "storefront",
  );
  return {
    name: string(item.name, "name", 200),
    slug: string(item.slug, "slug", 160),
    canonical_hostname: string(
      item.canonical_hostname,
      "canonical_hostname",
      253,
    ),
    currency: parseCurrency(item.currency),
    presentation:
      item.presentation === undefined || item.presentation === null
        ? null
        : parsePresentation(item.presentation),
  };
}

function parseCategory(value: unknown): PublicCategory {
  const item = object(value, ["name", "slug", "parent_slug"], "category");
  return {
    name: string(item.name, "category.name", 200),
    slug: string(item.slug, "category.slug", 160),
    parent_slug: nullableString(item.parent_slug, "category.parent_slug"),
  };
}

export function parseCategoryPage(value: unknown): PublicCategoryPage {
  const item = object(value, ["items", "next_cursor"], "category page");
  return {
    items: array(item.items, "categories", parseCategory),
    next_cursor: cursor(item.next_cursor),
  };
}

export function parseCategoryDetail(value: unknown): PublicCategoryDetail {
  const item = object(
    value,
    ["name", "slug", "parent_slug", "product_count"],
    "category detail",
  );
  return {
    ...parseCategory({
      name: item.name,
      slug: item.slug,
      parent_slug: item.parent_slug,
    }),
    product_count: integer(item.product_count, "product_count"),
  };
}

function parseCollection(value: unknown): PublicCollection {
  const item = object(value, ["name", "slug", "description"], "collection");
  return {
    name: string(item.name, "collection.name", 200),
    slug: string(item.slug, "collection.slug", 160),
    description: nullableString(item.description, "collection.description"),
  };
}

export function parseCollectionPage(value: unknown): PublicCollectionPage {
  const item = object(value, ["items", "next_cursor"], "collection page");
  return {
    items: array(item.items, "collections", parseCollection),
    next_cursor: cursor(item.next_cursor),
  };
}

export function parseCollectionDetail(value: unknown): PublicCollectionDetail {
  const item = object(
    value,
    ["name", "slug", "description", "product_count"],
    "collection detail",
  );
  return {
    ...parseCollection({
      name: item.name,
      slug: item.slug,
      description: item.description,
    }),
    product_count: integer(item.product_count, "product_count"),
  };
}

export function parsePublicMedia(value: unknown): PublicMedia {
  const item = object(
    value,
    ["url", "alt_text", "width", "height", "mime_type", "is_primary"],
    "media",
  );
  const url = string(item.url, "media.url", 100);
  const mimeType = string(item.mime_type, "media.mime_type", 10);
  if (!PUBLIC_MEDIA_URL.test(url)) {
    throw new StorefrontContractError("media.url is invalid");
  }
  if (!PUBLIC_MEDIA_TYPES.has(mimeType)) {
    throw new StorefrontContractError("media.mime_type is invalid");
  }
  const width = integer(item.width, "media.width", 1);
  const height = integer(item.height, "media.height", 1);
  if (width > MEDIA_MAX_DIMENSION || height > MEDIA_MAX_DIMENSION) {
    throw new StorefrontContractError("media dimensions are invalid");
  }
  return {
    url,
    alt_text: string(item.alt_text, "media.alt_text", 300),
    width,
    height,
    mime_type: mimeType,
    is_primary: boolean(item.is_primary, "media.is_primary"),
  };
}

function parsePrice(value: unknown): PublicPrice {
  const item = object(
    value,
    ["amount_minor", "currency_code", "minor_unit_count"],
    "price",
  );
  const currencyCode = string(item.currency_code, "price.currency_code", 3);
  if (!/^[A-Z]{3}$/.test(currencyCode))
    throw new StorefrontContractError("price currency is invalid");
  return {
    amount_minor: integer(item.amount_minor, "price.amount_minor", 1),
    currency_code: currencyCode,
    minor_unit_count: integer(item.minor_unit_count, "price.minor_unit_count"),
  };
}

function parseProductSummary(value: unknown): PublicProductSummary {
  const item = object(
    value,
    [
      "name",
      "slug",
      "short_description",
      "price",
      "primary_image",
      "availability",
    ],
    "product summary",
  );
  return {
    name: string(item.name, "product.name", 300),
    slug: string(item.slug, "product.slug", 160),
    short_description: nullableString(
      item.short_description,
      "product.short_description",
    ),
    price: parsePrice(item.price),
    primary_image: parsePublicMedia(item.primary_image),
    availability: availability(item.availability),
  };
}

export function parseProductPage(value: unknown): PublicProductPage {
  const item = object(value, ["items", "next_cursor"], "product page");
  return {
    items: array(item.items, "products", parseProductSummary),
    next_cursor: cursor(item.next_cursor),
  };
}

function parseSelection(value: unknown): PublicOptionSelection {
  const item = object(
    value,
    ["option_code", "option_name", "value_code", "value_name"],
    "selection",
  );
  return {
    option_code: string(item.option_code, "selection.option_code", 100),
    option_name: string(item.option_name, "selection.option_name", 200),
    value_code: string(item.value_code, "selection.value_code", 100),
    value_name: string(item.value_name, "selection.value_name", 200),
  };
}

function decimalString(value: unknown, label: string): string {
  if (
    (typeof value !== "string" && typeof value !== "number") ||
    !/^\d+(?:\.\d+)?$/.test(String(value))
  ) {
    throw new StorefrontContractError(`${label} is invalid`);
  }
  return String(value);
}

export function parseVariant(value: unknown): PublicVariant {
  const item = object(
    value,
    [
      "id",
      "selections",
      "price",
      "selling_unit_code",
      "minimum_quantity",
      "quantity_step",
      "quantity_scale",
      "availability",
      "gallery",
    ],
    "variant",
  );
  const id = string(item.id, "variant.id", 36);
  if (
    !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
      id,
    )
  ) {
    throw new StorefrontContractError("variant.id is invalid");
  }
  return {
    id,
    selections: array(item.selections, "variant.selections", parseSelection),
    price: parsePrice(item.price),
    selling_unit_code: string(item.selling_unit_code, "selling_unit_code", 40),
    minimum_quantity: decimalString(item.minimum_quantity, "minimum_quantity"),
    quantity_step: decimalString(item.quantity_step, "quantity_step"),
    quantity_scale: integer(item.quantity_scale, "quantity_scale"),
    availability: availability(item.availability),
    gallery: array(item.gallery, "variant.gallery", parsePublicMedia),
  };
}

function parseAttributeValue(value: unknown): PublicAttributeValue {
  const item = object(
    value,
    ["value", "choice_code", "choice_label"],
    "attribute value",
  );
  if (
    typeof item.value !== "string" &&
    typeof item.value !== "number" &&
    typeof item.value !== "boolean"
  ) {
    throw new StorefrontContractError("attribute value is invalid");
  }
  return {
    value: item.value,
    choice_code: nullableString(item.choice_code, "choice_code"),
    choice_label: nullableString(item.choice_label, "choice_label"),
  };
}

function parseAttribute(value: unknown): PublicAttribute {
  const item = object(
    value,
    [
      "code",
      "name",
      "data_type",
      "unit_code",
      "display_group",
      "filterable",
      "values",
    ],
    "attribute",
  );
  return {
    code: string(item.code, "attribute.code", 100),
    name: string(item.name, "attribute.name", 200),
    data_type: string(item.data_type, "attribute.data_type", 40),
    unit_code: nullableString(item.unit_code, "attribute.unit_code"),
    display_group: string(item.display_group, "attribute.display_group", 100),
    filterable: boolean(item.filterable, "attribute.filterable"),
    values: array(item.values, "attribute.values", parseAttributeValue),
  };
}

function exactKeys(value: JsonObject, keys: readonly string[], label: string) {
  if (
    Object.keys(value).length !== keys.length ||
    keys.some((key) => !Object.hasOwn(value, key))
  ) {
    throw new StorefrontContractError(`${label} has an invalid shape`);
  }
}

function safeLink(value: unknown): string {
  const href = string(value, "description link", 2_048);
  if (
    [...href].some(
      (character) =>
        character.charCodeAt(0) < 32 ||
        /\s/.test(character) ||
        character === "\\",
    )
  ) {
    throw new StorefrontContractError("description link is invalid");
  }
  let parsed: URL;
  try {
    parsed = new URL(href);
  } catch {
    throw new StorefrontContractError("description link is invalid");
  }
  if (
    (parsed.protocol !== "http:" && parsed.protocol !== "https:") ||
    !parsed.hostname ||
    parsed.username ||
    parsed.password
  ) {
    throw new StorefrontContractError("description link is invalid");
  }
  const authority = href.match(/^[a-z][a-z0-9+.-]*:\/\/([^/?#]*)/i)?.[1];
  if (!authority || authority.includes("@") || authority.endsWith(":")) {
    throw new StorefrontContractError("description link is invalid");
  }
  if (!parsed.hostname.includes(":")) {
    const labels = parsed.hostname.split(".");
    if (
      parsed.hostname.length > 253 ||
      labels.some(
        (label) => !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(label),
      )
    ) {
      throw new StorefrontContractError("description link is invalid");
    }
  }
  return `${parsed.protocol.toLowerCase()}${href.slice(href.indexOf(":"))}`;
}

function parseMark(value: unknown): PublicDescriptionMark {
  const mark = object(value, ["type", "attrs"], "description mark");
  const type = string(mark.type, "description mark type", 20);
  if (type === "link") {
    exactKeys(mark, ["type", "attrs"], "description link mark");
    const attrs = object(mark.attrs, ["href"], "description link attributes");
    exactKeys(attrs, ["href"], "description link attributes");
    return { type: "link", attrs: { href: safeLink(attrs.href) } };
  }
  exactKeys(mark, ["type"], "description mark");
  if (type === "bold" || type === "italic" || type === "underline") {
    return { type };
  }
  throw new StorefrontContractError("description mark type is invalid");
}

type DescriptionState = { nodes: number; text: number };

function parseDescriptionNode(
  value: unknown,
  depth: number,
  parent: string | null,
  state: DescriptionState,
): PublicDescriptionDocument | PublicDescriptionNode {
  state.nodes += 1;
  if (state.nodes > DESCRIPTION_MAX_NODES || depth > DESCRIPTION_MAX_DEPTH) {
    throw new StorefrontContractError(
      "description document exceeds its limits",
    );
  }
  const node = object(
    value,
    ["type", "attrs", "content", "text", "marks"],
    "description node",
  );
  const type = string(node.type, "description node type", 20);

  if (type === "hard_break") {
    exactKeys(node, ["type"], "description hard break");
    if (parent !== "paragraph" && parent !== "heading") {
      throw new StorefrontContractError(
        "description hard break nesting is invalid",
      );
    }
    return { type: "hard_break" };
  }

  if (type === "text") {
    if (parent !== "paragraph" && parent !== "heading") {
      throw new StorefrontContractError("description text nesting is invalid");
    }
    const allowedKeys =
      node.marks === undefined ? ["type", "text"] : ["type", "text", "marks"];
    exactKeys(node, allowedKeys, "description text");
    const text = string(node.text, "description text", DESCRIPTION_MAX_TEXT);
    state.text += text.length;
    if (state.text > DESCRIPTION_MAX_TEXT) {
      throw new StorefrontContractError("description text exceeds its limit");
    }
    if (node.marks === undefined) return { type: "text", text };
    if (!Array.isArray(node.marks) || node.marks.length > 4) {
      throw new StorefrontContractError("description marks are invalid");
    }
    const marks = node.marks.map(parseMark);
    const types = marks.map((mark) => mark.type);
    if (new Set(types).size !== types.length) {
      throw new StorefrontContractError("description marks must be unique");
    }
    marks.sort((left, right) =>
      left.type < right.type ? -1 : left.type > right.type ? 1 : 0,
    );
    return marks.length
      ? { type: "text", text, marks }
      : { type: "text", text };
  }

  if (type === "doc") {
    exactKeys(node, ["type", "content"], "description document");
    if (parent !== null) {
      throw new StorefrontContractError(
        "description document nesting is invalid",
      );
    }
    return {
      type: "doc",
      content: parseDescriptionChildren(
        node.content,
        depth,
        type,
        state,
        new Set(["paragraph", "heading", "bullet_list", "ordered_list"]),
      ) as PublicDescriptionBlock[],
    };
  }

  if (type === "paragraph") {
    exactKeys(node, ["type", "content"], "description paragraph");
    if (parent !== "doc" && parent !== "list_item") {
      throw new StorefrontContractError(
        "description paragraph nesting is invalid",
      );
    }
    return {
      type: "paragraph",
      content: parseDescriptionChildren(
        node.content,
        depth,
        type,
        state,
        new Set(["text", "hard_break"]),
      ) as PublicDescriptionInline[],
    } satisfies PublicDescriptionParagraph;
  }

  if (type === "heading") {
    exactKeys(node, ["type", "attrs", "content"], "description heading");
    if (parent !== "doc") {
      throw new StorefrontContractError(
        "description heading nesting is invalid",
      );
    }
    const attrs = object(
      node.attrs,
      ["level"],
      "description heading attributes",
    );
    exactKeys(attrs, ["level"], "description heading attributes");
    if (attrs.level !== 2 && attrs.level !== 3 && attrs.level !== 4) {
      throw new StorefrontContractError("description heading level is invalid");
    }
    return {
      type: "heading",
      attrs: { level: attrs.level },
      content: parseDescriptionChildren(
        node.content,
        depth,
        type,
        state,
        new Set(["text", "hard_break"]),
      ) as PublicDescriptionInline[],
    } satisfies PublicDescriptionHeading;
  }

  if (type === "bullet_list" || type === "ordered_list") {
    exactKeys(node, ["type", "content"], `description ${type}`);
    if (parent !== "doc" && parent !== "list_item") {
      throw new StorefrontContractError("description list nesting is invalid");
    }
    const content = parseDescriptionChildren(
      node.content,
      depth,
      type,
      state,
      new Set(["list_item"]),
      true,
    ) as PublicDescriptionListItem[];
    return type === "bullet_list"
      ? ({ type, content } satisfies PublicDescriptionBulletList)
      : ({ type, content } satisfies PublicDescriptionOrderedList);
  }

  if (type === "list_item") {
    exactKeys(node, ["type", "content"], "description list item");
    if (parent !== "bullet_list" && parent !== "ordered_list") {
      throw new StorefrontContractError(
        "description list item nesting is invalid",
      );
    }
    return {
      type: "list_item",
      content: parseDescriptionChildren(
        node.content,
        depth,
        type,
        state,
        new Set(["paragraph", "bullet_list", "ordered_list"]),
        true,
      ) as PublicDescriptionListItem["content"],
    } satisfies PublicDescriptionListItem;
  }

  throw new StorefrontContractError("description node type is invalid");
}

function parseDescriptionChildren(
  value: unknown,
  depth: number,
  parent: string,
  state: DescriptionState,
  allowed: ReadonlySet<string>,
  nonempty = false,
): PublicDescriptionNode[] {
  if (
    !Array.isArray(value) ||
    value.length > DESCRIPTION_MAX_NODES ||
    (nonempty && value.length === 0)
  ) {
    throw new StorefrontContractError("description content is invalid");
  }
  return value.map((child) => {
    if (typeof child !== "object" || child === null || Array.isArray(child)) {
      throw new StorefrontContractError("description child must be an object");
    }
    if (!allowed.has(String((child as JsonObject).type))) {
      throw new StorefrontContractError("description child type is invalid");
    }
    return parseDescriptionNode(
      child,
      depth + 1,
      parent,
      state,
    ) as PublicDescriptionNode;
  });
}

export function parseDescriptionDocument(
  value: unknown,
): PublicDescriptionDocument {
  let serialized: string;
  try {
    serialized = JSON.stringify(value);
  } catch {
    throw new StorefrontContractError("description document is invalid");
  }
  if (
    serialized === undefined ||
    new TextEncoder().encode(serialized).byteLength > DESCRIPTION_MAX_BYTES
  ) {
    throw new StorefrontContractError(
      "description document exceeds its byte limit",
    );
  }
  return parseDescriptionNode(value, 1, null, {
    nodes: 0,
    text: 0,
  }) as PublicDescriptionDocument;
}

export function parsePublicDescription(value: unknown): PublicDescription {
  const item = object(value, ["document", "plain_text"], "description");
  exactKeys(item, ["document", "plain_text"], "description");
  return {
    document: parseDescriptionDocument(item.document),
    plain_text: string(
      item.plain_text,
      "description.plain_text",
      DESCRIPTION_MAX_TEXT,
    ),
  };
}

export function parseProductDetail(value: unknown): PublicProductDetail {
  const item = object(
    value,
    [
      "name",
      "slug",
      "short_description",
      "description",
      "categories",
      "collections",
      "attributes",
      "variants",
      "price",
      "primary_image",
      "gallery",
      "availability",
      "related_products",
    ],
    "product detail",
  );
  return {
    name: string(item.name, "product.name", 300),
    slug: string(item.slug, "product.slug", 160),
    short_description: nullableString(
      item.short_description,
      "product.short_description",
    ),
    description: parsePublicDescription(item.description),
    categories: array(item.categories, "product.categories", parseCategory),
    collections: array(
      item.collections,
      "product.collections",
      parseCollection,
    ),
    attributes: array(item.attributes, "product.attributes", parseAttribute),
    variants: array(item.variants, "product.variants", parseVariant),
    price: parsePrice(item.price),
    primary_image: parsePublicMedia(item.primary_image),
    gallery: array(item.gallery, "product.gallery", parsePublicMedia),
    availability: availability(item.availability),
    related_products: array(
      item.related_products,
      "related_products",
      parseProductSummary,
    ),
  };
}
