"""Job administration API: authorization, filters, retry linkage, discard, audit (SHOP-056).

Covers FR-PLAT-014, FR-IMP-015/016, AC-024 and AC-047. The import job is produced by the real
import path (every row invalid -> permanent failure -> dead-letter queue); a generic job is
created through the public queue and failed with SQL.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.platform.jobs import JobQueue
from tests.integration.admin_support import ADMIN, signed_in
from tests.integration.auth_support import running_app
from tests.integration.catalog_admin_support import audit_rows
from tests.integration.imports_support import (
    IMPORTS,
    confirm,
    csv_text,
    fetch,
    make_catalog,
    row,
    upload,
    work,
)

pytestmark = pytest.mark.anyio
JOBS = f"{ADMIN}/jobs"
BAD = csv_text([row(1, gtin="1234567890123")])


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


async def failed_import(client: Any, settings: Settings) -> tuple[int, int]:
    """(import ID, queue job ID) of an import whose rows all failed."""
    report = (await upload(client, BAD)).json()
    imported = (await confirm(client, report["upload_id"])).json()
    await work(settings)
    return imported["id"], imported["job_id"]


async def generic_job(
    settings: Settings, engine: Engine, status: str, *, dead: bool, payload: dict[str, Any] | None
) -> int:
    database = Database(settings)
    try:
        async with database.session() as session:
            result = await JobQueue().enqueue(session, "demo_task", payload or {"ref": 5})
            await session.commit()
    finally:
        await database.dispose()
    job_id = result.job.id
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE jobs SET status = :s, last_error = :e, "
                "dead_lettered_at = CASE WHEN :d THEN now() END WHERE id = :id"
            ),
            {"s": status, "e": "Boom password=hunter2 for a@b.example", "d": dead, "id": job_id},
        )
    return job_id


@pytest.mark.parametrize("role", [None, "order_manager", "catalog_manager"])
async def test_roles_without_job_permissions_get_403(
    role: str | None, database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables, "other@example.com", role=role) as (
        _,
        client,
        _user,
    ):
        for url in (JOBS, f"{JOBS}/dead-letter", f"{JOBS}/1"):
            assert (await client.get(url)).status_code == 403
        assert (await client.post(f"{JOBS}/1/retry")).status_code == 403
        assert (await client.post(f"{JOBS}/1/discard")).status_code == 403
    assert audit_rows(clean_tables) == []


async def test_anonymous_callers_get_401_and_a_missing_csrf_token_is_refused(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with running_app(database_settings) as (_, client):
        assert (await client.get(JOBS)).status_code == 401
        assert (await client.post(f"{JOBS}/1/retry")).status_code == 401
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        client.auto_csrf = False
        refused = await client.post(f"{JOBS}/1/discard")
        assert (refused.status_code, refused.json()["code"]) == (403, "csrf_failed")
    assert audit_rows(clean_tables) == []


async def test_devops_can_read_but_not_retry_or_discard(
    database_settings: Settings, clean_tables: Engine
) -> None:
    job_id = await generic_job(database_settings, clean_tables, "failed", dead=True, payload=None)
    async with signed_in(database_settings, clean_tables, role="devops_operator") as (_, c, _u):
        assert (await c.get(JOBS)).status_code == 200
        assert (await c.get(f"{JOBS}/{job_id}")).status_code == 200
        assert (await c.post(f"{JOBS}/{job_id}/retry")).status_code == 403
        assert (await c.post(f"{JOBS}/{job_id}/discard")).status_code == 403
    assert audit_rows(clean_tables) == []


async def test_list_filters_by_status_type_and_dates_and_paginates(
    database_settings: Settings, clean_tables: Engine
) -> None:
    failed = await generic_job(database_settings, clean_tables, "failed", dead=True, payload=None)
    await generic_job(database_settings, clean_tables, "queued", dead=False, payload=None)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        everything = (await client.get(JOBS)).json()
        assert everything["pagination"]["total_items"] == 2
        assert [i["id"] for i in everything["items"]] == sorted(
            (i["id"] for i in everything["items"]), reverse=True
        )
        by_status = (await client.get(JOBS, params={"status": "failed"})).json()
        assert [i["id"] for i in by_status["items"]] == [failed]
        by_type = await client.get(JOBS, params={"job_type": "demo_task", "page_size": 1})
        assert by_type.json()["pagination"]["total_pages"] == 2
        assert (await client.get(JOBS, params={"job_type": "nope"})).json()["items"] == []
        future = await client.get(JOBS, params={"from": "2999-01-01T00:00:00"})
        assert future.json()["items"] == []
        past = await client.get(JOBS, params={"to": "2000-01-01T00:00:00"})
        assert past.json()["items"] == []
        window = await client.get(
            JOBS, params={"from": "2000-01-01T00:00:00", "to": "2999-01-01T00:00:00"}
        )
        assert window.json()["pagination"]["total_items"] == 2
        reversed_range = await client.get(
            JOBS, params={"from": "2999-01-01T00:00:00", "to": "2000-01-01T00:00:00"}
        )
        assert reversed_range.status_code == 422
        for bad in ({"status": "weird"}, {"job_type": "A B"}, {"page": 0}, {"page_size": 101}):
            assert (await client.get(JOBS, params=bad)).status_code == 422


async def test_detail_shows_attempts_and_redacts_errors_and_payload(
    database_settings: Settings, clean_tables: Engine
) -> None:
    job_id = await generic_job(
        database_settings,
        clean_tables,
        "failed",
        dead=True,
        payload={"ref": 5, "nested": {"note": "ok"}},
    )
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        body = (await client.get(f"{JOBS}/{job_id}")).json()
        assert body["payload"] == {"ref": 5, "nested": {"note": "ok"}}
        assert "hunter2" not in str(body)
        assert "a@b.example" not in str(body)
        assert body["in_dead_letter_queue"]
        assert body["can_retry"]
        assert body["can_discard"]
        assert (await client.get(f"{JOBS}/999999")).json()["code"] == "job_not_found"
        assert (await client.get(f"{JOBS}/0")).status_code == 422


async def test_retry_of_a_dead_lettered_import_links_a_new_attempt_and_audits_once(
    database_settings: Settings, clean_tables: Engine
) -> None:
    await make_catalog(Database(database_settings))
    async with signed_in(database_settings, clean_tables) as (_, client, user_id):
        import_id, job_id = await failed_import(client, database_settings)
        dead = (await client.get(f"{JOBS}/dead-letter")).json()
        assert [i["id"] for i in dead["items"]] == [job_id]
        assert (await client.get(f"{JOBS}/{job_id}")).json()["import_id"] == import_id
        before = len(audit_rows(clean_tables))
        retried = await client.post(f"{JOBS}/{job_id}/retry")
        repeat = await client.post(f"{JOBS}/{job_id}/retry")
        assert (retried.status_code, repeat.status_code) == (202, 200)
        new_id = retried.json()["id"]
        assert repeat.json()["id"] == new_id
        assert retried.json()["retry_of"] == job_id
        assert retried.json()["status"] == "queued"
        rows = audit_rows(clean_tables)[before:]
        assert [r["action"] for r in rows] == ["import.retried"]  # one entry; replay none
        assert rows[0]["actor_label"] == f"user:{user_id}"
        original = (await client.get(f"{JOBS}/{job_id}")).json()
        assert original["retried_by"] == [new_id]
        assert original["status"] == "failed"  # the original stays in the history
        assert (await client.get(f"{IMPORTS}/{import_id}")).json()["retried_by"]
        listed = (await client.get(JOBS)).json()["items"]
        assert {i["id"] for i in listed} == {job_id, new_id}
        await work(database_settings)  # the retry runs its own import row and fails again
        assert (await client.get(f"{JOBS}/{new_id}")).json()["status"] == "failed"


async def test_retry_of_a_generic_job_and_refusals(
    database_settings: Settings, clean_tables: Engine
) -> None:
    dead = await generic_job(database_settings, clean_tables, "failed", dead=True, payload=None)
    queued = await generic_job(database_settings, clean_tables, "queued", dead=False, payload=None)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        assert (await client.post(f"{JOBS}/{queued}/retry")).json()["code"] == "job_not_retryable"
        assert (await client.post(f"{JOBS}/999999/retry")).json()["code"] == "job_not_found"
        retried = await client.post(f"{JOBS}/{dead}/retry")
        assert retried.status_code == 202
        assert retried.json()["retry_of"] == dead
        assert [r["action"] for r in audit_rows(clean_tables)] == ["job.retry"]
        discarded = await client.post(f"{JOBS}/{dead}/discard")
        assert discarded.status_code == 200
        # a discarded job can no longer be retried
        assert (await client.post(f"{JOBS}/{dead}/retry")).json()["code"] == "job_not_retryable"


async def test_discard_hides_the_job_from_the_dlq_keeps_the_record_and_audits_once(
    database_settings: Settings, clean_tables: Engine
) -> None:
    dead = await generic_job(database_settings, clean_tables, "failed", dead=True, payload=None)
    queued = await generic_job(database_settings, clean_tables, "queued", dead=False, payload=None)
    async with signed_in(database_settings, clean_tables) as (_, client, user_id):
        first = await client.post(f"{JOBS}/{dead}/discard")
        assert first.status_code == 200
        assert first.json()["discarded_at"]
        assert not first.json()["in_dead_letter_queue"]
        assert (await client.get(f"{JOBS}/dead-letter")).json()["items"] == []
        assert (await client.get(f"{JOBS}/{dead}")).json()["can_discard"] is False
        again = await client.post(f"{JOBS}/{dead}/discard")
        assert (again.status_code, again.json()["code"]) == (409, "job_not_discardable")
        not_dead = await client.post(f"{JOBS}/{queued}/discard")
        assert not_dead.json()["code"] == "job_not_discardable"
        assert (await client.post(f"{JOBS}/999999/discard")).json()["code"] == "job_not_found"
    rows = audit_rows(clean_tables)
    assert [r["action"] for r in rows] == ["job.discard"]
    assert (rows[0]["target_type"], rows[0]["target_id"]) == ("job", str(dead))
    assert rows[0]["actor_label"] == f"user:{user_id}"
    assert fetch(clean_tables, "SELECT count(*) FROM jobs") == [(2,)]


async def test_the_retry_of_an_import_job_without_its_import_record_is_refused(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database = Database(database_settings)
    async with database.session() as session:
        result = await JobQueue().enqueue(session, "import_products", {"file_id": 1})
        await session.commit()
    await database.dispose()
    with clean_tables.begin() as conn:
        conn.execute(
            text("UPDATE jobs SET status = 'failed', dead_lettered_at = now() WHERE id = :i"),
            {"i": result.job.id},
        )
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        refused = await client.post(f"{JOBS}/{result.job.id}/retry")
        assert (refused.status_code, refused.json()["code"]) == (409, "job_not_retryable")
        assert (await client.get(f"{JOBS}/{result.job.id}")).json()["import_id"] is None
    assert audit_rows(clean_tables) == []
