"""Integration-layer settings (SHOP-053, ADR-0003, ADR-0017, ADR-0018).

External calls are off by default: no provider is enabled and the host allow-list is
empty. Both must be configured (plus `FEATURE_EXTERNAL_PRODUCT_SOURCES=true`) before any
outbound request can leave the process.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode

from app.core.settings_commerce import CommerceSettings


def _split_csv(value: object) -> object:
    items = value.split(",") if isinstance(value, str) else value
    if not isinstance(items, list):
        return items
    return [str(item).strip().lower() for item in items if str(item).strip()]


class IntegrationSettings(CommerceSettings, BaseSettings):
    # Providers allowed to make outbound calls (comma-separated names); empty = none.
    integration_enabled_providers: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Exact host names the HTTP client may contact (SSRF allow-list); empty = none.
    integration_allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    integration_user_agent: str = Field(default="eShop-AI-demo/0.1", min_length=1, max_length=100)
    http_connect_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    http_read_timeout_seconds: float = Field(default=10.0, gt=0, le=120)
    http_total_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    http_max_connections: int = Field(default=20, ge=1, le=200)
    http_max_keepalive_connections: int = Field(default=10, ge=0, le=200)
    http_max_response_bytes: int = Field(default=10_485_760, ge=1024, le=104_857_600)
    http_max_redirects: int = Field(default=3, ge=0, le=5)
    http_retry_max_attempts: int = Field(default=3, ge=1, le=6)
    http_retry_base_delay_seconds: float = Field(default=0.25, ge=0, le=10)
    http_retry_max_delay_seconds: float = Field(default=5.0, ge=0, le=60)
    http_retry_max_total_seconds: float = Field(default=20.0, gt=0, le=120)
    http_retry_max_retry_after_seconds: float = Field(default=30.0, ge=0, le=300)
    # Adapter selection (mock by default: no files, no network).
    product_data_adapter: Literal["mock", "file"] = "mock"
    product_data_file_path: str = ""
    storage_adapter: Literal["memory", "local"] = "memory"
    storage_local_root: str = "var/media"
    storage_max_object_bytes: int = Field(default=5_242_880, ge=1024, le=52_428_800)
    # Local fixture source (SHOP-058). Test/demo opt-in: plain http to loopback hosts only
    # (the Settings validator rejects it in staging/production and next to non-loopback hosts).
    integration_allow_loopback_http: bool = False
    # Ports plain http to loopback may use (SHOP-058/062 hardening); the port of
    # EXTERNAL_SOURCE_FIXTURE_BASE_URL is always included. Empty = only that port.
    integration_loopback_ports: Annotated[list[int], NoDecode] = Field(
        default_factory=list, max_length=10
    )
    # Base URL of the local fixture server, e.g. http://127.0.0.1:8765; empty = no adapter built.
    external_source_fixture_base_url: str = Field(default="", max_length=200)
    external_source_cache_ttl_seconds: int = Field(default=300, ge=0, le=86_400)  # 0 = no cache
    external_source_max_response_bytes: int = Field(default=1_048_576, ge=1024, le=10_485_760)
    external_source_max_pages: int = Field(default=20, ge=1, le=200)

    @field_validator("integration_loopback_ports", mode="before")
    @classmethod
    def _split_ports(cls, value: object) -> object:
        items = value.split(",") if isinstance(value, str) else value
        if not isinstance(items, list):
            return items
        return [int(str(item).strip()) for item in items if str(item).strip()]

    @field_validator("integration_loopback_ports")
    @classmethod
    def _valid_ports(cls, value: list[int]) -> list[int]:
        if any(not 1 <= port <= 65_535 for port in value):
            raise ValueError("INTEGRATION_LOOPBACK_PORTS must be ports between 1 and 65535")
        return value

    @field_validator("integration_enabled_providers", "integration_allowed_hosts", mode="before")
    @classmethod
    def _split(cls, value: object) -> object:
        return _split_csv(value)
