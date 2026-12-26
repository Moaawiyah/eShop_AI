"""Parallel and failing migration runs as real `alembic` processes (ADR-0027, risk K6)."""

from __future__ import annotations

import ast
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect, text

from app.core.settings import Settings
from app.database.migration_guard import LOCK_KEY, MigrationNotStartedError, lock_migrations
from tests.integration.conftest import ALEMBIC_INI, run_alembic
from tests.integration.test_database_outage import free_local_port
from tests.log_leak_capture import capture_process_output

BACKEND_DIR = ALEMBIC_INI.parent
EXTRA = '''"""Test revision."""
from alembic import op

revision = "9999"
down_revision = "{head}"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE lock_probe (id int)")
    op.execute("SELECT {then}")


def downgrade() -> None:
    op.execute("DROP TABLE lock_probe")
'''
SLOW, FAILING = "pg_sleep(3)", "1/0"


def head() -> str:
    found = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
    assert found is not None
    return found


def revision(engine: Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def scripts_with(folder: Path, then: str) -> Path:
    """A copy of the migrations with one more revision; returns its alembic.ini."""
    shutil.copytree(BACKEND_DIR / "migrations", folder / "migrations")
    shutil.copy(ALEMBIC_INI, folder / "alembic.ini")
    extra = folder / "migrations" / "versions" / "9999_probe.py"
    extra.write_text(EXTRA.format(head=head(), then=then))
    return folder / "alembic.ini"


class Run:
    """One `alembic` process, by default `upgrade head`."""

    def __init__(
        self,
        settings: Settings,
        ini: Path = ALEMBIC_INI,
        command: tuple[str, ...] = ("upgrade", "head"),
        **changed: str,
    ) -> None:
        self.environment = {
            **os.environ,
            "POSTGRES_HOST": settings.postgres_host,
            "POSTGRES_PORT": str(settings.postgres_port),
            "POSTGRES_DB": settings.postgres_db,
            "POSTGRES_MIGRATION_USER": settings.postgres_migration_user,
            "POSTGRES_MIGRATION_PASSWORD": settings.postgres_migration_password.get_secret_value(),
            **changed,
        }
        self.process = subprocess.Popen(  # noqa: S603 - fixed command
            [sys.executable, "-m", "alembic", "-c", str(ini), *command],
            cwd=BACKEND_DIR,
            env=self.environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    def finish(self) -> tuple[int, str]:
        output, _ = self.process.communicate(timeout=90)
        capture_process_output("migrate", output, self.environment)
        return self.process.returncode, output


def wait_until_locked(engine: Engine, granted: bool = True) -> None:
    deadline = time.monotonic() + 30
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        while time.monotonic() < deadline:
            if conn.scalar(
                text(
                    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND granted = :g"
                    " AND ((classid::bigint << 32) | objid::bigint) = :key"
                ),
                {"g": granted, "key": LOCK_KEY},
            ):
                return
            time.sleep(0.05)
    raise AssertionError("no migration run reached the lock")


@pytest.fixture
def before_head(migrated: Engine) -> Iterator[Engine]:
    run_alembic(migrated, "downgrade", "0024")
    yield migrated
    with migrated.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS lock_probe"))
        conn.execute(
            text("UPDATE alembic_version SET version_num = :v WHERE version_num = '9999'"),
            {"v": head()},
        )
    run_alembic(migrated, "upgrade", "head")


def test_a_second_run_waits_and_both_end_well(
    before_head: Engine, database_settings: Settings, tmp_path: Path
) -> None:
    ini = scripts_with(tmp_path, SLOW)
    runs = [Run(database_settings, ini) for _ in range(3)]
    wait_until_locked(before_head, granted=False)  # they really overlapped
    results = [run.finish() for run in runs]
    assert [code for code, _ in results] == [0, 0, 0], results
    outputs = [output for _, output in results]
    assert sum("Running upgrade" in output for output in outputs) == 1  # the others had no work
    assert sum("Waiting for another migration run" in output for output in outputs) == 2
    assert revision(before_head) == "9999"


def test_a_failed_run_changes_nothing_and_frees_the_lock(
    before_head: Engine, database_settings: Settings, tmp_path: Path
) -> None:
    code, output = Run(database_settings, scripts_with(tmp_path, FAILING)).finish()
    assert code != 0
    assert "division by zero" in output
    assert revision(before_head) == "0024"  # 0025 and later were rolled back as well
    assert not {"lock_probe", "worker_heartbeats"} & set(inspect(before_head).get_table_names())
    code, output = Run(database_settings).finish()  # the corrected release
    assert (code, revision(before_head)) == (0, head()), output


def test_a_killed_run_frees_the_lock(
    before_head: Engine, database_settings: Settings, tmp_path: Path
) -> None:
    killed = Run(database_settings, scripts_with(tmp_path, SLOW))
    wait_until_locked(before_head)
    killed.process.send_signal(signal.SIGKILL)
    killed.finish()
    code, output = Run(database_settings).finish()
    assert (code, revision(before_head)) == (0, head()), output


def test_the_wait_for_another_run_is_bounded(migrated: Engine) -> None:
    with migrated.begin() as holder:
        lock_migrations(holder)
        with migrated.connect() as second, second.begin():
            started = time.monotonic()
            with pytest.raises(MigrationNotStartedError, match="did not finish within 1 s"):
                lock_migrations(second, wait_seconds=1)
            assert time.monotonic() - started < 3
    with migrated.begin() as third:
        lock_migrations(third, wait_seconds=0.5)


def test_wrong_credentials_fail_at_once_and_are_not_shown(database_settings: Settings) -> None:
    started = time.monotonic()
    wrong = "not-the-password-of-anyone"
    code, output = Run(database_settings, POSTGRES_MIGRATION_PASSWORD=wrong).finish()
    assert code != 0
    assert "refused the migration role" in output
    assert "Traceback" not in output
    assert wrong not in output
    assert time.monotonic() - started < 30


def test_a_run_waits_for_a_server_that_starts_later(
    migrated: Engine, database_settings: Settings
) -> None:
    port = free_local_port()
    run = Run(database_settings, POSTGRES_HOST="127.0.0.1", POSTGRES_PORT=str(port))
    time.sleep(4)
    assert run.process.poll() is None, "it must wait for the server"
    forwarder = subprocess.Popen(  # noqa: S603 - fixed command
        [
            sys.executable,
            "-m",
            "tests.integration.tcp_forwarder",
            str(port),
            database_settings.postgres_host,
            str(database_settings.postgres_port),
        ],
        cwd=BACKEND_DIR,
    )
    try:
        code, output = run.finish()
    finally:
        forwarder.kill()
        forwarder.wait()
    assert code == 0, output
    assert "Waiting for PostgreSQL" in output


ENDS_TRANSACTION = re.compile(
    r"(^|;)\s*(commit|rollback|abort|prepare\s+transaction)\b(?!\s+to\b)|^\s*end\s*;?\s*$",
    re.IGNORECASE,
)


def leaves_the_transaction(source: str) -> bool:
    """Reads the SQL in the string literals, not the prose of docstrings and comments."""
    if re.search(r"autocommit|concurrently|\.(commit|rollback)\(", source, re.IGNORECASE):
        return True
    tree = ast.parse(source)
    prose = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    return any(
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in prose
        and ENDS_TRANSACTION.search(re.sub(r"--.*|/\*.*?\*/", "", node.value)) is not None
        for node in ast.walk(tree)
    )


def test_no_migration_leaves_the_locked_transaction() -> None:
    for path in (BACKEND_DIR / "migrations" / "versions").glob("*.py"):
        assert not leaves_the_transaction(path.read_text()), path.name


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ('op.execute("COMMIT")', True),
        ('op.execute(sa.text("SELECT 1; commit;"))', True),
        ('op.execute("""\n  -- done\n  ROLLBACK""")', True),
        ('op.execute("END")', True),
        ("op.get_bind().commit()", True),
        ("with op.get_context().autocommit_block(): pass", True),
        ('op.execute("CREATE INDEX CONCURRENTLY i ON t (a)")', True),
        ('op.execute("ROLLBACK TO SAVEPOINT s")', False),
        ('op.execute("DO $$ BEGIN PERFORM 1; END $$")', False),
        ('"""Commit is not used here."""', False),
    ],
)
def test_the_check_reads_sql_and_not_prose(line: str, found: bool) -> None:
    assert leaves_the_transaction(line) is found


