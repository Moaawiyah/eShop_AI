"""Connection URLs and connection options (SHOP-023)."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import SecretStr, ValidationError

from app.core.settings import Settings
from app.database.urls import DEAD_PATH, application_url, connect_args, migration_url


def test_roles_and_database_are_separate(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings(postgres_password="app-pw", postgres_migration_password="mig-pw")
    app, mig = application_url(settings), migration_url(settings)
    assert (app.username, app.password, app.database) == ("eshop_app", "app-pw", "eshop")
    assert (mig.username, mig.password) == ("eshop_migrator", "mig-pw")
    assert app.drivername == mig.drivername == "postgresql+psycopg"
    assert application_url(settings, "eshop_test").database == "eshop_test"


def test_passwords_are_escaped_and_hidden(make_settings: Callable[..., Settings]) -> None:
    url = application_url(make_settings(postgres_password="p@ss:/w?rd"))
    assert "p@ss" not in str(url)  # rendered URLs mask the password
    assert url.render_as_string(hide_password=False).count("@") == 1
    assert url.password == "p@ss:/w?rd"


def test_password_is_not_in_settings_repr(make_settings: Callable[..., Settings]) -> None:
    assert "hunter2" not in repr(make_settings(postgres_password="hunter2"))


def test_connect_args_set_timeouts(make_settings: Callable[..., Settings]) -> None:
    args = connect_args(
        make_settings(database_connect_timeout_seconds=3, database_statement_timeout_ms=1500)
    )
    assert args == {"connect_timeout": 3, "options": "-c statement_timeout=1500", **DEAD_PATH}


@pytest.mark.parametrize("name", ["Eshop", "eshop;drop", "1eshop", "eshop-test", ""])
def test_database_name_is_restricted(make_settings: Callable[..., Settings], name: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(postgres_db=name)


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_shared_environments_require_a_database_password(
    make_settings: Callable[..., Settings], environment: str
) -> None:
    origins = ["https://shop.example"]
    with pytest.raises(ValidationError, match="POSTGRES_PASSWORD"):
        make_settings(app_env=environment, allowed_origins=origins, postgres_password="")
    assert make_settings(app_env=environment, allowed_origins=origins).app_env == environment


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_shared_environments_require_a_redis_password(
    make_settings: Callable[..., Settings], environment: str
) -> None:
    origins = ["https://shop.example"]
    with pytest.raises(ValidationError, match="REDIS_PASSWORD"):
        make_settings(app_env=environment, allowed_origins=origins, redis_password="")


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_migration_url_requires_its_password_in_shared_environments(
    make_settings: Callable[..., Settings], environment: str
) -> None:
    """M2 security review: the backend starts without the migration password, but
    migrations in a shared environment refuse to run without one."""
    settings = make_settings(app_env=environment, allowed_origins=["https://shop.example"])
    with pytest.raises(ValueError, match="POSTGRES_MIGRATION_PASSWORD"):
        migration_url(settings)
    ready = settings.model_copy(update={"postgres_migration_password": SecretStr("x")})
    assert migration_url(ready).password == "x"


def test_migration_url_allows_an_empty_password_locally(
    make_settings: Callable[..., Settings],
) -> None:
    assert migration_url(make_settings(app_env="development")).password == ""
