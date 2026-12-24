"""db_backup.sh and db_restore.sh against a real, throwaway PostgreSQL container (needs Docker).

The container carries the Compose labels the scripts look for; it publishes no port.
"""

import os
import pathlib
import re
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

from db_case import BACKUP, RESTORE, ROOT, default_signals

IMAGE = re.search(r"image: (postgres:\S+)", (ROOT / "compose.yaml").read_text())[1]
PROJECT = f"dbtest{os.getpid()}"
ROWS = 300_000
# Owner, privileges and settings of the database itself, which pg_restore --create used to bring back.
DEFINITION = (
    "SELECT datdba::regrole, datacl, datconnlimit, datallowconn, (SELECT string_agg(concat(setrole::regrole,"
    " setconfig::text), ';' ORDER BY setrole) FROM pg_db_role_setting WHERE setdatabase = d.oid)"
    " FROM pg_database d WHERE datname = 'eshop'"
)
SEED = f"""
CREATE ROLE migrator; CREATE ROLE app;
CREATE DATABASE eshop OWNER migrator;
REVOKE ALL ON DATABASE eshop FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE eshop TO app;
ALTER DATABASE eshop SET statement_timeout = '30s';
ALTER ROLE app IN DATABASE eshop SET work_mem = '8MB';
\\connect eshop
CREATE TABLE alembic_version (version_num text); INSERT INTO alembic_version VALUES ('0024');
CREATE TABLE users (id int PRIMARY KEY); CREATE TABLE products (id int); CREATE TABLE orders (id int);
INSERT INTO users SELECT generate_series(1, {ROWS});
"""


def docker(*args: str, stdin: str = "") -> str:
    result = subprocess.run(["docker", *args], input=stdin, capture_output=True, text=True, timeout=600)
    if result.returncode:
        raise AssertionError(f"docker {args[0]} failed: {result.stderr}")
    return result.stdout.strip()


class RealPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cid = docker(
            "run", "-d", "--rm", "--label", f"com.docker.compose.project={PROJECT}",
            "--label", "com.docker.compose.service=postgres", "-e", "POSTGRES_APP_DB=eshop",
            "-e", "POSTGRES_HOST_AUTH_METHOD=trust", IMAGE,
        )
        cls.addClassCleanup(docker, "rm", "-f", "-v", cls.cid)
        deadline = time.monotonic() + 90
        # TCP answers only once initialisation is over.
        while subprocess.run(["docker", "exec", cls.cid, "pg_isready", "-h", "127.0.0.1", "-q"]).returncode:
            assert time.monotonic() < deadline, "PostgreSQL did not start"
            time.sleep(0.5)
        cls.sql(SEED)
        directory = pathlib.Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, directory)
        made = subprocess.run(["bash", BACKUP, PROJECT, str(directory)], capture_output=True, text=True)
        assert made.returncode == 0, made.stderr
        cls.dump = made.stdout.strip()
        cls.definition = cls.sql(DEFINITION)

    @classmethod
    def sql(cls, script: str, database: str = "postgres") -> str:
        return docker(
            "exec", "-i", cls.cid, "psql", "-U", "postgres", "-d", database, "-v", "ON_ERROR_STOP=1", "-Atq",
            stdin=script,
        )

    def names(self) -> list[str]:
        return self.sql("SELECT datname FROM pg_database WHERE datname LIKE 'eshop%' ORDER BY 1").split()

    def setUp(self) -> None:
        for name in self.names():
            if name != "eshop":
                self.sql(f'DROP DATABASE "{name}" (FORCE)')
        time.sleep(1.1)  # database names carry the time in seconds

    def change(self) -> None:
        self.sql("INSERT INTO users VALUES (0) ON CONFLICT DO NOTHING", "eshop")

    def version(self, database: str = "eshop") -> str:
        """'backup' or 'changed'; anything else would be a partly restored database."""
        count = int(self.sql("SELECT count(*) FROM users", database))
        return {ROWS: "backup", ROWS + 1: "changed"}[count]

    def test_restore_keeps_owner_privileges_settings_and_the_old_data(self) -> None:
        self.change()
        client = subprocess.Popen(  # must be disconnected before the rename
            ["docker", "exec", self.cid, "psql", "-U", "postgres", "-d", "eshop", "-c", "SELECT pg_sleep(120)"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(client.kill)
        result = subprocess.run(["bash", RESTORE, PROJECT, self.dump, "--yes"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.version(), "backup")
        self.assertEqual(self.sql(DEFINITION), self.definition)
        [aside] = [name for name in self.names() if name != "eshop"]
        self.assertEqual(self.version(aside), "changed")

    def test_a_missing_database_is_created_with_the_recorded_definition(self) -> None:
        self.sql("ALTER DATABASE eshop RENAME TO eshop_gone")
        result = subprocess.run(["bash", RESTORE, PROJECT, self.dump, "--yes"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.names(), ["eshop", "eshop_gone"])
        self.assertEqual(self.version(), "backup")
        self.assertEqual(self.sql(DEFINITION), self.definition)

    def test_interrupted_at_any_moment_the_database_is_entirely_old_or_new(self) -> None:
        started = time.monotonic()
        subprocess.run(["bash", RESTORE, PROJECT, self.dump, "--yes"], check=True, capture_output=True)
        duration = time.monotonic() - started
        for trial, number in enumerate((signal.SIGHUP, signal.SIGINT, signal.SIGTERM, signal.SIGKILL) * 2):
            self.setUp()
            self.change()
            process = subprocess.Popen(
                ["bash", RESTORE, PROJECT, self.dump, "--yes"], stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True, preexec_fn=default_signals,
            )
            time.sleep(duration * (trial + 0.5) / 8)
            if process.poll() is None:
                os.killpg(process.pid, number)
            status = process.wait(timeout=300)
            if number is signal.SIGKILL:  # what the script started in the container runs on; no clean-up
                time.sleep(duration + 2)
                subprocess.run(["docker", "exec", self.cid, "rm", "-rf", "/tmp/db_restore.lock"], check=True)
            state = f"{number.name} at {trial}: {self.names()}"
            version = self.version()
            self.assertEqual(self.sql(DEFINITION), self.definition, state)
            if status != 0 and version == "changed":
                self.assertFalse([n for n in self.names() if "_before_" in n], state)
            if status == 0:
                self.assertEqual(version, "backup", state)
            if number is not signal.SIGKILL:
                self.assertFalse([n for n in self.names() if "_restore_" in n], state)


if __name__ == "__main__":
    unittest.main()
