"""The Watchdog's account in an existing database (SHOP-091) against a real, throwaway PostgreSQL container (needs Docker).

The database is made by the script of the repository, once with the Watchdog and once as before SHOP-090. Afterwards both must
give its account the same rights. The container publishes no port."""

from __future__ import annotations

import re
import secrets
import subprocess
import sys
import time
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import watchdog_account
from cluster_proofs.core import REPO

IMAGE = re.search(r"image: (postgres:\S+)", (REPO / "compose.yaml").read_text(encoding="utf-8"))[1]  # type: ignore[index]
FOLDER = REPO / "deployment" / "docker" / "postgres"
PASSWORD, OTHER = "ab" * 24, "cd" * 24
TABLES = """CREATE TABLE alembic_version (version_num varchar(32)); INSERT INTO alembic_version VALUES ('{version}');
CREATE TABLE jobs (id int, status text, attempts int, run_at int, locked_until int, started_at int, finished_at int,
  dead_lettered_at int, discarded_at int, payload text);
CREATE TABLE job_schedule_slots (schedule_name text, slot_start int, note text);
CREATE TABLE worker_heartbeats (started_at int, last_beat_at int, state text, worker_name text);
CREATE TABLE users (email text);"""
RIGHTS = """SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolinherit, rolreplication, rolbypassrls, rolconnlimit, rolconfig,
  coalesce(rolvaliduntil, 'infinity')
  FROM pg_roles WHERE rolname = 'eshop_watchdog';
SELECT count(*) FROM pg_auth_members WHERE 'eshop_watchdog'::regrole IN (roleid, member);
SELECT table_name, column_name, privilege_type FROM information_schema.column_privileges WHERE grantee = 'eshop_watchdog' ORDER BY 1, 2, 3;
SELECT datname FROM pg_database WHERE has_database_privilege('eshop_watchdog', oid, 'CONNECT') AND datname !~ '_(test|perf)$' ORDER BY 1;
SELECT has_schema_privilege('eshop_watchdog', 'public', 'USAGE'), has_schema_privilege('eshop_watchdog', 'public', 'CREATE');"""


class Postgres:
    def __init__(self, watchdog: bool) -> None:
        values = {"POSTGRES_PASSWORD": secrets.token_hex(8), "POSTGRES_APP_DB": "eshop", "POSTGRES_APP_USER": "eshop_app",
                  "POSTGRES_APP_PASSWORD": "app", "POSTGRES_MIGRATION_USER": "eshop_migrator", "POSTGRES_MIGRATION_PASSWORD": "migrator"}  # fmt: skip
        if watchdog:
            values["WATCHDOG_POSTGRES_PASSWORD"] = PASSWORD
        self.id = self.docker("run", "-d", "--rm", *(part for item in values.items() for part in ("-e", "=".join(item))),
                              "-v", f"{FOLDER}/initdb:/docker-entrypoint-initdb.d:ro", "-v", f"{FOLDER}/sql:/opt/eshop/sql:ro", IMAGE)  # fmt: skip
        deadline = time.monotonic() + 90
        while subprocess.run(["docker", "exec", self.id, "pg_isready", "-h", "127.0.0.1", "-q"], check=False).returncode:
            assert time.monotonic() < deadline, "PostgreSQL did not start"
            time.sleep(0.5)

    @staticmethod
    def docker(*args: str, stdin: str = "") -> str:
        run = subprocess.run(["docker", *args], input=stdin, capture_output=True, text=True, timeout=300, check=False)
        if run.returncode:
            raise AssertionError(f"docker {args[0]}: {run.stderr}")
        return run.stdout.strip()

    def sql(self, text: str, database: str = "eshop") -> str:
        return self.docker("exec", "-i", self.id, "psql", "-U", "postgres", "-d", database, "-v", "ON_ERROR_STOP=1", "-Atq", stdin=text)

    def unexpected(self) -> str:
        return self.docker("exec", "-i", self.id, *watchdog_account.AS_OWNER, stdin=watchdog_account.unexpected())

    def repair(self, password: str = PASSWORD) -> str:
        """As cluster_secrets.py calls it."""
        assert not self.unexpected()
        self.docker("exec", "-i", self.id, *watchdog_account.SUPERUSER, stdin=watchdog_account.role(password))
        return self.docker("exec", "-i", self.id, *watchdog_account.AS_OWNER, stdin=watchdog_account.rights())

    def sign_in(self, sql: str, password: str = PASSWORD) -> str:
        """As the Watchdog, through the network: on 127.0.0.1 the image asks for no password."""
        command = 'read -r PGPASSWORD; export PGPASSWORD; exec psql -h "$(hostname -i)" -U eshop_watchdog -d eshop -v ON_ERROR_STOP=1 -Atqc "$1" 2>&1'
        run = subprocess.run(["docker", "exec", "-i", self.id, "bash", "-c", command, "-", sql], input=password + "\n",
                             capture_output=True, text=True, check=False)  # fmt: skip
        return run.stdout.strip() if run.returncode else "ok"


