import {
  parseBranding,
  parseDocumentResponse,
  parseEditorContext,
  parseHomepage,
  parseAuthorizedStorePage,
  parseNavigation,
  parseResourcePage,
  parseSectionDraftResponse,
  parseTheme,
} from "@/admin/contracts";
import type {
  AdminStorefrontClient,
  AdminMediaResource,
  AdminNamedResource,
  AdminResourcePage,
  AdminResourceType,
  BrandingConfiguration,
  HomepageConfiguration,
  NavigationConfiguration,
  StorefrontDocumentResponse,
  StorefrontDraftBundle,
  ThemeConfiguration,
  AuthorizedStorePage,
} from "@/admin/types";
import { parsePresentation } from "@/storefront/contracts";
import type { PublicStorefrontPresentation } from "@/storefront/types";

const UUID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function csrfToken(): string {
  if (typeof document === "undefined")
    throw new AdminApiError(
      "authentication",
      "Your administrator session has expired.",
      401,
    );
  const values = document.cookie
    .split(";")
    .map((part) => part.trim())
    .filter((part) => part.startsWith("commerce_admin_csrf="))
    .map((part) => part.slice("commerce_admin_csrf=".length));
  if (values.length !== 1 || !/^[A-Za-z0-9_-]{32,128}$/.test(values[0] ?? ""))
    throw new AdminApiError(
      "authentication",
      "Your administrator session has expired.",
      401,
    );
  return values[0]!;
}

export type AdminErrorKind =
  | "authentication"
  | "forbidden"
  | "not_found"
  | "stale"
  | "validation"
  | "network"
  | "service";

export class AdminApiError extends Error {
  constructor(
    readonly kind: AdminErrorKind,
    message: string,
    readonly status = 0,
  ) {
    super(message);
    this.name = "AdminApiError";
  }
}

