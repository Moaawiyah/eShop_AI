"""Security entries: invisible to `audit.read_own`, and one budget per caller population."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from tests.integration.admin_support import ADMIN, signed_in
from tests.integration.security_audit_support import (
    clear_audit_budgets,
    flush_audit,
    security_rows,
)

pytestmark = pytest.mark.anyio
AUDIT = f"{ADMIN}/audit"
MANAGER = "manager@example.com"


@pytest.fixture(autouse=True)
async def _stores(live_redis: None, database_settings: Settings) -> None:
    await clear_audit_budgets(database_settings)


def own_write(engine: Engine, actor_id: int) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO audit_events (actor_id, actor_label, action, target_type,"
                " target_id, changes) VALUES (:a, 'user:x', 'order.transition', 'order',"
                " 'ES-1', '{}'::jsonb)"
            ),
            {"a": actor_id},
        )


async def test_own_only_search_is_the_same_for_a_staff_id_and_an_unknown_id(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, admin_id),
        signed_in(database_settings, clean_tables, MANAGER, role="order_manager") as (
            app,
            manager,
            manager_id,
        ),
    ):
        own_write(clean_tables, manager_id)
        own_write(clean_tables, manager_id)

        async def views(target_id: int) -> list[Any]:
            assert (await manager.get(f"{ADMIN}/customers/{target_id}")).status_code == 404
            await flush_audit(app)
            queries: list[dict[str, str | int]] = [
                {"target_type": "user", "target_id": target_id},
                {"target_id": target_id},
                {"action": "customer.access_refused"},
                {},
                {"page_size": 1},
                {"page_size": 1, "page": 2},
                {"page_size": 1, "page": 3},
            ]
            bodies = [(await manager.get(AUDIT, params=query)).json() for query in queries]
            return [(body["items"], body["pagination"]) for body in bodies]

        unknown = await views(999_999)
        staff = await views(admin_id)
        assert staff == unknown
        assert [page["total_items"] for _, page in staff] == [0, 0, 0, 2, 2, 2, 2]
        found = await admin.get(AUDIT, params={"action": "customer.access_refused"})
        assert [item["target_id"] for item in found.json()["items"]] == [str(admin_id)]


async def test_customers_cannot_use_up_the_budget_of_staff_refusals(
    database_settings: Settings, clean_tables: Engine
) -> None:
    for index in range(5):  # five accounts on five networks, twenty refusals each
        async with signed_in(
            database_settings, clean_tables, f"c{index}@example.com", role=None
        ) as (_, client, _):
            for _attempt in range(20):
                await client.get(f"{ADMIN}/customers")
    async with signed_in(database_settings, clean_tables, "extra@example.com", role=None) as (
        _,
        client,
        extra_id,
    ):
        await client.get(f"{ADMIN}/customers")  # the customers' budget is used up
    async with signed_in(database_settings, clean_tables, MANAGER, role="order_manager") as (
        _,
        manager,
        manager_id,
    ):
        assert (await manager.get(f"{ADMIN}/users")).status_code == 403
    actors = [row["actor_id"] for row in security_rows(clean_tables, "access.denied")]
    assert len(actors) == 101
    assert extra_id not in actors
    assert actors[-1] == manager_id
