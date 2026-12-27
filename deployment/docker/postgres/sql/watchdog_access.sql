-- Lets the Watchdog role connect to one database and see its public schema (SHOP-090). Run by a
-- superuser after database.sql:
--   psql -v ON_ERROR_STOP=1 -v db=... -v watchdog_user=... -f watchdog_access.sql
\connect :"db"
GRANT CONNECT ON DATABASE :"db" TO :"watchdog_user";
GRANT USAGE ON SCHEMA public TO :"watchdog_user";
