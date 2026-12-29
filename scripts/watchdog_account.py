"""The Watchdog's account in PostgreSQL (SHOP-090, SHOP-091). A new volume gets it from initdb; a database from before the Watchdog
gets it here, by `scripts/cluster.sh secrets`, with the same files and rights. Without it the Watchdog calls the database failed, and
that alert silences others. It may be repeated: it sets the password, the limits and the rights of this one role again."""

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
ROLE, DATABASE = "eshop_watchdog", "eshop"
# Through the socket inside the pod, where the server asks the superuser for no password.
PSQL = ("psql", "--no-psqlrc", "--quiet", "--tuples-only", "--no-align", "--set=ON_ERROR_STOP=1", "--username=postgres",
        "--dbname=postgres", "--file=-")  # fmt: skip
OPEN = "open to everyone"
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


def statements(password: str) -> str:
    """For psql's standard input. The first line keeps the statements out of the server log, also when one of them fails."""
    if not re.fullmatch(r"[0-9a-f]{48}", password) or password.endswith("\n"):
        raise ValueError("unexpected password format")
    create, access = ((SQL / name).read_text(encoding="utf-8") for name in ("watchdog_role.sql", "watchdog_access.sql"))
    if create.count("CREATE ROLE ") != 1:
        raise RuntimeError("watchdog_role.sql does not create exactly one role")
    grants = "\n".join(f"GRANT SELECT ({names}) ON {table} TO {ROLE};" for table, names in columns().items())
    return rf"""SET log_statement = 'none'; SET log_min_error_statement = 'panic'; SET log_min_duration_statement = -1;
\set watchdog_user {ROLE}
\set watchdog_password '{password}'
\set db {DATABASE}
BEGIN;
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'watchdog_user') AS missing \gset
\if :missing
{create}
\else
{create.replace("CREATE ROLE ", "ALTER ROLE ")}
\endif
COMMIT;
\unset watchdog_password
{access}
\set granted false
SELECT to_regclass('public.alembic_version') IS NOT NULL AS migrated \gset
\if :migrated
SELECT coalesce(max(version_num) >= '{MIGRATION.name[:4]}', false) AS granted FROM alembic_version \gset
\endif
\if :granted
BEGIN;
{grants}
COMMIT;
\endif
SELECT '{OPEN}' WHERE has_database_privilege('public', 'postgres', 'CONNECT') OR has_function_privilege('public', 'lo_creat(integer)', 'EXECUTE');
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
