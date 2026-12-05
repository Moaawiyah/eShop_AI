"""Restrict write access to migration metadata (SHOP-030; M2 security review).

`alembic_version` is created by the migration role, so the default
privileges from `database.sql` grant the application role SELECT, INSERT,
UPDATE and DELETE on it. Only migrations may change the recorded schema
revision: other roles keep read access at most. Role names are not
hard-coded; every grantee other than the owner is restricted.

Privilege-only change: no data or schema objects are modified.

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

GRANTEES = """
    SELECT DISTINCT g.grantee FROM information_schema.role_table_grants g
    WHERE g.table_schema = current_schema()
      AND g.table_name = 'alembic_version'
      AND g.privilege_type = '{privilege}'
      AND g.grantee NOT IN (current_user, 'PUBLIC')
"""


def _for_each_grantee(privilege: str, statement: str) -> None:
    op.execute(
        f"""
        DO $$
        DECLARE grantee text;
        BEGIN
          FOR grantee IN {GRANTEES.format(privilege=privilege)} LOOP
            EXECUTE format('{statement}', grantee);
          END LOOP;
        END $$;
        """
    )


def upgrade() -> None:
    for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
        _for_each_grantee(privilege, f"REVOKE {privilege} ON alembic_version FROM %I")


def downgrade() -> None:
    _for_each_grantee("SELECT", "GRANT INSERT, UPDATE, DELETE ON alembic_version TO %I")