def test_the_statement_limit_of_the_role_ends_the_wait_clearly(migrated: Engine) -> None:
    with migrated.begin() as holder:
        lock_migrations(holder)
        with migrated.connect() as second, second.begin():
            second.execute(text("SET LOCAL statement_timeout = '300ms'"))
            with pytest.raises(MigrationNotStartedError, match=r"cancelled.*statement_timeout"):
                lock_migrations(second)


def test_a_migration_does_not_queue_behind_a_long_transaction(
    before_head: Engine, database_settings: Settings, tmp_path: Path
) -> None:
    """Its waiting ALTER TABLE would block every customer query on that table."""
    ini = scripts_with(tmp_path, "count(*) FROM users")
    with before_head.connect() as other, other.begin():
        other.execute(text("LOCK TABLE users IN ACCESS EXCLUSIVE MODE"))
        started = time.monotonic()
        code, output = Run(database_settings, ini).finish()
        assert time.monotonic() - started < 25  # 5 s plus the start of the process
    assert code != 0
    assert "lock timeout" in output
    assert revision(before_head) == "0024"


NEWER = "Database is at revision 9999, newer than this image"


@pytest.fixture
def newer_database(before_head: Engine) -> Engine:
    """The database of a later release: this image does not know its revision."""
    run_alembic(before_head, "upgrade", "head")
    with before_head.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = '9999'"))
    return before_head


