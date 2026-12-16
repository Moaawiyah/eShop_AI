"""Image ingestion against the real local fixture server (loopback only, SHOP-062).

Marked `loopback`: the no-network fixture allows 127.0.0.1 for these tests. The client uses
the production transport and SSRF guard with the explicit loopback opt-in. No real host is
ever contacted; the `INTEGRATION_ALLOW_LOOPBACK_HTTP` opt-in is what makes plain http work.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx2
import pytest
from fixture_server import FixtureServer, image_data

from app.integrations.errors import (
    InvalidResponse,
    PolicyDeniedError,
    ResponseTooLarge,
    SsrfBlocked,
    Timeout,
)
from app.integrations.http.client import HttpClient, HttpLimits
from app.integrations.http.retry import RetryPolicy
from app.integrations.http.ssrf import SsrfGuard
from app.integrations.http.transport import build_transport
from app.integrations.storage.ingest import ImageIngestor
from app.integrations.storage.memory import MemoryStorage
from app.platform.outbound_policy import Decision
from tests.integrations.support import RecordingPolicy

pytestmark = [pytest.mark.anyio, pytest.mark.loopback]
MAX_BYTES = 5 * 1024 * 1024


@dataclass
class Rig:
    server: FixtureServer
    storage: MemoryStorage = field(default_factory=MemoryStorage)
    clients: list[HttpClient] = field(default_factory=list)

    def ingestor(
        self, *, loopback: bool = True, policy: RecordingPolicy | None = None
    ) -> ImageIngestor:
        guard = SsrfGuard(
            ["127.0.0.1"], allow_loopback_http=loopback, loopback_ports=[self.server.port]
        )
        client = HttpClient(
            transport=build_transport(guard, httpx2.Limits(max_connections=5)),
            guard=guard,
            policy=policy or RecordingPolicy(),
            limits=HttpLimits(read_timeout=0.3, total_timeout=2.0, max_response_bytes=MAX_BYTES),
            retry=RetryPolicy(max_attempts=1),
        )
        self.clients.append(client)
        return ImageIngestor(
            client, self.storage, max_bytes=MAX_BYTES, max_pixels=25_000_000, max_dimension=2000
        )

    def url(self, scenario: str) -> str:
        return f"{self.server.base_url}/img/{scenario}"


@pytest.fixture
async def rig() -> AsyncIterator[Rig]:
    with FixtureServer(slow_seconds=1.0) as server:
        rig = Rig(server)
        yield rig
        for client in rig.clients:
            await client.aclose()


@pytest.mark.parametrize(
    ("scenario", "content_type"),
    [("png", "image/png"), ("jpeg", "image/jpeg"), ("webp", "image/webp")],
)
async def test_valid_images_are_ingested(rig: Rig, scenario: str, content_type: str) -> None:
    image = await rig.ingestor().ingest(rig.url(scenario), "7")
    assert rig.storage.objects[image.stored.key][1] == content_type
    assert image.stored.key.startswith("products/7/")


async def test_exif_jpeg_is_stored_without_metadata(rig: Rig) -> None:
    image = await rig.ingestor().ingest(rig.url("exif-jpeg"), "7")
    data, _ = rig.storage.objects[image.stored.key]
    assert not any(marker in data for marker in image_data.METADATA_MARKERS)


async def test_same_host_redirect_is_followed(rig: Rig) -> None:
    await rig.ingestor().ingest(rig.url("redirect-ok"), "7")
    assert rig.server.counts["img/redirect-ok"] == 1
    assert rig.server.counts["img/png"] == 1


async def test_redirect_to_the_metadata_address_is_blocked(rig: Rig) -> None:
    with pytest.raises(SsrfBlocked):
        await rig.ingestor().ingest(rig.url("redirect-metadata"), "7")
    assert rig.storage.objects == {}


async def test_wrong_magic_bytes_are_rejected(rig: Rig) -> None:
    with pytest.raises(InvalidResponse):
        await rig.ingestor().ingest(rig.url("wrong-magic"), "7")
    assert rig.storage.objects == {}


async def test_decompression_bomb_header_is_rejected(rig: Rig) -> None:
    with pytest.raises(InvalidResponse, match="pixels"):
        await rig.ingestor().ingest(rig.url("bomb"), "7")
    assert rig.storage.objects == {}


async def test_oversized_body_is_rejected(rig: Rig) -> None:
    with pytest.raises(ResponseTooLarge):
        await rig.ingestor().ingest(rig.url("oversized"), "7")
    assert rig.storage.objects == {}


async def test_endless_chunked_stream_is_aborted_at_the_cap(rig: Rig) -> None:
    with pytest.raises(ResponseTooLarge):
        await rig.ingestor().ingest(rig.url("oversized-stream"), "7")
    assert rig.storage.objects == {}


async def test_slow_server_times_out(rig: Rig) -> None:
    with pytest.raises(Timeout):
        await rig.ingestor().ingest(rig.url("slow"), "7")


async def test_plain_http_is_refused_without_the_loopback_opt_in(rig: Rig) -> None:
    with pytest.raises(SsrfBlocked) as caught:
        await rig.ingestor(loopback=False).ingest(rig.url("png"), "7")
    assert caught.value.reason == "scheme_not_allowed"
    assert sum(rig.server.counts.values()) == 0  # nothing reached the server


async def test_gatekeeper_denial_reaches_the_server_zero_times(rig: Rig) -> None:
    policy = RecordingPolicy(Decision.deny("external_sources_disabled"))
    with pytest.raises(PolicyDeniedError):
        await rig.ingestor(policy=policy).ingest(rig.url("png"), "7")
    assert sum(rig.server.counts.values()) == 0
