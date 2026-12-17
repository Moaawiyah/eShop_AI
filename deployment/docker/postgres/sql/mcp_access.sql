-- Lets the MCP role connect to one database and see its public schema (SHOP-082). Run by a
-- superuser after database.sql:  psql -v ON_ERROR_STOP=1 -v db=... -v mcp_user=... -f mcp_access.sql
\connect :"db"
GRANT CONNECT ON DATABASE :"db" TO :"mcp_user";
GRANT USAGE ON SCHEMA public TO :"mcp_user";
