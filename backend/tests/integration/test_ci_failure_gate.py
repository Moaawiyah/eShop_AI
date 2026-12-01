"""Deliberately failing test: proves CI blocks merging on a failed PostgreSQL
integration test (M2 final acceptance). This branch is never merged."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text

pytestmark = pytest.mark.anyio


def test_deliberate_failure_against_postgresql(migrated: Engine) -> None:
    with migrated.connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar_one() == 2
