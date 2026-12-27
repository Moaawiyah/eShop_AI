"""What the API does when PostgreSQL accepts connections but stops answering (ARCHITECTURE 12.5).

`statement_timeout` is applied by the server, so a paused server or a dead network path never
triggers it, and psycopg itself waits forever. Two rules bound a request:

- A server that answers ends every statement within its own limit. The client therefore waits
  that long plus a margin for each answer, then drops the connection. SQLAlchemy replaces the
  rest of the pool after such an error.
- After a silence, new connections are refused at once for a short pause. Then one attempt at a
  time finds out whether the server is back, so the others do not each wait for it.

Only the API sets a limit. Worker, seeder and commands wait as long as the server works: one of
their waits can cover many statements (psycopg's pipeline). One `executemany` batch is a single
wait, for the API too: the whole batch has to be answered within one limit. The worker limits its
own short calls instead (`platform/jobs`). When such a call is cancelled, or a limit is reached,
the idle connections are suspects too: after lost packets each of them would cost the same wait
again.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from psycopg import AsyncConnection, OperationalError
from psycopg.abc import RV, PQGen
from psycopg.errors import ConnectionTimeout, _WaitTimeout
from psycopg.pq import TransactionStatus

logger = logging.getLogger(__name__)

ANSWER_MARGIN_SECONDS = 1.0  # on top of the statement limit, for the way there and back
RETRY_PAUSE_SECONDS = 2.0
CANCEL_SECONDS = 1.0
POLL_SECONDS = 0.1  # psycopg's own interval


class ServerSilentError(OperationalError):
    """PostgreSQL did not answer in time."""


class CommitUnknownError(OperationalError):
    """The connection was lost during COMMIT: the change may or may not have been saved."""


class SilenceGuard:
    """The answer limit and the shared memory of one process's pool; None means no limit."""

    def __init__(self, answer_limit_seconds: float | None = None) -> None:
        self.answer_limit = answer_limit_seconds
        self._retry_at: float | None = None
        self._trying = False
        self.suspicions = 0

    def silent(self) -> None:
        self.suspicions += 1
        if self.answer_limit is None:
            return
        if self._retry_at is None:
            logger.warning("PostgreSQL does not answer; new connections pause")
        self._retry_at = time.monotonic() + RETRY_PAUSE_SECONDS

    def _answered(self) -> None:
        if self._retry_at is not None:
            logger.info("PostgreSQL answers again")
        self._retry_at = None

    async def connect(self, *args: Any, **kwargs: Any) -> GuardedConnection:
        """SQLAlchemy's connection factory (`async_creator_fn`)."""
        retry = self._retry_at is not None
        if self._retry_at is not None and (self._trying or time.monotonic() < self._retry_at):
            raise ServerSilentError("PostgreSQL did not answer a moment ago")
        self._trying = self._trying or retry
        try:
            connection = await GuardedConnection.connect(*args, **kwargs)
        except ConnectionTimeout:
            self.silent()
            raise
        except OperationalError:  # refused: that is an answer, and it comes quickly
            self._answered()
            raise
        finally:
            if retry:
                self._trying = False
        self._answered()
        connection.guard, connection.checked = self, self.suspicions
        return connection


class GuardedConnection(AsyncConnection[Any]):
    guard: SilenceGuard | None = None
    checked = 0  # the guard's count when this connection was opened

    async def wait(  # the signature is psycopg's
        self,
        gen: PQGen[RV],
        interval: float = POLL_SECONDS,
        timeout: float | None = None,  # noqa: ASYNC109
    ) -> RV:
        """Every exchange with the server passes here (documented psycopg method)."""
        if self.guard is None:  # still connecting
            return await super().wait(gen, interval, timeout)
        idle = self.pgconn.transaction_status == TransactionStatus.IDLE
        if idle and self.checked != self.guard.suspicions:
            self.pgconn.finish()  # SQLAlchemy's check before each use sees this and reconnects
            raise ServerSilentError("Opened before PostgreSQL stopped answering")
        if timeout is not None or self.guard.answer_limit is None:
            return await super().wait(gen, interval, timeout)
        try:
            return await super().wait(gen, interval, self.guard.answer_limit)
        except _WaitTimeout:
            self.pgconn.finish()  # its state is unknown; nothing may use it again
            self.guard.silent()
            raise ServerSilentError("PostgreSQL did not answer in time") from None

    async def commit(self) -> None:
        """Tell a lost answer from a failed commit, so that nobody reports it as failed."""
        if self.closed or self.pgconn.transaction_status == TransactionStatus.IDLE:
            await super().commit()  # nothing to save, so a failure loses nothing
            return
        try:
            await super().commit()
        except OperationalError as error:
            if error.sqlstate is not None:  # the server said no
                raise
            raise CommitUnknownError("The connection was lost during COMMIT") from None

    async def _try_cancel(self, *, timeout: float = CANCEL_SECONDS) -> None:  # noqa: ASYNC109
        """After a cancelled task: ask the server to stop the query, then close at once.

        psycopg would give a silent server about 10 s, and SQLAlchemy discards the connection of
        a cancelled call in any case.
        """
        try:
            await self.cancel_safe(timeout=min(timeout, CANCEL_SECONDS))
        except Exception:
            logger.warning("Query not cancelled in time: closing the connection")
        self.pgconn.finish()
        if self.guard is not None and self.guard.answer_limit is None:
            self.guard.silent()
