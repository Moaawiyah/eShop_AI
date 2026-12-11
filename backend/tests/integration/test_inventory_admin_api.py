"""Back-office inventory API (SHOP-043): overview, adjustments, history, thresholds, audit."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.platform import audit
from tests.integration.admin_support import ADMIN, count, signed_in
from tests.integration.auth_support import CsrfClient
from tests.integration.commerce_support import Seed, seed_products

pytestmark = pytest.mark.anyio
INVENTORY = f"{ADMIN}/inventory"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


def adjustments(product_id: int) -> str:
    return f"{INVENTORY}/{product_id}/adjustments"


def on_hand(engine: Engine, product_id: int) -> int:
    return count(engine, "SELECT on_hand FROM inventory_items WHERE product_id = :p", p=product_id)


def audit_actions(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT action FROM audit_events ORDER BY id"))
        return [row[0] for row in rows]


async def adjust(
    client: CsrfClient, product_id: int, delta: int, reason: str | None = "received", **extra: Any
) -> Any:
    body: dict[str, Any] = {"delta": delta, **extra}
    if reason is not None:
        body["reason"] = reason
    return await client.post(adjustments(product_id), json=body)


async def test_overview_shows_exact_counts_search_filter_and_pagination(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed = await seed_products(session)
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        everything = (await admin.get(INVENTORY)).json()
        assert everything["pagination"]["total_items"] == 5
        by_id = {i["product"]["id"]: i for i in everything["items"]}
        cheap = by_id[seed.cheap]
        assert cheap["on_hand"] == 50
        assert cheap["low_stock_threshold"] == 5
        assert cheap["status"] == "in_stock"
        assert cheap["last_movement_at"] is None
        assert cheap["product"] == {"id": seed.cheap, "sku": "SKU-cheap", "name": "Product cheap"}
        assert by_id[seed.sold_out]["status"] == "out_of_stock"

        by_sku = (await admin.get(INVENTORY, params={"q": "sku-pRiCey"})).json()
        assert [i["product"]["id"] for i in by_sku["items"]] == [seed.pricey]
        by_name = (await admin.get(INVENTORY, params={"q": "Product sold"})).json()
        assert [i["product"]["id"] for i in by_name["items"]] == [seed.sold_out]
        assert (await admin.get(INVENTORY, params={"q": "100%_"})).json()["items"] == []

        assert (await adjust(admin, seed.pricey, -1, "lost")).status_code == 201  # 3 -> 2: low
        low = (await admin.get(INVENTORY, params={"status": "low_stock"})).json()
        assert [i["product"]["id"] for i in low["items"]] == [seed.pricey]
        assert low["items"][0]["last_movement_at"] is not None
        attention = (await admin.get(INVENTORY, params={"status": "attention"})).json()
        assert {i["product"]["id"] for i in attention["items"]} == {seed.pricey, seed.sold_out}
        out = (await admin.get(INVENTORY, params={"status": "out_of_stock"})).json()
        assert [i["product"]["id"] for i in out["items"]] == [seed.sold_out]

        page = (await admin.get(INVENTORY, params={"page": 2, "page_size": 2})).json()
        assert len(page["items"]) == 2
        assert page["pagination"] == {"page": 2, "page_size": 2, "total_items": 5, "total_pages": 3}
        assert (await admin.get(INVENTORY, params={"status": "bogus"})).status_code == 422
        assert (await admin.get(INVENTORY, params={"page_size": 101})).status_code == 422


async def test_adjustment_records_movement_actor_and_exactly_one_audit_entry(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed = await seed_products(session)
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        response = await adjust(admin, seed.cheap, 7, "received", note="  Pallet 4  ")
        assert response.status_code == 201
        body = response.json()
        assert body["item"]["on_hand"] == 57
        assert body["item"]["last_movement_at"] is not None
        movement = body["movement"]
        assert (movement["delta"], movement["reason"]) == (7, "adjustment")
        assert (movement["adjustment_reason"], movement["note"]) == ("received", "Pallet 4")
        assert movement["actor"]["id"] == admin_id
        assert movement["order_id"] is None
        assert response.headers["cache-control"] == "no-store"

        assert on_hand(clean_tables, seed.cheap) == 57
        assert audit_actions(clean_tables) == ["inventory.adjust"]
        with clean_tables.connect() as conn:
            row = conn.execute(
                text("SELECT actor_id, target_type, target_id, changes FROM audit_events")
            ).one()
        assert (row.actor_id, row.target_type, row.target_id) == (
            admin_id,
            "inventory_item",
            str(seed.cheap),
        )
        assert row.changes["on_hand"] == {"before": 50, "after": 57}
        assert row.changes["reason"]["after"] == "received"


@pytest.mark.parametrize(
    ("payload", "status", "code"),
    [
        ({"delta": 5}, 422, "validation_error"),  # reason is mandatory
        ({"delta": 5, "reason": "because"}, 422, "validation_error"),
        ({"delta": 0, "reason": "correction"}, 422, "validation_error"),
        ({"delta": 100_001, "reason": "received"}, 422, "validation_error"),
        ({"delta": -100_001, "reason": "lost"}, 422, "validation_error"),
        ({"delta": 1.5, "reason": "received"}, 422, "validation_error"),
        ({"delta": 5, "reason": "received", "note": "x" * 501}, 422, "validation_error"),
        ({"delta": 5, "reason": "received", "note": "bad\x00note"}, 422, "validation_error"),
        ({"delta": 5, "reason": "received", "on_hand": 9}, 422, "validation_error"),
        ({"delta": -5, "reason": "received"}, 422, "invalid_adjustment"),
        ({"delta": 5, "reason": "damaged"}, 422, "invalid_adjustment"),
        ({"delta": -51, "reason": "correction"}, 409, "stock_would_be_negative"),
        ({"delta": -51, "reason": "lost"}, 409, "stock_would_be_negative"),
    ],
)
async def test_refused_adjustments_change_and_record_nothing(
    database_settings: Settings,
    session: AsyncSession,
    clean_tables: Engine,
    payload: dict[str, Any],
    status: int,
    code: str,
) -> None:
    seed = await seed_products(session)
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        before = on_hand(clean_tables, seed.cheap)
        moves = count(clean_tables, "SELECT count(*) FROM inventory_movements")
        audits = count(clean_tables, "SELECT count(*) FROM audit_events")
        response = await admin.post(adjustments(seed.cheap), json=payload)
        assert response.status_code == status
        assert response.json()["code"] == code
        assert on_hand(clean_tables, seed.cheap) == before
        assert count(clean_tables, "SELECT count(*) FROM inventory_movements") == moves
        assert count(clean_tables, "SELECT count(*) FROM audit_events") == audits


async def test_stock_cannot_exceed_the_maximum_level(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed = await seed_products(session)
    with clean_tables.begin() as conn:
        conn.execute(
            text("UPDATE inventory_items SET on_hand = 999990 WHERE product_id = :p"),
            {"p": seed.cheap},
        )
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        refused = await adjust(admin, seed.cheap, 11)
        assert (refused.status_code, refused.json()["code"]) == (409, "stock_limit_exceeded")
        assert (await adjust(admin, seed.cheap, 10)).json()["item"]["on_hand"] == 1_000_000


async def test_unknown_product_is_404_and_creates_nothing(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    await seed_products(session)
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        response = await adjust(admin, 999_999, 5)
        assert response.status_code == 404
        assert response.json()["code"] == "target_not_found"
        put = await admin.put(
            f"{INVENTORY}/999999/low-stock-threshold", json={"low_stock_threshold": 3}
        )
        assert put.status_code == 404
    assert (
        count(clean_tables, "SELECT count(*) FROM inventory_items WHERE product_id = 999999") == 0
    )
    assert count(clean_tables, "SELECT count(*) FROM audit_events") == 0


async def test_a_failure_after_the_audit_write_rolls_everything_back(
    database_settings: Settings,
    session: AsyncSession,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed = await seed_products(session)
    original = audit.record

    async def record_then_fail(*args: Any, **kwargs: Any) -> Any:
        await original(*args, **kwargs)
        raise RuntimeError("forced failure after the audit write")

    monkeypatch.setattr(audit, "record", record_then_fail)
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        assert (await adjust(admin, seed.cheap, 5)).status_code == 500
        put = await admin.put(
            f"{INVENTORY}/{seed.cheap}/low-stock-threshold", json={"low_stock_threshold": 9}
        )
        assert put.status_code == 500
    assert on_hand(clean_tables, seed.cheap) == 50
    assert count(clean_tables, "SELECT count(*) FROM inventory_movements") == 0
    assert count(clean_tables, "SELECT count(*) FROM audit_events") == 0
    assert (
        count(
            clean_tables,
            "SELECT low_stock_threshold FROM inventory_items WHERE product_id = :p",
            p=seed.cheap,
        )
        == 5
    )


async def test_threshold_update_is_validated_audited_and_changes_the_status(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed: Seed = await seed_products(session)
    url = f"{INVENTORY}/{seed.cheap}/low-stock-threshold"
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        response = await admin.put(url, json={"low_stock_threshold": 60})
        assert response.status_code == 200
        assert response.json()["status"] == "low_stock"  # 50 <= 60
        assert response.json()["low_stock_threshold"] == 60
        assert audit_actions(clean_tables) == ["inventory.threshold_update"]
        with clean_tables.connect() as conn:
            row = conn.execute(text("SELECT actor_id, changes FROM audit_events")).one()
        assert row.actor_id == admin_id
        assert row.changes == {"low_stock_threshold": {"before": 5, "after": 60}}

        same = await admin.put(url, json={"low_stock_threshold": 60})  # no-op: no second entry
        assert same.status_code == 200
        assert len(audit_actions(clean_tables)) == 1
        assert (await admin.put(url, json={"low_stock_threshold": 0})).json()[
            "status"
        ] == "in_stock"
        for bad in (-1, 10_001, "x", None):
            assert (await admin.put(url, json={"low_stock_threshold": bad})).status_code == 422
        assert (await admin.put(url, json={})).status_code == 422
    assert len(audit_actions(clean_tables)) == 2


async def test_movement_history_is_newest_first_and_filterable(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed = await seed_products(session)
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        await adjust(admin, seed.cheap, 5, "received")
        await adjust(admin, seed.cheap, -2, "damaged", note="dropped")
        await adjust(admin, seed.spare, 1, "returned")
        with clean_tables.begin() as conn:  # a sale, as checkout writes it
            conn.execute(
                text(
                    "INSERT INTO inventory_movements (product_id, delta, reason)"
                    " VALUES (:p, -1, 'sale')"
                ),
                {"p": seed.cheap},
            )
        history = (await admin.get(f"{INVENTORY}/movements")).json()
        assert history["pagination"]["total_items"] == 4
        assert [m["reason"] for m in history["items"]] == [
            "sale",
            "adjustment",
            "adjustment",
            "adjustment",
        ]
        assert history["items"][0]["actor"] is None
        assert history["items"][1]["product"]["sku"] == "SKU-spare"

        mine = (await admin.get(f"{INVENTORY}/{seed.cheap}/movements")).json()
        assert [m["delta"] for m in mine["items"]] == [-1, -2, 5]
        assert mine["items"][1]["actor"]["id"] == admin_id
        assert mine["items"][1]["note"] == "dropped"
        by_code = (await admin.get(f"{INVENTORY}/movements", params={"reason": "damaged"})).json()
        assert [m["delta"] for m in by_code["items"]] == [-2]
        by_kind = (await admin.get(f"{INVENTORY}/movements", params={"reason": "sale"})).json()
        assert by_kind["pagination"]["total_items"] == 1
        by_product = (
            await admin.get(f"{INVENTORY}/movements", params={"product_id": seed.spare})
        ).json()
        assert by_product["pagination"]["total_items"] == 1
        paged = (
            await admin.get(f"{INVENTORY}/movements", params={"page_size": 3, "page": 2})
        ).json()
        assert len(paged["items"]) == 1

        future = {"from": "2999-01-01T00:00:00Z"}
        assert (await admin.get(f"{INVENTORY}/movements", params=future)).json()["items"] == []
        until = {"to": "2000-01-01T00:00:00"}
        assert (await admin.get(f"{INVENTORY}/movements", params=until)).json()["items"] == []
        inverted = {"from": "2025-01-02T00:00:00Z", "to": "2025-01-01T00:00:00Z"}
        bad = await admin.get(f"{INVENTORY}/movements", params=inverted)
        assert bad.status_code == 422
        assert bad.json()["code"] == "invalid_time_range"
        assert (
            await admin.get(f"{INVENTORY}/movements", params={"reason": "x"})
        ).status_code == 422


async def test_a_product_without_a_stock_row_can_be_received_into(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed = await seed_products(session)
    with clean_tables.begin() as conn:
        conn.execute(text("DELETE FROM inventory_items WHERE product_id = :p"), {"p": seed.spare})
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        refused = await adjust(admin, seed.spare, -1, "lost")
        assert refused.status_code == 409
        assert (await adjust(admin, seed.spare, 4, "received")).json()["item"]["on_hand"] == 4


async def test_a_blank_note_is_stored_as_no_note(
    database_settings: Settings, session: AsyncSession, clean_tables: Engine
) -> None:
    seed = await seed_products(session)
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        response = await adjust(admin, seed.cheap, 1, "correction", note="   ")
        assert response.status_code == 201
        assert response.json()["movement"]["note"] is None
