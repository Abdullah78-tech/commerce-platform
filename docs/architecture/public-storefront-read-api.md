# Domain-resolved public storefront read API

Phase 3I-A exposes a read-only storefront projection under `/api/v1/storefront`. The
route shape never accepts a store identifier. A verified hostname is resolved to one
active, non-deleted store before any catalog query runs, and every repository query then
includes that authoritative store UUID. Public responses deliberately omit store UUIDs,
user and membership data, audit information, versions, storage keys, inventory locations,
and exact stock quantities.

Migration 0015 adds stored PostgreSQL `tsvector` columns and GIN indexes for bounded
storefront search. The existing globally unique normalized `store_domains.hostname`,
verification timestamp, soft-deletion marker, and indexed store relationship provide
the domain-resolution boundary.

## Domain and proxy resolution

The resolver accepts a single Host header, normalizes case and a trailing dot, removes a
valid TCP port, and converts valid international names to IDNA ASCII. It rejects user-info,
paths, query or fragment syntax, controls and whitespace, IP-literal bracket syntax,
invalid labels, invalid ports, duplicate Host fields, and ambiguous forwarded values.
Unknown, unverified, deleted, disabled, or ambiguous records all return the same generic
not-found response.

`Forwarded` and `X-Forwarded-Host` are ignored unless the immediate peer IP is listed in
`COMMERCE_TRUSTED_PROXY_ADDRESSES`. A trusted request may contain at most one value for
each header. If both are present, their normalized hosts must agree. The reverse proxy
must replace, rather than append to, inbound forwarding headers and connect directly to
the application from a configured IP. Production `COMMERCE_TRUSTED_HOSTS` must enumerate
the public storefront domains accepted by the ASGI host middleware.

Development aliases are explicit JSON mappings, for example:

```dotenv
COMMERCE_STOREFRONT_LOCAL_DOMAIN_MAP={"electronics.test":"electronics.example.com"}
```

Only normalized `localhost`, subdomains of `.localhost`, and `.test` aliases are accepted.
An alias not in the map fails closed. Any local mapping makes production configuration
invalid.

## Endpoint contracts

All endpoints are GET-only:

- `/api/v1/storefront` returns public store name, slug, canonical hostname, and the
  authoritative default currency with minor-unit metadata.
- `/categories` and `/categories/{slug}` provide active navigation and a count of publicly
  ready products.
- `/collections` and `/collections/{slug}` provide active collection navigation and a
  count of publicly ready products.
- `/products` provides bounded cursor pagination, search, category, collection, integer
  minor-unit price range, availability, and typed attribute filters. Sorting is `newest`,
  `name`, `price_asc`, or `price_desc`, always with UUID tie-breaking.
- `/products/{product_slug}` provides structured and plain-text descriptions, taxonomy,
  public attributes, active variants and selections, authoritative prices, ordered ready
  media, aggregate availability, and related products.
- `/products/{product_slug}/variants/{variant_id}` provides one variant only when its
  parent product is public in the same resolved store.
- `/media/{asset_id}` streams only a ready, non-archived asset with a current assignment
  to a public product or active variant in the resolved store.

Pages are limited to 50 records. Search is limited to 100 characters, cursors to 512
characters, and callers may submit at most ten typed attribute filters in `code:value`
form. Attribute definitions must be active and currently assigned to an active category
as filterable. Price input is a nonnegative integer minor-unit amount; neither price nor
currency is trusted from a browser.

Search uses PostgreSQL's `simple` full-text configuration over product name, short
description, and the sanitized plain-text product description. Terms use
`plainto_tsquery` semantics: words are combined as an AND query, and punctuation,
percent signs, underscores, and backslashes are treated as input text rather than SQL
wildcards or query operators. Both search branches include the resolved store UUID and
are index-supported: PostgreSQL can use the GIN search-vector index, a selective
store-key B-tree index, or combine bitmap indexes according to current statistics.
Operators must monitor normal PostgreSQL autovacuum/analyze health and include the GIN
indexes in routine index-bloat and reindex procedures.

