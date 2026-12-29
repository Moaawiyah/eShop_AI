"""The Watchdog's account in PostgreSQL (SHOP-090, SHOP-091). A new volume gets it from initdb; a database from before the Watchdog
gets it here, by `scripts/cluster.sh secrets`, with the same files and rights. Without it the Watchdog calls the database failed, and
that alert silences others. It may be repeated: it sets the password, the limits and the settings of this one role again.

The superuser never enters the database of the application: the migration role owns that one and could have put a function or a view in
its way. Whatever happens there, happens as the migration role."""

from __future__ import annotations

import ast
import json
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cluster_proofs.core import Target

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SQL = REPO / "deployment" / "docker" / "postgres" / "sql"
MIGRATION = REPO / "backend" / "migrations" / "versions" / "0028_watchdog_reader_grants.py"
ROLE, DATABASE, OWNER = "eshop_watchdog", "eshop", "eshop_migrator"
# Through the socket inside the pod, where the server asks for no password.
PSQL = ("psql", "--no-psqlrc", "--quiet", "--tuples-only", "--no-align", "--set=ON_ERROR_STOP=1", "--file=-")
SUPERUSER = (*PSQL, "--username=postgres", "--dbname=postgres")
AS_OWNER = (*PSQL, f"--username={OWNER}", f"--dbname={DATABASE}")
OPEN = "open to everyone"
SAFE = "SET search_path = pg_catalog, pg_temp;"
# Runs in the pod of the Watchdog, with its own password, and says one word: never the text of an error.
PROBE = """
import json, os, sys, psycopg
e = os.environ
try:
    with psycopg.connect(host=e["POSTGRES_HOST"], port=e["POSTGRES_PORT"], dbname=e["POSTGRES_DB"], user=e["WATCHDOG_POSTGRES_USER"],
                         password=e["WATCHDOG_POSTGRES_PASSWORD"], connect_timeout=5) as connection:
        for table, columns in json.loads(sys.argv[1]).items():
            connection.execute(f"SELECT {columns} FROM {table} LIMIT 0")
    word = "ok"
except psycopg.Error as error:
    refused = any(text in str(error) for text in ("authentication failed", "not permitted to log in", "permission denied for database"))
    word = "refused" if refused else "rights" if error.sqlstate == "42501" else type(error).__name__
print(word)
"""