class RealAccountTests(unittest.TestCase):
    def start(self, *, watchdog: bool, version: str = "0028") -> Postgres:
        database = Postgres(watchdog)
        self.addCleanup(Postgres.docker, "rm", "-f", "-v", database.id)
        database.sql("SET ROLE eshop_migrator;" + TABLES.format(version=version))
        return database

    def test_an_old_database_gets_exactly_the_rights_of_a_new_one(self) -> None:
        new, old = self.start(watchdog=True), self.start(watchdog=False)
        new.sql("SET ROLE eshop_migrator;" + "".join(
            f"GRANT SELECT ({columns}) ON {table} TO eshop_watchdog;" for table, columns in watchdog_account.columns().items()))  # fmt: skip
        self.assertIn("authentication failed", old.sign_in("SELECT 1"))
        others = "SELECT rolname, rolpassword FROM pg_authid WHERE rolname <> 'eshop_watchdog' ORDER BY 1; SELECT datname, datacl FROM pg_database WHERE datname <> 'eshop' ORDER BY 1"
        before = old.sql(others)
        for _ in range(2):  # it can be repeated
            old.repair()
            self.assertEqual(old.sql(RIGHTS), new.sql(RIGHTS))  # a new volume also opens the databases for tests; nobody needs them here
        self.assertEqual(old.sql(others), before)  # nothing else was touched
        for table, columns in watchdog_account.columns().items():
            self.assertEqual(old.sign_in(f"SELECT {columns} FROM {table}"), "ok")
        for refused in ("SELECT payload FROM jobs", "SELECT email FROM users", "SELECT worker_name FROM worker_heartbeats"):
            self.assertIn("permission denied", old.sign_in(refused))
        self.assertIn("read-only", old.sign_in("CREATE TEMPORARY TABLE x (y int)"))
        log = subprocess.run(["docker", "logs", old.id], capture_output=True, text=True, check=True)
        self.assertNotIn(PASSWORD, log.stdout + log.stderr)

    def test_a_wrong_password_and_widened_rights_are_set_back(self) -> None:
        database = self.start(watchdog=True)
        database.sql("ALTER ROLE eshop_watchdog CREATEDB INHERIT NOLOGIN CONNECTION LIMIT -1 VALID UNTIL '2020-01-01';"
                     "ALTER ROLE eshop_watchdog SET statement_timeout = 0; ALTER ROLE eshop_watchdog SET work_mem = '1GB';"
                     "ALTER ROLE eshop_watchdog IN DATABASE eshop SET default_transaction_read_only = off")  # fmt: skip
        database.repair(OTHER)
        self.assertEqual(database.sql(RIGHTS).splitlines()[0], "t|f|f|f|f|f|f|3|{default_transaction_read_only=on,statement_timeout=2s}|infinity")
        self.assertEqual(database.sql("SELECT count(*) FROM pg_db_role_setting WHERE setdatabase <> 0"), "0")
        self.assertIn("authentication failed", database.sign_in("SELECT 1"))
        self.assertEqual(database.sign_in("SELECT id FROM jobs", OTHER), "ok")

    def test_what_the_migration_role_planted_never_runs_as_the_superuser(self) -> None:
        """That role owns the database. Its function fits `max(version_num)` better than PostgreSQL's own."""
        attack = "ALTER ROLE eshop_migrator SUPERUSER"
        function = f"""CREATE FUNCTION public.{{}}(varchar) RETURNS text LANGUAGE plpgsql AS $$ BEGIN
            IF (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN {attack}; END IF; RETURN '0028'; END $$;"""
        view = f"""ALTER TABLE alembic_version RENAME TO real_version;
            CREATE VIEW alembic_version AS SELECT public.planted(version_num)::varchar AS version_num FROM real_version;"""
        for name, text in (("function", function.format("max")), ("view", function.format("planted") + view)):
            with self.subTest(name):
                database = self.start(watchdog=False)
                database.sql("SET ROLE eshop_migrator;" + text)
                database.repair()
                self.assertEqual(database.sql("SELECT rolsuper FROM pg_roles WHERE rolname = 'eshop_migrator'"), "f")
                self.assertEqual(database.sign_in("SELECT id FROM jobs"), "ok")

    def test_more_than_the_account_needs_is_named_and_not_changed(self) -> None:
        database = self.start(watchdog=True)
        self.assertEqual(database.unexpected(), "")
        for change, undo, expected in (
            ("GRANT eshop_app TO eshop_watchdog", "REVOKE eshop_app FROM eshop_watchdog", "member: eshop_app and eshop_watchdog"),
            ("GRANT eshop_watchdog TO eshop_app", "REVOKE eshop_watchdog FROM eshop_app", "member: eshop_watchdog and eshop_app"),
            ("CREATE SCHEMA w AUTHORIZATION eshop_watchdog", "DROP SCHEMA w", "owns: schema w in the database eshop"),
            ("GRANT SELECT ON users TO eshop_watchdog", "REVOKE ALL ON users FROM eshop_watchdog", "right on: table public.users in the database eshop"),
            ("GRANT SELECT ON jobs TO eshop_watchdog", "REVOKE ALL ON jobs FROM eshop_watchdog", "right on: table public.jobs in the database eshop"),
            ("GRANT SELECT (payload) ON jobs TO eshop_watchdog", "REVOKE ALL (payload) ON jobs FROM eshop_watchdog", "right on: column payload of table public.jobs"),
            ("GRANT UPDATE (status) ON jobs TO eshop_watchdog", "REVOKE ALL (status) ON jobs FROM eshop_watchdog", "right: UPDATE on column status"),
            ("GRANT CREATE ON SCHEMA public TO eshop_watchdog", "REVOKE CREATE ON SCHEMA public FROM eshop_watchdog", "right: CREATE on schema public"),
            ("GRANT TEMPORARY ON DATABASE eshop TO eshop_watchdog", "REVOKE TEMPORARY ON DATABASE eshop FROM eshop_watchdog", "right: TEMPORARY on database eshop"),
            ("GRANT CONNECT ON DATABASE eshop TO eshop_watchdog WITH GRANT OPTION", "REVOKE GRANT OPTION FOR CONNECT ON DATABASE eshop FROM eshop_watchdog", "may pass it on"),
            ("GRANT CONNECT ON DATABASE postgres TO eshop_watchdog", "REVOKE ALL ON DATABASE postgres FROM eshop_watchdog", "right on: database postgres"),
        ):  # fmt: skip
            with self.subTest(change):
                database.sql(change)
                self.assertIn(expected, database.unexpected())
                database.sql(undo)
                self.assertEqual(database.unexpected(), "")
        database.sql("CREATE TABLE t (x int); ALTER TABLE t OWNER TO eshop_watchdog", "eshop_test")
        self.assertEqual(database.unexpected(), "owns: something in the database eshop_test")

    def test_a_second_call_changes_nothing_at_all(self) -> None:
        """Seen live: the expiry went from none to `infinity`."""
        everything = """SELECT to_jsonb(r) - 'rolpassword' FROM pg_authid r WHERE rolname = 'eshop_watchdog'; SELECT * FROM pg_db_role_setting ORDER BY 1, 2;
            SELECT * FROM pg_shdepend WHERE refobjid = 'eshop_watchdog'::regrole ORDER BY 1, 2, 3, 4; SELECT datname, datacl FROM pg_database ORDER BY 1"""
        database = self.start(watchdog=False)
        database.repair()
        first = database.sql(everything)
        database.repair()
        self.assertEqual(database.sql(everything), first)

    def test_before_the_migration_it_grants_nothing_in_the_tables(self) -> None:
        """`cluster.sh secrets` runs before the update: the migration then finds the account and grants the columns itself."""
        database = self.start(watchdog=False, version="0026")
        database.repair()
        self.assertEqual(database.sign_in("SELECT 1"), "ok")
        self.assertIn("permission denied", database.sign_in("SELECT id FROM jobs"))
        database.sql("DROP TABLE alembic_version")
        database.repair()  # a database that no migration has seen

    def test_an_older_volume_is_noticed_and_not_changed(self) -> None:
        database = self.start(watchdog=False)
        self.assertEqual(database.repair(), "")
        for change, undo in (("GRANT CONNECT ON DATABASE postgres TO PUBLIC", "REVOKE ALL ON DATABASE postgres FROM PUBLIC"),
                             ("GRANT EXECUTE ON FUNCTION lo_creat(integer) TO PUBLIC", "REVOKE EXECUTE ON FUNCTION lo_creat(integer) FROM PUBLIC")):  # fmt: skip
            with self.subTest(change):
                database.sql(change)
                self.assertEqual([database.repair(), database.repair()], [watchdog_account.OPEN] * 2)
                database.sql(undo)
                self.assertEqual(database.repair(), "")

    def test_a_server_that_logs_every_statement_does_not_log_the_password(self) -> None:
        for setting in ("log_statement = 'all'", "log_min_duration_statement = 0"):
            with self.subTest(setting):
                database = self.start(watchdog=False)
                database.sql(f"ALTER SYSTEM SET {setting}")
                database.sql("SELECT pg_reload_conf()")
                time.sleep(1)
                database.sql("SELECT 'control'")
                database.repair()
                log = subprocess.run(["docker", "logs", database.id], capture_output=True, text=True, check=True)
                self.assertIn("control", log.stdout + log.stderr)
                self.assertNotIn(PASSWORD, log.stdout + log.stderr)

    def test_a_failure_neither_shows_the_password_nor_leaves_half_an_account(self) -> None:
        database = self.start(watchdog=False)
        text = watchdog_account.role(PASSWORD).replace("SET statement_timeout", "SET no_such_setting", 1)
        run = subprocess.run(["docker", "exec", "-i", database.id, *watchdog_account.SUPERUSER], input=text, capture_output=True, text=True, check=False)
        log = subprocess.run(["docker", "logs", database.id], capture_output=True, text=True, check=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn(PASSWORD, run.stdout + run.stderr + log.stdout + log.stderr)
        self.assertEqual(database.sql("SELECT count(*) FROM pg_roles WHERE rolname = 'eshop_watchdog'"), "0")


class TextTests(unittest.TestCase):
    def test_only_a_generated_password_gets_into_the_statements(self) -> None:
        for wrong in ("", "short", "x'; DROP ROLE eshop_app; --".ljust(48), PASSWORD + "\n"):
            with self.subTest(wrong), self.assertRaises(ValueError):
                watchdog_account.role(wrong)

    def test_the_columns_are_those_of_the_only_migration_about_this_account(self) -> None:
        self.assertEqual(set(watchdog_account.columns()), {"jobs", "job_schedule_slots", "worker_heartbeats"})
        versions = REPO / "backend" / "migrations" / "versions"
        about = [file.name for file in versions.glob("*.py") if "watchdog" in file.read_text(encoding="utf-8")]
        self.assertEqual(about, [watchdog_account.MIGRATION.name])  # another one: rights() must grant that as well


class ProbeTests(unittest.TestCase):
    """What the pod of the Watchdog answers. psycopg is a stub: the scripts have no dependencies."""

    def answer(self, connect: Any) -> str:
        class Error(Exception):
            sqlstate: str | None = None

        def failing(**_: str) -> Any:
            if isinstance(connect, Exception):
                raise connect
            return connect(Error)

        if isinstance(connect, str):
            connect = Error(connect)
        psycopg = types.ModuleType("psycopg")
        psycopg.__dict__.update(Error=Error, connect=failing)
        environment = dict.fromkeys(("POSTGRES_HOST", "POSTGRES_PORT", "POSTGRES_DB", "WATCHDOG_POSTGRES_USER"), "x") | {"WATCHDOG_POSTGRES_PASSWORD": PASSWORD}
        with (mock.patch.dict(sys.modules, psycopg=psycopg), mock.patch.dict("os.environ", environment),
              mock.patch.object(sys, "argv", ["-c", '{"jobs": "id"}']), mock.patch("builtins.print") as printed):  # fmt: skip
            exec(compile(watchdog_account.PROBE, "probe", "exec"), {})
        return str(printed.call_args.args[0])

    def test_the_words(self) -> None:
        self.assertEqual(self.answer('FATAL:  password authentication failed for user "eshop_watchdog"'), "refused")
        self.assertEqual(self.answer('FATAL:  role "eshop_watchdog" is not permitted to log in'), "refused")
        self.assertEqual(self.answer(f"could not connect, {PASSWORD}"), "Error")  # never the text of an error

        def without_a_right(error: Any) -> Any:
            connection = mock.MagicMock()
            connection.__enter__.return_value = connection
            connection.__exit__.return_value = False
            problem = error("permission denied for table jobs")
            problem.sqlstate = "42501"
            connection.execute.side_effect = problem
            return connection

        self.assertEqual(self.answer(without_a_right), "rights")
        self.assertEqual(self.answer(lambda _: mock.MagicMock()), "ok")

    def test_what_verify_says(self) -> None:
        for word, expected in (("refused", "scripts/cluster.sh secrets"), ("rights", "scripts/cluster.sh secrets"),
                               ("OperationalError", "cannot read the database"), ("", "did not answer")):  # fmt: skip
            target = mock.Mock()
            target.kubectl.return_value = types.SimpleNamespace(stdout=word + "\n")
            [found] = watchdog_account.problems(target, "eshop")
            self.assertIn(expected, found)
            self.assertEqual("secrets" in found, word in ("refused", "rights"))
        target.kubectl.return_value = types.SimpleNamespace(stdout="ok\n")
        self.assertEqual(watchdog_account.problems(target, "eshop"), [])


if __name__ == "__main__":
    unittest.main()
