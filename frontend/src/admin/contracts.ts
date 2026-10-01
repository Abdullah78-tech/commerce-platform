import type {
  AdminMediaResource,
  AdminNamedResource,
  BrandingConfiguration,
  HomepageConfiguration,
  HomepageSection,
  NavigationConfiguration,
  NavigationItem,
  StorefrontDocumentResponse,
  StorefrontDraftDocument,
  StorefrontEditorContext,
  StorefrontLink,
  ThemeConfiguration,
  ThemePalette,
  TrustFeature,
} from "@/admin/types";

const UUID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const KEY = /^[a-z][a-z0-9_-]{0,63}$/;
const HEX = /^#[0-9A-F]{6}$/;
const ENCODED_CONTROL_OR_BACKSLASH = /%(?:0[0-9a-f]|1[0-9a-f]|5c|7f)/i;

export class AdminContractError extends Error {
  constructor(
    message: string,
    readonly path = "response",
  ) {
    super(message);
    this.name = "AdminContractError";
  }
}

function record(value: unknown, path: string): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new AdminContractError("Expected an object", path);
  }
  return value as Record<string, unknown>;
}

function exact(
  item: Record<string, unknown>,
  keys: readonly string[],
  path: string,
) {
  const allowed = new Set(keys);
  const unknown = Object.keys(item).find((key) => !allowed.has(key));
  if (unknown)
    throw new AdminContractError(
      `Unexpected field ${unknown}`,
      `${path}.${unknown}`,
    );
  const missing = keys.find((key) => !(key in item));
  if (missing)
    throw new AdminContractError(
      `Missing field ${missing}`,
      `${path}.${missing}`,
    );
}

function string(
  value: unknown,
  path: string,
  minimum: number,
  maximum: number,
): string {
  if (
    typeof value !== "string" ||
    value.length < minimum ||
    value.length > maximum
  ) {
    throw new AdminContractError(
      `Expected text between ${minimum} and ${maximum} characters`,
      path,
    );
  }
  return value;
}

function trimmed(value: unknown, path: string, maximum: number): string {
  const result = string(value, path, 1, maximum);
  if (result !== result.trim())
    throw new AdminContractError("Text must be trimmed", path);
  return result;
}

function nullableText(
  value: unknown,
  path: string,
  maximum: number,
): string | null {
  return value === null ? null : trimmed(value, path, maximum);
}

function boolean(value: unknown, path: string): boolean {
  if (typeof value !== "boolean")
    throw new AdminContractError("Expected a boolean", path);
  return value;
}

function integer(value: unknown, path: string, minimum = 0): number {
  if (!Number.isSafeInteger(value) || (value as number) < minimum) {
    throw new AdminContractError("Expected a bounded integer", path);
  }
  return value as number;
}

function uuid(value: unknown, path: string): string {
  if (typeof value !== "string" || !UUID.test(value)) {
    throw new AdminContractError("Expected a UUID", path);
  }
  return value.toLowerCase();
}

function nullableUuid(value: unknown, path: string): string | null {
  return value === null ? null : uuid(value, path);
}

function oneOf<const T extends readonly string[]>(
  value: unknown,
  allowed: T,
  path: string,
): T[number] {
  if (typeof value !== "string" || !allowed.includes(value)) {
    throw new AdminContractError("Value is not allowed", path);
  }
  return value as T[number];
}

function array(value: unknown, path: string, maximum: number): unknown[] {
  if (!Array.isArray(value) || value.length > maximum) {
    throw new AdminContractError(
      `Expected an array with at most ${maximum} entries`,
      path,
    );
  }
  return value;
}

