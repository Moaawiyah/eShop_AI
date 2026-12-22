"""Safe remote image ingestion over a mock transport (SHOP-062, ADR-0018, NFR-SEC-017).

No sockets: the SSRF matrix, size cap, magic-byte check, pixel cap, metadata stripping and
the Gatekeeper contract (a denial sends zero requests).
"""

from __future__ import annotations

import hashlib
import io

import httpx2
import pytest
from fixture_server import image_data
from fixture_server.images import PNG_SIGNATURE, png
from PIL import Image

from app.integrations.errors import (
    InvalidRequest,
    InvalidResponse,
    NotFound,
    PolicyDeniedError,
    ResponseTooLarge,
    SsrfBlocked,
    Unavailable,
)
from app.integrations.storage.keys import validate_key
from app.platform.outbound_policy import Decision
from tests.integrations.image_support import (
    IMAGE_URL,
    image_response,
    make_ingestor,
    serve_png,
)
from tests.integrations.support import HOST, RecordingPolicy, fixed_resolver

pytestmark = pytest.mark.anyio


async def test_valid_image_is_reencoded_and_stored_under_a_server_generated_key() -> None:
    ingestor, harness, storage = make_ingestor(serve_png)
    image = await ingestor.ingest(IMAGE_URL, "42")
    key = image.stored.key
    assert validate_key(key) == key
    assert key.startswith("products/42/")
    assert key.endswith(".png")
    data, content_type = storage.objects[key]
    assert content_type == "image/png"
    assert hashlib.sha256(data).hexdigest() in key  # content-hash key of the stored bytes
    assert data != png()  # the original bytes are not stored
    assert (image.width, image.height) == (16, 12)
    assert len(harness.requests) == 1
    assert harness.requests[0].headers["accept"].startswith("image/")


async def test_exif_and_comments_do_not_reach_storage() -> None:
    ingestor, _, storage = make_ingestor(
        lambda request: image_response(image_data.EXIF_JPEG, "image/jpeg")
    )
    image = await ingestor.ingest(IMAGE_URL, "1")
    data, _ = storage.objects[image.stored.key]
    assert not any(marker in data for marker in image_data.METADATA_MARKERS)
    with Image.open(io.BytesIO(data)) as clean:
        assert not clean.getexif()


async def test_content_type_header_is_ignored_in_favour_of_magic_bytes() -> None:
    ingestor, _, storage = make_ingestor(lambda request: image_response(png(), "text/html"))
    image = await ingestor.ingest(IMAGE_URL, "1")
    assert storage.objects[image.stored.key][1] == "image/png"


@pytest.mark.parametrize(
    "body",
    [b"<html>not an image</html>", b"GIF89a" + b"\x00" * 20, b"%PDF-1.7", b"\x00" * 64],
)
async def test_wrong_magic_bytes_are_rejected_even_when_labelled_as_an_image(body: bytes) -> None:
    ingestor, _, storage = make_ingestor(lambda request: image_response(body, "image/png"))
    with pytest.raises(InvalidResponse):
        await ingestor.ingest(IMAGE_URL, "1")
    assert storage.objects == {}


@pytest.mark.parametrize("extension", ["jpg", "png", "webp", "tiff"])
@pytest.mark.parametrize("content_type", ["image/jpeg", "image/png", "image/tiff"])
async def test_tiff_is_rejected_whatever_the_url_and_content_type_claim(
    extension: str, content_type: str
) -> None:
    """The decision uses the bytes only (CVE-2026-137940 needs a TIFF to be decoded)."""
    buffer = io.BytesIO()
    Image.new("I", (4, 4), -(2**31)).save(buffer, "TIFF")
    ingestor, _, storage = make_ingestor(
        lambda request: image_response(buffer.getvalue(), content_type)
    )
    url = f"{IMAGE_URL.rsplit('/', 1)[0]}/photo.{extension}"
    with pytest.raises(InvalidResponse, match="unsupported image type"):
        await ingestor.ingest(url, "1")
    assert storage.objects == {}


async def test_decompression_bomb_is_rejected_and_nothing_is_stored() -> None:
    ingestor, _, storage = make_ingestor(
        lambda request: image_response(png(declared=(20_000, 20_000)))
    )
    with pytest.raises(InvalidResponse, match="too many pixels"):
        await ingestor.ingest(IMAGE_URL, "1")
    assert storage.objects == {}


async def test_oversize_by_content_length_is_rejected_before_reading() -> None:
    body = PNG_SIGNATURE + b"\x00" * 8000
    ingestor, _, storage = make_ingestor(lambda request: image_response(body))
    with pytest.raises(ResponseTooLarge):
        await ingestor.ingest(IMAGE_URL, "1")
    assert storage.objects == {}


async def test_oversize_stream_without_content_length_is_aborted_at_the_cap() -> None:
    delivered: list[int] = []

    class Endless(httpx2.AsyncByteStream):
        async def __aiter__(self):  # type: ignore[no-untyped-def]
            for _ in range(10_000):
                delivered.append(1)
                yield b"\x00" * 1024

    ingestor, _, storage = make_ingestor(
        lambda request: httpx2.Response(
            200, stream=Endless(), headers={"content-type": "image/png"}
        )
    )
    with pytest.raises(ResponseTooLarge):
        await ingestor.ingest(IMAGE_URL, "1")
    assert len(delivered) <= 8  # stopped shortly after 4 KiB, not read to the end
    assert storage.objects == {}


