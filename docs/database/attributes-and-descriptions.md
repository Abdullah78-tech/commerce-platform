# Phase 3E: product specifications and descriptions

## Attribute and variant boundary

Attributes describe a product. A store can define a `material`, `battery-capacity`, or
`skin-type` attribute and assign it to categories. Variants represent purchasable choices
that produce different sellable SKUs, such as color, garment size, storage capacity, or a
furniture finish offered as a selectable purchase option. The two systems are separate.

The same store-scoped tables support electronics, undergarments, beauty, and furniture:

| Profile | Example attributes | Possible variant choices |
| --- | --- | --- |
| Electronics | brand, model, warranty, battery capacity (mAh), power (W), connectivity | storage, color |
| Undergarments | material, fit, padding, cup style, care instructions, size-chart reference | size, color |
| Beauty | skin type, ingredients, shade family, volume (mL), cruelty-free, warnings | shade, pack size |
| Furniture | material, width/height/depth (cm), weight (kg), seating capacity, assembly required | finish, fabric |

Attribute codes and choice codes are normalized to lowercase ASCII words separated by
hyphens. They remain reserved after archival. Names and labels may change; type and unit
do not. Archiving is irreversible through the API. Historical values and assignments are
retained. No runtime API physically deletes them.

The supported types are `short_text` (500 characters), `long_text` (10,000 characters),
`integer` (signed BIGINT), `decimal` (`NUMERIC(18,6)`), `boolean`, `date`, `single_choice`,
and `multiple_choice`. An optional `unit_code` is permitted only for integer and decimal
definitions. Units are display and meaning metadata, not a conversion engine; clients
must submit measurements in the definition's unit. Decimal requests reject binary floats.
Short and long text values must be nonempty, including when inserted directly into the
database; their 500- and 10,000-character column limits remain unchanged.

## Category templates and resolution

Current template assignments are ordered by `sort_position`, then attribute ID. Each
replacement requires the category's current version and commits as one transaction. Old
assignments receive `removed_at`; their history and existing product values remain.

For a product in multiple non-archived categories, first order its current category assignments by
their `sort_position` and category ID. Within each category, order template attributes by
`sort_position` and attribute ID. The union uses the first occurrence's display group and
display order. `required`, `filterable`, `searchable`, and `comparable` are combined with
logical OR. The API returns each attribute once in this deterministic order. A replacement
of product values requires every resolved required attribute. Product activation also
checks required values and the availability of every saved value for a currently resolved
attribute. An archived selected choice produces `ATTRIBUTE_VALUE_UNAVAILABLE`, including
when it is one selection of a multiple-choice value. A draft product cannot activate until
the unavailable value is replaced. A template cannot newly require a value missing from an
already active product. Replacing values validates definition and choice availability before
returning an unchanged result; a valid identical replacement remains a no-op with no product
version increment or audit event.

Filterable types are short text, integer, decimal, boolean, date, and both choice types.
Long text is not filterable. Searchable flags may be set on text and choice attributes
for a future indexed search implementation; they do not create a public
search endpoint now. Future equality filters can use `(store_id, attribute_definition_id,
typed_value)`, numeric and date ranges can use ordered typed indexes, and choice filters
can use `(store_id, attribute_definition_id, choice_id, product_id)`. Every query, cache
key, and index prefix must contain `store_id`. Category templates determine which filters
appear for a browsing category. Related-product ranking can later compare shared
categories and attribute values within one store only.

All five new tables have named constraints and indexes. Composite foreign keys tie
choices to definitions, templates to categories and definitions, values to products,
definitions and choices, and descriptions to products within the same store. The value
table has a database check allowing exactly one typed field. Partial unique indexes
allow one current scalar value per product and attribute and one current row per selected
choice for multiple-choice attributes. Soft removal preserves history, and a named check
requires each `removed_at` to be null or at least its `assigned_at`. Product version
checks and the lock order `store → product/category → definition/choice/value` serialize
write requests, while database uniqueness is the final concurrency guard.

## Rich description document, version 1

The canonical document is JSONB: `{"type":"doc","content":[...]}`. Top-level blocks
are `paragraph`, `heading`, `bullet_list`, and `ordered_list`. Headings allow levels 2–4
because the product title is the H1. Paragraphs and headings contain `text` or
`hard_break` nodes. Lists contain `list_item` nodes, whose content may contain paragraphs
and nested lists. Text may have unique `bold`, `italic`, `underline`, and `link` marks.
Links have exactly one `href` attribute and only HTTP or HTTPS URLs are accepted. Unknown
nodes, marks, attributes, and nesting are rejected. Raw HTML is never interpreted; text
containing markup remains text. This is also the paste normalization contract for a
future editor: it must convert supported paste content to these nodes and discard or
reject unsupported content before submission.

The server bounds a document at 65,536 UTF-8 bytes, 1,000 nodes, 50,000 text characters,
and eight nesting levels. It normalizes mark order and link schemes, then derives plain
text itself. Empty paragraphs and hard breaks remain meaningful. The empty document is
`{"type":"doc","content":[]}`. The document and derived plain text are stored and
updated together in `product_descriptions`; product version controls concurrency. The
legacy `products.description` field remains for existing clients. New writes through
either description API keep it synchronized with the derived plain text. Migration 0011
backfills representable legacy descriptions into the new table and leaves oversized
legacy descriptions in the original field. Future frontend rendering must escape text
and render only the enumerated nodes and marks, using safe link attributes. Product
media is deferred and no embedded images, CSS, scripts, iframes, forms, or executable
content are part of this schema. FastAPI does not render HTML.

## Privileges and operations

Migration 0011 creates `attribute_definitions`, `attribute_choices`,
`category_attribute_assignments`, `product_attribute_values`, and
`product_descriptions`, owned by `commerce_migration`. `commerce_runtime` receives
`SELECT, INSERT` on each table. Its exact update columns are:

| Table | UPDATE columns |
| --- | --- |
| `attribute_definitions` | `name`, `help_text`, `status`, `version`, `updated_at`, `archived_at` |
| `attribute_choices` | `label`, `sort_position`, `status`, `version`, `updated_at`, `archived_at` |
| `category_attribute_assignments` | `removed_at` |
| `product_attribute_values` | `removed_at` |
| `product_descriptions` | `document`, `plain_text`, `updated_at` |

The migration grants no `DELETE`, `TRUNCATE`, sequence privileges, or access to
`commerce_auth`. It leaves previous authentication and pricing grants untouched.
Runtime audit records contain an action, store, actor, subject type, and subject ID;
they never contain attribute values or description content. Platform super-admin
actions preserve the platform authorization scope. API input cannot set store or actor.

The admin API under `/admin/stores/{store_id}` provides attribute definition listing,
creation, detail, safe metadata update and archival; choice listing, creation, update,
reorder and archival; category template read and replacement; product resolved template,
current values and replacement; and rich description read and update. Product reads use
`PRODUCT_READ`; all writes use `PRODUCT_MANAGE` and derive identity from authorization.
Category-template replacement deliberately reuses `PRODUCT_MANAGE`, the existing catalog
category management permission. An empty product-value replacement clears all optional
values; it is rejected when the product has a required resolved attribute.

Media, inventory, domains, themes, promotions, orders, analytics, public storefront
search, and the rich-text visual editor remain outside this phase.
