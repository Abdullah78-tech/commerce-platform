# Catalog taxonomy and product foundation

Phase 3C adds store-owned categories, curated collections, basic draft products, and
historical product assignments. Phase 3D-A extends draft products with options and
variants; see [Product options and variants](variants-foundation.md). Phase 3D-B adds
variant prices and activation; see
[Variant pricing and catalog readiness](variant-pricing-readiness.md). Specifications,
images, inventory, promotions, themes, storefront APIs, and frontend pages remain
outside this foundation.

## Data model

`categories`, `collections`, and `products` use UUIDv7 primary keys and carry a non-null
`store_id`. Each also has a composite unique key on `(store_id, id)` so dependent rows
can use store-aware foreign keys. Their normalized slugs are unique by `(store_id, slug)`
across every lifecycle state. Archival and soft deletion therefore never release a URL;
another store may use the same slug.

Categories form an adjacency list through nullable `parent_id`. The composite
`(store_id, parent_id)` foreign key prevents cross-store parents. Service operations lock
the store row before moving or reordering a category, reject self-parenting and archived
parents, and use a recursive descendant query to reject cycles. Categories and
collections order by `(sort_position, id)`, giving deterministic UUID tie-breaking.
Archiving a category requires its direct, non-deleted children to be archived or moved
first; the store lock keeps that check consistent with concurrent taxonomy changes.

Products begin in `draft` and contain name, slug, short and long descriptions, an
optimistic `version`, publication timestamps, archival state, and soft-deletion state.
They deliberately contain no currency. Controlled activation now derives currency from
the store's default price list and requires an active sellable variant. Physical
deletion is unavailable. A product with a current variant must archive its variants
before it can be archived. Active-to-draft deactivation is unsupported.

`product_category_assignments` and `product_collection_assignments` include `store_id`
and composite foreign keys to both sides. A partial unique index allows one current row
per product/target pair. Removal sets `removed_at` and `removed_by_user_id`; re-adding
inserts another UUIDv7 row, preserving history. Current listing indexes use
`sort_position`, target/product ID, and assignment ID for stable ordering.

All timestamps are `timestamp with time zone` and application timestamps are UTC.
Lifecycle, normalized text, non-negative position, positive version, and removal-field
consistency are enforced with database checks. Runtime receives `SELECT`, `INSERT`, and
`UPDATE` on the five Phase 3C tables and never receives `DELETE`.

## Service and API rules

Admin reads require `product:read`; creation, updates, moves, ordering, assignment, and
archival require `product:manage`. Authorization reloads current user, store, membership,
and platform state before producing `StoreAccessContext`. Repositories include its
`store_id` in queries, and writes derive both store and actor from the context. Request
schemas accept neither field. Platform super-admin access continues through the platform
scope and is audited.

List endpoints use opaque cursors and page sizes from 1 through 100. Category and
collection cursors contain `(sort_position, id)`; product cursors contain the UUIDv7 ID.
Update, move, reorder, archive, and assignment requests carry the expected version.
Store-row locking serializes taxonomy topology and ordering changes, while the version
check rejects a caller that read older state.

The protected API is rooted at `/api/v1/admin/stores/{store_id}` and exposes:

- category list/create and `{category_id}` detail/update, plus `move`, `reorder`, and
  `archive` operations;
- collection list/create and `{collection_id}` detail/update, plus `reorder` and
  `archive` operations;
- product list/create and `{product_id}` detail/update, plus `archive`; and
- complete replacement of current product category or collection assignments through
  `PUT /products/{product_id}/categories` and
  `PUT /products/{product_id}/collections`.

Successful changes append identifier-only events in the same database transaction:
`category.created`, `category.updated`, `category.moved`, `category.reordered`,
`category.archived`, `collection.created`, `collection.updated`,
`collection.reordered`, `collection.archived`, `product.created`, `product.updated`,
`product.archived`, `product.categories_changed`, and
`product.collections_changed`.

The application boundary provides store isolation, while composite keys prevent a
mistaken cross-store relationship at the database layer. Database row-level security is
still deferred. Future catalog phases must retain context-derived ownership and add
public queries that return only publishable products with complete variants, prices,
inventory, and images.

## Migration and validation

Migration `0006` creates the three resources first, then the two assignment tables,
indexes, constraints, and explicit grants. Downgrade revokes grants and removes tables in
dependency order. Dedicated validation uses a uniquely named empty PostgreSQL 18
database. Its read-only preflight checks explicit opt-in, both role-specific URLs,
database/server identity, and absence of application objects or an Alembic revision
before Alembic can run.