Name cursors contain the exact `lower(name)` value returned by PostgreSQL, not a Python
Unicode approximation. Every sort also includes a stable UUID tie-breaker.

## Publication and readiness

A public product must be active, published, non-deleted, have a ready current primary
image, and have at least one active non-deleted variant with a positive price in the
store's active default price list and selected currency. Product and variant galleries
include only ready, non-archived assets on current assignments. Categories, collections,
option definitions, option values, attribute definitions, attribute choices, and their
assignments must be active and current. Availability is reduced across active inventory
locations to `in_stock`, `backorder`, or `out_of_stock`; quantities and locations are not
returned.

Administrative activation readiness remains the write-side gate. The public repository
also repeats the security-critical publication predicates so stale or independently
changed rows cannot become public merely because they were once ready.

An active child category remains visible when its parent is unavailable, but its
`parent_slug` is returned as `null`. Parent joins are store-scoped and require the parent
to be active and non-deleted, so an archived, deleted, or cross-store parent identifier
is never disclosed.

## Related products

Related products are selected from the same resolved store and the same public-readiness
query. The initial deterministic rank is the number of shared categories, then shared
collections, then applicable typed attribute definitions, followed by ascending product
UUID. The current product is excluded and the result is bounded to six. This is catalog
similarity only; there is no customer tracking or cross-domain personalization. A future
ranking revision may compare typed values and use aggregate order analytics without
changing the public isolation boundary.

## Cache and database boundaries

JSON and media responses use an ETag hashed with the resolved canonical domain. Responses
set `Vary: Host, Forwarded, X-Forwarded-Host`; generic errors are `no-store`. A CDN must
forward the original Host, strip untrusted forwarding headers, include Host in its cache
key, honor Vary, and never merge cache objects across canonical domains. Administrative
responses remain outside this public cache policy.

Every storefront response also sets `X-Content-Type-Options: nosniff` and an API-safe
content security policy of `default-src 'none'; base-uri 'none'; frame-ancestors 'none'`.
These headers are applied by a path-scoped outer middleware, including validation,
routing, trusted-host, dependency, and unexpected-error responses; non-storefront routes
are unaffected.

The public dependency uses a dedicated engine configured only by
`STOREFRONT_DATABASE_URL`. The URL must identify `commerce_storefront_app`; missing,
runtime, authentication, migration, malformed, or incorrect credentials fail closed and
there is no fallback. This LOGIN role has membership only in the NOLOGIN
`commerce_storefront` group. Every request still starts a PostgreSQL `READ ONLY`
transaction as an independent database-enforced defense.

Migration 0016 grants the group SELECT on only the 25 tables queried by the storefront
repository. It grants no authentication, user, membership, platform-role, audit,
promotion, administrative-currency, inventory-history, or selling-unit access. The group
and login have no write, sequence, business-function execution, ownership, CREATE, TEMP,
role-management, or elevated role attributes. Migration 0016 replaces legacy PUBLIC
execution on the four catalog guard functions with direct `commerce_runtime` execution
required by write-side variant validation. The login has no direct table grants.
`commerce_runtime` retains its
administrative modular-monolith grants, `commerce_auth` retains only its authentication
surface, and `PUBLIC` receives no table access. Alembic continues to use only its owner
URL. Downgrading 0016 revokes exactly the storefront SELECT grants and restores the 0015
table privilege state without deleting operator-managed roles.

## Deferred work

This phase does not add a frontend, themes, customer accounts, carts, checkout, orders,
public promotion preview or redemption, usage accounting, analytics, or mutations.
Persistent carts will later call the existing promotion evaluator with server-controlled
time, store identity, currency, and authoritative prices. Promotion calculation is not
performed by these public read endpoints.
