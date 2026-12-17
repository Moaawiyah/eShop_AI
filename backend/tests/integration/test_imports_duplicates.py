"""Probable duplicates: detection, review decisions and record retry (SHOP-061, FR-IMP-009/017)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.catalog.import_similarity import most_similar
from tests.integration.admin_support import signed_in
from tests.integration.auth_support import running_app
from tests.integration.catalog_admin_support import audit_rows
from tests.integration.duplicates_support import (
    KNOWN,
    LOOKALIKE,
    UNRELATED,
    duplicates_url,
    held_import,
    run_import,
)
from tests.integration.imports_support import (
    IMPORTS,
    confirm,
    csv_text,
    fetch,
    make_catalog,
    row,
    scalar,
    upload,
    work,
)

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


async def test_a_similar_new_product_is_held_never_merged_or_imported(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        detail = await held_import(client, database_settings)
        before = fetch(clean_tables, "SELECT name, price_cents, updated_at FROM products")
        listed = (await client.get(duplicates_url(detail["id"]))).json()
    # the look-alike and the invalid row are not products; only known + unrelated exist
    names = {r[0] for r in before}
    assert names == {KNOWN, UNRELATED}
    assert detail["counts"] == {"created": 1, "updated": 0, "skipped": 1, "failed": 1}
    assert detail["status"] == "partially_succeeded"
    assert listed["pending"] == 1
    (item,) = listed["items"]
    assert (item["row"], item["status"]) == (2, "pending")  # CSV header is row 1
    assert item["incoming"]["name"] == LOOKALIKE
    assert item["existing"]["name"] == KNOWN
    assert 0.8 <= item["score"] <= 1
    # the existing product is untouched: no merge, no rename, no price change
    assert fetch(
        clean_tables,
        "SELECT name, price_cents, updated_at FROM products WHERE sku <> 'FEED-B-EXT-2'",
    ) == [r for r in before if r[0] == KNOWN]
    assert scalar(clean_tables, "SELECT count(*) FROM price_history") == 0


async def test_the_dry_run_reports_probable_duplicates_and_writes_nothing(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        await held_import(client, database_settings)
        report = (
            await upload(client, csv_text([row(9, name=LOOKALIKE, mpn="C-9")]), source="feed-c")
        ).json()
    assert report["summary"]["probable_duplicate_rows"] == 1
    assert report["summary"]["would_create"] == 0
    assert report["probable_duplicates"][0]["candidate_name"] == KNOWN
    assert scalar(clean_tables, "SELECT count(*) FROM import_duplicate_candidates") == 1  # feed-b's


async def test_scope_threshold_and_same_source_rules(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        await held_import(client, database_settings)
        other_brand = row(5, name=LOOKALIKE, mpn="D-5", brand="Globex")
        same_source = row(6, name=KNOWN + " 2027", mpn="D-6")
        far = row(7, name="Acme Pro Laptop Sleeve", mpn="D-7")
        await run_import(client, database_settings, [other_brand], "feed-d")  # other brand
        await run_import(client, database_settings, [same_source], "feed-a")  # same source
        await run_import(client, database_settings, [far], "feed-e")  # below the threshold
    assert scalar(clean_tables, "SELECT count(*) FROM import_duplicate_candidates") == 1
    assert scalar(clean_tables, "SELECT count(*) FROM products") == 5


async def test_similarity_threshold_boundaries(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        await held_import(client, database_settings)
    database = Database(database_settings)
    async with database.session() as session:
        ids = fetch(clean_tables, "SELECT brand_id, category_id FROM products LIMIT 1")[0]
        args = {"brand_id": ids[0], "category_id": ids[1], "source": "feed-x"}
        best = await most_similar(session, title=LOOKALIKE, threshold=0.0, **args)
        assert best is not None
        assert best.name == KNOWN
        score = best.score
        assert await most_similar(session, title=LOOKALIKE, threshold=score - 0.01, **args)
        assert await most_similar(session, title=LOOKALIKE, threshold=score + 0.01, **args) is None
        assert await most_similar(session, title="  !!  ", threshold=0.0, **args) is None
        own_source = {**args, "source": "feed-a"}  # a source's own products are never candidates
        other = await most_similar(session, title=LOOKALIKE, threshold=0.5, **own_source)
        assert other is None  # the only close title is the source's own product
    await database.dispose()


async def test_decisions_are_audited_once_and_replays_record_nothing(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, client, user_id):
        detail = await held_import(client, database_settings)
        cid = (await client.get(duplicates_url(detail["id"]))).json()["items"][0]["id"]
        url = duplicates_url(detail["id"], f"/{cid}/decision")
        first = await client.post(url, json={"decision": "confirmed_duplicate"})
        again = await client.post(url, json={"decision": "confirmed_duplicate"})
        changed = await client.post(url, json={"decision": "not_duplicate"})
        pending = (await client.get(duplicates_url(detail["id"]) + "?status=pending")).json()
    assert (first.status_code, again.status_code, changed.status_code) == (200, 200, 200)
    assert first.json()["status"] == "confirmed_duplicate"
    assert first.json()["decided_by"] == user_id
    assert changed.json()["status"] == "not_duplicate"
    assert pending["items"] == []
    assert pending["pending"] == 0
    decided = [r for r in audit_rows(clean_tables) if r["action"] == "import.duplicate_decided"]
    assert len(decided) == 2  # one per real decision; the replay recorded none
    assert {r["actor_label"] for r in decided} == {f"user:{user_id}"}


async def test_only_failed_and_released_records_are_retried_as_a_linked_job(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, client, user_id):
        detail = await held_import(client, database_settings)
        import_id = detail["id"]
        cid = (await client.get(duplicates_url(import_id))).json()["items"][0]["id"]
        decision = duplicates_url(import_id, f"/{cid}/decision")
        await client.post(decision, json={"decision": "not_duplicate"})
        before = fetch(clean_tables, "SELECT sku, updated_at FROM products ORDER BY sku")
        retry = await client.post(f"{IMPORTS}/{import_id}/retry-records")
        assert retry.status_code == 202, retry.text
        body = retry.json()
        assert body["created"] is True
        assert body["retry"]["retry_of"] == import_id
        again = await client.post(f"{IMPORTS}/{import_id}/retry-records")
        assert await work(database_settings) == 1
        done = (await client.get(f"{IMPORTS}/{body['retry']['id']}")).json()
        locked = await client.post(decision, json={"decision": "confirmed_duplicate"})
        nothing = await client.post(f"{IMPORTS}/{import_id}/retry-records")
    assert again.status_code == 409  # everything was handed over; nothing is left
    assert done["counts"] == {"created": 1, "updated": 0, "skipped": 0, "failed": 1}
    assert done["total_rows"] == 2  # the released row and the failed row, nothing else
    assert (locked.status_code, locked.json()["code"]) == (409, "duplicate_decision_locked")
    assert nothing.status_code == 409
    after = fetch(clean_tables, "SELECT sku, updated_at FROM products ORDER BY sku")
    assert [r for r in after if r in before] == before  # succeeded rows were not touched
    assert len(after) == 3
    assert scalar(clean_tables, "SELECT count(*) FROM import_jobs") == 3
    assert (
        scalar(
            clean_tables,
            "SELECT count(*) FROM import_duplicate_candidates WHERE retry_job_id = :j",
            j=done["id"],
        )
        == 1
    )
    retried = [r for r in audit_rows(clean_tables) if r["action"] == "import.records_retried"]
    assert len(retried) == 1
    assert retried[0]["actor_label"] == f"user:{user_id}"


async def test_a_confirmed_duplicate_stays_skipped_and_nothing_else_retries_twice(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        detail = await held_import(client, database_settings)
        import_id = detail["id"]
        cid = (await client.get(duplicates_url(import_id))).json()["items"][0]["id"]
        await client.post(
            duplicates_url(import_id, f"/{cid}/decision"), json={"decision": "confirmed_duplicate"}
        )
        first = await client.post(f"{IMPORTS}/{import_id}/retry-records")  # the failed row only
        await work(database_settings)
        second = await client.post(f"{IMPORTS}/{import_id}/retry-records")
    assert first.status_code == 202
    assert second.status_code == 409  # failed rows were already retried; none released
    assert scalar(clean_tables, "SELECT count(*) FROM products WHERE name = :n", n=LOOKALIKE) == 0


async def test_retry_is_refused_while_running_or_with_nothing_to_retry(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        await make_catalog(Database(database_settings))
        clean = await run_import(client, database_settings, [row(1, mpn="Z-1")], "feed-a")
        report = (await upload(client, csv_text([row(2, mpn="Z-2")]), source="feed-q")).json()
        queued = (await confirm(client, report["upload_id"])).json()  # not worked off yet
        nothing = await client.post(f"{IMPORTS}/{clean['id']}/retry-records")
        early = await client.post(f"{IMPORTS}/{queued['id']}/retry-records")
        missing = await client.post(f"{IMPORTS}/999999/retry-records")
        listing = await client.get(duplicates_url(999999))
        decide = await client.post(
            duplicates_url(clean["id"], "/99/decision"), json={"decision": "not_duplicate"}
        )
        bad = await client.post(
            duplicates_url(clean["id"], "/99/decision"), json={"decision": "merge"}
        )
    assert (nothing.status_code, nothing.json()["code"]) == (409, "nothing_to_retry")
    assert (early.status_code, early.json()["code"]) == (409, "import_not_finished")
    assert (missing.status_code, listing.status_code, decide.status_code) == (404, 404, 404)
    assert bad.status_code == 422


async def test_review_endpoints_enforce_authorization_and_csrf(
    database_settings: Settings, clean_tables: Engine
) -> None:
    url = duplicates_url(1, "/1/decision")
    async with running_app(database_settings) as (_, client):
        assert (await client.get(duplicates_url(1))).status_code == 401
        assert (await client.post(url, json={"decision": "not_duplicate"})).status_code == 401
        assert (await client.post(f"{IMPORTS}/1/retry-records")).status_code == 401
    for role in (None, "order_manager", "devops_operator"):
        async with signed_in(database_settings, clean_tables, "other@example.com", role=role) as (
            _,
            client,
            _user,
        ):
            reads = (await client.get(duplicates_url(1))).status_code
            assert reads == (
                404 if role == "devops_operator" else 403
            )  # SHOP-082: read-only access
            assert (await client.post(url, json={"decision": "not_duplicate"})).status_code == 403
            assert (await client.post(f"{IMPORTS}/1/retry-records")).status_code == 403
    async with signed_in(database_settings, clean_tables, "third@example.com") as (_, client, _u):
        client.auto_csrf = False
        refused = await client.post(url, json={"decision": "not_duplicate"})
        assert (refused.status_code, refused.json()["code"]) == (403, "csrf_failed")
        assert (await client.post(f"{IMPORTS}/1/retry-records")).status_code == 403
    assert audit_rows(clean_tables) == []
