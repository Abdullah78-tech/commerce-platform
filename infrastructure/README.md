# Infrastructure

Deployment configuration belongs in this directory. Local PostgreSQL and Valkey services are defined in the repository-level `compose.yaml`.

`postgres/10-roles.sql` initializes separate migration-owner and restricted runtime
roles on the first start of PostgreSQL 18.6 Bookworm. It does not rerun on existing
data directories. See [database roles and initialization](../docs/database/roles.md).
