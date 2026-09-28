import { majorToMinor } from "@/storefront/format";
import type { ProductQuery, ProductSort } from "@/storefront/types";

export type SearchParameters = Record<string, string | string[] | undefined>;

const SLUG = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const ATTRIBUTE = /^[a-z0-9]+(?:-[a-z0-9]+)*:[^:\s][^:]{0,198}$/;
const SORTS = new Set<ProductSort>([
  "newest",
  "name",
  "price_asc",
  "price_desc",
]);

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

function bounded(
  value: string | undefined,
  maximum: number,
): string | undefined {
  const trimmed = value?.trim();
  return trimmed && trimmed.length <= maximum ? trimmed : undefined;
}

function slug(value: string | undefined): string | undefined {
  const candidate = bounded(value, 160);
  return candidate && SLUG.test(candidate) ? candidate : undefined;
}

export function parseProductQuery(
  parameters: SearchParameters,
  minorUnitCount: number,
  overrides: Pick<ProductQuery, "category" | "collection"> = {},
): ProductQuery {
  const rawSort = first(parameters.sort);
  const sort =
    rawSort && SORTS.has(rawSort as ProductSort)
      ? (rawSort as ProductSort)
      : "newest";
  const rawAttributes = parameters.attribute;
  const attributes = (
    Array.isArray(rawAttributes)
      ? rawAttributes
      : rawAttributes
        ? [rawAttributes]
        : []
  )
    .filter((value) => value.length <= 200 && ATTRIBUTE.test(value))
    .slice(0, 10);
  const cursor = bounded(first(parameters.cursor), 512);
  return {
    limit: 12,
    sort,
    search: bounded(first(parameters.q), 100),
    category: overrides.category ?? slug(first(parameters.category)),
    collection: overrides.collection ?? slug(first(parameters.collection)),
    minimumPrice: majorToMinor(first(parameters.min), minorUnitCount),
    maximumPrice: majorToMinor(first(parameters.max), minorUnitCount),
    availableOnly: first(parameters.available) === "true",
    attributes,
    ...(cursor ? { cursor } : {}),
  };
}

export function productQueryParameters(query: ProductQuery): URLSearchParams {
  const parameters = new URLSearchParams();
  if (query.cursor) parameters.set("cursor", query.cursor);
  if (query.limit)
    parameters.set("limit", String(Math.min(50, Math.max(1, query.limit))));
  if (query.sort) parameters.set("sort", query.sort);
  if (query.search) parameters.set("search", query.search.slice(0, 100));
  if (query.category) parameters.set("category", query.category);
  if (query.collection) parameters.set("collection", query.collection);
  if (query.minimumPrice !== undefined)
    parameters.set("minimum_price", String(query.minimumPrice));
  if (query.maximumPrice !== undefined)
    parameters.set("maximum_price", String(query.maximumPrice));
  if (query.availableOnly) parameters.set("available_only", "true");
  for (const attribute of (query.attributes ?? []).slice(0, 10))
    parameters.append("attribute", attribute.slice(0, 200));
  return parameters;
}

export function paginationHref(
  pathname: string,
  current: SearchParameters,
  cursor: string,
): string {
  const parameters = new URLSearchParams();
  for (const [key, value] of Object.entries(current)) {
    for (const item of Array.isArray(value) ? value : value ? [value] : []) {
      if (key !== "cursor" && item.length <= 512) parameters.append(key, item);
    }
  }
  parameters.set("cursor", cursor);
  return `${pathname}?${parameters.toString()}`;
}
