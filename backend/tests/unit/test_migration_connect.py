"""Which connection errors a migration run waits for (app/database/migration_guard.py)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import psycopg
import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError

from app.database import migration_guard
from app.database.migration_guard import MigrationNotStartedError, connect_when_ready

FULL = [
    'FATAL:  too many connections for role "someone"',
    "FATAL:  sorry, too many clients already",
    "FATAL:  remaining connection slots are reserved for roles with the SUPERUSER attribute",
]


class _Engine:
    def __init__(self, message: str, failures: int) -> None:
        self.message, self.failures, self.calls = message, failures, 0

    def connect(self) -> Any:
        self.calls += 1
        if self.calls > self.failures:
            return "connection"
        server = cast(Any, SimpleNamespace(used_password=True))
        cause = psycopg.OperationalError(self.message, pgconn=server)
        raise OperationalError("connect", None, cause)


@pytest.fixture(autouse=True)
def short_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(migration_guard, "CONNECT_RETRY_SECONDS", 0.01)


@pytest.mark.parametrize("message", FULL)
def test_a_connection_limit_is_waited_for_and_named(message: str) -> None:
    engine = _Engine(message, failures=2)
    assert connect_when_ready(cast(Engine, engine), 5) == cast(Any, "connection")
    with pytest.raises(MigrationNotStartedError, match="connection limit") as error:
        connect_when_ready(cast(Engine, _Engine(message, failures=10_000)), 0.05)
    assert "someone" not in str(error.value)


def test_a_refused_role_fails_at_once() -> None:
    engine = _Engine('FATAL:  password authentication failed for user "someone"', failures=5)
    with pytest.raises(MigrationNotStartedError, match="refused the migration role"):
        connect_when_ready(cast(Engine, engine), 5)
    assert engine.calls == 1
