# Architecture overview

The platform begins as a modular monolith. The Next.js frontend, FastAPI backend, and background worker run as separate processes while business rules remain organized around explicit modules in one codebase.

## Goals

The platform will support visually distinct stores for apparel, electronics, and home textiles. Storefront appearance and product attributes will be configurable without copying application logic.

## Boundaries

- `frontend/` owns web rendering and browser interaction.
- `backend/` owns API validation, permissions, business rules, and persistence.
- `worker/` will execute asynchronous work through backend-defined application contracts.
- `infrastructure/` owns deployment configuration.

Future domains may include stores, catalog, inventory, promotions, imports, media, customers, and orders. They should remain modules within the monolith until a documented operational requirement justifies a service boundary.

## Store isolation

Every store-owned record must carry `store_id`. Requests, repository queries, background jobs, and imports must establish store context before accessing store-owned data. Platform-wide access is reserved for explicitly protected super-administrator operations.

