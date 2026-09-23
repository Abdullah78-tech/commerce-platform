# Product options and variants

Phase 3D-A adds selling units, product options and values, listed product variants,
and variant selections. A product is still a draft catalog record. Prices and product
readiness are Phase 3D-B work, so neither products nor variants can be activated yet.

## Terms and lifecycle

An **option** is a product-specific dimension such as color. An **option value** is
one choice in that dimension, such as blue. A **variant** is one sellable combination
of option values. A simple product has one default variant with no selections and an
empty combination key. Archive that default variant before adding an active option.
Archived options, values, and variants cannot be reactivated, including through direct
runtime SQL.

Combinations are listed explicitly. Adding two options does not automatically create
every possible pair. Each current variant selects exactly one active value from every
active option. Selections cannot change after creation; archive the variant and create
another combination instead. An option or value referenced by a current draft or
active variant cannot be archived. Adding an active option requires archiving current
variants first, since their selections would otherwise become incomplete. Archived
options, values, variants, and reserved codes remain in the database.

Variant SKUs are normalized to uppercase and, when present, unique within a store.
Barcodes retain leading zeroes and are likewise unique within a store. Both identities
remain reserved after archival. The database enforces one current variant per
combination, composite store and product relationships, one value per option, and a
deferred check that the stored combination key matches the selections. Clients cannot
provide a combination key.

## Selling units and quantities

The global, read-only selling-unit catalog initially contains `item` and `set` for
counts, and `meter` and `yard` for lengths. Count units require quantity scale zero;
length units permit scale zero through six. `minimum_quantity` and `quantity_step`
must be positive and must fit the chosen scale. Quantities use `NUMERIC(18,6)` rather
than floating-point values. Runtime code can read selling units but cannot change the
curated catalog.

## Administration

Under `/api/v1/admin/stores/{store_id}`:

- `GET /selling-units` lists the curated units.
- `/products/{product_id}/options` lists and creates options. The option ID path
  supports update, reorder, and archive; its `/values` path lists and creates values,
  with corresponding value update, reorder, and archive operations.
- `/products/{product_id}/variants` creates variants. Its `/preview` and `/generate`
  paths preview and create requested combinations. The variant ID path supports
  update and archive.
- `GET /variants` searches across the authorized store; `GET /variants/{variant_id}`
  returns one variant. Search filters include product, status, exact normalized SKU,
  exact barcode, option value, selling unit, missing SKU, and missing barcode. Results
  use a filter-bound cursor and a page size of 1 through 100.

Preview reports missing, existing, archived-conflict, and invalid combinations.
Generation creates only missing combinations, never replaces an existing variant, and
accepts at most 500 requested combinations. It calculates the Cartesian count before
materializing combinations. It uses an expected product version and increments that
version once only when it creates a variant. A no-op request leaves the version and
generation audit history unchanged. The request transaction makes generated variants
and their audit events atomic.

Reads, previews, and search require `product:read`; mutations require
`product:manage`. Store and actor IDs come from verified authorization context.
Topology mutations lock store, product, then child rows, and check expected versions.
The parent lock serializes option and value limits: five active options per product
and 100 active values per option. Platform super-admin actions retain platform audit
scope. Audit events identify records only; they omit names, SKU, barcode, combination
contents, and quantities. Row-level security remains deferred.

Migration `0007` creates the five tables, seeds selling units, installs constraints
and the combination guard, and grants only required runtime privileges. Downgrade
removes those objects in dependency order. The dedicated PostgreSQL suite checks
metadata parity, grants, constraints, concurrency, and upgrade/downgrade against a
new disposable database.
