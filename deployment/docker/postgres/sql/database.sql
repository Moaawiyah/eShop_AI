-- One application database (SHOP-022, ADR-0011). Run by a superuser with psql:
--   psql -v ON_ERROR_STOP=1 -v db=... -v migrator_user=... -v app_user=... -f database.sql
-- The migration role owns the database and its public schema (DDL, trusted
-- extensions such as pg_trgm). The application role only reads and writes
-- data in tables the migration role creates.
CREATE DATABASE :"db" OWNER :"migrator_user";
\connect :"db"
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"db" TO :"app_user";
ALTER SCHEMA public OWNER TO :"migrator_user";
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO :"app_user";
-- The application stores no large objects; without this every role could, also the read-only ones.
REVOKE EXECUTE ON FUNCTION lo_creat(integer), lo_create(oid), lo_from_bytea(oid, bytea) FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE :"migrator_user" IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migrator_user" IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO :"app_user";
