import { ProductListing } from "@/components/product-listing";
import {
  getStorefrontContext,
  requiredStorefrontResource,
} from "@/storefront/request";

export default async function CollectionPage({
  params,
  searchParams,
}: PageProps<"/collections/[slug]">) {
  const { slug } = await params;
  const parameters = await searchParams;
  const { client, configuration } = await getStorefrontContext();
  const [collection, categories, collections] =
    await requiredStorefrontResource(
      Promise.all([
        client.collection(slug),
        client.categories(),
        client.collections(),
      ]),
    );
  return (
    <ProductListing
      title={collection.name}
      description={collection.description}
      pathname={`/collections/${encodeURIComponent(slug)}`}
      parameters={parameters}
      client={client}
      configuration={configuration}
      categories={categories.items}
      collections={collections.items}
      collection={slug}
    />
  );
}
