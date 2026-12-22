"""Composition-root wiring of the internal SDK (SHOP-053, ADR-0003).

Builds the single shared HTTP client, the outbound policy and the configured adapters once
and stores them on `app.state.integrations`; `close_integrations` releases the client.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx2
from fastapi import FastAPI

from app.core.settings import Settings
from app.integrations.http.client import HttpClient, HttpLimits
from app.integrations.http.retry import RetryPolicy
from app.integrations.http.ssrf import SsrfGuard
from app.integrations.http.transport import build_transport
from app.integrations.llm.port import LlmPort
from app.integrations.product_data.external import RedisResponseCache
from app.integrations.product_data.port import ProductDataSource
from app.integrations.registry import (
    build_external_sources,
    build_llm,
    build_product_data,
    build_storage,
)
from app.integrations.storage.port import ObjectStorage
from app.platform.gatekeeper import Gatekeeper, GatekeeperConfig, InboundLimits
from app.platform.outbound_policy import OutboundPolicy


@dataclass(frozen=True, slots=True)
class Integrations:
    http: HttpClient
    policy: OutboundPolicy
    product_data: ProductDataSource
    storage: ObjectStorage
    # External HTTP sources by provider name; every call is still Gatekeeper-checked (denied
    # by default). Empty unless a source is configured (SHOP-058: the local fixture only).
    external_sources: Mapping[str, ProductDataSource]
    # The LLM port: the deterministic mock by default, always behind the Gatekeeper wrapper.
    llm: LlmPort


def loopback_ports(settings: Settings) -> frozenset[int]:
    """Ports plain-http loopback may use: the configured list plus the fixture URL's port."""
    ports = set(settings.integration_loopback_ports)
    try:
        port = urlsplit(settings.external_source_fixture_base_url).port
    except ValueError:
        port = None
    if port is not None:
        ports.add(port)
    return frozenset(ports)


def build_http_client(
    settings: Settings,
    policy: OutboundPolicy,
    guard: SsrfGuard | None = None,
    max_response_bytes: int | None = None,
    user_agent: str | None = None,
) -> HttpClient:
    guard = guard or SsrfGuard(
        settings.integration_allowed_hosts,
        allow_loopback_http=settings.integration_allow_loopback_http,
        loopback_ports=loopback_ports(settings),
    )
    limits = httpx2.Limits(
        max_connections=settings.http_max_connections,
        max_keepalive_connections=settings.http_max_keepalive_connections,
    )
    return HttpClient(
        transport=build_transport(guard, limits),
        guard=guard,
        policy=policy,
        limits=HttpLimits(
            connect_timeout=settings.http_connect_timeout_seconds,
            read_timeout=settings.http_read_timeout_seconds,
            total_timeout=settings.http_total_timeout_seconds,
            max_connections=settings.http_max_connections,
            max_keepalive_connections=settings.http_max_keepalive_connections,
            max_response_bytes=max_response_bytes or settings.http_max_response_bytes,
            max_redirects=settings.http_max_redirects,
        ),
        retry=RetryPolicy(
            max_attempts=settings.http_retry_max_attempts,
            base_delay_seconds=settings.http_retry_base_delay_seconds,
            max_delay_seconds=settings.http_retry_max_delay_seconds,
            max_total_seconds=settings.http_retry_max_total_seconds,
            max_retry_after_seconds=settings.http_retry_max_retry_after_seconds,
        ),
        user_agent=user_agent or settings.integration_user_agent,
    )


def wire_integrations(app: FastAPI, settings: Settings) -> None:
    """Create the SDK components (no connection is opened until a request is made).

    The Gatekeeper is the HTTP client's policy: external calls stay denied unless the
    external-sources flag, the provider policy and the provider list all allow them."""
    policy = Gatekeeper(app.state.redis, GatekeeperConfig.from_settings(settings))
    app.state.gatekeeper = policy  # outbound quotas and AI token budgets (fail closed)
    app.state.inbound_limits = InboundLimits(app.state.rate_limiter, app.state.rate_rules)
    # the stream is aborted at the source cap, not only checked after the body was read
    http = build_http_client(
        settings, policy, max_response_bytes=settings.external_source_max_response_bytes
    )
    cache = RedisResponseCache(app.state.redis.client, settings.external_source_cache_ttl_seconds)
    app.state.integrations = Integrations(
        http=http,
        policy=policy,
        product_data=build_product_data(settings),
        storage=build_storage(settings),
        external_sources=build_external_sources(settings, http, cache),
        llm=build_llm(settings, gate=policy),
    )


async def close_integrations(app: FastAPI) -> None:
    integrations: Integrations = app.state.integrations
    await integrations.http.aclose()
    await integrations.llm.aclose()
