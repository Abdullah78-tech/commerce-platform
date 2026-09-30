# Storefront frontend development

Phase 4A adds a hostname-resolved Next.js App Router storefront. The browser never sends
or selects a store identifier. Server Components read the incoming `Host`, validate it,
and pass it to the existing `/api/v1/storefront` API. The API remains the authority for
store resolution, publication readiness, currency, prices, media, variants, attributes,
availability, pagination, and related products.

## Local API mode

Copy `frontend/.env.example` to `frontend/.env.local` and set `API_BASE_URL` to the FastAPI
origin. The value is server-only: it must never use a `NEXT_PUBLIC_` prefix. Configure the
backend's explicit local domain aliases for the hostnames you intend to use, then run:

```powershell
pnpm --dir frontend dev --hostname 127.0.0.1 --port 3000
```

Open the configured hostname on port 3000. Store configuration is resolved from that
hostname and cannot be overridden by a route or query parameter.

The development bind address defaults to `127.0.0.1`. Override it with
`STOREFRONT_BIND_HOST` or `--hostname`; set the port with `PORT` or `--port`. Command-line
options take precedence over environment variables. Bind configuration controls only
the listening socket and is independent of both the browser-facing origin and the
server-only `API_BASE_URL`.

## Production hosting

The custom server is mandatory: it enforces `Vary: Host` as a hostname cache boundary
after every supported Node response-header operation. Production defaults to
`0.0.0.0:3000`, and can be configured with `STOREFRONT_BIND_HOST` and `PORT` or their
higher-precedence `--hostname` and `--port` command-line options. Invalid bind hosts and
ports stop startup rather than falling back.

Run production behind a TLS-terminating reverse proxy or load balancer, and forward the
validated public hostname without rewriting it to an internal service name. Deployment
must execute `pnpm --dir frontend start` (or the equivalent
`node frontend/scripts/start-storefront.mjs` entrypoint). A hosting provider's default
Next.js launcher must not bypass this server. Next.js standalone output is not compatible
with this custom-server deployment model.

## Safe visual previews

The repository includes clearly synthetic fixtures because a development database may
not contain public products. Fixture selection is exact-host only and is rejected when
`NODE_ENV=production`, even if the flag is accidentally enabled.

```powershell
pnpm --dir frontend dev:demo
```

Preview URLs:

- Electronics: `http://electronics.localhost:3000`
- Undergarments and beauty: `http://beauty.localhost:3000`
- Furniture: `http://furniture.localhost:3000`

Product-detail previews are available at `/products/axis-headphones`,
`/products/silk-balance-set`, and `/products/harbor-lounge-chair` on their corresponding
hosts. Unknown hosts are never assigned fixture content.

## Presentation boundary

The public store response does not yet include logos, typography, palette, editorial
copy, or a theme identifier. `frontend/src/storefront/themes.ts` is a typed presentation
adapter for the three Phase 4A brands. A future public store-branding response should
replace this adapter with validated tokens and asset URLs; it must remain hostname
resolved and must not expose administrative settings or internal identifiers.

The current API already returns a deterministic, store-scoped related-product list based
on shared categories, collections, and applicable public attributes. The frontend uses
that bounded result without customer tracking. A future recommendation endpoint can
replace this catalogue-similarity projection without changing components.

Public promotions are intentionally not shown because the public API does not expose an
authoritative promotion projection. Cart, checkout, payments, customer authentication,
orders, analytics, and writable storefront operations remain deferred. Quantity and cart
controls are visibly marked as previews and cannot submit a purchase.

Phase 4B replaces the hostname/slug presentation adapter whenever a validated published
configuration exists. Branding, controlled theme tokens, header/footer navigation, homepage
sections, favicon, and social metadata then come from the published public projection. Stores
without a published configuration retain the existing three development-safe presentation
presets. Configured header and footer children remain nested under their parents on desktop
and in the keyboard-managed mobile dialog. Configured image-with-text media always uses its
validated alt text; hero media uses validated alt text or an explicit decorative empty alt.
The UI never derives alt text from a URL or identifier. Policy destinations are not accepted
until the platform has a real store-scoped policy model and public route. Drafts and
administrative versions are never sent to the storefront client.

There is no standalone admin frontend yet. Phase 4C should add responsive desktop and mobile
preview frames to the established admin application, approved media/catalog pickers,
accessible token controls with contrast feedback, deterministic navigation and section
ordering, stale-version recovery, validation summaries, and an explicit publish action. The
preview must consume the safe preview projection and must not evaluate stored HTML, CSS, or
JavaScript.

## Caching and media

The server-only client keys conditional ETag state by API origin, normalized browser
hostname, and request path. It forwards `If-None-Match` only within that key, preventing
cross-domain cache reuse. The mandatory custom Next.js server preserves `Host` when the
framework adds, appends, removes, or commits its required router and compression values
to `Vary`; this prevents cross-domain cache reuse without discarding framework cache
keys. Public media is exposed through the local GET/HEAD-only `/media/{assetId}` proxy,
which validates opaque UUIDs, preserves Host, ETag, content type and cache policy, and
replaces upstream errors with generic responses.

## Validation and screenshots

Run the frontend checks from the repository root:

```powershell
pnpm frontend:format:check
pnpm frontend:lint
pnpm frontend:typecheck
pnpm frontend:test
pnpm frontend:build
pnpm e2e
```

Playwright starts a development-only fixture server and exercises desktop, tablet, and
mobile viewports. Desktop and mobile visual captures are written under
`frontend/test-results/phase4a-screenshots/`.
