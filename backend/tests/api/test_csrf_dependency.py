"""The CSRF dependency on every unsafe method, without external stores (SHOP-032, AC-002)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.main import create_app
from app.modules.auth import csrf as csrf_module
from app.modules.auth.csrf import verify_csrf
from app.modules.auth.sessions import SessionRecord
from tests.conftest import LogCapture

NOW = datetime(2026, 12, 5, tzinfo=UTC)
TOKEN = "session-csrf-token-123"
SESSION = SessionRecord("hash", None, None, TOKEN, NOW, NOW, NOW)


def session_loader(record: SessionRecord | None) -> Callable[..., Awaitable[SessionRecord | None]]:
    async def load(*_: object) -> SessionRecord | None:
        return record

    return load


@pytest.fixture
def client(make_settings: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch) -> TestClient:
    app: FastAPI = create_app(make_settings(app_env="test"))
    router = APIRouter(prefix="/v/things", dependencies=[Depends(verify_csrf)])

    @router.api_route("", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def thing() -> dict[str, bool]:
        return {"ok": True}

    app.include_router(router)
    monkeypatch.setattr(csrf_module, "get_current_session", session_loader(SESSION))
    return TestClient(app)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_unsafe_methods_need_the_matching_token(client: TestClient, method: str) -> None:
    assert client.request(method, "/v/things").status_code == 403
    assert client.request(method, "/v/things", headers={"X-CSRF-Token": "nope"}).status_code == 403
    ok = client.request(method, "/v/things", headers={"X-CSRF-Token": TOKEN})
    assert ok.status_code == 200


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
def test_safe_methods_do_not_need_a_token(client: TestClient, method: str) -> None:
    assert client.request(method, "/v/things").status_code in (200, 405)


def test_failure_is_a_problem_with_a_correlation_id_and_is_logged_without_the_token(
    client: TestClient, log_capture: LogCapture
) -> None:
    response = client.post("/v/things", headers={"X-CSRF-Token": "secret-wrong-value"})
    body = response.json()
    assert response.status_code == 403
    assert response.headers["content-type"] == "application/problem+json"
    assert (body["code"], body["correlation_id"]) == (
        "csrf_failed",
        response.headers["X-Request-ID"],
    )
    events = [r for r in log_capture.records if r.get("security_event") == "csrf_failed"]
    assert [(e["reason"], e["method"]) for e in events] == [("invalid_token", "POST")]
    assert "secret-wrong-value" not in log_capture.text
    assert TOKEN not in log_capture.text


def test_requests_without_a_session_are_rejected(
    client: TestClient, log_capture: LogCapture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(csrf_module, "get_current_session", session_loader(None))
    response = client.post("/v/things", headers={"X-CSRF-Token": TOKEN})
    assert response.status_code == 403
    assert response.json()["code"] == "csrf_failed"
    assert any(r.get("reason") == "no_session" for r in log_capture.records)


def test_health_endpoints_are_exempt(client: TestClient) -> None:
    assert client.get("/health/live").status_code == 200
    assert client.post("/health/live").status_code == 405  # not 403: outside /api/v1
