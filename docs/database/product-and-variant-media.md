# Phase 3F: product and variant media

## Schema and lifecycle

Migration `0012` adds `media_assets`, `product_media_assignments`, and
`variant_media_assignments`. All three tables are store-owned. Assets have UUIDv7 IDs,
an actor ID, a server-generated opaque storage key, safe MIME type, SHA-256 checksum of
the stored image, stored byte size, dimensions, version, and timestamps. The database
stores no image bytes. Asset states are `processing`, `ready`, `failed`, and `archived`.
Failures expose only a bounded classification such as `invalid_image` or
`storage_failure`; raw content, paths, and exception details are never audited.

Archival is irreversible through the administrator API. An asset currently assigned to
an active product, including through a variant gallery, cannot be archived. Archived
assets remain available as historical records but cannot be assigned again or served by
the authenticated content endpoint. A failed or processing asset cannot be assigned.

Product and variant assignments preserve history with `assigned_at` and `removed_at`.
Composite foreign keys bind products, variants, and assets to the same store. Current
product assignments have unique positions and asset IDs, and a partial unique index
permits at most one current primary image. Product galleries require exactly one primary
when nonempty; drafts may have no images. Variant galleries are optional and have no
primary flag. Order is the request list order, stored as positions starting at zero and
read with the assignment ID as a stable tie-breaker. Alt text is trimmed, required, and
limited to 300 characters.

All gallery changes use the store → product → variant/asset lock order and optimistic
product or variant versions. A valid identical request changes no version or audit row.
Removing or replacing an assignment marks the old row as removed and inserts a new
current row. Failed writes and their audit rows roll back in the same database
transaction. Active products may change galleries only when the resulting gallery has a
ready, available primary image. Product activation requires this image and otherwise
returns `PRODUCT_MEDIA_MISSING` or `PRODUCT_MEDIA_UNAVAILABLE`; existing variant,
pricing, currency, and attribute blockers still apply.

The runtime role receives SELECT and INSERT plus only the UPDATE columns needed for
asset state transitions and assignment removal. It receives no media DELETE, TRUNCATE,
ownership, schema CREATE, or sequence privileges. `commerce_auth` and `PUBLIC` receive
no media-table privileges.

## Upload and image safety

The administrator uploads a raw image body to
`POST /api/v1/admin/stores/{store_id}/media` with `Content-Type` and
`X-Media-Filename`. The filename is used only to check its extension; it is never used
as a storage path or persisted. The authenticated read endpoint is
`GET /api/v1/admin/stores/{store_id}/media/{asset_id}/content`. Product and variant
gallery endpoints use asset IDs. No public storefront URL or route exists in this phase.

Only JPEG, PNG, and WebP are supported. Declared MIME type, filename extension,
signature, and Pillow's decoded format must agree. SVG, HTML, scripts, executables,
animated images, malformed files, and unsupported formats are rejected. The input and
generated output must each fit within `COMMERCE_MEDIA_UPLOAD_MAX_BYTES`, which defaults
to 5 MiB and cannot exceed 5 MiB. The service checks raw input size before decoding,
storage, database writes, or audit creation; the sanitizer checks the re-encoded size
before storage. An image whose re-encoded bytes exceed the configured limit is rejected
even when its input bytes fit. Dimensions are limited to 4096 pixels per
side and 16 million decoded pixels. Decoding and re-encoding run in a child process
with a 10-second default hard deadline. Accepted images are rebuilt from decoded
pixels and re-encoded, removing EXIF and ancillary metadata. Errors returned to clients
contain only safe classifications. Requests, audit rows, and API responses never expose
local filesystem paths, storage keys, or uploaded bytes.

Gallery replacement verifies each selected asset's stored size and checksum in a worker
thread, one asset at a time. Product readiness verifies its primary image there as well,
so filesystem checks do not pause the API event loop. Missing or changed files remain
unavailable for assignment and block activation.

## Storage configuration and recovery

The `MediaStorage` interface separates key generation, writing, reading, availability,
and deletion from the media service. Phase 3F implements guarded local storage only.
Development defaults to `backend/.local-media`, which is ignored by Git; set
`COMMERCE_MEDIA_LOCAL_ROOT` to an explicit protected path if preferred. The provider
rejects traversal keys and symlinked roots, writes with exclusive temporary files,
installs completed files without overwriting existing names, and removes temporary
files after success or failure.

Production startup rejects local media unless
`COMMERCE_MEDIA_ALLOW_LOCAL_IN_PRODUCTION=true` and
`COMMERCE_MEDIA_LOCAL_ROOT` is an absolute, nonsymlinked path outside the repository
and system temporary directory. Deploy it as a private persistent volume accessible
only to the API identity. Never mount it beneath a static web root or expose it through
a web server. The local provider is an explicit deployment choice, not a default
production configuration. Production local storage is supported on POSIX hosts only;
the provider checks that the root is owned by the API identity and has owner-only
permissions. Configure the body and processing limits within the bounds
in the backend settings.

Back up media files together with the database, using a consistent point-in-time or a
quiesced write window. Database commit and filesystem installation cannot be fully
atomic. If a commit fails after a file was installed, an orphan may remain. Periodic
recovery should enumerate storage keys, compare them with `media_assets` records,
quarantine unreferenced files for a grace period, and remove only confirmed orphans.
Never delete a file referenced by a ready or historical asset during ordinary gallery
edits. Reconcile missing ready files as operational incidents; readiness blocks their
use. Retention and deletion policy for archived files should be defined before adding
physical cleanup.

An object-storage provider and CDN delivery can be added behind the same interface in
a later phase. That integration must preserve server-generated keys, per-store access
checks, validated image derivatives, and private origin access. The schema reserves an
`object` provider label, but this phase deliberately has no object-storage adapter or
public URL generation.
