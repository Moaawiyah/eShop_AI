"""Baseline: anchors the revision chain before the first tables (SHOP-023).

The catalog and inventory tables follow in 0002 (SHOP-024). Keeping an
empty baseline lets CI verify upgrade and downgrade on an empty database
independently of any domain schema.

Revision ID: 0001
Revises:
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Nothing to create yet."""


def downgrade() -> None:
    """Nothing to drop."""
