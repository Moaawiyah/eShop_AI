"""Availability view and SELECT-only grants for the external MCP role (SHOP-082, ADR-0021).

Expand-only. `product_availability(product_id, availability)` applies the availability rule
(`availability_of`) in SQL and exposes the category, never the stock count. Catalog reads use it
instead of `inventory_items`, so the MCP role needs no privilege on the stock table at all.

When the role named by `MCP_POSTGRES_USER` (default `eshop_mcp_reader`) exists, it receives
SELECT on exactly the catalog tables and the view the five public tools read. Roles are created
outside migrations (`deployment/docker/postgres/sql/mcp_role.sql`); without the role this
migration only creates the view. To grant a role created later, run
`alembic downgrade 0022 && alembic upgrade head` once.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

from app.core.settings import Settings

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VIEW = "product_availability"
# The only relations the MCP role may read (see docs/SECURITY.md section 7.1).
MCP_TABLES = (
    "products",
    "brands",
    "categories",
    "category_attributes",
    "product_specs",
    "product_images",
    "product_reviews",
    VIEW,
)


def _for_mcp_role(statement: str) -> None:
    """Run `statement` (with %I for the role name) when the role exists."""
    # A fresh Settings, not the cached `get_settings()`: a migration must not fill that cache.
    role = Settings().mcp_postgres_user.replace("'", "''")
    tables = ", ".join(MCP_TABLES)
    op.execute(
        f"""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
            EXECUTE format('{statement.format(tables=tables)}', '{role}');
          END IF;
        END $$;
        """  # noqa: S608 (validated role-name setting and constant table names)
    )


def upgrade() -> None:
    op.execute(
        f"""
        CREATE VIEW {VIEW} AS
        SELECT product_id,
               CASE WHEN on_hand = 0 THEN 'out_of_stock'
                    WHEN on_hand <= low_stock_threshold THEN 'low_stock'
                    ELSE 'in_stock' END AS availability
        FROM inventory_items
        """  # noqa: S608 (constants only)
    )
    _for_mcp_role("GRANT SELECT ON {tables} TO %I")


def downgrade() -> None:
    _for_mcp_role("REVOKE ALL ON {tables} FROM %I")
    op.execute(f"DROP VIEW {VIEW}")
