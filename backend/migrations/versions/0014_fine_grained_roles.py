"""Fine-grained back-office roles (SHOP-049): extend the role CHECK additively.

Adds catalog_manager, order_manager and devops_operator to `ck_user_roles_known_role`. No data
changes. The downgrade REFUSES (raises) while any row holds a new role, instead of deleting
grants or leaving rows that violate the restored constraint; revoke those roles first.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINT = "ck_user_roles_known_role"
OLD_ROLES = ("administrator",)
NEW_ROLES = ("catalog_manager", "order_manager", "devops_operator")


def _check(roles: Sequence[str]) -> str:
    return "role IN (" + ", ".join(f"'{role}'" for role in roles) + ")"


def _replace_check(roles: Sequence[str]) -> None:
    op.drop_constraint(op.f(CONSTRAINT), "user_roles", type_="check")
    op.create_check_constraint(op.f(CONSTRAINT), "user_roles", _check(roles))


def upgrade() -> None:
    _replace_check((*OLD_ROLES, *NEW_ROLES))


def downgrade() -> None:
    held = (
        op.get_bind()
        .execute(
            sa.text("SELECT count(*) FROM user_roles WHERE role = ANY(:roles)"),
            {"roles": list(NEW_ROLES)},
        )
        .scalar_one()
    )
    if held:
        raise RuntimeError(
            f"Cannot downgrade: {held} user_roles row(s) hold catalog_manager, order_manager"
            " or devops_operator. Revoke those roles first."
        )
    _replace_check(OLD_ROLES)
