import { ProductCard } from "@/components/product-card";
import { ProductExperience } from "@/components/product-experience";
import { RichDescription } from "@/components/rich-description";
import { englishMessages } from "@/i18n/messages/en";
import {
  getStorefrontContext,
  requiredStorefrontResource,
} from "@/storefront/request";

export default async function ProductPage({
  params,
}: PageProps<"/products/[slug]">) {
  const { slug } = await params;
  const { client } = await getStorefrontContext();
  const product = await requiredStorefrontResource(client.product(slug));
  const groups = Map.groupBy(
    product.attributes,
    (attribute) => attribute.display_group,
  );
  return (
    <main id="main-content" className="product-page page-shell">
      <ProductExperience product={product} />
      <div className="product-information">
        <section aria-labelledby="details-heading">
          <p className="eyebrow">Composition</p>
          <h2 id="details-heading">{englishMessages.product.details}</h2>
          <RichDescription description={product.description} />
        </section>
        <section aria-labelledby="specifications-heading">
          <p className="eyebrow">At a glance</p>
          <h2 id="specifications-heading">
            {englishMessages.product.specifications}
          </h2>
          {[...groups].map(([group, attributes]) => (
            <div className="specification-group" key={group}>
              <h3>{group}</h3>
              <dl>
                {attributes.map((attribute) => (
                  <div key={attribute.code}>
                    <dt>{attribute.name}</dt>
                    <dd>
                      {attribute.values
                        .map((item) => item.choice_label ?? String(item.value))
                        .join(", ")}
                      {attribute.unit_code ? ` ${attribute.unit_code}` : ""}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          ))}
        </section>
      </div>
      {product.related_products.length > 0 && (
        <section className="related-products">
          <div className="section-heading">
            <p className="eyebrow">Consider with</p>
            <h2>{englishMessages.product.related}</h2>
          </div>
          <div className="product-grid">
            {product.related_products.map((related) => (
              <ProductCard key={related.slug} product={related} />
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
