"""Remote image ingestion settings and worker wiring (SHOP-062): off by default."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import ValidationError

from app.bootstrap_images import build_image_ingestor
from app.core.settings import Settings
from app.database.redis import RedisStore
from app.integrations.storage.ingest import ImageIngestor

MakeSettings = Callable[..., Settings]


def test_everything_is_off_by_default(make_settings: MakeSettings) -> None:
    settings = make_settings()
    assert settings.feature_image_ingest is False
    assert settings.image_ingest_allowed_hosts == []
    assert settings.image_max_bytes == 5_242_880
    assert settings.image_max_pixels == 25_000_000
    assert settings.image_permitted_licenses == ["cc0-1.0", "cc-by-4.0", "cc-by-sa-4.0"]


def test_hosts_and_licences_are_parsed_and_normalised(make_settings: MakeSettings) -> None:
    settings = make_settings(
        image_ingest_allowed_hosts="Images.Example.com, ", image_permitted_licenses="CC0-1.0,MIT"
    )
    assert settings.image_ingest_allowed_hosts == ["images.example.com"]
    assert settings.image_permitted_licenses == ["cc0-1.0", "mit"]


@pytest.mark.parametrize(
    "host", ["10.0.0.1", "169.254.169.254", "localhost", "a b.example.com", "x"]
)
def test_ip_literals_and_odd_hosts_are_rejected_without_the_loopback_opt_in(
    make_settings: MakeSettings, host: str
) -> None:
    with pytest.raises(ValidationError):
        make_settings(image_ingest_allowed_hosts=host)


def test_loopback_is_allowed_only_with_the_opt_in_outside_shared_environments(
    make_settings: MakeSettings,
) -> None:
    settings = make_settings(
        image_ingest_allowed_hosts="127.0.0.1", integration_allow_loopback_http=True
    )
    assert settings.image_ingest_allowed_hosts == ["127.0.0.1"]
    with pytest.raises(ValidationError):
        make_settings(app_env="production", integration_allow_loopback_http=True)
    with pytest.raises(ValidationError):  # a real host next to the opt-in
        make_settings(
            image_ingest_allowed_hosts="images.example.com", integration_allow_loopback_http=True
        )


def test_ingestion_requires_the_local_storage_adapter(make_settings: MakeSettings) -> None:
    with pytest.raises(ValidationError, match="STORAGE_ADAPTER=local"):
        make_settings(feature_image_ingest=True)
    assert make_settings(feature_image_ingest=True, storage_adapter="local")


@pytest.mark.parametrize(
    "values",
    [
        {"image_max_bytes": 10},
        {"image_max_pixels": 0},
        {"image_permitted_licenses": "Bad Licence!"},
    ],
)
def test_invalid_limits_are_rejected(
    make_settings: MakeSettings, values: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**values)


def test_no_ingestor_exists_while_the_flag_is_off(make_settings: MakeSettings) -> None:
    assert build_image_ingestor(make_settings(), RedisStore(make_settings())) is None


@pytest.mark.anyio
async def test_enabled_flag_builds_a_capped_ingestor(
    make_settings: MakeSettings, tmp_path: object
) -> None:
    settings = make_settings(
        feature_image_ingest=True, storage_adapter="local", storage_local_root=str(tmp_path)
    )
    redis = RedisStore(settings)
    ingestor = build_image_ingestor(settings, redis)
    assert isinstance(ingestor, ImageIngestor)
    await ingestor.aclose()
    await redis.close()
