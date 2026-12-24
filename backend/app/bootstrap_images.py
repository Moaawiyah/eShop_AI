"""Worker composition for remote image ingestion (SHOP-062, ADR-0018).

Returns None unless `FEATURE_IMAGE_INGEST` is on, so by default no HTTP client exists in the
worker and nothing can be fetched. The client has its own SSRF allow-list
(`IMAGE_INGEST_ALLOWED_HOSTS`), a response cap equal to `IMAGE_MAX_BYTES` (aborts the stream),
and the Gatekeeper as policy (denied unless the `image_ingest` provider is enabled).
"""

from __future__ import annotations

from app.bootstrap_integrations import build_http_client, loopback_ports
from app.core.settings import Settings
from app.database.redis import RedisStore
from app.integrations.http.ssrf import SsrfGuard
from app.integrations.registry import build_storage
from app.integrations.storage.ingest import ImageIngestor
from app.platform.gatekeeper import Gatekeeper, GatekeeperConfig


def build_image_ingestor(settings: Settings, redis: RedisStore) -> ImageIngestor | None:
    if not settings.feature_image_ingest:
        return None
    guard = SsrfGuard(
        settings.image_ingest_allowed_hosts,
        allow_loopback_http=settings.integration_allow_loopback_http,
        loopback_ports=loopback_ports(settings),
    )
    http = build_http_client(
        settings,
        Gatekeeper(redis, GatekeeperConfig.from_settings(settings)),
        guard,
        max_response_bytes=settings.image_max_bytes,
        user_agent=settings.image_ingest_user_agent,
    )
    return ImageIngestor(
        http,
        build_storage(settings),
        max_bytes=settings.image_max_bytes,
        max_pixels=settings.image_max_pixels,
        max_dimension=settings.image_max_dimension,
        output_format=settings.image_output_format,
    )
