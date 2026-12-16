"""The migration history has exactly one head (parallel M5 branches must re-point, SHOP-052)."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def test_single_head_is_the_jobs_migration_or_later() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    heads = script.get_heads()
    assert len(heads) == 1
    revisions = {revision.revision: revision.down_revision for revision in script.walk_revisions()}
    assert revisions["0016"] == "0015"  # the jobs migration is chained onto MFA
    assert revisions["0017"] == "0016"  # notifications and password reset (SHOP-057)
    assert revisions["0018"] == "0017"  # product imports and price history (SHOP-055)
    assert revisions["0019"] == "0018"  # import duplicate review queue (SHOP-061)
    assert revisions["0020"] == "0019"  # price synchronization approvals (SHOP-059)
    assert revisions["0021"] == "0020"  # image provenance (SHOP-062)
    assert revisions["0022"] == "0021"  # credential version for sessions (SHOP-057)
