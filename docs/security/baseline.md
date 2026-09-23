# Security baseline

- Keep passwords, tokens, payment credentials, and other secrets out of source control.
- Commit only environment examples containing placeholder values.
- Validate external input at the API boundary with Pydantic schemas.
- Enforce authorization and store isolation in the backend for every protected operation.
- Treat the platform super-administrator role as a high-impact privilege with explicit checks and auditable use.
- Use a modern adaptive password hashing algorithm when authentication is introduced.
- Exclude secrets and sensitive customer or payment data from application logs.
- Restrict CORS to configured trusted origins. Wildcard origins are rejected by backend configuration.
- Keep dependencies updated and review lockfile changes.

Phase 2D implements bounded administrator authentication. See
[administrator authentication](admin-authentication.md) for initial account creation,
Argon2id password storage, opaque server-side sessions, secure cookies, CSRF,
rate limiting, lifecycle invalidation, and audit behavior.

Phase 2C adds the authorization core. See
[authorization core](authorization.md) for the permission matrix, verified-principal
boundary, current-state checks, role-assignment rules, transaction semantics, and
audit behavior. Phase 2D resolves that principal only from a valid server-side session.

Phase 3C applies that boundary to catalog administration. Store-owned category,
collection, product, and assignment operations derive ownership from the verified
context, use store-scoped queries, and preserve lifecycle and assignment history. See
[catalog taxonomy and product foundation](../database/catalog-foundation.md).

Phase 2B keeps platform privilege separate from store membership and limits the current
`platform_super_admin` assignment to one user at the database layer. This constraint is
not a substitute for explicit service-layer authorization when that role is managed.
The runtime database role can append and read audit logs but cannot update or delete
them. Audit fields must contain identifiers and safe event names only; never write
passwords, tokens, credentials, session material, request bodies, or payment data.

Audit authorization scope is explicit: platform/store events require a user actor,
store events require a target store, and platform events may also target a store.
System scope is reserved for automated events. Future authorization must check store,
user, and membership lifecycle status as described in the core schema document.
