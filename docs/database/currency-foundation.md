# Store currency foundation

Phase 3B adds the currency reference catalog and the one-time store currency
initialization required by later catalog prices. Phase 3D-B derives every variant price
currency from a price list; see
[Variant pricing and catalog readiness](variant-pricing-readiness.md). Inventory,
promotions, themes, storefront pages, carts, checkout, and orders remain deferred.

## ISO 4217 catalog

`currencies` is global reference data. Migration `0005` seeds all 178 distinct entries
from the SIX ISO 4217 List One published on 2026-09-17. The catalog preserves the ISO
code, numeric code, name, and minor-unit definition; `minor_unit_count` is null when the
source says `N.A.`. The seeded set includes zero-decimal currencies such as JPY and
three-decimal currencies such as BHD. CLF retains its four-decimal reference metadata but
is not a storefront currency.

ISO List One contains currencies and funds, and also contains accounting units, precious
metals, a testing code, and a no-currency code. `classification` records one of
`currency`, `fund`, `accounting_unit`, `precious_metal`, `testing`, `no_currency`, or
`other`. `is_storefront_selectable` is a separate explicit decision and can be true only
for a classified currency with a numeric minor-unit definition. Migration `0005` marks
155 ordinary currencies selectable and marks the other 23 entries non-selectable.

The source's ten `IsFund=true` entries are BOV, CHE, CHW, CLF, COU, MXV, USN, UYI, UYW,
and XAD. XAD is classified more specifically as an accounting unit. XBA, XBB, XBC, XBD,
XDR, XSU, and XUA are also treated as accounting units; XAG, XAU, XPD, and XPT are
precious metals; XTS is reserved for testing; and XXX means no currency. These rows stay
available as ISO reference data but cannot be selected for store pricing.

SIX is the ISO 4217 maintenance agency. Each catalog refresh must compare the complete
current List One by code, numeric code, name, minor unit, and `IsFund` marker. The review
must explicitly classify new codes and decide storefront suitability. Existing referenced
or historical codes must be retained and deactivated instead of deleted. Runtime code
receives `SELECT` only, so an administrator cannot create or alter currency definitions.

Authoritative sources:

- <https://www.six-group.com/en/products-services/financial-information/market-reference-data/data-standards.html>
- <https://www.six-group.com/dam/download/financial-information/data-center/iso-currrency/lists/list-one.xml>

## Store-owned records

- `store_currency_settings` has one row per configured store. Its primary key is
  `store_id`; `default_currency_code` references the global catalog and
  `configured_by_user_id` records the verified actor.
- `store_enabled_currencies` records currencies enabled for a store. Initialization
  creates one active row for the default currency. The unique store/currency constraint
  prevents duplicates, and status/timestamp checks keep disabled state consistent.
- `price_lists` establishes the store's active default price-list identity and currency
  before product pricing is introduced. Initialization creates exactly one default list.
  A partial unique index prevents two current default lists for one store.

All three rows derive `store_id` and actor IDs from `StoreAccessContext`. Initialization
locks the active, non-deleted store, checks that settings do not already exist, validates
the selected code against an active `currencies` row, inserts all three records, and
records `store_currency.initialized` in the same transaction. The store primary key and
store lock make concurrent initialization attempts deterministic: one succeeds and later
attempts are rejected.

The normal initialization operation cannot replace a configured default currency. A
future protected conversion workflow must preview and atomically replace prices before it
can change the store default. No API in Phase 3B enables additional currencies or changes
an existing setting.

## API and authorization

The authenticated admin API exposes:

- `GET /api/v1/admin/stores/{store_id}/currency-settings/currencies` for active catalog
  search active, storefront-selectable currencies by code or name;
- `GET /api/v1/admin/stores/{store_id}/currency-settings` for the store setting;
- `POST /api/v1/admin/stores/{store_id}/currency-settings/initialize` for one-time setup.

Search and read require `store_settings:read`. Initialization requires
`store_settings:manage`, held by store owners and store administrators. Platform super
administrators receive both permissions through the existing platform authorization
path. Product, order, inventory, and viewer roles can read the setting but cannot
initialize it. Session authentication and CSRF checks remain in force; request bodies do
not carry an actor or store ID.

Runtime grants are explicit: `currencies` permits only `SELECT`; the three store-owned
tables permit only `SELECT` and `INSERT`. Withholding `UPDATE` and `DELETE` makes the
Phase 3B configuration immutable to runtime code after initialization. The later
conversion and additional-currency workflows must add only the grants they need.
Application authorization and store predicates remain mandatory until database RLS is
implemented.

ISO validity and storefront suitability do not guarantee that a payment gateway supports
a currency. Future payment integration must intersect the configured store currency with
the selected provider's supported currencies before creating payment requests.
