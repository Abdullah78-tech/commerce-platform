"use client";

import { useMemo, useState } from "react";

import { ImageWithFallback } from "@/components/image-with-fallback";
import { englishMessages } from "@/i18n/messages/en";
import { formatMinorUnits } from "@/storefront/format";
import { storefrontMediaSource } from "@/storefront/media";
import type { PublicMedia, PublicProductDetail } from "@/storefront/types";

function galleryFor(
  product: PublicProductDetail,
  variantId: string,
): PublicMedia[] {
  const variant = product.variants.find((item) => item.id === variantId);
  return variant?.gallery.length ? variant.gallery : product.gallery;
}

export function ProductExperience({
  product,
}: {
  product: PublicProductDetail;
}) {
  const firstAvailable =
    product.variants.find(
      (variant) => variant.availability !== "out_of_stock",
    ) ?? product.variants[0];
  const [variantId, setVariantId] = useState(firstAvailable?.id ?? "");
  const [imageIndex, setImageIndex] = useState(0);
  const [quantity, setQuantity] = useState(1);
  const selected = useMemo(
    () =>
      product.variants.find((variant) => variant.id === variantId) ??
      firstAvailable,
    [firstAvailable, product.variants, variantId],
  );
  const gallery = galleryFor(product, variantId);
  const currentImage =
    gallery[imageIndex] ?? gallery[0] ?? product.primary_image;
  const availability = selected?.availability ?? product.availability;
  const selectVariant = (id: string) => {
    setVariantId(id);
    setImageIndex(0);
  };

  return (
    <div className="product-detail-grid">
      <section className="gallery" aria-label={englishMessages.product.gallery}>
        <div className="gallery-main">
          <ImageWithFallback
            src={storefrontMediaSource(currentImage.url)}
            alt={currentImage.alt_text}
            sizes="(max-width: 900px) 100vw, 58vw"
            priority
          />
        </div>
        {gallery.length > 1 && (
          <div className="gallery-thumbnails">
            {gallery.map((media, index) => (
              <button
                key={`${media.url}-${index}`}
                type="button"
                aria-label={`Show image ${index + 1}`}
                aria-pressed={index === imageIndex}
                onClick={() => setImageIndex(index)}
              >
                <ImageWithFallback
                  src={storefrontMediaSource(media.url)}
                  alt=""
                  sizes="96px"
                />
              </button>
            ))}
          </div>
        )}
      </section>
      <section className="product-purchase" aria-labelledby="product-title">
        <p className="product-kicker">
          {product.categories.map((category) => category.name).join(" · ")}
        </p>
        <h1 id="product-title">{product.name}</h1>
        {product.short_description && (
          <p className="product-lede">{product.short_description}</p>
        )}
        <div className="purchase-meta">
          <p className="product-price">
            {formatMinorUnits(selected?.price ?? product.price)}
          </p>
          <p className={`availability availability-${availability}`}>
            <span aria-hidden="true" />
            {englishMessages.availability[availability]}
          </p>
        </div>
        {product.variants.length > 0 && (
          <fieldset className="variant-picker">
            <legend>{englishMessages.product.chooseVariant}</legend>
            <div className="variant-options">
              {product.variants.map((variant) => (
                <button
                  key={variant.id}
                  type="button"
                  className="variant-option"
                  aria-pressed={variant.id === variantId}
                  disabled={variant.availability === "out_of_stock"}
                  onClick={() => selectVariant(variant.id)}
                >
                  <span>
                    {variant.selections
                      .map((selection) => selection.value_name)
                      .join(" / ")}
                  </span>
                  <small>{formatMinorUnits(variant.price)}</small>
                </button>
              ))}
            </div>
          </fieldset>
        )}
        <div className="quantity-row">
          <span>{englishMessages.product.quantity}</span>
          <div className="quantity-control">
            <button
              type="button"
              aria-label={englishMessages.product.decrease}
              onClick={() => setQuantity((current) => Math.max(1, current - 1))}
            >
              −
            </button>
            <output aria-live="polite">{quantity}</output>
            <button
              type="button"
              aria-label={englishMessages.product.increase}
              onClick={() =>
                setQuantity((current) => Math.min(99, current + 1))
              }
            >
              +
            </button>
          </div>
        </div>
        <button
          className="button button-primary add-button"
          type="button"
          disabled
        >
          {englishMessages.product.cartUnavailable}
        </button>
        <p className="cart-note">{englishMessages.product.cartNote}</p>
      </section>
    </div>
  );
}