async def test_missing_image_is_a_permanent_not_found() -> None:
    ingestor, _, _ = make_ingestor(lambda request: httpx2.Response(404))
    with pytest.raises(NotFound) as caught:
        await ingestor.ingest(IMAGE_URL, "1")
    assert not caught.value.retryable


async def test_server_errors_are_transient() -> None:
    ingestor, _, _ = make_ingestor(lambda request: httpx2.Response(503))
    with pytest.raises(Unavailable):
        await ingestor.ingest(IMAGE_URL, "1")


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("http://img.example.com/a.png", "scheme_not_allowed"),
        ("https://not-allowed.example.net/a.png", "host_not_allowed"),
        (f"https://{HOST}.evil.example.net/a.png", "host_not_allowed"),
        (f"https://user:pw@{HOST}/a.png", "userinfo"),
        (f"https://{HOST}:8443/a.png", "port_not_allowed"),
        ("file:///etc/passwd", "scheme_not_allowed"),
        ("https://169.254.169.254/latest/meta-data/", "host_not_allowed"),
    ],
)
async def test_ssrf_url_rules_block_before_any_request(url: str, reason: str) -> None:
    policy = RecordingPolicy()
    ingestor, harness, storage = make_ingestor(serve_png, policy=policy)
    with pytest.raises(SsrfBlocked) as caught:
        await ingestor.ingest(url, "1")
    assert caught.value.reason == reason
    assert harness.requests == []
    assert policy.checks == []
    assert storage.objects == {}


@pytest.mark.parametrize(
    "address",
    [
        "10.0.0.5",
        "192.168.1.10",
        "127.0.0.1",
        "169.254.169.254",
        "100.64.0.1",
        "::1",
        "fd00:ec2::254",
    ],
)
async def test_allow_listed_host_resolving_to_a_blocked_address_is_refused(address: str) -> None:
    ingestor, harness, storage = make_ingestor(
        serve_png, resolver=fixed_resolver({HOST: [address]})
    )
    with pytest.raises(SsrfBlocked) as caught:
        await ingestor.ingest(IMAGE_URL, "1")
    assert caught.value.reason == "blocked_address"
    assert harness.requests == []
    assert storage.objects == {}


async def test_mixed_dns_answer_with_one_private_address_is_refused() -> None:
    ingestor, harness, _ = make_ingestor(
        serve_png, resolver=fixed_resolver({HOST: ["93.184.216.34", "10.0.0.5"]})
    )
    with pytest.raises(SsrfBlocked):
        await ingestor.ingest(IMAGE_URL, "1")
    assert harness.requests == []


async def test_redirect_to_the_metadata_address_is_blocked() -> None:
    def redirect(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(302, headers={"location": "http://169.254.169.254/latest/"})

    ingestor, harness, storage = make_ingestor(redirect)
    with pytest.raises(SsrfBlocked):
        await ingestor.ingest(IMAGE_URL, "1")
    assert len(harness.requests) == 1  # the second hop was never sent
    assert storage.objects == {}


async def test_redirect_to_another_allow_listed_host_is_refused_without_opt_in() -> None:
    def redirect(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(302, headers={"location": "https://other.example.org/a.png"})

    ingestor, harness, _ = make_ingestor(redirect)
    with pytest.raises(PolicyDeniedError):
        await ingestor.ingest(IMAGE_URL, "1")
    assert len(harness.requests) == 1


async def test_same_host_redirects_are_followed_at_most_three_times() -> None:
    def hops(request: httpx2.Request) -> httpx2.Response:
        step = int(request.url.path.removeprefix("/h") or 0)
        if step < 3:
            return httpx2.Response(302, headers={"location": f"/h{step + 1}"})
        return image_response(png())

    ingestor, harness, _ = make_ingestor(hops)
    await ingestor.ingest(f"https://{HOST}/h", "1")
    assert len(harness.requests) == 4

    def forever(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(302, headers={"location": "/again"})

    looping, looping_harness, _ = make_ingestor(forever)
    with pytest.raises(InvalidRequest, match="redirect"):
        await looping.ingest(IMAGE_URL, "1")
    assert len(looping_harness.requests) == 4  # first request plus three followed hops


async def test_gatekeeper_denial_sends_zero_requests_and_stores_nothing() -> None:
    policy = RecordingPolicy(Decision.deny("provider_disabled"))
    ingestor, harness, storage = make_ingestor(serve_png, policy=policy)
    with pytest.raises(PolicyDeniedError) as caught:
        await ingestor.ingest(IMAGE_URL, "1")
    assert caught.value.reason == "provider_disabled"
    assert policy.checks == [("image_ingest", "fetch", 1)]
    assert harness.requests == []
    assert storage.objects == {}


async def test_the_request_is_a_plain_get_without_credentials() -> None:
    ingestor, harness, _ = make_ingestor(serve_png)
    await ingestor.ingest(IMAGE_URL, "1")
    request = harness.requests[0]
    assert request.method == "GET"
    assert "authorization" not in request.headers
    assert "cookie" not in request.headers