export function validateExternalUrl(value: string): string {
  if (
    value !== value.trim() ||
    value.length < 9 ||
    value.length > 500 ||
    /[\s\\\u0000-\u001f\u007f]/u.test(value) ||
    ENCODED_CONTROL_OR_BACKSLASH.test(value)
  ) {
    throw new AdminContractError(
      "External links must not contain whitespace, controls, or backslashes",
      "url",
    );
  }
  const authority = value.match(/^[a-z][a-z0-9+.-]*:\/\/([^/?#]*)/i)?.[1];
  if (!authority || authority.includes("@") || authority.endsWith(":")) {
    throw new AdminContractError("External link authority is invalid", "url");
  }
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    throw new AdminContractError("External link is malformed", "url");
  }
  if (
    parsed.protocol !== "https:" ||
    !parsed.hostname ||
    parsed.username ||
    parsed.password ||
    parsed.hash ||
    (parsed.port && parsed.port !== "443")
  ) {
    throw new AdminContractError(
      "External links must be credential-free HTTPS URLs",
      "url",
    );
  }
  return value;
}

function parseLink(value: unknown, path: string): StorefrontLink {
  const item = record(value, path);
  exact(item, ["kind", "destination", "target_id", "query", "url"], path);
  const kind = oneOf(
    item.kind,
    ["internal", "external"] as const,
    `${path}.kind`,
  );
  if (kind === "external") {
    if (
      item.destination !== null ||
      item.target_id !== null ||
      item.query !== null
    ) {
      throw new AdminContractError("External link shape is invalid", path);
    }
    return {
      kind,
      destination: null,
      target_id: null,
      query: null,
      url: validateExternalUrl(string(item.url, `${path}.url`, 9, 500)),
    };
  }
  if (item.url !== null)
    throw new AdminContractError("Internal link shape is invalid", path);
  const destination = oneOf(
    item.destination,
    [
      "home",
      "products",
      "product",
      "category",
      "collection",
      "search",
    ] as const,
    `${path}.destination`,
  );
  const needsTarget = ["product", "category", "collection"].includes(
    destination,
  );
  const target = nullableUuid(item.target_id, `${path}.target_id`);
  if (needsTarget !== (target !== null))
    throw new AdminContractError("Internal target is invalid", path);
  const query =
    item.query === null ? null : trimmed(item.query, `${path}.query`, 100);
  if (destination !== "search" && query !== null) {
    throw new AdminContractError("Only search links may define a query", path);
  }
  return { kind, destination, target_id: target, query, url: null };
}

function parseNavigationItem(
  value: unknown,
  path: string,
  depth: number,
): NavigationItem {
  if (depth > 2)
    throw new AdminContractError("Navigation depth exceeds two levels", path);
  const item = record(value, path);
  exact(item, ["key", "label", "enabled", "link", "children"], path);
  const key = string(item.key, `${path}.key`, 1, 64);
  if (!KEY.test(key))
    throw new AdminContractError("Navigation key is invalid", `${path}.key`);
  return {
    key,
    label: trimmed(item.label, `${path}.label`, 80),
    enabled: boolean(item.enabled, `${path}.enabled`),
    link: parseLink(item.link, `${path}.link`),
    children: array(item.children, `${path}.children`, 10).map((child, index) =>
      parseNavigationItem(child, `${path}.children.${index}`, depth + 1),
    ),
  };
}

export function parseNavigation(
  value: unknown,
  path = "navigation",
): NavigationConfiguration {
  const item = record(value, path);
  exact(item, ["header", "footer"], path);
  const header = array(item.header, `${path}.header`, 20).map((entry, index) =>
    parseNavigationItem(entry, `${path}.header.${index}`, 1),
  );
  const footer = array(item.footer, `${path}.footer`, 20).map((entry, index) =>
    parseNavigationItem(entry, `${path}.footer.${index}`, 1),
  );
  const keys = [...header, ...footer].flatMap((entry) => [
    entry.key,
    ...entry.children.map((child) => child.key),
  ]);
  if (keys.length > 100 || new Set(keys).size !== keys.length) {
    throw new AdminContractError(
      "Navigation keys must be unique and bounded",
      path,
    );
  }
  return { header, footer };
}

export function parseBranding(
  value: unknown,
  path = "branding",
): BrandingConfiguration {
  const item = record(value, path);
  exact(
    item,
    [
      "display_name",
      "tagline",
      "announcement_text",
      "announcement_enabled",
      "logo_asset_id",
      "favicon_asset_id",
      "social_image_asset_id",
      "support_email",
      "support_phone",
      "social_links",
    ],
    path,
  );
  const announcement = nullableText(
    item.announcement_text,
    `${path}.announcement_text`,
    300,
  );
  const enabled = boolean(
    item.announcement_enabled,
    `${path}.announcement_enabled`,
  );
  if (enabled && announcement === null)
    throw new AdminContractError("Enabled announcement requires text", path);
  const links = array(item.social_links, `${path}.social_links`, 10).map(
    (value, index) => {
      const link = record(value, `${path}.social_links.${index}`);
      exact(link, ["platform", "url"], `${path}.social_links.${index}`);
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
          `${path}.social_links.${index}.platform`,
        ),
        url: validateExternalUrl(
          string(link.url, `${path}.social_links.${index}.url`, 9, 500),
        ),
      };
    },
  );
  if (new Set(links.map((link) => link.platform)).size !== links.length) {
    throw new AdminContractError(
      "Social platforms must be unique",
      `${path}.social_links`,
    );
  }
  const supportEmail =
    item.support_email === null
      ? null
      : trimmed(item.support_email, `${path}.support_email`, 254).toLowerCase();
  if (supportEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(supportEmail)) {
    throw new AdminContractError(
      "Support email is invalid",
      `${path}.support_email`,
    );
  }
  const supportPhone =
    item.support_phone === null
      ? null
      : string(item.support_phone, `${path}.support_phone`, 8, 16);
  if (supportPhone && !/^\+[1-9][0-9]{7,14}$/.test(supportPhone)) {
    throw new AdminContractError(
      "Support phone must use E.164 format",
      `${path}.support_phone`,
    );
  }
  return {
    display_name: trimmed(item.display_name, `${path}.display_name`, 200),
    tagline: nullableText(item.tagline, `${path}.tagline`, 240),
    announcement_text: announcement,
    announcement_enabled: enabled,
    logo_asset_id: nullableUuid(item.logo_asset_id, `${path}.logo_asset_id`),
    favicon_asset_id: nullableUuid(
      item.favicon_asset_id,
      `${path}.favicon_asset_id`,
    ),
    social_image_asset_id: nullableUuid(
      item.social_image_asset_id,
      `${path}.social_image_asset_id`,
    ),
    support_email: supportEmail,
    support_phone: supportPhone,
    social_links: links,
  };
}

