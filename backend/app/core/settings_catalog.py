"""Catalog profile setting (SHOP-128, ADR-0029, FR-IMP-025).

`synthetic` (default) is the deterministic, fictional catalog of CI, tests, benchmarks and
development. `realworld` holds verified commercial products. The two never share a database, a
Redis database or a media root; `profile_store_problems` names every mismatch and `Settings`
refuses to start with one, so the API, the worker, the MCP server, the migrations and the
operator commands are all covered.
"""

from __future__ import annotations

from os.path import normpath
from pathlib import PurePath
from typing import Literal

from pydantic_settings import BaseSettings

CatalogProfileName = Literal["synthetic", "realworld"]
REALWORLD = "realworld"
REALWORLD_DB_SUFFIX = "_realworld"
REALWORLD_REDIS_DB = 1  # reserved: the synthetic profile refuses it


class CatalogSettings(BaseSettings):
    catalog_profile: CatalogProfileName = "synthetic"


def profile_store_problems(
    *, profile: str, postgres_db: str, redis_db: int, storage_adapter: str, storage_root: str
) -> list[str]:
    """What is wrong with the stores for `profile`; empty when they match."""
    folders = PurePath(normpath(storage_root)).parts
    realworld_root = any(REALWORLD in folder.lower() for folder in folders)
    if profile != REALWORLD:
        problems = []
        if postgres_db.endswith(REALWORLD_DB_SUFFIX):
            problems.append(f"POSTGRES_DB must not end in {REALWORLD_DB_SUFFIX}")
        if storage_adapter == "local" and realworld_root:
            problems.append("STORAGE_LOCAL_ROOT must not be the realworld media root")
        if redis_db == REALWORLD_REDIS_DB:
            problems.append(f"REDIS_DB {REALWORLD_REDIS_DB} is reserved for the realworld profile")
        return problems
    problems = []
    if not postgres_db.endswith(REALWORLD_DB_SUFFIX):
        problems.append(f"POSTGRES_DB must end in {REALWORLD_DB_SUFFIX}")
    if redis_db != REALWORLD_REDIS_DB:
        problems.append(f"REDIS_DB must be {REALWORLD_REDIS_DB}")
    if storage_adapter == "local" and not realworld_root:
        problems.append("STORAGE_LOCAL_ROOT must have a folder named with 'realworld'")
    return problems
