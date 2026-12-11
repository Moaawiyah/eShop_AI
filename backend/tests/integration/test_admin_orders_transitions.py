"""Back-office order transitions (SHOP-044): matrix, restock, audit, rollback, concurrency."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from tests.integration.admin_support import count, signed_in
from tests.integration.auth_support import CsrfClient
from tests.integration.commerce_support import Seed, scalar, seed_products
from tests.integration.order_admin_support import (
    ORDERS_URL,
    audit_entries,
    force_status,
    place_paid,
    stock_of,
)

pytestmark = pytest.mark.anyio
STATUSES = (
    "pending_payment",
    "paid",
    "payment_failed",
    "processing",
    "shipped",
    "delivered",
    "cancelled",
    "refunded",
)
VALID = {
    ("pending_payment", "cancelled"),
    ("paid", "processing"),
    ("paid", "cancelled"),
    ("processing", "shipped"),
    ("processing", "cancelled"),
    ("shipped", "delivered"),
}


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


def move(number: str, status: str, note: str | None = None) -> tuple[str, dict[str, Any]]:
    body: dict[str, Any] = {"status": status}
    if note is not None:
        body["note"] = note
    return f"{ORDERS_URL}/{number}/transitions", body


async def send(
    client: CsrfClient, number: str, status: str, note: str | None = None
) -> httpx.Response:
    url, body = move(number, status, note)
    return await client.post(url, json=body)


def status_in_db(engine: Engine, number: str) -> str:
    return str(scalar(engine, "SELECT status FROM orders WHERE order_number = :n", n=number))


async def test_full_transition_matrix(
    database_settings: Settings, clean_tables: Engine, seed: Seed
) -> None:
    number = await place_paid(database_settings, seed.cheap, "ada@example.com", 1)
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        applied = 0
        for current in STATUSES:
            for target in STATUSES:
                force_status(clean_tables, number, current)
                url, body = move(number, target)
                response = await admin.post(url, json=body)
                if (current, target) in VALID:
                    applied += 1
                    assert response.status_code == 200, (current, target)
                    assert response.json()["status"] == target
                    assert status_in_db(clean_tables, number) == target
                else:
                    assert response.status_code == 409, (current, target)
                    assert response.json()["code"] == "invalid_transition"
                    assert status_in_db(clean_tables, number) == current
        assert applied == len(VALID)
        assert len(audit_entries(clean_tables, "order.transition")) == len(VALID)


async def test_fulfilment_flow_records_events_tracking_note_and_one_audit_each(
    database_settings: Settings, clean_tables: Engine, seed: Seed
) -> None:
    number = await place_paid(database_settings, seed.cheap, "ada@example.com", 1)
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        for target in ("processing", "shipped", "delivered"):
            note = "Packed by <b>Sam</b>" if target == "shipped" else None
            response = await send(admin, number, target, note)
            assert response.status_code == 200
        detail = response.json()
        assert detail["allowed_transitions"] == []
        assert detail["tracking_number"].startswith("SIM")
        events = [t for t in detail["timeline"] if t["occurred"]]
        assert [t["code"] for t in events] == [
            "pending_payment",
            "paid",
            "processing",
            "shipped",
            "delivered",
        ]
        assert (
            events[3]["note"] == "Shipped (simulated carrier). Packed by <b>Sam</b>"
        )  # plain text
        rows = audit_entries(clean_tables, "order.transition")
        assert [r["changes"]["status"]["after"] for r in rows] == [
            "processing",
            "shipped",
            "delivered",
        ]
        assert rows[1]["changes"]["note"]["after"] == "Packed by <b>Sam</b>"
        assert {(r["actor_id"], r["target_type"], r["target_id"]) for r in rows} == {
            (admin_id, "order", number)
        }
        for bad in ("two\nlines", "x" * 201, "tab\there"):
            refused = await send(admin, number, "processing", bad)
            assert refused.status_code == 422
        extra = await admin.post(move(number, "processing")[0], json={"status": "shipped", "x": 1})
        assert extra.status_code == 422
        assert len(audit_entries(clean_tables, "order.transition")) == 3  # refusals audit nothing


async def test_cancel_restocks_paid_and_processing_but_not_unpaid(
    database_settings: Settings, clean_tables: Engine, seed: Seed
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        paid = await place_paid(database_settings, seed.cheap, "ada@example.com", 2)
        assert stock_of(clean_tables, seed.cheap) == 48
        assert (await send(admin, paid, "cancelled")).status_code == 200
        assert stock_of(clean_tables, seed.cheap) == 50
        movements = count(
            clean_tables,
            "SELECT count(*) FROM inventory_movements WHERE reason = 'cancellation' "
            "AND delta = 2 AND product_id = :p",
            p=seed.cheap,
        )
        assert movements == 1
        again = await send(admin, paid, "cancelled")  # no second restock
        assert again.status_code == 409
        assert stock_of(clean_tables, seed.cheap) == 50

        processing = await place_paid(database_settings, seed.cheap, "bob@example.com", 3)
        force_status(clean_tables, processing, "processing")
        assert (await send(admin, processing, "cancelled")).status_code == 200
        assert stock_of(clean_tables, seed.cheap) == 50

        unpaid = await place_paid(database_settings, seed.cheap, "cy@example.com", 1)
        force_status(clean_tables, unpaid, "pending_payment")
        before = stock_of(clean_tables, seed.cheap)
        assert (await send(admin, unpaid, "cancelled")).status_code == 200
        assert stock_of(clean_tables, seed.cheap) == before  # nothing was taken, nothing returned
        cancelled = (await admin.get(f"{ORDERS_URL}/{paid}")).json()
        assert cancelled["timeline"][-1]["note"] == "Cancelled by an administrator"
        assert len(audit_entries(clean_tables, "order.transition")) == 3


async def test_unknown_order_is_404_and_audits_nothing(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        response = await send(admin, "ES-0000000000", "processing")
        assert (response.status_code, response.json()["code"]) == (404, "order_not_found")
        assert count(clean_tables, "SELECT count(*) FROM audit_events") == 0


async def test_failure_after_the_audit_write_rolls_back_status_stock_and_audit(
    database_settings: Settings,
    clean_tables: Engine,
    seed: Seed,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.platform import audit

    original = audit.record

    async def record_then_fail(*args: Any, **kwargs: Any) -> Any:
        await original(*args, **kwargs)
        raise RuntimeError("forced failure after the audit write")

    number = await place_paid(database_settings, seed.cheap, "ada@example.com", 2)
    monkeypatch.setattr(audit, "record", record_then_fail)
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        assert (await send(admin, number, "cancelled")).status_code == 500
    assert status_in_db(clean_tables, number) == "paid"
    assert stock_of(clean_tables, seed.cheap) == 48
    assert count(clean_tables, "SELECT count(*) FROM audit_events") == 0
    assert (
        count(clean_tables, "SELECT count(*) FROM order_status_events WHERE status='cancelled'")
        == 0
    )
    assert (
        count(clean_tables, "SELECT count(*) FROM inventory_movements WHERE reason='cancellation'")
        == 0
    )


async def test_concurrent_ship_and_cancel_leave_one_winner(
    database_settings: Settings, clean_tables: Engine, seed: Seed
) -> None:
    number = await place_paid(database_settings, seed.cheap, "ada@example.com", 2)
    force_status(clean_tables, number, "processing")
    async with (
        signed_in(database_settings, clean_tables) as (_, first, _),
        signed_in(database_settings, clean_tables, "two@example.com") as (_, second, _),
    ):
        results = await asyncio.gather(
            send(first, number, "shipped"), send(second, number, "cancelled")
        )
    codes = sorted(r.status_code for r in results)
    assert codes == [200, 409]
    final = status_in_db(clean_tables, number)
    assert final in ("shipped", "cancelled")
    rows = audit_entries(clean_tables, "order.transition")
    assert [r["changes"]["status"]["after"] for r in rows] == [final]
    restocked = final == "cancelled"
    assert stock_of(clean_tables, seed.cheap) == (50 if restocked else 48)
    cancellations = "SELECT count(*) FROM inventory_movements WHERE reason = 'cancellation'"
    assert count(clean_tables, cancellations) == (1 if restocked else 0)


async def test_two_concurrent_cancellations_restock_once(
    database_settings: Settings, clean_tables: Engine, seed: Seed
) -> None:
    number = await place_paid(database_settings, seed.cheap, "ada@example.com", 2)
    async with (
        signed_in(database_settings, clean_tables) as (_, first, _),
        signed_in(database_settings, clean_tables, "two@example.com") as (_, second, _),
    ):
        results = await asyncio.gather(
            send(first, number, "cancelled"), send(second, number, "cancelled")
        )
    assert sorted(r.status_code for r in results) == [200, 409]
    assert stock_of(clean_tables, seed.cheap) == 50
    assert len(audit_entries(clean_tables, "order.transition")) == 1
