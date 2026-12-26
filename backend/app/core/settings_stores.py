"""Data store settings (PostgreSQL: SHOP-022, SHOP-023, ADR-0011; Redis: SHOP-030, ADR-0012).

Passwords have no default: set them in `.env` locally and in a managed
secrets service in the cloud. `Settings` validates them for shared environments.
"""

from __future__ import annotations

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings


class DataStoreSettings(BaseSettings):
    postgres_host: str = "localhost"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_db: str = Field(default="eshop", pattern=r"^[a-z][a-z0-9_]{0,62}$")
    postgres_user: str = "eshop_app"
    postgres_password: SecretStr = SecretStr("")
    postgres_migration_user: str = "eshop_migrator"
    postgres_migration_password: SecretStr = SecretStr("")
    # Rollback: let an older image's `alembic upgrade head` accept a newer database (FR-DEV-018).
    migration_allow_newer_database: bool = False
    database_pool_size: int = Field(default=5, ge=1, le=50)
    database_max_overflow: int = Field(default=5, ge=0, le=50)
    database_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)
    database_statement_timeout_ms: int = Field(default=5000, ge=100, le=60000)

    redis_host: str = "localhost"
    redis_port: int = Field(default=6379, ge=1, le=65535)
    redis_db: int = Field(default=0, ge=0, le=15)
    redis_user: str = "eshop_app"
    redis_password: SecretStr = SecretStr("")
    redis_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
