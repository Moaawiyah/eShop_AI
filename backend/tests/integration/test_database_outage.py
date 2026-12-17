"""A real PostgreSQL connection failure (not a faked exception) maps to a safe 503 (SHOP-077).

`tests/api` fakes an `OperationalError`; these tests use real connection attempts: a port with
nothing listening, and a TCP forwarder that is stopped and restarted under one running app so
readiness and requests are shown to recover without a restart.
"""

from __future__ import annotations

import asyncio
import secrets
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI
from sqlalchemy import Engine

from app.core.settings import Settings
from tests.conftest import LogCapture
from tests.integration.auth_support import CsrfClient, running_app, sign_in

pytestmark = pytest.mark.anyio

DATABASE_ENDPOINT = "/api/v1/categories"  # public and database-backed


def free_local_port() -> int:
    """A port that was free a moment ago; nothing listens on it once the socket is closed."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class DatabaseForwarder:
    """A TCP forwarder in front of PostgreSQL that can be stopped and started again."""

    def __init__(self, target_host: str, target_port: int, port: int) -> None:
        self.target, self.port = (target_host, target_port), port
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", self.port)

    async def stop(self) -> None:
        """Refuse new connections and cut the ones that are open (a database outage)."""
        server, self._server = self._server, None
        if server is not None:
            server.close()
        for writer in list(self._writers):
            writer.close()
        self._writers.clear()
        if server is not None:
            await server.wait_closed()  # Python 3.12+ waits for open connections: close them first

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        upstream_reader, upstream_writer = await asyncio.open_connection(*self.target)
        self._writers.update({writer, upstream_writer})

        async def pipe(source: asyncio.StreamReader, sink: asyncio.StreamWriter) -> None:
            try:
                while data := await source.read(65536):
                    sink.write(data)
                    await sink.drain()
            except ConnectionError:
                pass
            finally:
                sink.close()

        await asyncio.gather(pipe(reader, upstream_writer), pipe(upstream_reader, writer))


def unreachable_settings(database_settings: Settings, port: int) -> tuple[Settings, list[str]]:
    """Settings for a database that refuses connections, plus the values that must never leak."""
    password = secrets.token_hex(12)  # derived at run time: never a literal secret
    user = f"outage_user_{secrets.token_hex(3)}"
    settings = database_settings.model_copy(
        update={
            "postgres_host": "localhost",
            "postgres_port": port,
            "postgres_user": user,
            "postgres_password": type(database_settings.postgres_password)(password),
            "database_connect_timeout_seconds": 2,
        }
    )
    return settings, [password, user, "localhost", f":{port}", "postgresql", "asyncpg"]


def assert_safe_503(
    response_text: str, response_json: dict[str, object], secrets_: list[str]
) -> None:
    assert response_json["code"] == "service_unavailable"
    assert response_json["status"] == 503
    assert isinstance(response_json["correlation_id"], str)
    assert response_json["correlation_id"]
    for leaked in (*secrets_, "refused", "Traceback", "OperationalError", "sqlalchemy"):
        assert leaked not in response_text, leaked


async def test_a_refused_database_connection_is_a_safe_503(
    database_settings: Settings, log_capture: LogCapture
) -> None:
    settings, sensitive = unreachable_settings(database_settings, free_local_port())
    async with running_app(settings) as (_, client):
        response = await client.get(DATABASE_ENDPOINT)
    body = response.json()
    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["retry-after"] == "5"
    assert body["correlation_id"] == response.headers["x-request-id"]
    assert_safe_503(response.text, body, sensitive)
    assert log_capture.text  # the failure was logged ...
    for leaked in sensitive:  # ... without the connection details
        assert leaked not in log_capture.text, leaked


async def test_the_sign_in_path_also_fails_safely_when_the_database_is_down(
    database_settings: Settings, log_capture: LogCapture
) -> None:
    settings, sensitive = unreachable_settings(database_settings, free_local_port())
    async with running_app(settings) as (_, client):
        response = await sign_in(client, password=secrets.token_hex(8))
    assert response.status_code == 503
    assert_safe_503(response.text, response.json(), sensitive)
    for leaked in sensitive:
        assert leaked not in log_capture.text, leaked


async def test_readiness_withdraws_while_the_database_is_down(database_settings: Settings) -> None:
    settings, _ = unreachable_settings(database_settings, free_local_port())
    async with running_app(settings) as (app, client):
        app.state.readiness.mark_ready()  # the lifespan does this; the test transport skips it
        response = await client.get("/health/ready")
    assert (response.status_code, response.json()) == (503, {"status": "not_ready"})


@asynccontextmanager
async def forwarded_app(
    database_settings: Settings,
) -> AsyncIterator[tuple[FastAPI, CsrfClient, DatabaseForwarder]]:
    """One running app whose database connections pass through a stoppable forwarder."""
    forwarder = DatabaseForwarder(
        database_settings.postgres_host, database_settings.postgres_port, free_local_port()
    )
    await forwarder.start()
    settings = database_settings.model_copy(
        update={
            "postgres_host": "127.0.0.1",
            "postgres_port": forwarder.port,
            "database_connect_timeout_seconds": 2,
        }
    )
    try:
        async with running_app(settings) as (app, client):
            app.state.readiness.mark_ready()
            yield app, client, forwarder
    finally:
        await forwarder.stop()


async def test_requests_and_readiness_recover_when_the_database_returns(
    database_settings: Settings, migrated: Engine
) -> None:
    async with forwarded_app(database_settings) as (_, client, forwarder):
        assert (await client.get(DATABASE_ENDPOINT)).status_code == 200
        assert (await client.get("/health/ready")).status_code == 200  # pool now holds connections

        await forwarder.stop()  # outage: new connections refused, pooled ones cut
        down = await client.get(DATABASE_ENDPOINT)
        not_ready = await client.get("/health/ready")
        assert down.status_code == 503
        assert down.json()["code"] == "service_unavailable"
        assert (not_ready.status_code, not_ready.json()) == (503, {"status": "not_ready"})

        await forwarder.start()  # the database returns; no app restart
        recovered = await client.get(DATABASE_ENDPOINT)
        ready = await client.get("/health/ready")
    assert recovered.status_code == 200
    assert (ready.status_code, ready.json()) == (200, {"status": "ready"})
