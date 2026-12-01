#!/usr/bin/env bash
# Runs once, when the PostgreSQL data volume is first initialized (SHOP-022).
# Creates the migration and application roles and three databases:
#   POSTGRES_APP_DB (development), <db>_test (automated tests) and
#   <db>_perf (performance dataset, SHOP-028), so tests and performance data
#   never touch development data. Credentials come from .env via Compose.
set -euo pipefail

: "${POSTGRES_APP_DB:?}" "${POSTGRES_MIGRATION_USER:?}" "${POSTGRES_MIGRATION_PASSWORD:?}"
: "${POSTGRES_APP_USER:?}" "${POSTGRES_APP_PASSWORD:?}"

SQL_DIR=/opt/eshop/sql
run_psql() {
  psql -v ON_ERROR_STOP=1 --no-psqlrc --username "$POSTGRES_USER" --dbname postgres "$@"
}

run_psql -v migrator_user="$POSTGRES_MIGRATION_USER" \
  -v migrator_password="$POSTGRES_MIGRATION_PASSWORD" \
  -v app_user="$POSTGRES_APP_USER" -v app_password="$POSTGRES_APP_PASSWORD" \
  -f "$SQL_DIR/roles.sql"

for db in "$POSTGRES_APP_DB" "${POSTGRES_APP_DB}_test" "${POSTGRES_APP_DB}_perf"; do
  run_psql -v db="$db" -v migrator_user="$POSTGRES_MIGRATION_USER" \
    -v app_user="$POSTGRES_APP_USER" -f "$SQL_DIR/database.sql"
done
