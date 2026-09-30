import type { Metadata } from "next";
import type { CSSProperties } from "react";

import { StoreFooter } from "@/components/store-footer";
import { StoreHeader } from "@/components/store-header";
import {
  getStorefrontContext,
  requiredStorefrontResource,
} from "@/storefront/request";

export async function generateMetadata(): Promise<Metadata> {
  const { configuration } = await requiredStorefrontResource(
    getStorefrontContext(),
  );
  const branding = configuration.presentation?.branding;
  const displayName = branding?.display_name ?? configuration.name;
  return {
    title: displayName,
    description: branding?.tagline ?? undefined,
    icons: branding?.favicon ? [{ url: branding.favicon.url }] : undefined,
    openGraph: {
      title: displayName,
      description: branding?.tagline ?? undefined,
      images: branding?.social_image ? [branding.social_image.url] : undefined,
    },
  };
}

export default async function StorefrontLayout({ children }: LayoutProps<"/">) {
  const { client, configuration, theme } = await requiredStorefrontResource(
    getStorefrontContext(),
  );
  const [categories, collections] = await requiredStorefrontResource(
    Promise.all([client.categories(), client.collections()]),
  );
  const palette = configuration.presentation?.theme.palette;
  const style = palette
    ? ({
        "--paper": palette.background,
        "--paper-strong": palette.surface,
        "--ink": palette.text,
        "--ink-soft": palette.muted_text,
        "--line": palette.border,
        "--accent": palette.primary,
        "--accent-soft": palette.surface,
        "--contrast": palette.primary,
        "--primary-text": palette.primary_text,
      } as CSSProperties)
    : undefined;
  return (
    <div
      className="storefront"
      data-theme={theme.id}
      data-typography={configuration.presentation?.theme.typography}
      data-button-style={configuration.presentation?.theme.button_style}
      data-corner-radius={configuration.presentation?.theme.corner_radius}
      data-spacing-density={configuration.presentation?.theme.spacing_density}
      data-product-card-style={
        configuration.presentation?.theme.product_card_style
      }
      data-header-style={configuration.presentation?.theme.header_style}
      data-footer-style={configuration.presentation?.theme.footer_style}
      style={style}
    >
      <StoreHeader
        configuration={configuration}
        categories={categories.items}
        collections={collections.items}
      />
      {children}
      <StoreFooter configuration={configuration} />
    </div>
  );
}
