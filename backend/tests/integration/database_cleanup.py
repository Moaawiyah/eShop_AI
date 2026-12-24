"""Emptying tables of a `_test` database (never anything else).

`audit_events` refuses TRUNCATE, the schema owner included (migration 0025). A test cleanup
switches that one trigger off and on again inside its own transaction, which is something only
the owner can do and no application path does.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import Engine, text

TRIGGER = "audit_events_no_truncate"


def empty_tables(engine: Engine, tables: Iterable[str]) -> None:
    database = engine.url.database or ""
    if not database.endswith("_test"):
        raise RuntimeError(f"Refusing to empty {database!r}: needs a *_test database")
    names = ", ".join(tables)
    with engine.begin() as conn:
        guarded = conn.execute(
            text("SELECT 1 FROM pg_trigger WHERE tgname = :name"), {"name": TRIGGER}
        ).scalar()
        if guarded:
            conn.execute(text(f"ALTER TABLE audit_events DISABLE TRIGGER {TRIGGER}"))
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
        if guarded:
            conn.execute(text(f"ALTER TABLE audit_events ENABLE TRIGGER {TRIGGER}"))
