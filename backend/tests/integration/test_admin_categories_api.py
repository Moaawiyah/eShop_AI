"""Admin category API (SHOP-042): tree, hierarchy rules, archive and attribute schemas."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from tests.integration.admin_support import ADMIN, signed_in
from tests.integration.auth_support import CsrfClient
from tests.integration.catalog_admin_support import (
    CATEGORIES,
    attribute,
    audit_rows,
    make_category,
    make_product,
    publish,
    set_attributes,
)

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


async def flat(admin: CsrfClient) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}

    def walk(nodes: list[dict[str, Any]]) -> None:
        for node in nodes:
            found[node["slug"]] = node
            walk(node["children"])

    walk((await admin.get(CATEGORIES)).json()["items"])
    return found


async def post(admin: CsrfClient, node: dict[str, Any], action: str, **body: Any) -> Any:
    return await admin.post(
        f"{CATEGORIES}/{node['id']}/{action}", json={"updated_at": node["updated_at"], **body}
    )


async def test_create_builds_a_tree_with_audit_and_a_depth_limit(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        parent: dict[str, Any] | None = None
        for level in range(4):
            parent = await make_category(admin, f"level-{level}", parent["id"] if parent else None)
        assert parent is not None
        assert parent["depth"] == 3
        too_deep = await admin.post(
            CATEGORIES, json={"slug": "level-4", "name": "L4", "parent_id": parent["id"]}
        )
        assert (too_deep.status_code, too_deep.json()["code"]) == (409, "category_depth_exceeded")
        dup = await admin.post(CATEGORIES, json={"slug": "level-0", "name": "Again"})
        assert (dup.status_code, dup.json()["code"]) == (409, "slug_taken")
        bad = await admin.post(CATEGORIES, json={"slug": "Bad Slug", "name": "x"})
        assert (bad.status_code, bad.json()["code"]) == (422, "invalid_catalog_data")
        orphan = await admin.post(CATEGORIES, json={"slug": "o", "name": "o", "parent_id": 9999})
        assert orphan.status_code == 404
        tree = (await admin.get(CATEGORIES)).json()["items"]
        assert tree[0]["children"][0]["children"][0]["children"][0]["slug"] == "level-3"
        rows = audit_rows(clean_tables, "category.create")
        assert len(rows) == 4
        assert rows[0]["changes"]["slug"] == {"before": None, "after": "level-0"}
        assert len(audit_rows(clean_tables)) == 4  # refusals recorded nothing


async def test_update_renames_and_detects_stale_versions(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        audio = await make_category(admin)
        video = await make_category(admin, "video")
        renamed = await admin.patch(
            f"{CATEGORIES}/{audio['id']}",
            json={"updated_at": audio["updated_at"], "name": "Sound", "slug": "sound"},
        )
        assert renamed.status_code == 200, renamed.text
        assert (renamed.json()["name"], renamed.json()["slug"]) == ("Sound", "sound")
        change = audit_rows(clean_tables, "category.update")[0]["changes"]
        assert change["name"] == {"before": "Audio", "after": "Sound"}
        stale = await admin.patch(
            f"{CATEGORIES}/{audio['id']}", json={"updated_at": audio["updated_at"], "name": "X"}
        )
        assert (stale.status_code, stale.json()["code"]) == (409, "stale_record")
        current = renamed.json()
        noop = await admin.patch(
            f"{CATEGORIES}/{audio['id']}",
            json={"updated_at": current["updated_at"], "name": "Sound"},
        )
        assert noop.status_code == 200
        assert len(audit_rows(clean_tables, "category.update")) == 1
        clash = await admin.patch(
            f"{CATEGORIES}/{audio['id']}",
            json={"updated_at": current["updated_at"], "slug": video["slug"]},
        )
        assert (clash.status_code, clash.json()["code"]) == (409, "slug_taken")
        ghost = await admin.patch(
            f"{CATEGORIES}/9999", json={"updated_at": current["updated_at"], "name": "x"}
        )
        assert ghost.status_code == 404


async def test_move_prevents_cycles_and_depth_overflow_and_updates_depths(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        a = await make_category(admin, "a")
        b = await make_category(admin, "b", a["id"])
        c = await make_category(admin, "c", b["id"])
        d = await make_category(admin, "d")
        await make_category(admin, "e", d["id"])
        before = len(audit_rows(clean_tables))
        for target in (a, b, c):  # itself and its descendants
            nodes = await flat(admin)
            response = await post(admin, nodes["a"], "move", parent_id=target["id"], position=0)
            assert (response.status_code, response.json()["code"]) == (409, "category_cycle"), (
                target
            )
        nodes = await flat(admin)
        deep = await make_category(admin, "deep", c["id"])  # a>b>c>deep is depth 3
        refused = await post(admin, nodes["d"], "move", parent_id=deep["id"], position=0)
        assert (refused.status_code, refused.json()["code"]) == (409, "category_depth_exceeded")
        assert len(audit_rows(clean_tables)) == before + 1  # only the `deep` creation
        moved = await post(admin, nodes["e"], "move", parent_id=None, position=0)
        assert moved.status_code == 200
        assert moved.json()["depth"] == 0
        nodes = await flat(admin)
        shifted = await post(admin, nodes["b"], "move", parent_id=nodes["d"]["id"], position=0)
        assert shifted.status_code == 200, shifted.text
        nodes = await flat(admin)
        assert (nodes["b"]["depth"], nodes["c"]["depth"], nodes["deep"]["depth"]) == (1, 2, 3)
        assert nodes["b"]["parent_id"] == d["id"]
        assert nodes["e"]["parent_id"] is None
        rows = audit_rows(clean_tables, "category.move")
        assert rows[-1]["changes"]["parent_id"] == {"before": a["id"], "after": d["id"]}
        missing = await post(admin, nodes["b"], "move", parent_id=9999, position=0)
        assert missing.status_code == 404


async def test_reorder_among_siblings(database_settings: Settings, clean_tables: Engine) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        for slug in ("one", "two", "three"):
            await make_category(admin, slug)
        nodes = await flat(admin)
        assert [n["slug"] for n in (await admin.get(CATEGORIES)).json()["items"]] == [
            "one",
            "two",
            "three",
        ]
        moved = await post(admin, nodes["three"], "move", parent_id=None, position=0)
        assert moved.status_code == 200
        assert moved.json()["sort_order"] == 0
        order = [n["slug"] for n in (await admin.get(CATEGORIES)).json()["items"]]
        assert order == ["three", "one", "two"]
        nodes = await flat(admin)
        same = await post(admin, nodes["three"], "move", parent_id=None, position=0)
        assert same.status_code == 200
        assert len(audit_rows(clean_tables, "category.move")) == 1
        clamped = await post(admin, nodes["three"], "move", parent_id=None, position=500)
        assert clamped.json()["sort_order"] == 2
        stale = await post(
            admin,
            {**nodes["three"], "updated_at": "2020-01-01T00:00:00Z"},
            "move",
            parent_id=None,
            position=0,
        )
        assert stale.status_code == 409


async def test_archive_rules_and_public_visibility(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        parent = await make_category(admin, "parent")
        child = await make_category(admin, "child", parent["id"])
        product = await make_product(admin, child["id"], slug="item", name="Item")
        await publish(admin, product)
        nodes = await flat(admin)
        children = await post(admin, nodes["parent"], "archive")
        assert (children.status_code, children.json()["code"]) == (
            409,
            "category_has_active_children",
        )
        active = await post(admin, nodes["child"], "archive")
        assert (active.status_code, active.json()["code"]) == (409, "category_has_active_products")
        assert (await admin.get("/api/v1/categories/child")).status_code == 200
        current = (await admin.get(f"{ADMIN}/products/{product['id']}")).json()
        archived_product = await admin.post(
            f"{ADMIN}/products/{product['id']}/status",
            json={"status": "archived", "updated_at": current["updated_at"]},
        )
        assert archived_product.status_code == 200
        nodes = await flat(admin)
        assert (await post(admin, nodes["child"], "archive")).status_code == 200
        nodes = await flat(admin)
        again = await post(admin, nodes["child"], "archive")
        assert again.status_code == 200
        assert len(audit_rows(clean_tables, "category.archive")) == 1
        assert nodes["child"]["archived"] is True
        assert (await admin.get("/api/v1/categories/child")).status_code == 404
        public = (await admin.get("/api/v1/categories")).json()["items"]
        assert public[0]["children"] == []
        assert (await post(admin, nodes["parent"], "archive")).status_code == 200
        nodes = await flat(admin)
        under_archived = await admin.post(
            CATEGORIES, json={"slug": "x", "name": "x", "parent_id": nodes["parent"]["id"]}
        )
        assert (under_archived.status_code, under_archived.json()["code"]) == (
            409,
            "category_archived",
        )
        refused = await post(admin, nodes["child"], "restore")
        assert (refused.status_code, refused.json()["code"]) == (409, "category_archived")
        assert (await post(admin, nodes["parent"], "restore")).status_code == 200
        nodes = await flat(admin)
        assert (await post(admin, nodes["child"], "restore")).status_code == 200
        nodes = await flat(admin)
        noop = await post(admin, nodes["child"], "restore")
        assert noop.status_code == 200
        assert (await admin.get("/api/v1/categories/child")).status_code == 200
        assert len(audit_rows(clean_tables, "category.restore")) == 2


async def test_a_product_cannot_be_activated_in_an_archived_category(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        category = await make_category(admin)
        product = await make_product(admin, category["id"])
        assert (await post(admin, category, "archive")).status_code == 200  # drafts do not block
        blocked = await admin.post(
            f"{ADMIN}/products/{product['id']}/status",
            json={"status": "active", "updated_at": product["updated_at"]},
        )
        assert (blocked.status_code, blocked.json()["code"]) == (409, "activation_blocked")


async def test_attribute_schema_edits_are_safe(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        parent = await make_category(admin, "parent")
        child = await make_category(admin, "child", parent["id"])
        schema = [attribute("ram_gb", unit="GB", filterable=True), attribute("panel", "text")]
        done = await set_attributes(admin, parent, schema)
        assert done.status_code == 200, done.text
        assert [a["key"] for a in done.json()["attributes"]] == ["ram_gb", "panel"]
        change = audit_rows(clean_tables, "category.attributes_update")[0]["changes"]
        assert change["attributes"]["before"] == []
        assert len(change["attributes"]["after"]) == 2
        nodes = await flat(admin)
        same = await set_attributes(admin, nodes["parent"], schema)
        assert same.status_code == 200
        assert len(audit_rows(clean_tables, "category.attributes_update")) == 1
        dup = await set_attributes(admin, nodes["parent"], [attribute("a"), attribute("a")])
        assert dup.status_code == 422
        badkey = await set_attributes(admin, nodes["parent"], [attribute("Bad Key")])
        assert badkey.status_code == 422
        collision = await set_attributes(admin, child, [attribute("ram_gb")])
        assert (collision.status_code, collision.json()["code"]) == (409, "schema_conflict")
        nodes = await flat(admin)
        product = await make_product(
            admin, child["id"], specifications={"ram_gb": 8, "panel": "LCD"}
        )
        stale = await set_attributes(admin, parent, schema)
        assert stale.status_code == 409
        assert stale.json()["code"] == "stale_record"
        removal = await set_attributes(admin, nodes["parent"], [attribute("panel", "text")])
        assert (removal.status_code, removal.json()["code"]) == (409, "attribute_in_use")
        retype = await set_attributes(
            admin, nodes["parent"], [attribute("ram_gb", "text"), attribute("panel", "text")]
        )
        assert (retype.status_code, retype.json()["code"]) == (409, "attribute_in_use")
        await publish(admin, product)
        nodes = await flat(admin)
        new_required = await set_attributes(
            admin, nodes["parent"], [*schema, attribute("weight_kg", required=True)]
        )
        assert (new_required.status_code, new_required.json()["code"]) == (409, "schema_conflict")
        ok = await set_attributes(
            admin,
            nodes["parent"],
            [attribute("panel", "text", required=True), attribute("ram_gb", unit="GB")],
        )
        assert ok.status_code == 200, ok.text
        assert [a["key"] for a in ok.json()["attributes"]] == ["panel", "ram_gb"]
        before = len(audit_rows(clean_tables))
        nodes = await flat(admin)
        gone = await set_attributes(admin, nodes["child"], [attribute("own_attr", required=True)])
        assert gone.status_code == 409  # the active product in the category lacks it
        assert len(audit_rows(clean_tables)) == before
        loose = await make_category(admin, "loose")
        fresh = await set_attributes(admin, loose, [attribute("weight_kg", required=True)])
        assert fresh.status_code == 200
        ghost = await set_attributes(admin, {"id": 9999, "updated_at": loose["updated_at"]}, [])
        assert ghost.status_code == 404


async def test_a_failure_after_the_audit_write_rolls_back_category_changes(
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
        failed = await admin.post(CATEGORIES, json={"slug": "new", "name": "New"})
        renamed = await admin.patch(
            f"{CATEGORIES}/{category['id']}",
            json={"updated_at": category["updated_at"], "name": "Renamed"},
        )
        schema = await set_attributes(admin, category, [attribute()])
        assert {failed.status_code, renamed.status_code, schema.status_code} == {500}
        monkeypatch.undo()
        nodes = await flat(admin)
        assert set(nodes) == {"audio"}
        assert nodes["audio"]["name"] == "Audio"
        assert nodes["audio"]["attributes"] == []
        assert len(audit_rows(clean_tables)) == 1  # only the setup creation
