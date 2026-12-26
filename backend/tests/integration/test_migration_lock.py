"""Parallel and failing migration runs as real `alembic` processes (ADR-0027, risk K6)."""

from __future__ import annotations

import os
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
    """One `alembic upgrade head` process."""

    def __init__(self, settings: Settings, ini: Path = ALEMBIC_INI, **changed: str) -> None:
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
            [sys.executable, "-m", "alembic", "-c", str(ini), "upgrade", "head"],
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


def test_no_migration_leaves_the_locked_transaction() -> None:
    for path in (BACKEND_DIR / "migrations" / "versions").glob("*.py"):
        source = path.read_text().lower()
        assert "autocommit" not in source, path.name
        assert "concurrently" not in source, path.name
