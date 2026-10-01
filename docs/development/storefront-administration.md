# Storefront administration

Phase 4C provides a responsive administration interface at
`/admin/stores/{storeId}/storefront`. The nested branding, theme, navigation, homepage,
and preview routes share one authenticated, store-scoped editor. The browser route selects
the requested store but does not establish ownership: FastAPI reloads the active principal,
store, membership or platform assignment and produces `StoreAccessContext` for every call.
An ordinary administrator cannot use a guessed store UUID to discover another store.

## Permissions and transport

Store owners and store administrators may read, save drafts, validate, preview, and
publish. Product managers, order managers, inventory managers, and viewers have the
existing presentation read permission but receive a disabled review-only editor. A
platform super administrator may select any active store through the same backend
authorization path. Frontend visibility is only a usability feature; backend
`product:read` and `storefront:manage` checks remain authoritative.

The browser calls a bounded same-origin `/api/admin` adapter. It accepts only login,
logout, the explicit storefront administration operations, and authenticated raster media
delivery. Mutations require an exact same-origin `Origin`, same-origin Fetch Metadata when
available, exactly one CSRF cookie, and an independently supplied matching `X-CSRF-Token`;
the adapter never synthesizes the header from the cookie. Login still requires origin checks,
and logout uses the full CSRF check. Request bodies are streamed through a one-megabyte limit.
Only the exact session and CSRF cookies cross the boundary. Redirects, unexpected media
types, unapproved cookies, and malformed upstream responses fail closed with generic errors.
Responses are private and `no-store`; media is limited to JPEG, PNG, and WebP. Production
must set the backend `API_BASE_URL` for this server-side adapter.

The `editor-context` response contains only the store display name, authorization scope,
role, and presentation capability. Media, products, categories, and collections use a
separate bounded search API with deterministic opaque cursors. Selected resources are
returned even outside the current page, while PostgreSQL rechecks store ownership and public
eligibility on every request. There is no fixed 100-resource ceiling. Both projections omit storage keys,
filesystem paths, database roles, audits, memberships, prices, inventory locations, user
identifiers, and historical revision identifiers.

`GET /api/v1/admin/stores` supplies the store chooser. Ordinary users see only active stores
with a current active membership. Platform super administrators may page and search all
active stores. Results contain only store ID, display name, slug, authorization scope, and
the caller's role; cursors are bound to the principal, authorization mode, and search.

## Editing workflow

- Branding supports the Phase 4B name, tagline, announcement, ready logo/compact/social
  media, support contacts, and allowlisted social destinations. A searchable, paginated
  thumbnail picker uses UUIDs from the authoritative resource API; arbitrary URLs and
  storage paths are unavailable.
- Theme editing starts from the electronics, beauty, or furniture preset. Administrators
  may change only the published palette and enumerated typography, button, radius, density,
  product-card, header, and footer tokens. Four live contrast checks report the 4.5:1 AA
  threshold. There is no CSS, JavaScript, font URL, markup, tracking, or open-ended token
  input.
- Header and footer navigation preserve deterministic order and allow one parent plus one
  child level. Buttons provide keyboard-accessible reordering in addition to pointer drag
  and drop. Items can be enabled, disabled, added, and removed. Internal links use only the
  Phase 4B destinations; external links repeat the backend's strict credential-free HTTPS
  validation. Policy destinations remain unavailable until a complete policy model exists.
- The homepage builder supports hero, announcement, featured products, featured categories,
  featured collections, image with text, trust features, and the newsletter placeholder.
  Each card can be expanded, duplicated with a new stable key, reordered, enabled, disabled,
  or removed. Products and taxonomy come from authoritative store-scoped selectors.

Hero media requires meaningful alt text or an explicit decorative choice. Image-with-text
media always requires trimmed, nonblank alt text. The interface never derives accessibility
text from a filename, UUID, path, or storage key. Logo accessibility uses the configured
store display name. Newsletter configuration is visible but remains non-submitting until a
store-scoped subscription and consent foundation exists.

## Preview, revisions, and concurrency

Preview reuses the public React renderers with a strict locally validated draft projection.
It supports desktop, tablet, and mobile frames, disables link navigation, and uses only
authenticated same-origin media. Draft data is not sent through a public storefront route,
an arbitrary iframe, or raw HTML. React escapes customer text and the editor never uses
`dangerouslySetInnerHTML`.

The editor loads all four draft sections concurrently and rejects inconsistent versions.
Saving is section-specific and only enabled after an effective local change. Backend no-op
semantics still decide whether a revision, version, or audit is created. Publishing is
disabled while edits are unsaved and requires a native modal confirmation with contained
focus, Escape/cancel behavior, focus restoration, and duplicate-submission prevention. A structured stale
conflict never overwrites the server: the administrator may discard local changes and reload,
or load the latest server version underneath the current edits and review them before saving.
Failed network, validation, authorization, save, and publish operations do not update the UI
as though they succeeded.

## Accessibility and operations

Controls use semantic headings, labels, fieldsets, lists, buttons, status regions, and
dialogs. Keyboard reorder actions parallel pointer drag and drop, focus indicators remain
visible, essential controls use AA contrast, and animations stop under
`prefers-reduced-motion`. The layout adapts its sidebar, forms, action bar, and preview frames
for desktop, tablet, and mobile widths.

Unsaved changes guard editor navigation, store switching, sign-out, browser history, reload,
and session-expiry sign-in links. Clean drafts do not prompt. Server routes reject malformed
store identifiers before constructing a browser client, and save responses are parsed as the
complete strict section contract before the local version advances.

Deployments must run the existing custom storefront server entrypoint so the hostname cache
boundary remains enforced. The administrator adapter and storefront share that same-origin
server, while the browser-facing origin, API origin, and server listen address remain
separate configuration. Run the application behind the documented TLS reverse proxy or load
balancer in production.
