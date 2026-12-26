"""One migration run at a time, started only when PostgreSQL answers (ADR-0027, risk K6).

Used by `migrations/env.py`. Two runs can overlap when a deployment is repeated or a Job is
restarted. The lock belongs to the transaction that also holds every schema change, so success, a
failed migration and a killed process all release it, and the next run reads the revision only
after it has the lock. A migration that leaves this transaction (`autocommit_block`, needed for
CREATE INDEX CONCURRENTLY) would lose the lock halfway; a test forbids it.
"""

from __future__ import annotations

import logging
import time

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import OperationalError

logger = logging.getLogger("alembic.guard")

LOCK_KEY = 0x6553_686F_704D_4947  # "eShopMIG"; advisory locks are separate per database
LOCK_WAIT_SECONDS = 120
CONNECT_WAIT_SECONDS = 60.0
CONNECT_RETRY_SECONDS = 1.0
LOCK_NOT_AVAILABLE = "55P03"


class MigrationNotStartedError(RuntimeError):
    """The run ended before it changed anything; the message is safe to show."""


def connect_when_ready(engine: Engine, wait_seconds: float = CONNECT_WAIT_SECONDS) -> Connection:
    """Connect, waiting a limited time for a server that is still starting.

    A server that refuses the credentials or does not know the database is answering already:
    waiting cannot help, so that fails at once.
    """
    deadline = time.monotonic() + wait_seconds
    waiting = False
    while True:
        try:
            return engine.connect()
        except OperationalError as error:
            if _refused_after_authentication(error):
                raise MigrationNotStartedError(
                    "PostgreSQL refused the migration role or does not have the database; "
                    "nothing was changed"
                ) from None
            if time.monotonic() + CONNECT_RETRY_SECONDS > deadline:
                raise MigrationNotStartedError(
                    f"PostgreSQL did not accept a connection within {wait_seconds:.0f} s; "
                    "nothing was changed"
                ) from None
        if not waiting:
            logger.info("Waiting for PostgreSQL")
            waiting = True
        time.sleep(CONNECT_RETRY_SECONDS)


def _refused_after_authentication(error: OperationalError) -> bool:
    """libpq knows whether the server got as far as asking for the password."""
    connection = getattr(error.orig, "pgconn", None)
    return bool(getattr(connection, "used_password", False))


def lock_migrations(connection: Connection, wait_seconds: float = LOCK_WAIT_SECONDS) -> None:
    """Take the lock for the current transaction, waiting a limited time for another run."""
    if connection.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": LOCK_KEY}):
        return
    logger.info("Waiting for another migration run to finish")
    connection.execute(
        text("SELECT set_config('lock_timeout', :limit, true)"),
        {"limit": f"{int(wait_seconds * 1000)}ms"},
    )
    try:
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": LOCK_KEY})
    except OperationalError as error:
        if getattr(error.orig, "sqlstate", None) != LOCK_NOT_AVAILABLE:
            raise
        raise MigrationNotStartedError(
            f"Another migration run did not finish within {wait_seconds:.0f} s; "
            "this run changed nothing"
        ) from None
