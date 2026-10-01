import type { PublicStorefrontPresentation } from "@/storefront/types";

export type ThemePreset = "electronics" | "beauty" | "furniture" | "custom";
export type InternalDestination =
  "home" | "products" | "product" | "category" | "collection" | "search";

export interface AdminMediaResource {
  id: string;
  mime_type: "image/jpeg" | "image/png" | "image/webp";
  width: number;
  height: number;
  created_at: string;
}

export interface AdminNamedResource {
  id: string;
  name: string;
  slug: string;
}

export interface StorefrontEditorContext {
  store_name: string;
  authorization_scope: "platform" | "store";
  role:
    | "store_owner"
    | "store_admin"
    | "product_manager"
    | "order_manager"
    | "inventory_manager"
    | "viewer"
    | null;
  can_manage: boolean;
  // Referenced resources only; browse/search results are loaded in bounded pages.
  media: AdminMediaResource[];
  products: AdminNamedResource[];
  categories: AdminNamedResource[];
  collections: AdminNamedResource[];
}

export type AdminResourceType = "media" | "product" | "category" | "collection";
export type AdminResourcePage =
  | {
      resource_type: "media";
      items: AdminMediaResource[];
      selected: AdminMediaResource[];
      next_cursor: string | null;
    }
  | {
      resource_type: "product" | "category" | "collection";
      items: AdminNamedResource[];
      selected: AdminNamedResource[];
      next_cursor: string | null;
    };

export interface AuthorizedStore {
  id: string;
  name: string;
  slug: string;
  authorization_scope: "platform" | "store";
  role: StorefrontEditorContext["role"];
}

export interface AuthorizedStorePage {
  items: AuthorizedStore[];
  next_cursor: string | null;
}

export interface SocialLink {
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

export interface BrandingConfiguration {
  display_name: string;
  tagline: string | null;
  announcement_text: string | null;
  announcement_enabled: boolean;
  logo_asset_id: string | null;
  favicon_asset_id: string | null;
  social_image_asset_id: string | null;
  support_email: string | null;
  support_phone: string | null;
  social_links: SocialLink[];
}

export interface ThemePalette {
  background: string;
  surface: string;
  text: string;
  muted_text: string;
  primary: string;
  primary_text: string;
  border: string;
}

export interface ThemeConfiguration {
  preset: ThemePreset;
  palette: ThemePalette;
  typography: "modern" | "editorial" | "geometric";
  button_style: "solid" | "outline" | "soft";
  corner_radius: "sharp" | "subtle" | "rounded" | "pill";
  spacing_density: "compact" | "comfortable" | "spacious";
  product_card_style: "minimal" | "bordered" | "elevated";
  header_style: "minimal" | "centered" | "utility";
  footer_style: "compact" | "columns" | "editorial";
}

export type StorefrontLink =
  | {
      kind: "internal";
      destination: InternalDestination;
      target_id: string | null;
      query: string | null;
      url: null;
    }
  | {
      kind: "external";
      destination: null;
      target_id: null;
      query: null;
      url: string;
    };

export interface NavigationItem {
  key: string;
  label: string;
  enabled: boolean;
  link: StorefrontLink;
  children: NavigationItem[];
}

export interface NavigationConfiguration {
  header: NavigationItem[];
  footer: NavigationItem[];
}

interface SectionBase {
  key: string;
  enabled: boolean;
}

export interface HeroSection extends SectionBase {
  type: "hero";
  title: string;
  body: string | null;
  media_asset_id: string | null;
  media_alt_text: string | null;
  decorative: boolean;
  call_to_action_label: string | null;
  call_to_action_link: StorefrontLink | null;
}

export interface AnnouncementSection extends SectionBase {
  type: "announcement";
  text: string;
  link: StorefrontLink | null;
}

export interface FeaturedProductsSection extends SectionBase {
  type: "featured_products";
  title: string;
  product_ids: string[];
}

export interface FeaturedCategoriesSection extends SectionBase {
  type: "featured_categories";
  title: string;
  category_ids: string[];
}

export interface FeaturedCollectionsSection extends SectionBase {
  type: "featured_collections";
  title: string;
  collection_ids: string[];
}

export interface ImageWithTextSection extends SectionBase {
  type: "image_with_text";
  title: string;
  body: string;
  media_asset_id: string;
  media_alt_text: string;
  image_position: "start" | "end";
  link_label: string | null;
  link: StorefrontLink | null;
}

export interface TrustFeature {
  icon: "delivery" | "quality" | "returns" | "secure" | "support" | "warranty";
  title: string;
  body: string;
}

export interface TrustFeaturesSection extends SectionBase {
  type: "trust_features";
  title: string | null;
  features: TrustFeature[];
}

export interface NewsletterSection extends SectionBase {
  type: "newsletter";
  title: string;
  body: string | null;
}

export type HomepageSection =
  | HeroSection
  | AnnouncementSection
  | FeaturedProductsSection
  | FeaturedCategoriesSection
  | FeaturedCollectionsSection
  | ImageWithTextSection
  | TrustFeaturesSection
  | NewsletterSection;

export interface HomepageConfiguration {
  sections: HomepageSection[];
}

export interface StorefrontDraftDocument {
  branding: BrandingConfiguration;
  theme: ThemeConfiguration;
  navigation: NavigationConfiguration;
  homepage: HomepageConfiguration;
}

export interface StorefrontDocumentResponse {
  version: number;
  published_at: string | null;
  document: StorefrontDraftDocument;
}

export interface StorefrontDraftBundle extends StorefrontDocumentResponse {
  context: StorefrontEditorContext;
  published: StorefrontDocumentResponse | null;
}

export type EditorSection =
  "overview" | "branding" | "theme" | "navigation" | "homepage" | "preview";
export type PreviewDevice = "desktop" | "tablet" | "mobile";

export interface AdminStorefrontClient {
  load(): Promise<StorefrontDraftBundle>;
  saveBranding(version: number, value: BrandingConfiguration): Promise<number>;
  saveTheme(version: number, value: ThemeConfiguration): Promise<number>;
  saveNavigation(
    version: number,
    value: NavigationConfiguration,
  ): Promise<number>;
  saveHomepage(version: number, value: HomepageConfiguration): Promise<number>;
  publish(version: number): Promise<StorefrontDocumentResponse>;
  preview(version: number): Promise<PublicStorefrontPresentation>;
  listResources(
    resourceType: AdminResourceType,
    options?: { search?: string; cursor?: string; selected?: string[] },
  ): Promise<AdminResourcePage>;
  logout(): Promise<void>;
  mediaUrl(assetId: string): string;
}
