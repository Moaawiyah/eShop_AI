"""Read-only media route `/api/v1/media/{key}` (SHOP-062, ADR-0018)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fixture_server.images import png

from app.core.settings import Settings
from app.integrations.storage.keys import make_object_key
from app.integrations.storage.local import LocalFileStorage
from app.main import create_app

DATA = png()
KEY = make_object_key("products", "5", DATA, "image/png")


@pytest.fixture
def media_app(make_settings: Callable[..., Settings], tmp_path: Path) -> FastAPI:
    root = tmp_path / "media"
    app = create_app(
        make_settings(app_env="test", storage_adapter="local", storage_local_root=str(root))
    )
    storage = LocalFileStorage(root)
    asyncio.run(storage.put_object(KEY, DATA, "image/png"))
    (tmp_path / "secret.png").write_bytes(b"outside the media root")
    return app


@pytest.fixture
def client(media_app: FastAPI) -> TestClient:
    return TestClient(media_app)


def test_stored_image_is_served_with_strict_headers(client: TestClient) -> None:
    response = client.get(f"/api/v1/media/{KEY}")
    assert response.status_code == 200
    assert response.content == DATA
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-disposition"] == "inline"
    assert "immutable" in response.headers["cache-control"]
    assert "public" in response.headers["cache-control"]


def test_unknown_key_is_a_problem_details_404(client: TestClient) -> None:
    response = client.get(f"/api/v1/media/products/5/{'0' * 64}.png")
    assert response.status_code == 404
    assert response.json()["code"] == "media_not_found"


@pytest.mark.parametrize(
    "path",
    [
        "../secret.png",
        "products/../../secret.png",
        "products/5/../../../secret.png",
        "%2e%2e/secret.png",
        "products/%2e%2e/%2e%2e/secret.png",
        "products%2f..%2f..%2fsecret.png",
        "products\\5\\x.png",
        "/etc/passwd",
        "products/5/x.svg",
        "products/5/x.PNG",
        "products/5/" + "a" * 300 + ".png",
        "products/5/x.png%00.jpg",
        "products",
        "",
    ],
)
def test_traversal_and_malformed_keys_are_404(client: TestClient, path: str) -> None:
    response = client.get(f"/api/v1/media/{path}")
    assert response.status_code == 404
    assert b"outside the media root" not in response.content


def test_media_is_read_only(client: TestClient) -> None:
    for method in ("post", "put", "delete", "patch"):
        response = getattr(client, method)(f"/api/v1/media/{KEY}")
        assert response.status_code in (403, 405)  # CSRF or method not allowed, never a write
    assert client.get(f"/api/v1/media/{KEY}").content == DATA


def test_directory_listing_is_not_available(client: TestClient) -> None:
    assert client.get("/api/v1/media/products/5/").status_code == 404
    assert client.get("/api/v1/media/products/").status_code == 404
