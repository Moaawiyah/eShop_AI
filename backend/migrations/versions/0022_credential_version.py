"""Credential version on `users` (SHOP-057 closeout, ADR-0012). Additive only.

`credential_version` is incremented in the same transaction as every password change. A session
stores the version it was issued with and is rejected on any authenticated request when the
stored user version differs, so sessions created before or during a password change cannot
outlive it even while the asynchronous Redis revocation is pending.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("credential_version", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("users", "credential_version")