function linearChannel(channel: number): number {
  const value = channel / 255;
  return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
}

export function contrastRatio(first: string, second: string): number {
  const luminance = (color: string) => {
    const channels = [1, 3, 5].map((index) =>
      Number.parseInt(color.slice(index, index + 2), 16),
    );
    return (
      0.2126 * linearChannel(channels[0]!) +
      0.7152 * linearChannel(channels[1]!) +
      0.0722 * linearChannel(channels[2]!)
    );
  };
  const values = [luminance(first), luminance(second)].sort((a, b) => b - a);
  return (values[0]! + 0.05) / (values[1]! + 0.05);
}

function parsePalette(value: unknown, path: string): ThemePalette {
  const item = record(value, path);
  const keys = [
    "background",
    "surface",
    "text",
    "muted_text",
    "primary",
    "primary_text",
    "border",
  ] as const;
  exact(item, keys, path);
  const result = Object.fromEntries(
    keys.map((key) => {
      const color = string(item[key], `${path}.${key}`, 7, 7).toUpperCase();
      if (!HEX.test(color))
        throw new AdminContractError(
          "Color must use six-digit hexadecimal notation",
          `${path}.${key}`,
        );
      return [key, color];
    }),
  ) as unknown as ThemePalette;
  for (const [foreground, background, label] of [
    [result.text, result.background, "text/background"],
    [result.text, result.surface, "text/surface"],
    [result.muted_text, result.background, "muted text/background"],
    [result.primary_text, result.primary, "primary control"],
  ] as const) {
    if (contrastRatio(foreground, background) < 4.5) {
      throw new AdminContractError(
        `Insufficient color contrast for ${label}`,
        path,
      );
    }
  }
  return result;
}

export function parseTheme(value: unknown, path = "theme"): ThemeConfiguration {
  const item = record(value, path);
  exact(
    item,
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
    path,
  );
  return {
    preset: oneOf(
      item.preset,
      ["electronics", "beauty", "furniture", "custom"] as const,
      `${path}.preset`,
    ),
    palette: parsePalette(item.palette, `${path}.palette`),
    typography: oneOf(
      item.typography,
      ["modern", "editorial", "geometric"] as const,
      `${path}.typography`,
    ),
    button_style: oneOf(
      item.button_style,
      ["solid", "outline", "soft"] as const,
      `${path}.button_style`,
    ),
    corner_radius: oneOf(
      item.corner_radius,
      ["sharp", "subtle", "rounded", "pill"] as const,
      `${path}.corner_radius`,
    ),
    spacing_density: oneOf(
      item.spacing_density,
      ["compact", "comfortable", "spacious"] as const,
      `${path}.spacing_density`,
    ),
    product_card_style: oneOf(
      item.product_card_style,
      ["minimal", "bordered", "elevated"] as const,
      `${path}.product_card_style`,
    ),
    header_style: oneOf(
      item.header_style,
      ["minimal", "centered", "utility"] as const,
      `${path}.header_style`,
    ),
    footer_style: oneOf(
      item.footer_style,
      ["compact", "columns", "editorial"] as const,
      `${path}.footer_style`,
    ),
  };
}

