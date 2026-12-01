# PostgreSQL initialization (SHOP-022)

- `initdb/10-eshop.sh` runs once when the Compose data volume is created.
- `sql/roles.sql` creates the migration and application roles.
- `sql/database.sql` creates one database owned by the migration role and
  grants the application role data privileges only.

CI runs the same SQL files against its PostgreSQL service container. See
`docs/DEVELOPMENT.md` section 8 and ADR-0011.
