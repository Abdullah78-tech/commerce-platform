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
  presentation: PublicStorefrontPresentation | null;
}

export interface PublicBrandAsset {
  url: string;
  mime_type: "image/jpeg" | "image/png" | "image/webp";
  width: number;
  height: number;
}

export interface PublicSocialLink {
  platform:
    | "facebook"
    | "instagram"
    | "linkedin"
    | "pinterest"
    | "tiktok"
    | "x"
    | "youtube";
  url: string;
}

export interface PublicBranding {
  display_name: string;
  tagline: string | null;
  announcement_text: string | null;
  announcement_enabled: boolean;
  logo: PublicBrandAsset | null;
  favicon: PublicBrandAsset | null;
  social_image: PublicBrandAsset | null;
  support_email: string | null;
  support_phone: string | null;
  social_links: PublicSocialLink[];
}

export interface PublicTheme {
  preset: "electronics" | "beauty" | "furniture" | "custom";
  palette: {
    background: string;
    surface: string;
    text: string;
    muted_text: string;
    primary: string;
    primary_text: string;
    border: string;
  };
  typography: "modern" | "editorial" | "geometric";
  button_style: "solid" | "outline" | "soft";
  corner_radius: "sharp" | "subtle" | "rounded" | "pill";
  spacing_density: "compact" | "comfortable" | "spacious";
  product_card_style: "minimal" | "bordered" | "elevated";
  header_style: "minimal" | "centered" | "utility";
  footer_style: "compact" | "columns" | "editorial";
}

export interface PublicNavigationItem {
  label: string;
  href: string;
  external: boolean;
  children: PublicNavigationItem[];
}

export interface PublicNavigation {
  header: PublicNavigationItem[];
  footer: PublicNavigationItem[];
}

interface PublicHomepageSectionBase {
  key: string;
}

export type PublicHomepageSection = PublicHomepageSectionBase & {
  type:
    | "hero"
    | "announcement"
    | "featured_products"
    | "featured_categories"
    | "featured_collections"
    | "image_with_text"
    | "trust_features"
    | "newsletter";
  content: Record<string, unknown>;
};

export interface PublicConfiguredMedia {
  media: PublicBrandAsset;
  media_alt_text: string;
}

export interface PublicHeroMediaAccessibility {
  media: PublicBrandAsset | null;
  media_alt_text: string | null;
  decorative: boolean;
}

export interface PublicStorefrontPresentation {
  branding: PublicBranding;
  theme: PublicTheme;
  navigation: PublicNavigation;
  homepage: PublicHomepageSection[];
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