function uniqueUuids(value: unknown, path: string): string[] {
  const result = array(value, path, 12).map((entry, index) =>
    uuid(entry, `${path}.${index}`),
  );
  if (result.length < 1 || new Set(result).size !== result.length) {
    throw new AdminContractError(
      "Resource selections must be nonempty and unique",
      path,
    );
  }
  return result;
}

function baseSection(item: Record<string, unknown>, path: string) {
  const key = string(item.key, `${path}.key`, 1, 64);
  if (!KEY.test(key))
    throw new AdminContractError("Section key is invalid", `${path}.key`);
  return { key, enabled: boolean(item.enabled, `${path}.enabled`) };
}

function parseSection(value: unknown, path: string): HomepageSection {
  const item = record(value, path);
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
    `${path}.type`,
  );
  const base = baseSection(item, path);
  if (type === "hero") {
    exact(
      item,
      [
        "type",
        "key",
        "enabled",
        "title",
        "body",
        "media_asset_id",
        "media_alt_text",
        "decorative",
        "call_to_action_label",
        "call_to_action_link",
      ],
      path,
    );
    const media = nullableUuid(item.media_asset_id, `${path}.media_asset_id`);
    const alt = nullableText(
      item.media_alt_text,
      `${path}.media_alt_text`,
      300,
    );
    const decorative = boolean(item.decorative, `${path}.decorative`);
    if (
      media === null
        ? alt !== null || decorative
        : decorative === (alt !== null)
    ) {
      throw new AdminContractError(
        "Hero media requires alt text or explicit decorative treatment",
        path,
      );
    }
    const label = nullableText(
      item.call_to_action_label,
      `${path}.call_to_action_label`,
      80,
    );
    const link =
      item.call_to_action_link === null
        ? null
        : parseLink(item.call_to_action_link, `${path}.call_to_action_link`);
    if ((label === null) !== (link === null))
      throw new AdminContractError(
        "Hero action label and link must be paired",
        path,
      );
    return {
      ...base,
      type,
      title: trimmed(item.title, `${path}.title`, 160),
      body: nullableText(item.body, `${path}.body`, 500),
      media_asset_id: media,
      media_alt_text: alt,
      decorative,
      call_to_action_label: label,
      call_to_action_link: link,
    };
  }
  if (type === "announcement") {
    exact(item, ["type", "key", "enabled", "text", "link"], path);
    return {
      ...base,
      type,
      text: trimmed(item.text, `${path}.text`, 300),
      link: item.link === null ? null : parseLink(item.link, `${path}.link`),
    };
  }
  if (
    type === "featured_products" ||
    type === "featured_categories" ||
    type === "featured_collections"
  ) {
    const field =
      type === "featured_products"
        ? "product_ids"
        : type === "featured_categories"
          ? "category_ids"
          : "collection_ids";
    exact(item, ["type", "key", "enabled", "title", field], path);
    const common = {
      ...base,
      title: trimmed(item.title, `${path}.title`, 120),
    };
    if (type === "featured_products")
      return {
        ...common,
        type,
        product_ids: uniqueUuids(item[field], `${path}.${field}`),
      };
    if (type === "featured_categories")
      return {
        ...common,
        type,
        category_ids: uniqueUuids(item[field], `${path}.${field}`),
      };
    return {
      ...common,
      type,
      collection_ids: uniqueUuids(item[field], `${path}.${field}`),
    };
  }
  if (type === "image_with_text") {
    exact(
      item,
      [
        "type",
        "key",
        "enabled",
        "title",
        "body",
        "media_asset_id",
        "media_alt_text",
        "image_position",
        "link_label",
        "link",
      ],
      path,
    );
    const label = nullableText(item.link_label, `${path}.link_label`, 80);
    const link =
      item.link === null ? null : parseLink(item.link, `${path}.link`);
    if ((label === null) !== (link === null))
      throw new AdminContractError(
        "Image link label and target must be paired",
        path,
      );
    return {
      ...base,
      type,
      title: trimmed(item.title, `${path}.title`, 160),
      body: trimmed(item.body, `${path}.body`, 1000),
      media_asset_id: uuid(item.media_asset_id, `${path}.media_asset_id`),
      media_alt_text: trimmed(
        item.media_alt_text,
        `${path}.media_alt_text`,
        300,
      ),
      image_position: oneOf(
        item.image_position,
        ["start", "end"] as const,
        `${path}.image_position`,
      ),
      link_label: label,
      link,
    };
  }
  if (type === "trust_features") {
    exact(item, ["type", "key", "enabled", "title", "features"], path);
    const features = array(item.features, `${path}.features`, 6).map(
      (feature, index): TrustFeature => {
        const value = record(feature, `${path}.features.${index}`);
        exact(value, ["icon", "title", "body"], `${path}.features.${index}`);
        return {
          icon: oneOf(
            value.icon,
            [
              "delivery",
              "quality",
              "returns",
              "secure",
              "support",
              "warranty",
            ] as const,
            `${path}.features.${index}.icon`,
          ),
          title: trimmed(value.title, `${path}.features.${index}.title`, 80),
          body: trimmed(value.body, `${path}.features.${index}.body`, 200),
        };
      },
    );
    if (!features.length)
      throw new AdminContractError(
        "Trust features require at least one item",
        `${path}.features`,
      );
    return {
      ...base,
      type,
      title: nullableText(item.title, `${path}.title`, 120),
      features,
    };
  }
  exact(item, ["type", "key", "enabled", "title", "body"], path);
  return {
    ...base,
    type,
    title: trimmed(item.title, `${path}.title`, 120),
    body: nullableText(item.body, `${path}.body`, 300),
  };
}

