"""One case per admin write route for the runtime audit sweep (SHOP-077, AC-020).

Each case prepares a minimal valid write from synthetic fixtures (`prepare`) and names the row
the write must leave behind. Background jobs are only requested here, never run: the helpers
that finish an import or a price sync belong to the setup of a LATER write, not to the write
under test. This module is a table of 27 small setup functions, so it exceeds the usual file
size target on purpose.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.admin import audit_actions as paths
from tests.integration import price_sync_support as prices
from tests.integration.auth_support import CsrfClient
from tests.integration.catalog_admin_support import attribute, make_category, make_product
from tests.integration.commerce_support import seed_products
from tests.integration.duplicates_support import duplicates_url, held_import
from tests.integration.imports_support import (
    IMPORTS,
    confirm,
    csv_text,
    make_catalog,
    row,
    upload,
    work,
)
from tests.integration.order_admin_support import place_paid
from tests.integration.test_admin_jobs_api import generic_job

Target = str | Callable[[Any], str]
PLACEHOLDER_HASH = (
    "$argon2id$v=19$m=8,t=1,p=1$c29tZXNhbHQ$b2xkaGFzaG9sZGhhc2hvbGQ"  # never verified
)


@dataclass
class Env:
    settings: Settings
    engine: Engine
    client: CsrfClient
    user_id: int
    database: Database


@dataclass
class Prepared:
    """The write to send and the audit target it must record (`target` may read the response)."""

    method: str
    url: str
    target_type: str
    target: Target
    kwargs: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Bad:
    """A request the validation layer rejects (422) before anything is written."""

    url: str
    kwargs: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Case:
    method: str
    path: str
    role: str  # the least-privileged role that holds the route's permission
    prepare: Callable[[Env], Awaitable[Prepared]]
    bad: Bad | None  # None: the route accepts no input that can be invalid (see NO_INPUT)


def _insert_user(
    engine: Engine, email: str, *, active: bool = True, role: str | None = None
) -> int:
    with engine.begin() as conn:
        user_id = int(
            conn.execute(
                text(
                    "INSERT INTO users (email, display_name, password_hash, is_active) "
                    "VALUES (:e, 'Target Person', :h, :a) RETURNING id"
                ),
                {"e": email, "a": active, "h": PLACEHOLDER_HASH},
            ).scalar_one()
        )
        if role:
            conn.execute(
                text("INSERT INTO user_roles (user_id, role) VALUES (:u, :r)"),
                {"u": user_id, "r": role},
            )
    return user_id


def _id(key: str = "id") -> Callable[[Any], str]:
    return lambda body: str(body[key])


async def _role(env: Env, method: str, *, held: bool) -> Prepared:
    target = _insert_user(
        env.engine, "target@example.test", role="catalog_manager" if held else None
    )
    url = paths.ROLE_PATH.format(user_id=target, role="catalog_manager")
    return Prepared(method, url, "user", str(target))


async def _customer(env: Env, action: str) -> Prepared:
    target = _insert_user(env.engine, "buyer@example.test", active=action == "disable")
    url = paths.CUSTOMER_DISABLE_PATH if action == "disable" else paths.CUSTOMER_ENABLE_PATH
    return Prepared("POST", url.format(user_id=target), "user", str(target))


async def _transition(env: Env) -> Prepared:
    async with env.database.session() as session:
        seed = await seed_products(session)
    number = await place_paid(env.settings, seed.cheap, "buyer@example.test")
    url = paths.ORDER_TRANSITION_PATH.format(order_number=number)
    return Prepared(
        "POST", url, "order", number, {"json": {"status": "processing", "note": "Packing"}}
    )


async def _product_create(env: Env) -> Prepared:
    category = await make_category(env.client)
    body = {
        "sku": "SKU-9",
        "slug": "gadget",
        "name": "Gadget",
        "brand": "Acme",
        "price_cents": 1999,
        "description": "A synthetic gadget.",
        "category_id": category["id"],
        "images": [
            {"url": "/demo/placeholders/audio.svg", "alt_text": "Photo", "attribution": "Synthetic"}
        ],
    }
    return Prepared("POST", paths.PRODUCTS, "product", _id(), {"json": body})


async def _product(env: Env, suffix: str, body: dict[str, Any]) -> Prepared:
    product = await make_product(env.client, (await make_category(env.client))["id"])
    method = "PATCH" if not suffix else "POST"
    url = paths.PRODUCT.format(product_id=product["id"]) + suffix
    payload = {"updated_at": product["updated_at"], **body}
    return Prepared(method, url, "product", str(product["id"]), {"json": payload})


async def _category_create(env: Env) -> Prepared:
    body = {"slug": "audio", "name": "Audio", "parent_id": None}
    return Prepared("POST", paths.CATEGORIES, "category", _id(), {"json": body})


async def _category(env: Env, method: str, suffix: str, body: dict[str, Any] | None) -> Prepared:
    category = await make_category(env.client)
    if suffix == "/move":  # moving a root to the same place changes nothing, so use a new parent
        parent = await make_category(env.client, "video")
        body = {**(body or {}), "parent_id": parent["id"]}
    if suffix == "/restore":  # a category must be archived before it can be restored
        archived = await env.client.post(
            f"{paths.CATEGORIES}/{category['id']}/archive",
            json={"updated_at": category["updated_at"]},
        )
        assert archived.status_code == 200, archived.text
        category = archived.json()
    payload = {"updated_at": category["updated_at"], **(body or {})}
    url = paths.CATEGORY.format(category_id=category["id"]) + suffix
    return Prepared(method, url, "category", str(category["id"]), {"json": payload})


async def _inventory(env: Env, method: str, suffix: str, body: dict[str, Any]) -> Prepared:
    async with env.database.session() as session:
        seed = await seed_products(session)
    url = f"{paths.ADMIN_PREFIX}/inventory/{seed.cheap}/{suffix}"
    return Prepared(method, url, "inventory_item", str(seed.cheap), {"json": body})


async def _dry_run(env: Env) -> Prepared:
    await make_catalog(env.database)
    kwargs = {
        "params": {"filename": "products.csv", "source": "feed-a"},
        "content": csv_text([row(1)]).encode(),
        "headers": {"Content-Type": "text/csv"},
    }
    return Prepared("POST", f"{IMPORTS}/dry-runs", "import_file", _id("upload_id"), kwargs)


async def _confirm(env: Env) -> Prepared:
    await make_catalog(env.database)
    staged = (await upload(env.client, csv_text([row(1)]))).json()
    return Prepared(
        "POST", IMPORTS, "import_job", _id(), {"json": {"upload_id": staged["upload_id"]}}
    )


async def _failed_import(env: Env) -> int:
    await make_catalog(env.database)
    staged = (await upload(env.client, csv_text([row(1, gtin="1234567890123")]))).json()
    imported = (await confirm(env.client, staged["upload_id"])).json()
    await work(env.settings)  # setup only: the earlier import fails, the retry below never runs
    return int(imported["id"])


async def _import_retry(env: Env) -> Prepared:
    url = paths.IMPORT_RETRY_PATH.format(import_id=await _failed_import(env))
    return Prepared("POST", url, "import_job", _id())


async def _retry_records(env: Env) -> Prepared:
    held = await held_import(env.client, env.settings)
    url = paths.IMPORT_RETRY_RECORDS_PATH.format(import_id=held["id"])
    return Prepared("POST", url, "import_job", lambda body: str(body["retry"]["id"]))


async def _decision(env: Env) -> Prepared:
    held = await held_import(env.client, env.settings)
    candidates = (await env.client.get(duplicates_url(held["id"]))).json()["items"]
    url = duplicates_url(held["id"], f"/{candidates[0]['id']}/decision")
    kwargs = {"json": {"decision": "confirmed_duplicate"}}
    return Prepared("POST", url, "import_duplicate", str(candidates[0]["id"]), kwargs)


async def _price_run(env: Env) -> Prepared:
    return Prepared("POST", paths.PRICE_SYNC_RUNS, "job", _id("job_id"))


async def _price_decision(env: Env, verb: str) -> Prepared:
    await prices.make_products(env.database, {"A": 10_000})
    await prices.run_sync(env.database, {"A": 20_000})  # +100%: held for approval
    approval_id = prices.approvals(env.engine, "pending")[0][0]
    url = paths.PRICE_APPROVAL.format(approval_id=approval_id) + f"/{verb}"
    return Prepared("POST", url, "price_change_approval", str(approval_id))


async def _job(env: Env, verb: str) -> Prepared:
    dead = verb == "discard"  # a retry needs a failed job, a discard a dead-lettered one
    job_id = await generic_job(env.settings, env.engine, "failed", dead=dead, payload=None)
    url = (paths.JOB_RETRY_PATH if verb == "retry" else paths.JOB_DISCARD_PATH).format(
        job_id=job_id
    )
    return Prepared("POST", url, "job", str(job_id))


def _bad_id(template: str, **params: str) -> Bad:
    return Bad(
        template.format(
            **{
                "product_id": "abc",
                "category_id": "abc",
                "import_id": "abc",
                "user_id": "abc",
                "approval_id": "abc",
                "job_id": "abc",
                **params,
            }
        )
    )


def _bad_body(template: str, json: Any, **params: str) -> Bad:
    defaults = {"product_id": "1", "category_id": "1", "import_id": "1", "candidate_id": "1"}
    return Bad(template.format(**{**defaults, **params}), {"json": json})


CASES: list[Case] = [
    Case(
        "PUT",
        paths.ROLE_PATH,
        "administrator",
        lambda e: _role(e, "PUT", held=False),
        _bad_id(paths.ROLE_PATH, role="NOT-A-ROLE"),
    ),
    Case(
        "DELETE",
        paths.ROLE_PATH,
        "administrator",
        lambda e: _role(e, "DELETE", held=True),
        _bad_id(paths.ROLE_PATH, role="NOT-A-ROLE"),
    ),
    Case(
        "POST",
        paths.ORDER_TRANSITION_PATH,
        "order_manager",
        _transition,
        _bad_body(paths.ORDER_TRANSITION_PATH, {"status": "bogus"}, order_number="ES-0000000000"),
    ),
    Case(
        "POST",
        paths.CUSTOMER_DISABLE_PATH,
        "administrator",
        lambda e: _customer(e, "disable"),
        _bad_id(paths.CUSTOMER_DISABLE_PATH),
    ),
    Case(
        "POST",
        paths.CUSTOMER_ENABLE_PATH,
        "administrator",
        lambda e: _customer(e, "enable"),
        _bad_id(paths.CUSTOMER_ENABLE_PATH),
    ),
    Case("POST", paths.PRODUCTS, "catalog_manager", _product_create, _bad_body(paths.PRODUCTS, {})),
    Case(
        "PATCH",
        paths.PRODUCT,
        "catalog_manager",
        lambda e: _product(e, "", {"name": "Renamed"}),
        _bad_id(paths.PRODUCT),
    ),
    Case(
        "POST",
        f"{paths.PRODUCT}/status",
        "catalog_manager",
        lambda e: _product(e, "/status", {"status": "active"}),
        _bad_body(f"{paths.PRODUCT}/status", {"status": "bogus"}),
    ),
    Case(
        "POST",
        paths.CATEGORIES,
        "catalog_manager",
        _category_create,
        _bad_body(paths.CATEGORIES, {}),
    ),
    Case(
        "PATCH",
        paths.CATEGORY,
        "catalog_manager",
        lambda e: _category(e, "PATCH", "", {"name": "Renamed"}),
        _bad_id(paths.CATEGORY),
    ),
    Case(
        "POST",
        f"{paths.CATEGORY}/move",
        "catalog_manager",
        lambda e: _category(e, "POST", "/move", {"parent_id": None, "position": 0}),
        _bad_body(f"{paths.CATEGORY}/move", {"position": -1}),
    ),
    Case(
        "POST",
        f"{paths.CATEGORY}/archive",
        "catalog_manager",
        lambda e: _category(e, "POST", "/archive", None),
        _bad_id(f"{paths.CATEGORY}/archive"),
    ),
    Case(
        "POST",
        f"{paths.CATEGORY}/restore",
        "catalog_manager",
        lambda e: _category(e, "POST", "/restore", None),
        _bad_id(f"{paths.CATEGORY}/restore"),
    ),
    Case(
        "PUT",
        f"{paths.CATEGORY}/attributes",
        "catalog_manager",
        lambda e: _category(e, "PUT", "/attributes", {"attributes": [attribute()]}),
        _bad_body(f"{paths.CATEGORY}/attributes", {}),
    ),
    Case(
        "POST",
        paths.INVENTORY_ADJUST_PATH,
        "catalog_manager",
        lambda e: _inventory(e, "POST", "adjustments", {"delta": 5, "reason": "received"}),
        _bad_body(paths.INVENTORY_ADJUST_PATH, {"delta": 5}, product_id="1"),
    ),
    Case(
        "PUT",
        paths.INVENTORY_THRESHOLD_PATH,
        "catalog_manager",
        lambda e: _inventory(e, "PUT", "low-stock-threshold", {"low_stock_threshold": 9}),
        _bad_body(paths.INVENTORY_THRESHOLD_PATH, {}, product_id="1"),
    ),
    Case(
        "POST",
        paths.IMPORT_DRY_RUN_PATH,
        "catalog_manager",
        _dry_run,
        Bad(paths.IMPORT_DRY_RUN_PATH, {"content": b"a,b"}),
    ),
    Case("POST", paths.IMPORTS, "catalog_manager", _confirm, _bad_body(paths.IMPORTS, {})),
    Case(
        "POST",
        paths.IMPORT_RETRY_PATH,
        "catalog_manager",
        _import_retry,
        _bad_id(paths.IMPORT_RETRY_PATH),
    ),
    Case(
        "POST",
        paths.IMPORT_RETRY_RECORDS_PATH,
        "catalog_manager",
        _retry_records,
        _bad_id(paths.IMPORT_RETRY_RECORDS_PATH),
    ),
    Case(
        "POST",
        paths.IMPORT_DUPLICATE_DECISION_PATH,
        "catalog_manager",
        _decision,
        _bad_body(paths.IMPORT_DUPLICATE_DECISION_PATH, {"decision": "bogus"}),
    ),
    Case("POST", paths.PRICE_SYNC_RUNS, "catalog_manager", _price_run, None),
    Case(
        "POST",
        f"{paths.PRICE_APPROVAL}/approve",
        "catalog_manager",
        lambda e: _price_decision(e, "approve"),
        _bad_id(f"{paths.PRICE_APPROVAL}/approve"),
    ),
    Case(
        "POST",
        f"{paths.PRICE_APPROVAL}/reject",
        "catalog_manager",
        lambda e: _price_decision(e, "reject"),
        _bad_id(f"{paths.PRICE_APPROVAL}/reject"),
    ),
    Case(
        "POST",
        paths.JOB_RETRY_PATH,
        "administrator",
        lambda e: _job(e, "retry"),
        _bad_id(paths.JOB_RETRY_PATH),
    ),
    Case(
        "POST",
        paths.JOB_DISCARD_PATH,
        "administrator",
        lambda e: _job(e, "discard"),
        _bad_id(paths.JOB_DISCARD_PATH),
    ),
]

# Routes with no documented audit row. Empty: every admin write is audited.
UNAUDITED: dict[tuple[str, str], str] = {}

# Routes whose 422 leg does not apply: nothing in the request can be invalid.
NO_INPUT: dict[tuple[str, str], str] = {
    (
        "POST",
        paths.PRICE_SYNC_RUNS,
    ): "takes no path, query or body parameter; the window is derived server-side",
}
