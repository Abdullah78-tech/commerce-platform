# Storefront presentation configuration

Phase 4B adds controlled, store-scoped branding, theme, navigation, and homepage
configuration. It does not provide arbitrary HTML, CSS, JavaScript, tracking snippets,
component names, imports, expressions, or remote media URLs.

## Revision and publishing lifecycle

`storefront_configuration_revisions` stores immutable full documents. Every effective
draft edit inserts a revision; prior navigation and homepage assignments remain available
as history. `storefront_configurations` contains the current draft pointer, the optional
published pointer, an optimistic version, and publication timestamps. Publishing validates
the current draft and advances the published pointer in the same transaction as its
identifier-only audit event. Draft changes never change the public pointer.

Valid no-ops create no revision, audit event, or version change. Stale versions return a
structured `409` response. Failed validation, persistence, publication, or audit work rolls
back as one transaction. A database guard prevents either pointer from moving backward and
prevents a published pointer from being cleared. The last valid published revision therefore
remains live until a later draft publishes successfully.

`storefront_revision_references` records immutable historical resource references with
composite `(store_id, id)` foreign keys. Cross-store media, product, category, and collection
references cannot be persisted. Draft updates and publication both require referenced media
to remain ready, taxonomy to remain active, and products to remain publicly ready with a
default price and ready primary media.

## Branding and media

Branding supports a display name, tagline, optional announcement, ready logo/favicon/social
image assets, support email and E.164 phone number, and one validated HTTPS link per supported
social platform. Requests accept media UUIDs only. Storage keys, filesystem paths, public
URLs, store identifiers, and owner identifiers are forbidden by strict request models.

Published asset responses contain only the same-origin storefront media URL, raster MIME
type, and bounded dimensions. SVG, pending, failed, archived, foreign-store, and oversized
media cannot publish. Homepage media accessibility is configured separately from the opaque
asset identity: image-with-text media requires trimmed nonblank alt text of at most 300
characters, while hero media requires either equivalent alt text or an explicit
`decorative: true` declaration that renders `alt=""`. Filenames, storage keys, and identifiers
are never used to infer alt text. Logo alt text may use the published store display name.

## Controlled themes and accessibility

Themes contain only these enumerated token groups:

- preset: `electronics`, `beauty`, `furniture`, or `custom`;
- typography: `modern`, `editorial`, or `geometric`;
- button, corner-radius, spacing-density, product-card, header, and footer presets;
- seven six-digit color tokens for backgrounds, text, controls, and borders.

The electronics, beauty, and furniture presets remain safe defaults. Customer text,
secondary text, surface text, and primary-control text must meet a WCAG contrast ratio of
at least 4.5:1. Adding a token requires coordinated backend validation, public projection,
frontend contract validation, accessibility testing, and documentation.

## Navigation URL policy

Header and footer navigation preserve list order, allow at most two levels, and have bounded
item counts and unique stable keys. Draft items have an explicit enabled state; disabled
parents and children remain in immutable history but are omitted from preview and public
projection. Internal destinations are limited to home, product list,
product, category, collection, and search routes. Policy links are intentionally unavailable
until a complete store-scoped policy-content model and public route exist. Resource destinations use
store-scoped identifiers in drafts and safe slugs in the public projection.

External destinations must be explicit HTTPS URLs without credentials, fragments,
non-standard ports, whitespace, backslashes, ASCII control characters, or encoded control
characters. Protocol-relative, HTTP, `javascript:`, `data:`, `file:`, malformed IPv6,
invalid-port, and credential-bearing values are rejected. The frontend repeats the same
fail-closed checks before rendering the public projection.

The authenticated Phase 4C editor obtains media and resource selectors from a separate
store-scoped, searchable, cursor-paginated API. The small `editor-context` projection carries
only store name and authorization capability. Ready media, active taxonomy, and publicly ready
products are re-evaluated authoritatively in PostgreSQL, including selections outside the
current page. The projections contain no storage,
audit, membership, user, database-role, or revision-history details. See
[Storefront administration](../development/storefront-administration.md).

## Homepage section policy

The allowed discriminated section types are `hero`, `announcement`, `featured_products`,
`featured_categories`, `featured_collections`, `image_with_text`, `trust_features`, and the
non-submitting `newsletter` placeholder. Every type has bounded text, item, media, and link
fields. Unknown sections and fields fail validation. Disabled sections remain in draft
history but are absent from the public projection. Rendering uses React text escaping and
never executes stored markup. Header and footer render the configured two-level hierarchy as
nested semantic lists in deterministic order; children remain visibly associated with their
parents in desktop and keyboard-trapped mobile navigation.

## Authorization, preview, and database boundary

All assigned store roles may read drafts through `product:read`. Only store owners, store
admins, and platform super administrators receive `storefront:manage`; store-scoped access
continues to come solely from `StoreAccessContext`. Cross-store failures disclose no shared
application or database details.

Preview returns the same identifier-free safe projection used publicly and executes no
stored code. A future Phase 4C admin interface should provide responsive desktop/mobile
frames, version-conflict recovery, token controls with live contrast feedback, approved
resource pickers, deterministic drag ordering, validation summaries, and explicit publish
confirmation. It must use these APIs rather than implement a separate configuration format.

Authenticated operations live under `/api/v1/admin/stores/{store_id}/storefront`. The API
provides `GET` and `PUT` operations for each of `branding/draft`, `theme/draft`,
`navigation/draft`, and `homepage/draft`; `POST /validate`; `GET /preview`; `POST /publish`;
and `GET /published`. Draft writes and publishing carry an expected version. Preview and
validation never mutate state, and there is no public presentation mutation route.

Migration 0017 grants `commerce_runtime` SELECT, required column-level INSERT, and narrow
configuration-pointer UPDATE privileges. It grants `commerce_storefront` SELECT only on the
security-barrier `storefront_published_configurations` view. The storefront login cannot read
draft tables. `commerce_auth`, `commerce_storefront_app`, and PUBLIC receive no direct access.
Neither runtime nor storefront receives DELETE, TRUNCATE, CREATE, TEMP, ownership, sequence,
or presentation-trigger function privileges.

## Cache behavior

The public configuration response remains hostname-resolved and includes the published
projection in its domain-separated ETag body. A successful publish changes that body and its
ETag while preserving `Vary: Host, Forwarded, X-Forwarded-Host`. Existing cache lifetimes
therefore bound propagation without allowing cross-domain cache reuse.
