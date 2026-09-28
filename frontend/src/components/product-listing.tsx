import Link from "next/link";

import { EmptyState } from "@/components/empty-state";
import { FilterForm } from "@/components/filter-form";
import { ProductGrid } from "@/components/product-card";
import type { SearchParameters } from "@/storefront/query";
import { paginationHref, parseProductQuery } from "@/storefront/query";
import type {
  PublicCategory,
  PublicCollection,
  StorefrontClient,
  StorefrontConfiguration,
} from "@/storefront/types";

export async function ProductListing({
  title,
  description,
  pathname,
  parameters,
  client,
  configuration,
  categories,
  collections,
  category,
  collection,
}: {
  title: string;
  description?: string | null;
  pathname: string;
  parameters: SearchParameters;
  client: StorefrontClient;
  configuration: StorefrontConfiguration;
  categories: PublicCategory[];
  collections: PublicCollection[];
  category?: string;
  collection?: string;
}) {
  const query = parseProductQuery(
    parameters,
    configuration.currency.minor_unit_count,
    { category, collection },
  );
  const page = await client.products(query);
  return (
    <main id="main-content" className="listing-page page-shell">
      <header className="page-heading">
        <p className="eyebrow">Curated catalogue</p>
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </header>
      <FilterForm
        parameters={parameters}
        categories={categories}
        collections={collections}
        currency={configuration.currency}
        action={pathname}
        lockedCategory={category}
        lockedCollection={collection}
      />
      <p className="results-note" aria-live="polite">
        Showing {page.items.length}{" "}
        {page.items.length === 1 ? "product" : "products"}
      </p>
      {page.items.length ? (
        <ProductGrid products={page.items} />
      ) : (
        <EmptyState />
      )}
      {page.next_cursor && (
        <div className="load-more">
          <Link
            className="button button-secondary"
            href={paginationHref(pathname, parameters, page.next_cursor)}
          >
            Load more
          </Link>
        </div>
      )}
    </main>
  );
}