export function parseHomepage(
  value: unknown,
  path = "homepage",
): HomepageConfiguration {
  const item = record(value, path);
  exact(item, ["sections"], path);
  const sections = array(item.sections, `${path}.sections`, 30).map(
    (entry, index) => parseSection(entry, `${path}.sections.${index}`),
  );
  if (
    new Set(sections.map((section) => section.key)).size !== sections.length
  ) {
    throw new AdminContractError(
      "Section keys must be unique",
      `${path}.sections`,
    );
  }
  return { sections };
}

export function parseDraftDocument(
  value: unknown,
  path = "document",
): StorefrontDraftDocument {
  const item = record(value, path);
  exact(item, ["branding", "theme", "navigation", "homepage"], path);
  return {
    branding: parseBranding(item.branding, `${path}.branding`),
    theme: parseTheme(item.theme, `${path}.theme`),
    navigation: parseNavigation(item.navigation, `${path}.navigation`),
    homepage: parseHomepage(item.homepage, `${path}.homepage`),
  };
}

export function parseDocumentResponse(
  value: unknown,
): StorefrontDocumentResponse {
  const item = record(value, "response");
  exact(item, ["version", "published_at", "document"], "response");
  const published = item.published_at;
  if (
    published !== null &&
    (typeof published !== "string" || Number.isNaN(Date.parse(published)))
  ) {
    throw new AdminContractError(
      "Published time is invalid",
      "response.published_at",
    );
  }
  return {
    version: integer(item.version, "response.version"),
    published_at: published as string | null,
    document: parseDraftDocument(item.document),
  };
}

function parseNamedResource(value: unknown, path: string): AdminNamedResource {
  const item = record(value, path);
  exact(item, ["id", "name", "slug"], path);
  return {
    id: uuid(item.id, `${path}.id`),
    name: trimmed(item.name, `${path}.name`, 250),
    slug: string(item.slug, `${path}.slug`, 1, 160),
  };
}

