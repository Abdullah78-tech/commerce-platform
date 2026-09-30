import Image from "next/image";
import Link from "next/link";
import type { ReactNode } from "react";

import { englishMessages } from "@/i18n/messages/en";
import type {
  PublicBrandAsset,
  PublicHomepageSection,
} from "@/storefront/types";

function text(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

function asset(value: unknown): PublicBrandAsset | null {
  if (typeof value !== "object" || value === null || Array.isArray(value))
    return null;
  const item = value as Record<string, unknown>;
  return typeof item.url === "string" &&
    typeof item.mime_type === "string" &&
    typeof item.width === "number" &&
    typeof item.height === "number"
    ? (item as unknown as PublicBrandAsset)
    : null;
}

function link(
  value: unknown,
  label: string | null,
  className?: string,
): ReactNode {
  if (
    !label ||
    typeof value !== "object" ||
    value === null ||
    Array.isArray(value)
  ) {
    return null;
  }
  const item = value as Record<string, unknown>;
  if (typeof item.href !== "string" || typeof item.external !== "boolean")
    return null;
  return item.external ? (
    <a
      className={className}
      href={item.href}
      target="_blank"
      rel="noopener noreferrer external"
    >
      {label}
    </a>
  ) : (
    <Link className={className} href={item.href}>
      {label}
    </Link>
  );
}

function slugs(value: unknown): string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string")
    ? value
    : [];
}

function titleFromSlug(value: string): string {
  return value
    .split("-")
    .map((part) => `${part.slice(0, 1).toUpperCase()}${part.slice(1)}`)
    .join(" ");
}

function FeaturedLinks({
  title,
  values,
  prefix,
}: {
  title: string;
  values: string[];
  prefix: string;
}) {
  return (
    <section className="configured-section page-shell">
      <h2>{title}</h2>
      <div className="configured-links">
        {values.map((slug) => (
          <Link key={slug} href={`/${prefix}/${encodeURIComponent(slug)}`}>
            {titleFromSlug(slug)}
          </Link>
        ))}
      </div>
    </section>
  );
}

function HomepageSection({ section }: { section: PublicHomepageSection }) {
  const content = section.content;
  if (section.type === "hero") {
    const media = asset(content.media);
    return (
      <section className="hero configured-hero page-shell">
        <div className="hero-copy">
          <h1>{text(content.title)}</h1>
          {text(content.body) && <p>{text(content.body)}</p>}
          {link(
            content.call_to_action_link,
            text(content.call_to_action_label),
            "button button-primary",
          )}
        </div>
        {media && (
          <Image
            className="configured-image"
            src={media.url}
            alt={
              content.decorative === true
                ? ""
                : (text(content.media_alt_text) ?? "")
            }
            width={media.width}
            height={media.height}
            unoptimized
          />
        )}
      </section>
    );
  }
  if (section.type === "announcement") {
    return (
      <section className="configured-announcement page-shell">
        <p>{text(content.text)}</p>
        {link(
          content.link,
          englishMessages.presentation.learnMore,
          "text-link",
        )}
      </section>
    );
  }
  if (section.type === "featured_products") {
    return (
      <FeaturedLinks
        title={
          text(content.title) ?? englishMessages.presentation.featuredProducts
        }
        values={slugs(content.product_slugs)}
        prefix="products"
      />
    );
  }
  if (section.type === "featured_categories") {
    return (
      <FeaturedLinks
        title={
          text(content.title) ?? englishMessages.presentation.featuredCategories
        }
        values={slugs(content.category_slugs)}
        prefix="categories"
      />
    );
  }
  if (section.type === "featured_collections") {
    return (
      <FeaturedLinks
        title={
          text(content.title) ??
          englishMessages.presentation.featuredCollections
        }
        values={slugs(content.collection_slugs)}
        prefix="collections"
      />
    );
  }
  if (section.type === "image_with_text") {
    const media = asset(content.media);
    return (
      <section className="configured-image-text page-shell">
        {media && (
          <Image
            className="configured-image"
            src={media.url}
            alt={text(content.media_alt_text) ?? ""}
            width={media.width}
            height={media.height}
            unoptimized
          />
        )}
        <div>
          <h2>{text(content.title)}</h2>
          <p>{text(content.body)}</p>
          {link(content.link, text(content.link_label), "text-link")}
        </div>
      </section>
    );
  }
  if (section.type === "trust_features") {
    const features = Array.isArray(content.features) ? content.features : [];
    return (
      <section className="configured-section page-shell">
        {text(content.title) && <h2>{text(content.title)}</h2>}
        <div className="configured-features">
          {features.map((feature, index) => {
            if (
              typeof feature !== "object" ||
              feature === null ||
              Array.isArray(feature)
            ) {
              return null;
            }
            const item = feature as Record<string, unknown>;
            return (
              <article key={`${text(item.title)}:${index}`}>
                <h3>{text(item.title)}</h3>
                <p>{text(item.body)}</p>
              </article>
            );
          })}
        </div>
      </section>
    );
  }
  return (
    <section className="configured-newsletter page-shell">
      <h2>{text(content.title)}</h2>
      {text(content.body) && <p>{text(content.body)}</p>}
      <label>
        <span>{englishMessages.presentation.newsletterPlaceholder}</span>
        <input type="email" disabled aria-disabled="true" />
      </label>
    </section>
  );
}

export function HomepageSections({
  sections,
}: {
  sections: PublicHomepageSection[];
}) {
  return sections.map((section) => (
    <HomepageSection key={section.key} section={section} />
  ));
}
