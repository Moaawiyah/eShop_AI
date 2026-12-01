-- Local and CI database roles (SHOP-022, ADR-0011). Run by a superuser with psql:
--   psql -v ON_ERROR_STOP=1 -v migrator_user=... -v migrator_password=...
--        -v app_user=... -v app_password=... -f roles.sql
-- Neither role is a superuser or may create databases or roles.
CREATE ROLE :"migrator_user" LOGIN PASSWORD :'migrator_password'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
CREATE ROLE :"app_user" LOGIN PASSWORD :'app_password'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