def test_an_older_image_accepts_a_newer_database_only_when_allowed(
    newer_database: Engine, database_settings: Settings
) -> None:
    code, output = Run(database_settings).finish()
    assert code != 0  # the default stays strict
    assert "Can't locate revision identified by '9999'" in output
    tables = set(inspect(newer_database).get_table_names())
    code, output = Run(database_settings, MIGRATION_ALLOW_NEWER_DATABASE="true").finish()
    assert code == 0, output
    assert output.count(NEWER) == 1
    assert "Running upgrade" not in output
    assert revision(newer_database) == "9999"
    assert set(inspect(newer_database).get_table_names()) == tables


@pytest.mark.parametrize("versions", [["9999", "9998"], ["0011x"], ["0000"]])
def test_other_unknown_states_still_fail(
    versions: list[str], newer_database: Engine, database_settings: Settings
) -> None:
    """Several heads, an ID that is not ours, and one older than this image."""
    with newer_database.begin() as conn:
        conn.execute(text("DELETE FROM alembic_version"))
        for version in versions:
            conn.execute(text("INSERT INTO alembic_version VALUES (:v)"), {"v": version})
    try:
        code, output = Run(database_settings, MIGRATION_ALLOW_NEWER_DATABASE="true").finish()
        assert code != 0, output
        assert "newer than this image" not in output
    finally:
        with newer_database.begin() as conn:
            conn.execute(text("DELETE FROM alembic_version"))
            conn.execute(text("INSERT INTO alembic_version VALUES ('9999')"))


def test_an_empty_version_table_still_fails(
    newer_database: Engine, database_settings: Settings
) -> None:
    """The first migration then meets the existing tables."""
    with newer_database.begin() as conn:
        conn.execute(text("DELETE FROM alembic_version"))
    try:
        code, output = Run(database_settings, MIGRATION_ALLOW_NEWER_DATABASE="true").finish()
        assert code != 0, output
        assert "newer than this image" not in output
    finally:
        with newer_database.begin() as conn:
            conn.execute(text("INSERT INTO alembic_version VALUES ('9999')"))


def test_a_broken_history_in_the_image_still_fails(
    newer_database: Engine, database_settings: Settings, tmp_path: Path
) -> None:
    ini = scripts_with(tmp_path, SLOW)
    second = tmp_path / "migrations" / "versions" / "9998_second_head.py"
    second.write_text(EXTRA.format(head=head(), then="1").replace('"9999"', '"9998"'))
    (tmp_path / "migrations" / "versions" / "9999_probe.py").write_text(
        EXTRA.format(head=head(), then="1").replace('"9999"', '"9997"')
    )
    code, output = Run(database_settings, ini, MIGRATION_ALLOW_NEWER_DATABASE="true").finish()
    assert code != 0, output
    assert "newer than this image" not in output


def test_a_known_revision_is_upgraded_as_usual(
    before_head: Engine, database_settings: Settings
) -> None:
    code, output = Run(database_settings, MIGRATION_ALLOW_NEWER_DATABASE="true").finish()
    assert (code, revision(before_head)) == (0, head()), output


@pytest.mark.parametrize("command", [("downgrade", "0025"), ("upgrade", "0025"), ("check",)])
def test_the_setting_covers_only_upgrade_head(
    command: tuple[str, ...], newer_database: Engine, database_settings: Settings
) -> None:
    allowed = {"MIGRATION_ALLOW_NEWER_DATABASE": "true"}
    code, output = Run(database_settings, command=command, **allowed).finish()
    assert code != 0, output
    assert "newer than this image" not in output
