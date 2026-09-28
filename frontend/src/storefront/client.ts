import "server-only";

import {
  parseCategoryDetail,
  parseCategoryPage,
  parseCollectionDetail,
  parseCollectionPage,
  parseConfiguration,
  parseProductDetail,
  parseProductPage,
  parseVariant,
} from "@/storefront/contracts";
import {
  StorefrontConfigurationError,
  StorefrontNotFoundError,
  StorefrontServiceError,
} from "@/storefront/errors";
import { getFixtureClient } from "@/storefront/fixtures";
import { productQueryParameters } from "@/storefront/query";
import type {
  ProductQuery,
  PublicCategoryDetail,
  PublicCategoryPage,
  PublicCollectionDetail,
  PublicCollectionPage,
  PublicProductDetail,
  PublicProductPage,
  PublicVariant,
  StorefrontClient,
  StorefrontConfiguration,
} from "@/storefront/types";

type Parser<T> = (value: unknown) => T;
type CacheEntry = { etag: string; value: unknown };

const responseCache = new Map<string, CacheEntry>();
const CACHE_LIMIT = 200;
const UUID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const SLUG = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

export function normalizeRequestHostname(value: string | null): string {
  if (!value || value.length > 260 || /[\s,@/\\?#]/.test(value)) {
    throw new StorefrontNotFoundError();
  }
  try {
    const url = new URL(`http://${value}`);
    if (!url.hostname || url.username || url.password || url.pathname !== "/") {
      throw new StorefrontNotFoundError();
    }
    return url.port
      ? `${url.hostname.toLowerCase()}:${url.port}`
      : url.hostname.toLowerCase();
  } catch {
    throw new StorefrontNotFoundError();
  }
}

function apiBaseUrl(): string {
  const configured = process.env.API_BASE_URL;
  if (!configured && process.env.NODE_ENV === "production") {
    throw new StorefrontConfigurationError();
  }
  try {
    const url = new URL(configured ?? "http://127.0.0.1:8000");
    if (
      !/^https?:$/.test(url.protocol) ||
      url.username ||
      url.password ||
      url.search ||
      url.hash
    ) {
      throw new StorefrontConfigurationError();
    }
    return url.href.replace(/\/$/, "");
  } catch {
    throw new StorefrontConfigurationError();
  }
}

function validateSlug(value: string): string {
  if (!SLUG.test(value) || value.length > 160)
    throw new StorefrontNotFoundError();
  return value;
}

function remember(key: string, value: CacheEntry): void {
  if (responseCache.size >= CACHE_LIMIT) {
    const first = responseCache.keys().next().value as string | undefined;
    if (first) responseCache.delete(first);
  }
  responseCache.set(key, value);
}

export class HttpStorefrontClient implements StorefrontClient {
  constructor(
    private readonly hostname: string,
    private readonly request: typeof fetch = fetch,
    private readonly baseUrl = apiBaseUrl(),
  ) {}

  private async get<T>(path: string, parser: Parser<T>): Promise<T> {
    const key = `${this.baseUrl}\0${this.hostname}\0${path}`;
    const cached = responseCache.get(key);
    let response: Response;
    try {
      response = await this.request(
        `${this.baseUrl}/api/v1/storefront${path}`,
        {
          cache: "no-store",
          headers: {
            Accept: "application/json",
            Host: this.hostname,
            ...(cached ? { "If-None-Match": cached.etag } : {}),
          },
        },
      );
    } catch {
      throw new StorefrontServiceError();
    }
    if (response.status === 304 && cached) return cached.value as T;
    if (response.status === 404) throw new StorefrontNotFoundError();
    if (!response.ok) throw new StorefrontServiceError();
    let value: T;
    try {
      value = parser(await response.json());
    } catch (error) {
      if (error instanceof StorefrontConfigurationError) throw error;
      throw new StorefrontServiceError();
    }
    const etag = response.headers.get("etag");
    if (etag && etag.length <= 128) remember(key, { etag, value });
    return value;
  }

  configuration(): Promise<StorefrontConfiguration> {
    return this.get("", parseConfiguration);
  }
  categories(): Promise<PublicCategoryPage> {
    return this.get("/categories?limit=50", parseCategoryPage);
  }
  category(slug: string): Promise<PublicCategoryDetail> {
    return this.get(
      `/categories/${encodeURIComponent(validateSlug(slug))}`,
      parseCategoryDetail,
    );
  }
  collections(): Promise<PublicCollectionPage> {
    return this.get("/collections?limit=50", parseCollectionPage);
  }
  collection(slug: string): Promise<PublicCollectionDetail> {
    return this.get(
      `/collections/${encodeURIComponent(validateSlug(slug))}`,
      parseCollectionDetail,
    );
  }
  products(query: ProductQuery = {}): Promise<PublicProductPage> {
    const parameters = productQueryParameters(query);
    const suffix = parameters.size ? `?${parameters.toString()}` : "";
    return this.get(`/products${suffix}`, parseProductPage);
  }
  product(slug: string): Promise<PublicProductDetail> {
    return this.get(
      `/products/${encodeURIComponent(validateSlug(slug))}`,
      parseProductDetail,
    );
  }
  variant(productSlug: string, variantId: string): Promise<PublicVariant> {
    if (!UUID.test(variantId)) throw new StorefrontNotFoundError();
    return this.get(
      `/products/${encodeURIComponent(validateSlug(productSlug))}/variants/${variantId}`,
      parseVariant,
    );
  }
}

export function getStorefrontClient(hostname: string): StorefrontClient {
  const normalized = normalizeRequestHostname(hostname);
  const fixture = getFixtureClient(normalized);
  return fixture ?? new HttpStorefrontClient(normalized);
}

export async function fetchStorefrontMedia(
  hostname: string,
  assetId: string,
  ifNoneMatch: string | null,
  method: "GET" | "HEAD",
): Promise<Response> {
  if (!UUID.test(assetId)) throw new StorefrontNotFoundError();
  const normalized = normalizeRequestHostname(hostname);
  try {
    return await fetch(`${apiBaseUrl()}/api/v1/storefront/media/${assetId}`, {
      method,
      cache: "no-store",
      headers: {
        Host: normalized,
        ...(ifNoneMatch && ifNoneMatch.length <= 128
          ? { "If-None-Match": ifNoneMatch }
          : {}),
      },
    });
  } catch {
    throw new StorefrontServiceError();
  }
}

export function resetStorefrontResponseCache(): void {
  responseCache.clear();
}