export async function listAuthorizedStores(
  options: { search?: string; cursor?: string } = {},
  request: typeof fetch = (...args) => fetch(...args),
): Promise<AuthorizedStorePage> {
  const query = new URLSearchParams({ limit: "24" });
  const search = options.search?.trim();
  if (search) query.set("search", search);
  if (options.cursor) query.set("cursor", options.cursor);
  let response: Response;
  try {
    response = await request(`/api/admin/stores?${query}`, {
      cache: "no-store",
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
  } catch {
    throw new AdminApiError("network", "Unable to load authorized stores.");
  }
  const payload = await responsePayload(response);
  if (!response.ok) throw safeError(response, payload);
  return parseAuthorizedStorePage(payload);
}

function safeError(response: Response, payload: unknown): AdminApiError {
  const detail =
    payload && typeof payload === "object" && !Array.isArray(payload)
      ? (payload as Record<string, unknown>).detail
      : null;
  const structured =
    detail && typeof detail === "object" && !Array.isArray(detail)
      ? (detail as Record<string, unknown>)
      : null;
  const code = typeof structured?.code === "string" ? structured.code : null;
  const safeMessage =
    typeof structured?.message === "string" && structured.message.length <= 500
      ? structured.message
      : null;
  if (response.status === 401)
    return new AdminApiError(
      "authentication",
      "Your administrator session has expired.",
      401,
    );
  if (response.status === 403)
    return new AdminApiError(
      "forbidden",
      "You do not have permission to perform this action.",
      403,
    );
  if (response.status === 404)
    return new AdminApiError(
      "not_found",
      "The requested store or storefront resource is unavailable.",
      404,
    );
  if (response.status === 409 || code === "stale_version") {
    return new AdminApiError(
      "stale",
      "Another administrator changed this storefront. Review the latest draft before saving.",
      409,
    );
  }
  if (response.status === 422) {
    return new AdminApiError(
      "validation",
      safeMessage ?? "The draft did not pass storefront validation.",
      422,
    );
  }
  return new AdminApiError(
    "service",
    "The storefront administration service is unavailable.",
    response.status,
  );
}

async function responsePayload(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

export class HttpAdminStorefrontClient implements AdminStorefrontClient {
  private readonly root: string;

  constructor(
    readonly storeId: string,
    private readonly request: typeof fetch = (...args) => fetch(...args),
  ) {
    if (!UUID.test(storeId))
      throw new AdminApiError(
        "not_found",
        "The selected store is invalid.",
        404,
      );
    this.root = `/api/admin/stores/${storeId.toLowerCase()}/storefront`;
  }

  private async call(path: string, init: RequestInit = {}): Promise<unknown> {
    let response: Response;
    try {
      response = await this.request(`${this.root}${path}`, {
        ...init,
        cache: "no-store",
        credentials: "same-origin",
        headers: {
          Accept: "application/json",
          ...(init.body ? { "Content-Type": "application/json" } : {}),
          ...(!["GET", "HEAD"].includes(init.method ?? "GET")
            ? { "X-CSRF-Token": csrfToken() }
            : {}),
          ...init.headers,
        },
      });
    } catch {
      throw new AdminApiError(
        "network",
        "Unable to reach the storefront administration service.",
      );
    }
    const payload = await responsePayload(response);
    if (!response.ok) throw safeError(response, payload);
    return payload;
  }

  private async optionalCall(path: string): Promise<unknown | null> {
    try {
      return await this.call(path);
    } catch (error) {
      if (error instanceof AdminApiError && error.kind === "not_found")
        return null;
      throw error;
    }
  }

  async load(): Promise<StorefrontDraftBundle> {
    const [
      contextRaw,
      brandingRaw,
      themeRaw,
      navigationRaw,
      homepageRaw,
      publishedRaw,
    ] = await Promise.all([
      this.call("/editor-context"),
      this.call("/branding/draft"),
      this.call("/theme/draft"),
      this.call("/navigation/draft"),
      this.call("/homepage/draft"),
      this.optionalCall("/published"),
    ]);
    const branding = parseSectionDraftResponse(
      brandingRaw,
      "branding",
      parseBranding,
    );
    const theme = parseSectionDraftResponse(themeRaw, "theme", parseTheme);
    const navigation = parseSectionDraftResponse(
      navigationRaw,
      "navigation",
      parseNavigation,
    );
    const homepage = parseSectionDraftResponse(
      homepageRaw,
      "homepage",
      parseHomepage,
    );
    const versions = [
      branding.version,
      theme.version,
      navigation.version,
      homepage.version,
    ];
    if (new Set(versions).size !== 1) {
      throw new AdminApiError(
        "stale",
        "The draft changed while it was loading. Reload to continue.",
        409,
      );
    }
    const published: StorefrontDocumentResponse | null = publishedRaw
      ? parseDocumentResponse(publishedRaw)
      : null;
    const context = parseEditorContext(contextRaw);
    const ids = {
      media: new Set<string>(),
      product: new Set<string>(),
      category: new Set<string>(),
      collection: new Set<string>(),
    };
    for (const id of [
      branding.value.logo_asset_id,
      branding.value.favicon_asset_id,
      branding.value.social_image_asset_id,
    ])
      if (id) ids.media.add(id);
    const collectLink = (
      link: import("@/admin/types").StorefrontLink | null,
    ) => {
      if (
        link?.kind === "internal" &&
        link.target_id &&
        ["product", "category", "collection"].includes(link.destination)
      )
        ids[link.destination as "product" | "category" | "collection"].add(
          link.target_id,
        );
    };
    for (const item of [
      ...navigation.value.header,
      ...navigation.value.footer,
    ]) {
      collectLink(item.link);
      for (const child of item.children) collectLink(child.link);
    }
    for (const section of homepage.value.sections) {
      if (section.type === "hero") {
        if (section.media_asset_id) ids.media.add(section.media_asset_id);
        collectLink(section.call_to_action_link);
      } else if (section.type === "image_with_text") {
        ids.media.add(section.media_asset_id);
        collectLink(section.link);
      } else if (section.type === "announcement") collectLink(section.link);
      else if (section.type === "featured_products")
        section.product_ids.forEach((id) => ids.product.add(id));
      else if (section.type === "featured_categories")
        section.category_ids.forEach((id) => ids.category.add(id));
      else if (section.type === "featured_collections")
        section.collection_ids.forEach((id) => ids.collection.add(id));
    }
    const selected = async (type: AdminResourceType, values: Set<string>) => {
      const all = [...values];
      const pages = await Promise.all(
        Array.from({ length: Math.ceil(all.length / 30) }, (_, index) =>
          this.listResources(type, {
            selected: all.slice(index * 30, index * 30 + 30),
          }),
        ),
      );
      return pages.reduce<(AdminMediaResource | AdminNamedResource)[]>(
        (result, page) => [...result, ...page.selected],
        [],
      );
    };
    const [media, products, categories, collections] = await Promise.all([
      selected("media", ids.media),
      selected("product", ids.product),
      selected("category", ids.category),
      selected("collection", ids.collection),
    ]);
    return {
      context: {
        ...context,
        media: media as typeof context.media,
        products: products as typeof context.products,
        categories: categories as typeof context.categories,
        collections: collections as typeof context.collections,
      },
      version: branding.version,
      published_at: published?.published_at ?? null,
      published,
      document: {
        branding: branding.value,
        theme: theme.value,
        navigation: navigation.value,
        homepage: homepage.value,
      },
    };
  }

  private async save<T>(
    path: string,
    field: string,
    version: number,
    value: T,
    parser: (value: unknown, path?: string) => T,
  ): Promise<number> {
    const payload = await this.call(path, {
      method: "PUT",
      body: JSON.stringify({ expected_version: version, [field]: value }),
    });
    try {
      return parseSectionDraftResponse(
        payload,
        field as "branding" | "theme" | "navigation" | "homepage",
        parser,
      ).version;
    } catch {
      throw new AdminApiError(
        "service",
        "The server returned an invalid draft response.",
      );
    }
  }

  saveBranding(version: number, value: BrandingConfiguration) {
    return this.save(
      "/branding/draft",
      "branding",
      version,
      value,
      parseBranding,
    );
  }
  saveTheme(version: number, value: ThemeConfiguration) {
    return this.save("/theme/draft", "theme", version, value, parseTheme);
  }
  saveNavigation(version: number, value: NavigationConfiguration) {
    return this.save(
      "/navigation/draft",
      "navigation",
      version,
      value,
      parseNavigation,
    );
  }
  saveHomepage(version: number, value: HomepageConfiguration) {
    return this.save(
      "/homepage/draft",
      "homepage",
      version,
      value,
      parseHomepage,
    );
  }
  async publish(version: number): Promise<StorefrontDocumentResponse> {
    return parseDocumentResponse(
      await this.call("/publish", {
        method: "POST",
        body: JSON.stringify({ expected_version: version }),
      }),
    );
  }
  async preview(version: number): Promise<PublicStorefrontPresentation> {
    return parsePresentation(
      await this.call(`/preview?expected_version=${version}`),
    );
  }
  async listResources(
    resourceType: AdminResourceType,
    options: { search?: string; cursor?: string; selected?: string[] } = {},
  ): Promise<AdminResourcePage> {
    const query = new URLSearchParams({
      resource_type: resourceType,
      limit: "24",
    });
    const search = options.search?.trim();
    if (search) query.set("search", search);
    if (options.cursor) query.set("cursor", options.cursor);
    for (const id of options.selected ?? []) query.append("selected", id);
    return parseResourcePage(await this.call(`/resources?${query}`));
  }
  async logout(): Promise<void> {
    let response: Response;
    try {
      response = await this.request("/api/admin/auth/logout", {
        method: "POST",
        cache: "no-store",
        credentials: "same-origin",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken(),
        },
        body: "{}",
      });
    } catch {
      throw new AdminApiError("network", "Unable to sign out.");
    }
    const payload = await responsePayload(response);
    if (!response.ok) throw safeError(response, payload);
    if (
      !payload ||
      typeof payload !== "object" ||
      (payload as Record<string, unknown>).status !== "logged_out"
    )
      throw new AdminApiError("service", "Sign out did not complete.");
  }
  mediaUrl(assetId: string): string {
    if (!UUID.test(assetId)) return "";
    return `/api/admin/stores/${this.storeId.toLowerCase()}/media/${assetId.toLowerCase()}/content`;
  }
}
