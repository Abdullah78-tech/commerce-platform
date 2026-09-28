import { StoreFooter } from "@/components/store-footer";
import { StoreHeader } from "@/components/store-header";
import {
  getStorefrontContext,
  requiredStorefrontResource,
} from "@/storefront/request";

export default async function StorefrontLayout({ children }: LayoutProps<"/">) {
  const { client, configuration, theme } = await requiredStorefrontResource(
    getStorefrontContext(),
  );
  const [categories, collections] = await requiredStorefrontResource(
    Promise.all([client.categories(), client.collections()]),
  );
  return (
    <div className="storefront" data-theme={theme.id}>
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
