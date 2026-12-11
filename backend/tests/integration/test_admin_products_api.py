"""Admin product API (SHOP-042): create, edit, status, validation, concurrency, audit."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from tests.integration.admin_support import count, signed_in
from tests.integration.catalog_admin_support import (
    IMAGE,
    PRODUCTS,
    attribute,
    audit_rows,
    make_category,
    make_product,
    product_body,
    publish,
    set_attributes,
    set_status,
)

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


async def test_create_starts_as_a_draft_with_one_audit_entry(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, admin_id):
        category = await make_category(admin)
        created = await make_product(admin, category["id"])
        assert created["status"] == "draft"
        assert created["brand"] == "Acme"
        assert created["images"][0]["url"] == "/demo/placeholders/audio.svg"
        assert created["on_hand"] == 0
        # A new product is listed in the inventory at zero, so stock can be received in the UI.
        stock = (
            await admin.get("/api/v1/admin/inventory", params={"status": "out_of_stock"})
        ).json()
        assert [row["product"]["id"] for row in stock["items"]] == [created["id"]]
        assert stock["items"][0]["on_hand"] == 0
        rows = audit_rows(clean_tables, "product.create")
        assert len(rows) == 1
        assert rows[0]["target_id"] == str(created["id"])
        assert rows[0]["actor_label"] == f"user:{admin_id}"
        assert rows[0]["changes"]["price_cents"] == {"before": None, "after": 1999}
        assert rows[0]["changes"]["status"]["after"] == "draft"
        assert "password" not in str(rows[0]["changes"])


async def test_detail_shows_exact_stock_and_the_list_filters(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        audio = await make_category(admin)
        other = await make_category(admin, "video")
        first = await make_product(admin, audio["id"])
        await make_product(
            admin, other["id"], sku="SKU-2", slug="gadget", name="Gadget", brand="Zed"
        )
        with clean_tables.begin() as conn:
            conn.execute(
                text("UPDATE inventory_items SET on_hand = 7 WHERE product_id = :p"),
                {"p": first["id"]},
            )
        detail = (await admin.get(f"{PRODUCTS}/{first['id']}")).json()
        assert detail["on_hand"] == 7
        listing = (await admin.get(PRODUCTS)).json()
        assert listing["pagination"]["total_items"] == 2
        assert "on_hand" not in listing["items"][0]

        def names(body: dict[str, Any]) -> list[str]:
            return [i["name"] for i in body["items"]]

        assert names((await admin.get(PRODUCTS, params={"q": "gadg"})).json()) == ["Gadget"]
        assert names((await admin.get(PRODUCTS, params={"q": "%"})).json()) == []
        assert names((await admin.get(PRODUCTS, params={"brand": "zed"})).json()) == ["Gadget"]
        by_category = await admin.get(PRODUCTS, params={"category_id": audio["id"]})
        assert names(by_category.json()) == ["Widget"]
        assert (await admin.get(PRODUCTS, params={"status": "active"})).json()["items"] == []
        paged = (await admin.get(PRODUCTS, params={"page_size": 1, "page": 2})).json()
        assert len(paged["items"]) == 1
        assert paged["pagination"]["total_pages"] == 2
        assert (await admin.get(PRODUCTS, params={"status": "bogus"})).status_code == 422
        brands = (await admin.get("/api/v1/admin/brands")).json()
        assert [b["slug"] for b in brands] == ["acme", "zed"]
        assert (await admin.get(f"{PRODUCTS}/999999")).status_code == 404


@pytest.mark.parametrize(
    "over",
    [
        {"price_cents": 19.99},
        {"price_cents": 0},
        {"price_cents": 100_000_001},
        {"price_cents": True},
        {"slug": "Not A Slug"},
        {"sku": "lower"},
        {"brand": "!!!"},
        {"list_price_cents": 100},
        {"images": [{**IMAGE, "url": "https://evil.example.com/a.png"}]},
        {"images": [{**IMAGE, "url": "/demo/../secret.png"}]},
        {"specifications": {"unknown": 1}},
        {"role": "administrator"},
    ],
)
async def test_invalid_creates_are_refused_without_audit(
    database_settings: Settings, clean_tables: Engine, over: dict[str, Any]
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        before = len(audit_rows(clean_tables))
        response = await admin.post(PRODUCTS, json=product_body(category["id"], **over))
        assert response.status_code == 422, response.text
        assert response.json()["correlation_id"]
        assert len(audit_rows(clean_tables)) == before
        assert count(clean_tables, "SELECT count(*) FROM products") == 0


async def test_creating_with_unknown_or_archived_category_or_duplicates_conflicts(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        await make_product(admin, category["id"])
        missing = await admin.post(PRODUCTS, json=product_body(99999))
        assert (missing.status_code, missing.json()["code"]) == (404, "category_not_found")
        slug = await admin.post(PRODUCTS, json=product_body(category["id"], sku="SKU-9"))
        assert (slug.status_code, slug.json()["code"]) == (409, "slug_taken")
        sku = await admin.post(PRODUCTS, json=product_body(category["id"], slug="other"))
        assert (sku.status_code, sku.json()["code"]) == (409, "sku_taken")
        tree = (await admin.get("/api/v1/admin/categories")).json()["items"][0]
        archived = await admin.post(
            f"/api/v1/admin/categories/{tree['id']}/archive",
            json={"updated_at": tree["updated_at"]},
        )
        assert archived.status_code == 200, archived.text
        refused = await admin.post(PRODUCTS, json=product_body(category["id"], sku="S3", slug="s3"))
        assert (refused.status_code, refused.json()["code"]) == (409, "category_archived")
        assert len(audit_rows(clean_tables, "product.create")) == 1


async def test_update_records_changes_and_refuses_stale_writes(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        product = await make_product(admin, category["id"])
        url = f"{PRODUCTS}/{product['id']}"
        patch = {"updated_at": product["updated_at"], "name": "Widget Pro", "price_cents": 2500}
        updated = await admin.patch(url, json={**patch, "brand": "Zed", "list_price_cents": 3000})
        assert updated.status_code == 200, updated.text
        body = updated.json()
        assert (body["name"], body["price_cents"], body["brand"]) == ("Widget Pro", 2500, "Zed")
        assert body["updated_at"] != product["updated_at"]
        rows = audit_rows(clean_tables, "product.update")
        assert len(rows) == 1
        assert rows[0]["changes"]["name"] == {"before": "Widget", "after": "Widget Pro"}
        assert rows[0]["changes"]["brand"] == {"before": "Acme", "after": "Zed"}
        assert set(rows[0]["changes"]) == {"name", "price_cents", "brand", "list_price_cents"}
        stale = await admin.patch(url, json={**patch, "name": "Lost update"})
        assert (stale.status_code, stale.json()["code"]) == (409, "stale_record")
        assert (await admin.get(url)).json()["name"] == "Widget Pro"
        assert len(audit_rows(clean_tables, "product.update")) == 1
        fresh = {"updated_at": body["updated_at"]}
        noop = await admin.patch(url, json={**fresh, "name": "Widget Pro", "price_cents": 2500})
        assert noop.status_code == 200
        assert noop.json()["updated_at"] == body["updated_at"]
        assert len(audit_rows(clean_tables, "product.update")) == 1
        cleared = await admin.patch(url, json={**fresh, "list_price_cents": None, "slug": "w-pro"})
        assert cleared.status_code == 200
        assert cleared.json()["list_price_cents"] is None
        bad = await admin.patch(
            url, json={"updated_at": cleared.json()["updated_at"], "price_cents": 9.5}
        )
        assert bad.status_code == 422
        missing_version = await admin.patch(url, json={"name": "x"})
        assert missing_version.status_code == 422
        assert (await admin.patch(f"{PRODUCTS}/999999", json=patch)).status_code == 404


async def test_slug_conflicts_and_price_rules_on_update(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        await make_product(admin, category["id"], sku="A-1", slug="first")
        second = await make_product(admin, category["id"], sku="B-1", slug="second")
        url = f"{PRODUCTS}/{second['id']}"
        clash = await admin.patch(url, json={"updated_at": second["updated_at"], "slug": "first"})
        assert (clash.status_code, clash.json()["code"]) == (409, "slug_taken")
        low = await admin.patch(
            url, json={"updated_at": second["updated_at"], "list_price_cents": 5}
        )
        assert (low.status_code, low.json()["code"]) == (422, "invalid_catalog_data")


async def test_specifications_follow_the_category_schema(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        schema = [
            attribute("ram_gb", required=True, unit="GB"),
            attribute("panel", "text"),
            attribute("touch", "boolean"),
        ]
        assert (await set_attributes(admin, category, schema)).status_code == 200
        body = {"ram_gb": 16, "panel": "OLED", "touch": True}
        product = await make_product(admin, category["id"], specifications=body)
        assert product["specifications"] == {"ram_gb": 16.0, "panel": "OLED", "touch": True}
        for bad in ({"colour": "red"}, {"ram_gb": "16"}, {"ram_gb": -1}, {"touch": 1.5}):
            response = await admin.post(
                PRODUCTS,
                json=product_body(category["id"], sku="S-2", slug="s-2", specifications=bad),
            )
            assert response.status_code == 422, bad
        url = f"{PRODUCTS}/{product['id']}"
        edit = await admin.patch(
            url, json={"updated_at": product["updated_at"], "specifications": {"ram_gb": 32}}
        )
        assert edit.status_code == 200
        assert edit.json()["specifications"] == {"ram_gb": 32.0}
        changes = audit_rows(clean_tables, "product.update")[0]["changes"]["specifications"]
        assert changes["after"] == {"ram_gb": 32.0}
        draft_without_required = await make_product(
            admin, category["id"], sku="S-3", slug="s-3", specifications={"panel": "LCD"}
        )
        blocked = await set_status(admin, draft_without_required, "active")
        assert (blocked.status_code, blocked.json()["code"]) == (409, "activation_blocked")
        published = await publish(admin, edit.json())
        again = await admin.patch(
            url, json={"updated_at": published["updated_at"], "specifications": {"panel": "x"}}
        )
        assert again.status_code == 422  # an active product keeps its required attributes
        text_ = (await admin.get(f"{PRODUCTS}/{product['id']}")).json()
        assert text_["specifications"] == {"ram_gb": 32.0}


async def test_moving_a_product_revalidates_specifications(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        audio, video = await make_category(admin), await make_category(admin, "video")
        assert (await set_attributes(admin, audio, [attribute("ram_gb")])).status_code == 200
        product = await make_product(admin, audio["id"], specifications={"ram_gb": 8})
        url = f"{PRODUCTS}/{product['id']}"
        refused = await admin.patch(
            url, json={"updated_at": product["updated_at"], "category_id": video["id"]}
        )
        assert refused.status_code == 422
        moved = await admin.patch(
            url,
            json={
                "updated_at": product["updated_at"],
                "category_id": video["id"],
                "specifications": {},
            },
        )
        assert moved.status_code == 200
        assert moved.json()["category_id"] == video["id"]
        assert audit_rows(clean_tables, "product.update")[0]["changes"]["category_id"] == {
            "before": audio["id"],
            "after": video["id"],
        }
        missing = await admin.patch(
            url, json={"updated_at": moved.json()["updated_at"], "category_id": 99999}
        )
        assert missing.status_code == 404


async def test_images_can_be_replaced_and_hosts_are_allow_listed(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings = database_settings.model_copy(update={"catalog_image_hosts": ["images.example.com"]})
    async with signed_in(settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        product = await make_product(admin, category["id"])
        url = f"{PRODUCTS}/{product['id']}"
        remote = {**IMAGE, "url": "https://images.example.com/a.png", "license": "CC0-1.0"}
        edited = await admin.patch(
            url, json={"updated_at": product["updated_at"], "images": [remote, IMAGE]}
        )
        assert edited.status_code == 200, edited.text
        assert [i["url"] for i in edited.json()["images"]] == [
            "https://images.example.com/a.png",
            "/demo/placeholders/audio.svg",
        ]
        change = audit_rows(clean_tables, "product.update")[0]["changes"]["images"]
        assert len(change["before"]) == 1
        assert len(change["after"]) == 2
        same = await admin.patch(
            url, json={"updated_at": edited.json()["updated_at"], "images": [remote, IMAGE]}
        )
        assert same.status_code == 200
        assert len(audit_rows(clean_tables, "product.update")) == 1
        foreign = {**IMAGE, "url": "https://other.example.com/a.png"}
        refused = await admin.patch(
            url, json={"updated_at": edited.json()["updated_at"], "images": [foreign]}
        )
        assert refused.status_code == 422
        published = await publish(admin, edited.json())
        empty = await admin.patch(url, json={"updated_at": published["updated_at"], "images": []})
        assert empty.status_code == 422  # an active product keeps an image


async def test_status_transitions(database_settings: Settings, clean_tables: Engine) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        product = await make_product(admin, category["id"])
        assert (await set_status(admin, product, "archived")).status_code == 409  # draft->archived
        noop = await set_status(admin, product, "draft")
        assert noop.status_code == 200
        assert not audit_rows(clean_tables, "product.status_change")
        active = await publish(admin, product)
        assert active["status"] == "active"
        back = await set_status(admin, active, "draft")
        assert (back.status_code, back.json()["code"]) == (409, "invalid_status_transition")
        stale = await set_status(admin, product, "archived")
        assert (stale.status_code, stale.json()["code"]) == (409, "stale_record")
        archived = (await set_status(admin, active, "archived")).json()
        restored = (await set_status(admin, archived, "draft")).json()
        assert restored["status"] == "draft"
        again = await publish(admin, restored)
        assert again["status"] == "active"
        rows = audit_rows(clean_tables, "product.status_change")
        assert [r["changes"]["status"]["after"] for r in rows] == [
            "active",
            "archived",
            "draft",
            "active",
        ]
        assert (
            await admin.post(
                f"{PRODUCTS}/9999/status",
                json={"status": "active", "updated_at": product["updated_at"]},
            )
        ).status_code == 404
        no_image = await make_product(admin, category["id"], sku="S-2", slug="s-2", images=[])
        blocked = await set_status(admin, no_image, "active")
        assert (blocked.status_code, blocked.json()["code"]) == (409, "activation_blocked")


async def test_only_active_products_are_visible_to_customers(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        product = await make_product(admin, category["id"], name="Visible Gizmo", slug="gizmo")

        async def visible() -> tuple[int, int, int]:
            detail = await admin.get("/api/v1/products/gizmo")
            listing = (await admin.get("/api/v1/products")).json()["pagination"]["total_items"]
            found = (await admin.get("/api/v1/search", params={"q": "gizmo"})).json()
            return detail.status_code, listing, found["pagination"]["total_items"]

        assert await visible() == (404, 0, 0)  # draft
        active = await publish(admin, product)
        assert await visible() == (200, 1, 1)
        archived = (await set_status(admin, active, "archived")).json()
        assert await visible() == (404, 0, 0)  # archived
        await set_status(admin, archived, "active")
        assert await visible() == (200, 1, 1)  # restored
        stock = (await admin.get("/api/v1/products/gizmo")).json()
        assert "on_hand" not in stock
        assert stock["availability"] == "out_of_stock"


async def test_a_failure_after_the_audit_write_rolls_back_the_product(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.platform import audit

    original = audit.record

    async def record_then_fail(*args: Any, **kwargs: Any) -> Any:
        await original(*args, **kwargs)
        raise RuntimeError("forced failure after the audit write")

    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        monkeypatch.setattr(audit, "record", record_then_fail)
        response = await admin.post(PRODUCTS, json=product_body(category["id"]))
        assert response.status_code == 500
        assert count(clean_tables, "SELECT count(*) FROM products") == 0
        assert count(clean_tables, "SELECT count(*) FROM brands") == 0
        assert (
            count(clean_tables, "SELECT count(*) FROM audit_events WHERE action LIKE 'product.%'")
            == 0
        )
        monkeypatch.undo()
        product = await make_product(admin, category["id"])
        monkeypatch.setattr(audit, "record", record_then_fail)
        failed = await admin.patch(
            f"{PRODUCTS}/{product['id']}", json={"updated_at": product["updated_at"], "name": "New"}
        )
        assert failed.status_code == 500
        failed_status = await set_status(admin, product, "active")
        assert failed_status.status_code == 500
        monkeypatch.undo()
        current = (await admin.get(f"{PRODUCTS}/{product['id']}")).json()
        assert (current["name"], current["status"]) == ("Widget", "draft")
        assert len(audit_rows(clean_tables, "product.update")) == 0
