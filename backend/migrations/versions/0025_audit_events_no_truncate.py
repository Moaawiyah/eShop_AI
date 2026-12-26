"""The audit log refuses TRUNCATE for every role, the schema owner included.

Migration 0010 revoked TRUNCATE from the other roles and stopped UPDATE and DELETE with a
trigger; TRUNCATE (also by cascade from `users`) stayed possible for the owner. Additive and
safe next to the previous release, which never truncates.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TRIGGER audit_events_no_truncate
        BEFORE TRUNCATE ON audit_events
        FOR EACH STATEMENT EXECUTE FUNCTION audit_events_reject_change();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER audit_events_no_truncate ON audit_events")