function parseMedia(value: unknown, path: string): AdminMediaResource {
  const item = record(value, path);
  exact(item, ["id", "mime_type", "width", "height", "created_at"], path);
  const created = string(item.created_at, `${path}.created_at`, 1, 64);
  if (Number.isNaN(Date.parse(created)))
    throw new AdminContractError("Media time is invalid", `${path}.created_at`);
  const width = integer(item.width, `${path}.width`, 1);
  const height = integer(item.height, `${path}.height`, 1);
  if (width > 4096 || height > 4096)
    throw new AdminContractError(
      "Media dimensions exceed the supported bounds",
      path,
    );
  return {
    id: uuid(item.id, `${path}.id`),
    mime_type: oneOf(
      item.mime_type,
      ["image/jpeg", "image/png", "image/webp"] as const,
      `${path}.mime_type`,
    ),
    width,
    height,
    created_at: created,
  };
}

export function parseEditorContext(value: unknown): StorefrontEditorContext {
  const item = record(value, "response");
  exact(
    item,
    ["store_name", "authorization_scope", "role", "can_manage"],
    "response",
  );
  const role =
    item.role === null
      ? null
      : oneOf(
          item.role,
          [
            "store_owner",
            "store_admin",
            "product_manager",
            "order_manager",
            "inventory_manager",
            "viewer",
          ] as const,
          "response.role",
        );
  return {
    store_name: trimmed(item.store_name, "response.store_name", 250),
    authorization_scope: oneOf(
      item.authorization_scope,
      ["platform", "store"] as const,
      "response.authorization_scope",
    ),
    role,
    can_manage: boolean(item.can_manage, "response.can_manage"),
    media: [],
    products: [],
    categories: [],
    collections: [],
  };
}

export function parseResourcePage(value: unknown) {
  const item = record(value, "response");
  exact(
    item,
    ["resource_type", "items", "selected", "next_cursor"],
    "response",
  );
  const resourceType = oneOf(
    item.resource_type,
    ["media", "product", "category", "collection"] as const,
    "response.resource_type",
  );
  const parser = resourceType === "media" ? parseMedia : parseNamedResource;
  const items = array(item.items, "response.items", 50).map((entry, index) =>
    parser(entry, `response.items.${index}`),
  );
  const selected = array(item.selected, "response.selected", 30).map(
    (entry, index) => parser(entry, `response.selected.${index}`),
  );
  const next = item.next_cursor;
  if (
    next !== null &&
    (typeof next !== "string" || !/^[A-Za-z0-9_-]{1,512}$/.test(next))
  )
    throw new AdminContractError(
      "Pagination cursor is invalid",
      "response.next_cursor",
    );
  return {
    resource_type: resourceType,
    items,
    selected,
    next_cursor: next,
  } as import("@/admin/types").AdminResourcePage;
}

export function parseAuthorizedStorePage(
  value: unknown,
): import("@/admin/types").AuthorizedStorePage {
  const item = record(value, "response");
  exact(item, ["items", "next_cursor"], "response");
  const items = array(item.items, "response.items", 50).map((entry, index) => {
    const store = record(entry, `response.items.${index}`);
    exact(
      store,
      ["id", "name", "slug", "authorization_scope", "role"],
      `response.items.${index}`,
    );
    return {
      id: uuid(store.id, `response.items.${index}.id`),
      name: trimmed(store.name, `response.items.${index}.name`, 200),
      slug: string(store.slug, `response.items.${index}.slug`, 1, 100),
      authorization_scope: oneOf(
        store.authorization_scope,
        ["platform", "store"] as const,
        `response.items.${index}.authorization_scope`,
      ),
      role:
        store.role === null
          ? null
          : oneOf(
              store.role,
              [
                "store_owner",
                "store_admin",
                "product_manager",
                "order_manager",
                "inventory_manager",
                "viewer",
              ] as const,
              `response.items.${index}.role`,
            ),
    };
  });
  const next = item.next_cursor;
  if (
    next !== null &&
    (typeof next !== "string" || !/^[A-Za-z0-9_-]{1,512}$/.test(next))
  )
    throw new AdminContractError(
      "Pagination cursor is invalid",
      "response.next_cursor",
    );
  return { items, next_cursor: next };
}

export function parseSectionDraftResponse<T>(
  value: unknown,
  field: "branding" | "theme" | "navigation" | "homepage",
  parser: (value: unknown, path?: string) => T,
): { version: number; value: T } {
  const item = record(value, "response");
  exact(item, ["version", field], "response");
  return {
    version: integer(item.version, "response.version"),
    value: parser(item[field], `response.${field}`),
  };
}
