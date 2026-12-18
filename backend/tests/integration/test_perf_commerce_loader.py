"""Customers and historical orders of the performance dataset (SHOP-081)."""

from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.modules.auth.passwords import PasswordService
from app.modules.catalog.models import Product
from app.modules.orders.models import Order, OrderItem
from app.modules.users.models import User
from perf import cli
from perf.commerce_loader import clear_commerce, load_commerce
from perf.dataset import DatasetSize, generate
from perf.loader import load_dataset

pytestmark = pytest.mark.anyio
SIZE = DatasetSize(products=300, customers=12, orders=40)


async def count(session: AsyncSession, model: type) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def test_customers_and_orders_match_the_dataset(session: AsyncSession) -> None:
    dataset = generate(7, SIZE)
    await load_dataset(session, dataset)
    counts = await load_commerce(session, dataset, "x" * 40)
    assert counts["users"] == 12
    assert counts["orders"] == 40
    assert counts["order_items"] == sum(len(o["lines"]) for o in dataset.orders)
    expected = sum(o["total_cents"] for o in dataset.orders)
    stored = (await session.execute(select(func.sum(Order.total_cents)))).scalar_one()
    assert stored == expected  # integer cents, the check constraints held


async def test_reload_replaces_commerce_without_duplicates(session: AsyncSession) -> None:
    dataset = generate(7, SIZE)
    await load_dataset(session, dataset)
    first = await load_commerce(session, dataset, "x" * 40)
    assert await load_commerce(session, dataset, "x" * 40) == first


async def test_products_can_be_replaced_after_clearing_commerce(session: AsyncSession) -> None:
    dataset = generate(7, SIZE)
    await load_dataset(session, dataset)
    await load_commerce(session, dataset, "x" * 40)
    await clear_commerce(session)  # orders reference products: they go first
    await load_dataset(session, generate(8, DatasetSize(100, 5, 5)))
    assert await count(session, Order) == await count(session, OrderItem) == 0
    assert await count(session, User) == 0


async def test_customer_password_is_the_supplied_one(session: AsyncSession) -> None:
    dataset = generate(7, SIZE)
    await load_dataset(session, dataset)
    service = PasswordService()
    stored = await service.hash("a-synthetic-password-1")
    await load_commerce(session, dataset, stored)
    row = (
        await session.execute(select(User).where(User.email == "customer0001@example.test"))
    ).scalar_one()
    assert await service.verify(row.password_hash, "a-synthetic-password-1")
    assert not await service.verify(row.password_hash, "another-password-123")


async def test_cli_loads_commerce_and_writes_the_workload(
    session: AsyncSession,
    database_settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(cli.PASSWORD_VARIABLE, "a-synthetic-password-1")
    options = Namespace(seed=7, commerce=True, output=tmp_path / "workload.json")
    await cli.run_load(database_settings, options, SIZE)
    assert await count(session, User) == 12
    await cli.run_load(database_settings, options, SIZE)  # a second run replaces the first
    assert await count(session, Order) == 40
    await cli.run_workload(database_settings, options, SIZE)
    workload = json.loads(options.output.read_text(encoding="utf-8"))
    assert workload["seed"] == 7
    assert {p["id"] for p in workload["products"]} <= set(
        (await session.execute(select(Product.id))).scalars()
    )
