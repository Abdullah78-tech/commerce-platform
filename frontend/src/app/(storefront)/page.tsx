import Link from "next/link";

import { ArrowIcon } from "@/components/icons";
import { HomepageSections } from "@/components/homepage-sections";
import { ProductGrid } from "@/components/product-card";
import { englishMessages } from "@/i18n/messages/en";
import { getStorefrontContext } from "@/storefront/request";

export default async function HomePage() {
  const { client, configuration, theme } = await getStorefrontContext();
  const [products, categories, collections] = await Promise.all([
    client.products({ limit: 6, sort: "newest" }),
    client.categories(),
    client.collections(),
  ]);
  const publishedHomepage = configuration.presentation?.homepage;
  if (publishedHomepage && publishedHomepage.length > 0) {
    return (
      <main id="main-content">
        <HomepageSections sections={publishedHomepage} />
      </main>
    );
  }
  return (
    <main id="main-content">
      <section className="hero page-shell">
        <div className="hero-copy">
          <p className="eyebrow">{theme.eyebrow}</p>
          <h1>{theme.heroTitle}</h1>
          <p>{theme.heroDescription}</p>
          <Link className="button button-primary" href="/products">
            {englishMessages.home.browse}
            <ArrowIcon className="button-icon" />
          </Link>
        </div>
        <div className="hero-art" aria-hidden="true">
          <span className="hero-orbit" />
          <span className="hero-object" />
          <span className="hero-caption">{theme.editorialNote}</span>
        </div>
      </section>
      <section className="category-band">
        <div className="page-shell">
          <div className="section-heading">
            <p className="eyebrow">01 / Browse</p>
            <h2>{englishMessages.home.categories}</h2>
          </div>
          <div className="category-links">
            {categories.items.map((category, index) => (
              <Link
                key={category.slug}
                href={`/categories/${encodeURIComponent(category.slug)}`}
              >
                <span>{String(index + 1).padStart(2, "0")}</span>
                {category.name}
                <ArrowIcon className="arrow-icon" />
              </Link>
            ))}
          </div>
        </div>
      </section>
      {products.items.length > 0 && (
        <section className="featured page-shell">
          <div className="section-heading split">
            <div>
              <p className="eyebrow">02 / {theme.featuredLabel}</p>
              <h2>{englishMessages.home.featured}</h2>
            </div>
            <Link className="text-link" href="/products">
              View all <ArrowIcon className="arrow-icon" />
            </Link>
          </div>
          <ProductGrid products={products.items} />
        </section>
      )}
      {collections.items.length > 0 && (
        <section className="collection-section page-shell">
          <div className="section-heading">
            <p className="eyebrow">03 / Editions</p>
            <h2>{englishMessages.home.collections}</h2>
          </div>
          <div className="collection-grid">
            {collections.items.map((collection) => (
              <Link
                key={collection.slug}
                href={`/collections/${encodeURIComponent(collection.slug)}`}
              >
                <span className="collection-number">Collection</span>
                <h3>{collection.name}</h3>
                <p>{collection.description}</p>
                <ArrowIcon className="arrow-icon" />
              </Link>
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
