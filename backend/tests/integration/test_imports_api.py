"""Import API: authorization, CSRF, upload checks and audit entries (SHOP-055, AC-019, AC-020)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine

from app.api.body_limit import MAX_BODY_BYTES
from app.core.settings import Settings
from app.database.engine import Database
from tests.integration.admin_support import ADMIN, signed_in
from tests.integration.auth_support import API, running_app
from tests.integration.catalog_admin_support import audit_rows
from tests.integration.imports_support import (
    COLUMNS,
    IMPORTS,
    confirm,
    csv_text,
    make_catalog,
    product_count,
    row,
    upload,
    work,
)

pytestmark = pytest.mark.anyio
GOOD = csv_text([row(1), row(2)])


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


@pytest.mark.parametrize("role", [None, "order_manager"])
async def test_roles_without_import_permissions_get_403(
    role: str | None, database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables, "other@example.com", role=role) as (
        _,
        client,
        _user,
    ):
        assert (await upload(client, GOOD)).status_code == 403
        assert (await client.get(IMPORTS)).status_code == 403
        assert (await confirm(client, 1)).status_code == 403
        assert (await client.post(f"{IMPORTS}/1/retry")).status_code == 403
    assert audit_rows(clean_tables) == []


async def test_devops_can_read_imports_but_every_write_and_action_is_refused(
    database_settings: Settings, clean_tables: Engine
) -> None:
    """SHOP-082: the DevOps Operator sees import history, errors and the review queues (R only)."""
    await make_catalog(Database(database_settings))
    bad = csv_text([row(1, gtin="1234567890123")])
    async with signed_in(database_settings, clean_tables, "admin@example.com") as (_, admin, _u):
        import_id = (await confirm(admin, (await upload(admin, bad)).json()["upload_id"])).json()[
            "id"
        ]
        await work(database_settings)  # every row invalid: the import fails
        staged = (await upload(admin, GOOD)).json()["upload_id"]
    audited = audit_rows(clean_tables)
    async with signed_in(
        database_settings, clean_tables, "devops@example.com", role="devops_operator"
    ) as (_, devops, _user):
        reads = [
            IMPORTS,
            f"{IMPORTS}/{import_id}",
            f"{IMPORTS}/{import_id}/errors",
            f"{IMPORTS}/{import_id}/errors.csv",
            f"{IMPORTS}/{import_id}/duplicates",
            f"{ADMIN}/price-sync/runs",
            f"{ADMIN}/price-sync/approvals",
            f"{ADMIN}/price-history",
        ]
        for url in reads:
            assert (await devops.get(url)).status_code == 200, url
        assert (await devops.get(f"{IMPORTS}/{import_id}")).json()["id"] == import_id
        writes = [
            await upload(devops, GOOD),
            await confirm(devops, staged),
            await devops.post(f"{IMPORTS}/{import_id}/retry"),
            await devops.post(f"{IMPORTS}/{import_id}/retry-records"),
            await devops.post(f"{IMPORTS}/{import_id}/duplicates/1/decision", json={}),
            await devops.post(f"{ADMIN}/price-sync/runs"),
            await devops.post(f"{ADMIN}/price-sync/approvals/1/approve"),
            await devops.post(f"{ADMIN}/price-sync/approvals/1/reject"),
        ]
        assert [w.status_code for w in writes] == [403] * len(writes)
        assert {w.json()["code"] for w in writes} == {"permission_denied"}
    assert audit_rows(clean_tables) == audited  # the refused writes left no trace


async def test_anonymous_callers_get_401_and_a_missing_csrf_token_is_refused(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with running_app(database_settings) as (_, client):
        assert (await client.get(IMPORTS)).status_code == 401
        assert (await upload(client, GOOD)).status_code == 401
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        client.auto_csrf = False
        refused = await upload(client, GOOD)
        assert (refused.status_code, refused.json()["code"]) == (403, "csrf_failed")
        assert (await client.get(f"{API}/csrf")).status_code == 200
    assert audit_rows(clean_tables) == []


@pytest.mark.parametrize("role", ["catalog_manager", "administrator"])
async def test_catalog_managers_and_administrators_can_import(
    role: str, database_settings: Settings, clean_tables: Engine
) -> None:
    await make_catalog(Database(database_settings))
    async with signed_in(database_settings, clean_tables, role=role) as (_, client, _user):
        assert (await upload(client, GOOD)).status_code == 201
        assert (await client.get(IMPORTS)).status_code == 200


@pytest.mark.parametrize(
    ("filename", "content_type", "content", "status", "code"),
    [
        ("products.txt", "text/csv", GOOD, 415, "import_file_type_unsupported"),
        ("products.csv", "application/json", GOOD, 415, "import_file_type_unsupported"),
        ("products.csv", "text/html", GOOD, 415, "import_file_type_unsupported"),
        ("products.csv", "text/csv", b"PK\x03\x04binary", 415, "import_file_type_unsupported"),
        ("products.csv", "text/csv", b'{"products": []}', 415, "import_file_type_unsupported"),
        ("products.json", "application/json", GOOD, 415, "import_file_type_unsupported"),
        ("products.csv", "text/csv", b"", 415, "import_file_type_unsupported"),
        ("products.json", "application/json", b"[1, 2", 422, "invalid_import_file"),
        (
            "products.json",
            "application/json",
            b'[{"sku": ' + b"9" * 5000 + b"}]",
            422,
            "invalid_import_file",
        ),
        ("products.csv", "text/csv", b"a,b\n\xff\xfe,1\n", 422, "invalid_import_file"),
        (
            "products.csv",
            "text/csv",
            GOOD.replace("\n", "\x00\n", 1),
            415,
            "import_file_type_unsupported",
        ),
    ],
)
async def test_wrong_type_or_unreadable_files_are_rejected_and_nothing_is_staged(
    filename: str,
    content_type: str,
    content: str | bytes,
    status: int,
    code: str,
    database_settings: Settings,
    clean_tables: Engine,
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        response = await upload(client, content, filename, content_type)
        assert (response.status_code, response.json()["code"]) == (status, code)
        assert "Traceback" not in response.text
    assert audit_rows(clean_tables) == []


async def test_an_upload_larger_than_the_general_body_limit_is_accepted(
    database_settings: Settings, clean_tables: Engine
) -> None:
    await make_catalog(Database(database_settings))
    rows = [row(n, description="x" * 9_000) for n in range(1, 401)]
    large = csv_text(rows, [*COLUMNS, "description"])
    assert 3 * MAX_BODY_BYTES < len(large) < database_settings.import_max_upload_bytes
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        assert (await upload(client, large)).status_code == 201


async def test_an_oversize_file_is_refused_while_streaming(
    database_settings: Settings, clean_tables: Engine
) -> None:
    small = database_settings.model_copy(update={"import_max_upload_bytes": 2048})
    async with signed_in(small, clean_tables) as (_, client, _user):
        response = await upload(client, csv_text([row(n) for n in range(100)]))
        assert (response.status_code, response.json()["code"]) == (413, "import_file_too_large")
        assert (await upload(client, GOOD)).status_code == 201  # under the limit
    assert len(audit_rows(clean_tables, "import.requested")) == 1


@pytest.mark.parametrize("source", ["admin", "demo", "perf", "Bad Source", "x"])
async def test_reserved_and_malformed_sources_are_refused(
    source: str, database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        response = await upload(client, GOOD, source=source)
        assert response.status_code == 422
    assert audit_rows(clean_tables) == []


async def test_every_write_records_exactly_one_audit_entry_and_a_replay_none(
    database_settings: Settings, clean_tables: Engine
) -> None:
    await make_catalog(Database(database_settings))
    bad = csv_text([row(1, gtin="1234567890123")])
    async with signed_in(database_settings, clean_tables) as (_, client, user_id):
        report = (await upload(client, bad)).json()
        assert [r["action"] for r in audit_rows(clean_tables)] == ["import.requested"]
        first = await confirm(client, report["upload_id"])
        again = await confirm(client, report["upload_id"])
        assert (first.status_code, again.status_code) == (202, 200)
        assert first.json()["id"] == again.json()["id"]
        await work(database_settings)  # every row invalid: the import fails
        retried = await client.post(f"{IMPORTS}/{first.json()['id']}/retry")
        repeat = await client.post(f"{IMPORTS}/{first.json()['id']}/retry")
        assert (retried.status_code, repeat.status_code) == (202, 200)
    rows = audit_rows(clean_tables)
    assert [r["action"] for r in rows] == ["import.requested", "import.confirmed", "import.retried"]
    assert {r["actor_label"] for r in rows} == {f"user:{user_id}"}
    assert "content" not in str(rows)  # file content never reaches the audit trail
    assert product_count(clean_tables) == 0


async def test_an_upload_can_only_be_confirmed_by_who_staged_it(
    database_settings: Settings, clean_tables: Engine
) -> None:
    await make_catalog(Database(database_settings))
    async with signed_in(database_settings, clean_tables, "a@example.com") as (_, client, _user):
        upload_id = (await upload(client, GOOD)).json()["upload_id"]
    async with signed_in(database_settings, clean_tables, "b@example.com") as (_, other, _user):
        response = await confirm(other, upload_id)
        assert (response.status_code, response.json()["code"]) == (404, "import_not_found")
        assert (await confirm(other, 999_999)).status_code == 404


async def test_unknown_imports_are_404_and_ids_are_validated(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        for suffix in ("999", "999/errors", "999/errors.csv"):
            assert (await client.get(f"{IMPORTS}/{suffix}")).status_code == 404
        assert (await client.post(f"{IMPORTS}/999/retry")).status_code == 404
        assert (await client.get(f"{IMPORTS}/0")).status_code == 422
        assert (await client.get(f"{IMPORTS}?status=paused")).status_code == 422
        assert (await client.post(IMPORTS, json={"upload_id": 1, "x": 1})).status_code == 422


async def test_an_expired_staged_file_cannot_be_confirmed_and_is_purged(
    database_settings: Settings, clean_tables: Engine
) -> None:
    from sqlalchemy import text

    from app.modules.imports.maintenance import purge_expired_staged_files

    await make_catalog(Database(database_settings))
    async with signed_in(database_settings, clean_tables) as (app, client, _user):
        fresh = (await upload(client, GOOD)).json()["upload_id"]
        old = (await upload(client, GOOD + "\n")).json()["upload_id"]
        with clean_tables.begin() as conn:
            conn.execute(
                text("UPDATE import_files SET created_at = now() - interval '25h' WHERE id=:i"),
                {"i": old},
            )
        refused = await confirm(client, old)
        assert (refused.status_code, refused.json()["code"]) == (409, "import_file_expired")
        assert (await confirm(client, fresh)).status_code == 202
        cutoff = datetime.now(UTC) - timedelta(hours=24)
        assert await purge_expired_staged_files(app.state.database.sessions, cutoff) == 1
        assert await purge_expired_staged_files(app.state.database.sessions, cutoff) == 0
        with clean_tables.connect() as conn:
            remaining = list(conn.execute(text("SELECT id FROM import_files")).scalars())
        assert remaining == [fresh]  # confirmed and fresh files are never purged
        assert (await confirm(client, old)).status_code == 404
