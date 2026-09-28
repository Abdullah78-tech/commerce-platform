import Link from "next/link";

import { ArrowIcon } from "@/components/icons";
import { ImageWithFallback } from "@/components/image-with-fallback";
import { englishMessages } from "@/i18n/messages/en";
import { formatMinorUnits } from "@/storefront/format";
import { storefrontMediaSource } from "@/storefront/media";
import type { PublicProductSummary } from "@/storefront/types";

export function ProductCard({
  product,
  priority = false,
}: {
  product: PublicProductSummary;
  priority?: boolean;
}) {
  return (
    <article className="product-card">
      <Link
        className="product-image"
        href={`/products/${encodeURIComponent(product.slug)}`}
        aria-label={`View ${product.name}`}
      >
        <ImageWithFallback
          src={storefrontMediaSource(product.primary_image.url)}
          alt={product.primary_image.alt_text}
          sizes="(max-width: 640px) 92vw, (max-width: 1024px) 44vw, 30vw"
          priority={priority}
        />
        <span
          className={`availability-badge availability-${product.availability}`}
        >
          {englishMessages.availability[product.availability]}
        </span>
      </Link>
      <div className="product-card-copy">
        <div>
          <h3>
            <Link href={`/products/${encodeURIComponent(product.slug)}`}>
              {product.name}
            </Link>
          </h3>
          {product.short_description && <p>{product.short_description}</p>}
        </div>
        <div className="product-card-meta">
          <span>{formatMinorUnits(product.price)}</span>
          <ArrowIcon className="arrow-icon" />
        </div>
      </div>
    </article>
  );
}

export function ProductGrid({
  products,
}: {
  products: PublicProductSummary[];
}) {
  return (
    <div className="product-grid">
      {products.map((product, index) => (
        <ProductCard
          key={product.slug}
          product={product}
          priority={index < 2}
        />
      ))}
    </div>
  );
}
