export type Availability = "in_stock" | "backorder" | "out_of_stock";
export type ProductSort = "newest" | "name" | "price_asc" | "price_desc";

export interface PublicCurrency {
  code: string;
  minor_unit_count: number;
}

export interface StorefrontConfiguration {
  name: string;
  slug: string;
  canonical_hostname: string;
  currency: PublicCurrency;
}

export interface PublicCategory {
  name: string;
  slug: string;
  parent_slug: string | null;
}

export interface PublicCategoryPage {
  items: PublicCategory[];
  next_cursor: string | null;
}

export interface PublicCategoryDetail extends PublicCategory {
  product_count: number;
}

export interface PublicCollection {
  name: string;
  slug: string;
  description: string | null;
}

export interface PublicCollectionPage {
  items: PublicCollection[];
  next_cursor: string | null;
}

export interface PublicCollectionDetail extends PublicCollection {
  product_count: number;
}

export interface PublicMedia {
  url: string;
  alt_text: string;
  width: number;
  height: number;
  mime_type: string;
  is_primary: boolean;
}

export interface PublicPrice {
  amount_minor: number;
  currency_code: string;
  minor_unit_count: number;
}

export interface PublicProductSummary {
  name: string;
  slug: string;
  short_description: string | null;
  price: PublicPrice;
  primary_image: PublicMedia;
  availability: Availability;
}

export interface PublicProductPage {
  items: PublicProductSummary[];
  next_cursor: string | null;
}

export interface PublicOptionSelection {
  option_code: string;
  option_name: string;
  value_code: string;
  value_name: string;
}

export interface PublicVariant {
  id: string;
  selections: PublicOptionSelection[];
  price: PublicPrice;
  selling_unit_code: string;
  minimum_quantity: string;
  quantity_step: string;
  quantity_scale: number;
  availability: Availability;
  gallery: PublicMedia[];
}

export interface PublicAttributeValue {
  value: string | number | boolean;
  choice_code: string | null;
  choice_label: string | null;
}

export interface PublicAttribute {
  code: string;
  name: string;
  data_type: string;
  unit_code: string | null;
  display_group: string;
  filterable: boolean;
  values: PublicAttributeValue[];
}

export type PublicDescriptionMark =
  | { type: "bold" }
  | { type: "italic" }
  | { type: "underline" }
  | { type: "link"; attrs: { href: string } };

export type PublicDescriptionInline =
  | {
      type: "text";
      text: string;
      marks?: PublicDescriptionMark[];
    }
  | { type: "hard_break" };

export type PublicDescriptionParagraph = {
  type: "paragraph";
  content: PublicDescriptionInline[];
};

export type PublicDescriptionHeading = {
  type: "heading";
  attrs: { level: 2 | 3 | 4 };
  content: PublicDescriptionInline[];
};

export type PublicDescriptionListItem = {
  type: "list_item";
  content: (
    | PublicDescriptionParagraph
    | PublicDescriptionBulletList
    | PublicDescriptionOrderedList
  )[];
};

export type PublicDescriptionBulletList = {
  type: "bullet_list";
  content: PublicDescriptionListItem[];
};

export type PublicDescriptionOrderedList = {
  type: "ordered_list";
  content: PublicDescriptionListItem[];
};

export type PublicDescriptionBlock =
  | PublicDescriptionParagraph
  | PublicDescriptionHeading
  | PublicDescriptionBulletList
  | PublicDescriptionOrderedList;

export type PublicDescriptionNode =
  PublicDescriptionInline | PublicDescriptionBlock | PublicDescriptionListItem;

export interface PublicDescriptionDocument {
  type: "doc";
  content: PublicDescriptionBlock[];
}

export interface PublicDescription {
  document: PublicDescriptionDocument;
  plain_text: string;
}

export interface PublicProductDetail {
  name: string;
  slug: string;
  short_description: string | null;
  description: PublicDescription;
  categories: PublicCategory[];
  collections: PublicCollection[];
  attributes: PublicAttribute[];
  variants: PublicVariant[];
  price: PublicPrice;
  primary_image: PublicMedia;
  gallery: PublicMedia[];
  availability: Availability;
  related_products: PublicProductSummary[];
}

export interface ProductQuery {
  cursor?: string;
  limit?: number;
  sort?: ProductSort;
  search?: string;
  category?: string;
  collection?: string;
  minimumPrice?: number;
  maximumPrice?: number;
  availableOnly?: boolean;
  attributes?: string[];
}

export interface StorefrontClient {
  configuration(): Promise<StorefrontConfiguration>;
  categories(): Promise<PublicCategoryPage>;
  category(slug: string): Promise<PublicCategoryDetail>;
  collections(): Promise<PublicCollectionPage>;
  collection(slug: string): Promise<PublicCollectionDetail>;
  products(query?: ProductQuery): Promise<PublicProductPage>;
  product(slug: string): Promise<PublicProductDetail>;
  variant(productSlug: string, variantId: string): Promise<PublicVariant>;
}
