import { ProductListing } from "@/components/product-listing";
import {
  getStorefrontContext,
  requiredStorefrontResource,
} from "@/storefront/request";

export default async function CategoryPage({
  params,
  searchParams,
}: PageProps<"/categories/[slug]">) {
  const { slug } = await params;
  const parameters = await searchParams;
  const { client, configuration } = await getStorefrontContext();
  const [category, categories, collections] = await requiredStorefrontResource(
    Promise.all([
      client.category(slug),
      client.categories(),
      client.collections(),
    ]),
  );
  return (
    <ProductListing
      title={category.name}
      description={`${category.product_count} curated ${category.product_count === 1 ? "piece" : "pieces"}`}
      pathname={`/categories/${encodeURIComponent(slug)}`}
      parameters={parameters}
      client={client}
      configuration={configuration}
      categories={categories.items}
      collections={collections.items}
      category={slug}
    />
  );
}
