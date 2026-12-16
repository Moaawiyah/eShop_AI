"""Configuration-selected adapters (ADR-0003): `build_*` pick an adapter by settings name."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from app.core.settings import Settings
from app.integrations.http.client import HttpClient
from app.integrations.mail.memory import DisabledEmailSender
from app.integrations.mail.port import EmailSender
from app.integrations.mail.smtp import SmtpEmailSender
from app.integrations.product_data.csv_json import CsvJsonProductData
from app.integrations.product_data.external import ResponseCache
from app.integrations.product_data.fixture_source import FixtureProductSource
from app.integrations.product_data.mock import MockProductData
from app.integrations.product_data.port import ProductDataSource
from app.integrations.storage.local import LocalFileStorage
from app.integrations.storage.memory import MemoryStorage
from app.integrations.storage.port import ObjectStorage

PRODUCT_DATA_ADAPTERS: dict[str, Callable[[Settings], ProductDataSource]] = {
    "mock": lambda settings: MockProductData(),
    "file": lambda settings: CsvJsonProductData(
        Path(settings.product_data_file_path) if settings.product_data_file_path else None
    ),
}

STORAGE_ADAPTERS: dict[str, Callable[[Settings], ObjectStorage]] = {
    "memory": lambda settings: MemoryStorage(max_object_bytes=settings.storage_max_object_bytes),
    "local": lambda settings: LocalFileStorage(
        Path(settings.storage_local_root), max_object_bytes=settings.storage_max_object_bytes
    ),
}


def build_product_data(settings: Settings) -> ProductDataSource:
    return PRODUCT_DATA_ADAPTERS[settings.product_data_adapter](settings)


def build_external_sources(
    settings: Settings, http: HttpClient, cache: ResponseCache
) -> dict[str, ProductDataSource]:
    """HTTP sources by provider name. Building one grants nothing: the shared client still
    asks the Gatekeeper before each request, and everything is denied by default."""
    sources: dict[str, ProductDataSource] = {}
    if settings.external_source_fixture_base_url:
        sources[FixtureProductSource.name] = FixtureProductSource(
            http=http,
            cache=cache,
            base_url=settings.external_source_fixture_base_url,
            max_response_bytes=settings.external_source_max_response_bytes,
            max_pages=settings.external_source_max_pages,
            max_retry_after_seconds=settings.http_retry_max_retry_after_seconds,
        )
    return sources


def build_storage(settings: Settings) -> ObjectStorage:
    return STORAGE_ADAPTERS[settings.storage_adapter](settings)


def build_email_sender(settings: Settings) -> EmailSender:
    """The SMTP adapter for the configured local catcher, else a sender that rejects."""
    if not settings.email_enabled:
        return DisabledEmailSender()
    return SmtpEmailSender(
        settings.mail_catcher_host,
        settings.mail_catcher_port,
        settings.mail_from_address,
        settings.mail_timeout_seconds,
    )
