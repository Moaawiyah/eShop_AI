"""Remote image ingestion settings (SHOP-062, ADR-0018, NFR-SEC-017).

Everything is off by default: the flag is false, the host allow-list is empty and the
`image_ingest` Gatekeeper provider has no policy. Ingestion also needs
`FEATURE_EXTERNAL_PRODUCT_SOURCES=true`, a policy for `image_ingest` and its listing in
`INTEGRATION_ENABLED_PROVIDERS`; the worker is the only process that fetches.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode

from app.core.settings_integrations import IntegrationSettings, _split_csv

HOST_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]{1,63})+")
LOOPBACK_NAMES = frozenset({"127.0.0.1", "localhost", "::1"})  # test/demo only, see Settings
LICENSE_PATTERN = re.compile(r"[a-z0-9][a-z0-9.+-]{0,39}")


class ImageSettings(IntegrationSettings, BaseSettings):
    feature_image_ingest: bool = False
    # Exact host names images may be fetched from (own list: not the shared SDK allow-list).
    image_ingest_allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    image_max_bytes: int = Field(default=5_242_880, ge=1024, le=20_971_520)
    image_max_pixels: int = Field(default=25_000_000, ge=1, le=100_000_000)
    image_max_dimension: int = Field(default=2000, ge=16, le=8000)
    # `webp` writes every ingested photograph as WebP (smaller pages); `source` keeps the format.
    image_output_format: Literal["source", "webp"] = "source"
    # User-Agent of image downloads; empty uses INTEGRATION_USER_AGENT. Some hosts (Wikimedia)
    # require a contact in it.
    image_ingest_user_agent: str = Field(default="", max_length=100)
    # Licence identifiers (lowercase SPDX-like) an image may carry; anything else is rejected.
    image_permitted_licenses: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["cc0-1.0", "cc-by-4.0", "cc-by-sa-4.0"]
    )

    @field_validator("image_ingest_allowed_hosts", "image_permitted_licenses", mode="before")
    @classmethod
    def _split_lists(cls, value: object) -> object:
        return _split_csv(value)

    @field_validator("image_ingest_allowed_hosts")
    @classmethod
    def _dns_hosts(cls, value: list[str]) -> list[str]:
        for host in value:
            if host not in LOOPBACK_NAMES and not (
                HOST_NAME.fullmatch(host) and not host.replace(".", "").isdigit()
            ):
                raise ValueError("IMAGE_INGEST_ALLOWED_HOSTS entries must be DNS host names")
        return value

    @field_validator("image_permitted_licenses")
    @classmethod
    def _license_ids(cls, value: list[str]) -> list[str]:
        if any(not LICENSE_PATTERN.fullmatch(item) for item in value):
            raise ValueError("IMAGE_PERMITTED_LICENSES entries must be lowercase licence IDs")
        return value

    @model_validator(mode="after")
    def _ingestion_needs_local_storage(self) -> ImageSettings:
        if self.feature_image_ingest and self.storage_adapter != "local":
            raise ValueError("FEATURE_IMAGE_INGEST requires STORAGE_ADAPTER=local")
        return self

    @model_validator(mode="after")
    def _loopback_hosts_need_the_local_opt_in(self) -> ImageSettings:
        if not self.integration_allow_loopback_http and any(
            host in LOOPBACK_NAMES for host in self.image_ingest_allowed_hosts
        ):
            raise ValueError(
                "loopback IMAGE_INGEST_ALLOWED_HOSTS need INTEGRATION_ALLOW_LOOPBACK_HTTP"
            )
        return self
