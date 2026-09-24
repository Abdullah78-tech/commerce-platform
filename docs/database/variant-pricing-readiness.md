# Variant pricing and catalog readiness

Phase 3D-B adds store-owned variant prices, structured readiness evaluation, and
controlled draft-to-active transitions. Active means that the catalog and default-price
requirements implemented here are satisfied. It does not mean that a variant is in
stock, has complete media, qualifies for a promotion, or can be purchased through a
cart or checkout.

## Money and currency authority

`product_variant_prices.amount_minor` is a signed PostgreSQL `BIGINT` with a positive
value constraint. APIs accept and return integer minor units only; JSON floats, numeric
strings, zero, and negative values are rejected. The table deliberately omits a currency
column. Each price derives its currency from its verified, store-owned `price_list_id`,
and responses include the derived ISO code and `currencies.minor_unit_count`. This
supports zero-, two-, three-, and four-decimal metadata without floating-point
arithmetic or competing currency authorities. No conversion or exchange-rate behavior
exists.

The table uses a UUIDv7 primary key and stores `store_id`, `product_id`,
`product_variant_id`, `price_list_id`, `amount_minor`, optimistic `version`, and UTC
timestamps. Composite foreign keys bind the variant to the product and store and bind
the price list to the same store. One unique row is permitted per variant and price
list. Runtime can SELECT and INSERT, and can UPDATE only `amount_minor`, `version`, and
`updated_at`; it cannot DELETE, TRUNCATE, update ownership columns, or own the table.
`commerce_auth` has no price-table access.

## Price administration

All endpoints are below `/api/v1/admin/stores/{store_id}` and use the runtime database:

- `GET` and `POST /products/{product_id}/variants/{variant_id}/prices` list and create
  prices.
- `GET` and `PATCH /products/{product_id}/variants/{variant_id}/prices/{price_id}` read
  and update one price.
- `GET /products/{product_id}/variant-prices` filters product prices by variant or price
  list with a maximum result limit of 500.
- `POST /products/{product_id}/variant-prices/bulk` creates or updates at most 500
  unique variant/price-list pairs atomically.

Reads require `product:read`; writes require `product:manage`. Store and actor IDs come
only from `StoreAccessContext`. Mutations lock the store, product, variants, and prices
in that order, then validate the referenced price lists through their store-scoped
identities. Existing prices require `expected_version`. A request is fully validated
before bulk mutation. Identical updates keep their version and create no audit event.
A changed bulk request emits one bounded
`product_variant_prices.bulk_changed` event containing identifiers only.

Prices may be changed on an active variant through the same versioned and audited
operation. Every accepted amount remains positive. There is no physical deletion or
price-removal endpoint, so an active product cannot lose its last valid price through
the Phase 3D-B API.

## Readiness blocker codes

Readiness responses contain `ready`, current product or variant versions, and blockers
with a stable code, short administrator message, and affected identifiers. Codes are:

- `PRODUCT_MISSING`, `PRODUCT_ARCHIVED`, `VARIANT_MISSING`, `VARIANT_ARCHIVED`, and
  `OWNERSHIP_INVALID`;
- `VARIANT_SKU_MISSING`, `OPTION_SELECTION_INCOMPLETE`,
  `OPTION_SELECTION_DUPLICATE`, `OPTION_UNAVAILABLE`, `OPTION_VALUE_UNAVAILABLE`, and
  `COMBINATION_INVALID`;
- `STORE_CURRENCY_NOT_INITIALIZED`, `DEFAULT_PRICE_LIST_MISSING`,
  `DEFAULT_PRICE_LIST_INACTIVE`, `DEFAULT_PRICE_MISSING`, and
  `DEFAULT_PRICE_NOT_POSITIVE`;
- `SELLING_UNIT_INVALID`, `NO_VARIANTS`, `NO_ELIGIBLE_VARIANT`,
  `NO_ACTIVE_SELLABLE_VARIANT`, `REQUIRED_ATTRIBUTES_MISSING`,
  `ATTRIBUTE_VALUE_UNAVAILABLE`, `PRODUCT_MEDIA_MISSING`,
  `PRODUCT_MEDIA_UNAVAILABLE`, and `STALE_VERSION`.

A variant must have a SKU, valid selling-unit quantities, one active value for every
active option, a non-conflicting combination, initialized store currency, an active
default price list, and a positive default price. An optionless product remains valid
through one default variant with an empty combination and no invented option values.

A product requires initialized default pricing, at least one current variant, at least
one readiness-eligible variant, and at least one active sellable variant. The variant is
therefore activated before the product. It also requires values for every resolved required
attribute. `ATTRIBUTE_VALUE_UNAVAILABLE` identifies a saved value for a currently resolved
attribute whose definition or selected choice is no longer active, including one archived
selection of a multiple-choice value. Such a value blocks product activation.
Product activation also requires a ready primary image. `PRODUCT_MEDIA_MISSING` means
there is no current primary assignment; `PRODUCT_MEDIA_UNAVAILABLE` means its asset or
stored file is unavailable. The Phase 3F media lifecycle is documented in
[Product and variant media](product-and-variant-media.md).

## Controlled activation and concurrency

Readiness uses `GET /products/{product_id}/variants/{variant_id}/readiness` and
`GET /products/{product_id}/readiness`. Activation uses the corresponding `/activate`
POST endpoints and requires `product:manage` plus expected versions. Activation locks
the store and product before child rows, then re-reads readiness state. Stale callers
receive HTTP 409 with a structured `STALE_VERSION` blocker; unmet readiness returns
structured HTTP 422 detail. Successful status changes and identifier-only audit events
commit together. Failed and repeated active requests change no version and create no
activation event.

Variant activation changes `draft` to `active`. Product activation changes `draft` to
`active` and sets `published_at`. Archived records cannot be reactivated. Active-to-draft
deactivation is unsupported; the ordinary product update path rejects it. Existing
topology services already require a draft product and take the same parent locks, so
variant activation cannot race with option changes. Price mutations also take the
product lock, so activation cannot race with a price update. Phase 3D-B adds no physical
deletion.

Migration `0010` follows the security-boundary migration `0009`. Its downgrade revokes
only its price-table grants, drops the price table, and removes the composite price-list
key that it introduced. Inventory, media, promotions, storefront publication, carts,
checkout, and orders remain deferred.
