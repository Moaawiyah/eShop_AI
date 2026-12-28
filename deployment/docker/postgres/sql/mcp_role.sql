-- Read-only role of the external MCP server (SHOP-082, ADR-0021). Run by a superuser with psql:
--   psql -v ON_ERROR_STOP=1 -v <name>=<value> ... -f mcp_role.sql    (variables: mcp_user, mcp_password)
-- Cluster-level; the role itself holds no privilege (create it once per cluster).
-- Table privileges are granted by migration 0023 (SELECT on the catalog tables and the
-- availability view); CONNECT and schema USAGE per database come from mcp_access.sql.
-- A failed statement is logged with its text, here a password (for example when a role exists already).
SET log_min_error_statement = panic;
CREATE ROLE :"mcp_user" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION CONNECTION LIMIT 5 PASSWORD
  :'mcp_password';
ALTER ROLE :"mcp_user" SET default_transaction_read_only = on;
ALTER ROLE :"mcp_user" SET statement_timeout = '5s';
