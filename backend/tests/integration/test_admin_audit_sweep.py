"""Runtime audit sweep over every admin write route (SHOP-077; AC-020, FR-ADM-010).

Policy (SECURITY 7.3): a successful back-office write creates exactly one audit entry with the
actor, the registered action and the target, and no secret or full personal data; a refused
write (401, 403, CSRF) and a rejected one (422) create none. Routes come from the application
(the same enumeration as `test_admin_guards.py`), so a new write route without a case in
`audit_sweep_cases.CASES` fails the completeness test. Background jobs are requested, never run.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.redaction import REDACTED, is_sensitive
from app.core.settings import Settings
from app.database.engine import Database
from app.modules.admin.audit_actions import ADMIN_WRITE_AUDIT_ACTIONS
from tests.api.test_admin_guards import SAFE_METHODS, admin_routes
from tests.integration.admin_support import signed_in
from tests.integration.audit_sweep_cases import CASES, NO_INPUT, UNAUDITED, Case, Env
from tests.integration.auth_support import GOOD_PASSWORD, running_app
from tests.integration.security_audit_support import write_rows

pytestmark = pytest.mark.anyio
STAFF = "staff@example.com"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PERSONAL = ("Target Person", "Ada", "Lovelace", "Springfield", "1 Example Street")


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


def audit_rows(engine: Engine) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT * FROM audit_events ORDER BY id")).mappings().all()
    return [dict(row) for row in rows]


def keys(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [k for key, item in value.items() for k in [str(key), *keys(item)]]
    if isinstance(value, list):
        return [k for item in value for k in keys(item)]
    return []


def assert_no_secrets(row: dict[str, Any], secrets: list[str]) -> None:
    changes = row["changes"]
    for field, change in changes.items():
        if is_sensitive(field):
            assert change == {"before": REDACTED, "after": REDACTED}, field
    assert not [k for k in keys(changes) if is_sensitive(k) and k not in changes]
    text_form = json.dumps({k: str(v) for k, v in row.items()})
    assert not EMAIL.search(text_form), "an email address was written to the audit entry"
    for forbidden in (*secrets, *PERSONAL, GOOD_PASSWORD):
        assert forbidden not in text_form, forbidden


def key_of(case: Case) -> tuple[str, str]:
    return case.method, case.path


def admin_writes(app: Any) -> set[tuple[str, str]]:
    return {
        (method, route.path)
        for route in admin_routes(app)
        for method in route.methods
        if method not in SAFE_METHODS
    }


async def test_every_admin_write_route_has_a_sweep_case(database_settings: Settings) -> None:
    """A new admin write route fails here until it has a case (or a documented exemption)."""
    async with running_app(database_settings) as (app, _):
        written = admin_writes(app)
    cased = {key_of(case) for case in CASES}
    assert len(cased) == len(CASES), "duplicate case"
    assert written - cased - set(UNAUDITED) == set(), "admin write routes without a sweep case"
    assert (cased | set(UNAUDITED)) - written == set(), (
        "sweep cases for routes that no longer exist"
    )
    assert cased & set(UNAUDITED) == set()
    assert all(UNAUDITED.values())  # each exemption states its reason
    assert all(NO_INPUT.values())
    assert {key_of(c) for c in CASES if c.bad is None} == set(NO_INPUT)
    assert cased <= set(ADMIN_WRITE_AUDIT_ACTIONS)


@pytest.mark.parametrize("case", CASES, ids=lambda case: f"{case.method} {case.path}")
async def test_a_successful_write_leaves_exactly_one_audit_entry(
    case: Case, database_settings: Settings, clean_tables: Engine
) -> None:
    database = Database(database_settings)
    try:
        async with signed_in(database_settings, clean_tables, STAFF, role=case.role) as (
            _,
            client,
            user_id,
        ):
            env = Env(database_settings, clean_tables, client, user_id, database)
            write = await case.prepare(env)  # setup may itself be audited: only the delta counts
            seen = {row["id"] for row in audit_rows(clean_tables)}
            response = await client.request(write.method, write.url, **write.kwargs)
            assert 200 <= response.status_code < 300, response.text
            secrets = [
                client.cookies.get("eshop_session") or "",
                (await client.get("/api/v1/auth/csrf")).json()["csrf_token"],
            ]
            body = response.json() if response.content else {}
            request_id = response.headers.get("x-request-id")
    finally:
        await database.dispose()
    new = [row for row in audit_rows(clean_tables) if row["id"] not in seen]
    assert len(new) == 1, [row["action"] for row in new]
    row = new[0]
    expected_target = write.target(body) if callable(write.target) else write.target
    assert row["action"] == ADMIN_WRITE_AUDIT_ACTIONS[key_of(case)]
    assert (row["actor_id"], row["actor_label"]) == (user_id, f"user:{user_id}")
    assert (row["target_type"], row["target_id"]) == (write.target_type, expected_target)
    assert row["occurred_at"] is not None
    assert row["correlation_id"] == request_id
    assert_no_secrets(row, [s for s in [*secrets, STAFF] if s])


async def test_refused_writes_leave_no_audit_entry(
    database_settings: Settings, clean_tables: Engine
) -> None:
    """401 (anonymous), 403 (customer, DevOps, missing CSRF) on every write: zero rows."""
    urls = [(c.method, c.path) for c in CASES]
    refusals: list[tuple[str, str, int]] = []
    async with running_app(database_settings) as (_, guest):
        await guest.get("/api/v1/auth/csrf")  # a guest session, so CSRF passes
        for method, path in urls:
            refusals.append((method, path, (await guest.request(method, fill(path))).status_code))
    for email, role in (("ada@example.com", None), ("ops@example.com", "devops_operator")):
        async with signed_in(database_settings, clean_tables, email, role=role) as (_, client, _id):
            for method, path in urls:
                status = (await client.request(method, fill(path))).status_code
                refusals.append((method, path, status))
    async with signed_in(database_settings, clean_tables, "csrf@example.com") as (_, admin, _id):
        admin.auto_csrf = False
        for method, path in urls:
            refusals.append((method, path, (await admin.request(method, fill(path))).status_code))
    assert all(status in (401, 403) for *_, status in refusals), refusals
    assert write_rows(clean_tables) == []
    # the only entries are the refusals themselves (FR-PLAT-011)
    assert {row["action"] for row in audit_rows(clean_tables)} == {"access.denied"}


def fill(path: str) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: "administrator" if m[1] == "role" else "1", path)


async def test_rejected_writes_leave_no_audit_entry(
    database_settings: Settings, clean_tables: Engine
) -> None:
    """A request that fails validation (422) writes no row, on every route that can be invalid."""
    async with signed_in(database_settings, clean_tables) as (_, admin, _id):
        outcomes = []
        for case in CASES:
            if case.bad is not None:
                response = await admin.request(case.method, case.bad.url, **case.bad.kwargs)
                outcomes.append((case.method, case.path, response.status_code))
    assert len(outcomes) == len(CASES) - len(NO_INPUT)
    assert all(status == 422 for *_, status in outcomes), outcomes
    assert audit_rows(clean_tables) == []
