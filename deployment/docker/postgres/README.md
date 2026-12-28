# PostgreSQL initialization (SHOP-022)

- `initdb/10-eshop.sh` runs once when the Compose data volume is created.
- `sql/roles.sql` creates the migration and application roles.
- `sql/mcp_role.sql` and `sql/mcp_access.sql` create the SELECT-only role of the external MCP
  server (SHOP-082) when `MCP_POSTGRES_PASSWORD` is set; migration 0023 grants it the catalog tables.
- `sql/watchdog_role.sql` and `sql/watchdog_access.sql` create the read-only role of the Watchdog
  (SHOP-090) when `WATCHDOG_POSTGRES_PASSWORD` is set; migration 0028 grants it a few columns.
- `sql/database.sql` creates one database owned by the migration role and
  grants the application role data privileges only.

CI runs the same SQL files against its PostgreSQL service container. See
`docs/DEVELOPMENT.md` section 8 and ADR-0011.

The `eshop-data` Helm chart puts these files and `../redis/start-redis.sh` into ConfigMaps (SHOP-086). Trivy
(KSV-0109) reports a ConfigMap as a stored secret when a line has `password` directly followed by `=` or `:` and
some text. The scripts hold no secret, so they avoid that form, and the rule stays on for every ConfigMap.
Passwords reach `psql` through its environment (`\getenv`), not through its arguments.
