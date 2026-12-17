-- Read-only role of the external MCP server (SHOP-082, ADR-0021). Run by a superuser with psql:
--   psql -v ON_ERROR_STOP=1 -v mcp_user=... -v mcp_password=... -f mcp_role.sql
-- Cluster-level; the role itself holds no privilege (create it once per cluster).
-- Table privileges are granted by migration 0023 (SELECT on the catalog tables and the
-- availability view); CONNECT and schema USAGE per database come from mcp_access.sql.
CREATE ROLE :"mcp_user" LOGIN PASSWORD :'mcp_password'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION CONNECTION LIMIT 5;
ALTER ROLE :"mcp_user" SET default_transaction_read_only = on;
ALTER ROLE :"mcp_user" SET statement_timeout = '5s';
