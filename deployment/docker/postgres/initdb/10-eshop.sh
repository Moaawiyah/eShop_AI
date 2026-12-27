#!/usr/bin/env bash
# Runs once, when the PostgreSQL data volume is first initialized (SHOP-022).
# Creates the migration and application roles and three databases:
#   POSTGRES_APP_DB (development), <db>_test (automated tests) and
#   <db>_perf (performance dataset, SHOP-028), so tests and performance data
#   never touch development data. Credentials come from .env via Compose.
# When MCP_POSTGRES_PASSWORD is set, also creates the read-only role of the external MCP
# server (SHOP-082); without it the role is not created and the MCP server cannot start.
# WATCHDOG_POSTGRES_PASSWORD does the same for the read-only role of the Watchdog (SHOP-090).
set -euo pipefail

for required in POSTGRES_APP_DB POSTGRES_MIGRATION_USER POSTGRES_MIGRATION_PASSWORD \
  POSTGRES_APP_USER POSTGRES_APP_PASSWORD; do
  if [ -z "$(printenv "$required")" ]; then echo "$required must be set" >&2; exit 1; fi
done

SQL_DIR=/opt/eshop/sql
run_psql() {
  psql -v ON_ERROR_STOP=1 --no-psqlrc --username "$POSTGRES_USER" --dbname postgres "$@"
}

# psql reads the passwords from the environment itself: arguments are visible in the process list.
run_psql -v migrator_user="$POSTGRES_MIGRATION_USER" -v app_user="$POSTGRES_APP_USER" \
  -c '\getenv migrator_password POSTGRES_MIGRATION_PASSWORD' \
  -c '\getenv app_password POSTGRES_APP_PASSWORD' \
  -f "$SQL_DIR/roles.sql"

MCP_USER="${MCP_POSTGRES_USER:-eshop_mcp_reader}"
if [ -n "$(printenv MCP_POSTGRES_PASSWORD)" ]; then
  run_psql -v mcp_user="$MCP_USER" -c '\getenv mcp_password MCP_POSTGRES_PASSWORD' -f "$SQL_DIR/mcp_role.sql"
fi
WATCHDOG_USER="${WATCHDOG_POSTGRES_USER:-eshop_watchdog}"
if [ -n "$(printenv WATCHDOG_POSTGRES_PASSWORD)" ]; then
  run_psql -v watchdog_user="$WATCHDOG_USER" \
    -c '\getenv watchdog_password WATCHDOG_POSTGRES_PASSWORD' -f "$SQL_DIR/watchdog_role.sql"
fi

for db in "$POSTGRES_APP_DB" "${POSTGRES_APP_DB}_test" "${POSTGRES_APP_DB}_perf"; do
  run_psql -v db="$db" -v migrator_user="$POSTGRES_MIGRATION_USER" \
    -v app_user="$POSTGRES_APP_USER" -f "$SQL_DIR/database.sql"
  if [ -n "$(printenv MCP_POSTGRES_PASSWORD)" ]; then
    run_psql -v db="$db" -v mcp_user="$MCP_USER" -f "$SQL_DIR/mcp_access.sql"
  fi
  if [ -n "$(printenv WATCHDOG_POSTGRES_PASSWORD)" ]; then
    run_psql -v db="$db" -v watchdog_user="$WATCHDOG_USER" -f "$SQL_DIR/watchdog_access.sql"
  fi
done
