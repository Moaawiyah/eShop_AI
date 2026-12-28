-- Read-only role of the Watchdog (SHOP-090, ADR-0028). Run by a superuser with psql:
--   psql -v ON_ERROR_STOP=1 -v <name>=<value> ... -f watchdog_role.sql
-- Variables: watchdog_user, watchdog_password (read it with \getenv: arguments are visible to others).
-- Cluster-level; the role itself holds no privilege (create it once per cluster).
-- Migration 0028 grants SELECT on the few columns it needs; CONNECT and schema USAGE per database
-- come from watchdog_access.sql. The Watchdog opens two connections; the third covers a restart.
-- A failed statement is logged with its text, here a password (for example when a role exists already).
SET log_min_error_statement = panic;
CREATE ROLE :"watchdog_user" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS
  CONNECTION LIMIT 3 PASSWORD
  :'watchdog_password';
ALTER ROLE :"watchdog_user" SET default_transaction_read_only = on;
ALTER ROLE :"watchdog_user" SET statement_timeout = '2s';
