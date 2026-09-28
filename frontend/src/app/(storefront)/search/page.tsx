import { ProductListing } from "@/components/product-listing";
import { englishMessages } from "@/i18n/messages/en";
import { getStorefrontContext } from "@/storefront/request";

export default async function SearchPage({
  searchParams,
}: PageProps<"/search">) {
  const parameters = await searchParams;
  const { client, configuration } = await getStorefrontContext();
  const [categories, collections] = await Promise.all([
    client.categories(),
    client.collections(),
  ]);
  return (
    <ProductListing
      title={englishMessages.products.searchResults}
      pathname="/search"
      parameters={parameters}
      client={client}
      configuration={configuration}
      categories={categories.items}
      collections={collections.items}
    />
  );
}
