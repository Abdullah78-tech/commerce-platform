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
): T[] {
  if (!Array.isArray(value) || value.length > 100) {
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

export function parseConfiguration(value: unknown): StorefrontConfiguration {
  const item = object(
    value,
    ["name", "slug", "canonical_hostname", "currency"],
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
