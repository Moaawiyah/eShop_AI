"""The first request after a start does no work that belongs to the start."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx2 as httpx
import pytest
from fastapi import routing

from app.core.settings import Settings
from app.main import create_app

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("prepared", [True, False])
async def test_routes_are_prepared_before_the_first_request(
    make_settings: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch, prepared: bool
) -> None:
    """Without the preparation the hook must fire: else a new FastAPI could make this test blind."""
    if not prepared:
        monkeypatch.setattr("app.main.prepare_routes", lambda _: None)
    app = create_app(make_settings(app_env="test"))
    late: list[Any] = []
    prepare = routing.get_dependant

    def watched(**given: Any) -> Any:
        late.append(given.get("path"))
        return prepare(**given)

    monkeypatch.setattr(routing, "get_dependant", watched)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/health/live")).status_code == 200
        assert (await client.get("/api/v1/no-such-route")).status_code == 404
    assert (late == []) is prepared
