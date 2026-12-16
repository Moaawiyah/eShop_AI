"""The seed command end to end: CLI run path, then the catalog API (SHOP-025, AC-005)."""

from __future__ import annotations

import logging

import httpx2 as httpx
import pytest
from sqlalchemy import Engine

from app import seed
from app.core.settings import Settings
from app.main import create_app

pytestmark = pytest.mark.anyio


async def test_seeded_catalog_is_served_by_the_api(
    clean_tables: Engine,
    database_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.seed")
    await seed.seed_demo(database_settings)
    assert any(r.getMessage() == "Demo data seeded" for r in caplog.records)

    app = create_app(database_settings)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            tree = (await client.get("/api/v1/categories")).json()
            assert len(tree["items"]) == 8
            listing = (await client.get("/api/v1/products", params={"page_size": 100})).json()
            assert listing["pagination"]["total_items"] >= 500
            for top in tree["items"]:
                params = {"category": top["slug"]}
                body = (await client.get("/api/v1/products", params=params)).json()
                assert body["pagination"]["total_items"] >= 7, top["slug"]
            first = listing["items"][0]
            assert first["image"]["url"].startswith("/demo/placeholders/")
            detail = (await client.get(f"/api/v1/products/{first['slug']}")).json()
            assert detail["specifications"]
    finally:
        await app.state.database.dispose()


def test_main_runs_the_seeder(monkeypatch: pytest.MonkeyPatch, database_settings: Settings) -> None:
    calls: list[Settings] = []

    async def fake_seed(settings: Settings) -> None:
        calls.append(settings)

    monkeypatch.setattr(seed, "get_settings", lambda: database_settings)
    monkeypatch.setattr(seed, "seed_demo", fake_seed)
    assert seed.main(["demo"]) == 0
    assert calls == [database_settings]
