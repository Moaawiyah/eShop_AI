-- Local and CI database roles (SHOP-022, ADR-0011). Run by a superuser with psql:
--   psql -v ON_ERROR_STOP=1 -v <name>=<value> ... -f roles.sql
-- Variables: migrator_user, migrator_password, app_user, app_password.
-- Neither role is a superuser or may create databases or roles.
CREATE ROLE :"migrator_user" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD
  :'migrator_password';
CREATE ROLE :"app_user" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD
  :'app_password';