def columns() -> dict[str, str]:
    """Table -> columns, as migration 0028 grants them when the role exists at that moment."""
    for node in ast.parse(MIGRATION.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and [ast.unparse(target) for target in node.targets] == ["COLUMNS"]:
            found: dict[str, str] = ast.literal_eval(node.value)
            return found
    raise RuntimeError(f"{MIGRATION.name} has no COLUMNS")


def unexpected() -> str:
    """For AS_OWNER, changes nothing: one line for each membership, owned object or right that a new account does not have."""
    known = ", ".join(f"('{table}', '{name.strip()}')" for table, names in columns().items() for name in names.split(","))
    ours = f"('{DATABASE}', '{DATABASE}_test', '{DATABASE}_perf')"  # a new volume opens all three
    return f"""{SAFE}
WITH me AS (SELECT oid FROM pg_roles WHERE rolname = '{ROLE}'),
known AS (SELECT a.attrelid, a.attnum FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
          WHERE c.relnamespace = to_regnamespace('public') AND (c.relname, a.attname) IN ({known})),
uses AS (SELECT d.*, b.datname FROM pg_shdepend d JOIN me ON d.refobjid = me.oid LEFT JOIN pg_database b ON b.oid = d.dbid
         WHERE d.refclassid = 'pg_authid'::regclass)
SELECT 'member: ' || m.roleid::regrole || ' and ' || m.member::regrole FROM pg_auth_members m, me WHERE me.oid IN (m.roleid, m.member)
UNION ALL
SELECT CASE deptype WHEN 'o' THEN 'owns: ' ELSE 'right on: ' END || coalesce(pg_describe_object(classid, objid, objsubid), 'something')
       || coalesce(' in the database ' || datname, '')
FROM (SELECT classid, deptype, datname, CASE WHEN datname IS NULL OR datname = current_database() THEN objid END AS objid, objsubid FROM uses u
      WHERE deptype = 'o' OR NOT (
        (dbid = 0 AND classid = 'pg_database'::regclass AND objid IN (SELECT oid FROM pg_database WHERE datname IN {ours}))
        OR (classid = 'pg_namespace'::regclass AND datname IN {ours} AND objid = CASE WHEN datname = current_database() THEN to_regnamespace('public') ELSE 2200 END)
        OR (datname = current_database() AND classid = 'pg_class'::regclass AND EXISTS (SELECT 1 FROM known k WHERE (k.attrelid, k.attnum) = (u.objid, u.objsubid)))
      )) extra
UNION ALL
SELECT 'right: ' || g.privilege_type || CASE WHEN g.is_grantable THEN ', and may pass it on,' ELSE '' END || ' on ' || g.what FROM (
  SELECT x.*, 'database ' || datname AS what, 'CONNECT' AS good FROM pg_database, aclexplode(datacl) x
  UNION ALL SELECT x.*, 'schema public', 'USAGE' FROM pg_namespace, aclexplode(nspacl) x WHERE nspname = 'public'
  UNION ALL SELECT x.*, 'column ' || attname, 'SELECT' FROM pg_attribute JOIN known USING (attrelid, attnum), aclexplode(attacl) x
) g JOIN me ON g.grantee = me.oid WHERE g.privilege_type <> g.good OR g.is_grantable;
"""


def role(password: str) -> str:
    """For SUPERUSER. The first line keeps the statements out of the server log, also when one of them fails."""
    if not re.fullmatch(r"[0-9a-f]{48}", password) or password.endswith("\n"):
        raise ValueError("unexpected password format")
    create = (SQL / "watchdog_role.sql").read_text(encoding="utf-8")
    if create.count("CREATE ROLE ") != 1:
        raise RuntimeError("watchdog_role.sql does not create exactly one role")
    return rf"""SET log_statement = 'none'; SET log_min_error_statement = 'panic'; SET log_min_duration_statement = -1;
{SAFE}
\set watchdog_user {ROLE}
\set watchdog_password '{password}'
BEGIN;
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'watchdog_user') AS missing \gset
\if :missing
{create}
\else
ALTER ROLE :"watchdog_user" RESET ALL;
SELECT format('ALTER ROLE %I IN DATABASE %I RESET ALL', :'watchdog_user', d.datname) FROM pg_db_role_setting s
  JOIN pg_database d ON d.oid = s.setdatabase WHERE s.setrole = (SELECT oid FROM pg_roles WHERE rolname = :'watchdog_user') \gexec
SELECT format('ALTER ROLE %I VALID UNTIL %L', rolname, 'infinity') FROM pg_roles WHERE rolname = :'watchdog_user' AND rolvaliduntil < 'infinity' \gexec
{create.replace("CREATE ROLE ", "ALTER ROLE ")}
\endif
COMMIT;
"""


def rights() -> str:
    """For AS_OWNER: into the database, its schema, and the columns if the migration that grants them has already run."""
    access = (SQL / "watchdog_access.sql").read_text(encoding="utf-8")
    grants = "\n".join(f"GRANT SELECT ({names}) ON public.{table} TO {ROLE};" for table, names in columns().items())
    return rf"""{SAFE}
\set watchdog_user {ROLE}
\set db {DATABASE}
\set granted false
SELECT to_regclass('public.alembic_version') IS NOT NULL AS migrated \gset
\if :migrated
SELECT EXISTS (SELECT 1 FROM public.alembic_version WHERE version_num >= '{MIGRATION.name[:4]}') AS granted \gset
\endif
SELECT '{OPEN}' WHERE has_database_privilege('public', 'postgres', 'CONNECT') OR has_function_privilege('public', 'lo_creat(integer)', 'EXECUTE');
{access}
\if :granted
BEGIN;
{grants}
COMMIT;
\endif
"""


def problems(target: Target, namespace: str) -> list[str]:
    """Can the Watchdog read what it watches, with the password it runs with? Changes nothing."""
    run = target.kubectl("-n", namespace, "exec", "deployment/watchdog", "--", "python", "-c", PROBE, json.dumps(columns()), check=False)
    word = run.stdout.strip()
    if word == "ok":
        return []
    if word in ("refused", "rights"):
        return [f"watchdog: its account in the database is missing or cannot be used ({word}), so it reports the database as failed and "
                "other alerts stay silent. Repair it: scripts/cluster.sh secrets"]  # fmt: skip
    return [f"watchdog: it cannot read the database ({word})" if word else "watchdog: it did not answer whether it can read the database"]
