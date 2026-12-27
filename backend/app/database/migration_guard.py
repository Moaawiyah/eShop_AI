"""One migration run at a time, started only when PostgreSQL answers (ADR-0027, risk K6).

Used by `migrations/env.py`. Two runs can overlap when a deployment is repeated or a Job is
restarted. The lock belongs to the transaction that also holds every schema change, so success and a
failed migration release it; after a killed process the server does so when the statement that is
running ends. And the next run reads the revision only
after it has the lock. A migration that leaves this transaction (`autocommit_block`, needed for
CREATE INDEX CONCURRENTLY) would lose the lock halfway; a test forbids it.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Collection

from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import OperationalError

logger = logging.getLogger("alembic.guard")

LOCK_KEY = 0x6553_686F_704D_4947  # "eShopMIG"; advisory locks are separate per database
LOCK_WAIT_SECONDS = 120
CONNECT_WAIT_SECONDS = 60.0
CONNECT_RETRY_SECONDS = 1.0
LOCK_NOT_AVAILABLE = "55P03"
QUERY_CANCELED = "57014"
REVISION = re.compile(r"[0-9]{4}")  # this project numbers its migrations


class MigrationNotStartedError(RuntimeError):
    """The run ended before it changed anything; the message is safe to show."""


def connect_when_ready(engine: Engine, wait_seconds: float = CONNECT_WAIT_SECONDS) -> Connection:
    """Connect, waiting a limited time for a server that is still starting.

    A server that refuses the credentials or does not know the database is answering already:
    waiting cannot help, so that fails at once.
    """
    deadline = time.monotonic() + wait_seconds
    waiting = full = False
    while True:
        try:
            return engine.connect()
        except OperationalError as error:
            full = _connection_limit_reached(error)
            if not full and _refused_after_authentication(error):
                raise MigrationNotStartedError(
                    "PostgreSQL refused the migration role or does not have the database; "
                    "nothing was changed"
                ) from None
            if time.monotonic() + CONNECT_RETRY_SECONDS > deadline:
                reason = "is at its connection limit" if full else "did not accept a connection"
                raise MigrationNotStartedError(
                    f"PostgreSQL {reason} (waited {wait_seconds:.0f} s); nothing was changed"
                ) from None
        if not waiting:
            logger.info("Waiting for PostgreSQL")
            waiting = True
        time.sleep(CONNECT_RETRY_SECONDS)


def _connection_limit_reached(error: OperationalError) -> bool:
    """Of the role, the database or the server. libpq gives no SQLSTATE for a failed connection."""
    message = str(error.orig)
    return "too many" in message or "remaining connection slots" in message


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
        state = getattr(error.orig, "sqlstate", None)
        if state == QUERY_CANCELED:
            raise MigrationNotStartedError(
                "The wait for another migration run was cancelled (the statement_timeout of the "
                "migration role, or an administrator); this run changed nothing"
            ) from None
        if state != LOCK_NOT_AVAILABLE:
            raise
        raise MigrationNotStartedError(
            f"Another migration run did not finish within {wait_seconds:.0f} s; "
            "this run changed nothing"
        ) from None


def newer_revision(
    current: Collection[str], known: Collection[str], heads: Collection[str]
) -> str | None:
    """The database's revision, if a later release than this image wrote it.

    Only a single, unknown revision numbered after this image's single head counts. Everything
    else (no revision, several, a foreign or an older ID, a split history) stays an error.
    """
    if len(current) != 1 or len(heads) != 1:
        return None
    (revision,), (head,) = current, heads
    if revision in known or not REVISION.fullmatch(revision) or not REVISION.fullmatch(head):
        return None
    return revision if revision > head else None
