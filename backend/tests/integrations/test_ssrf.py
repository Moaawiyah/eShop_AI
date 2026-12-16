"""SSRF guard matrix (NFR-SEC-017)."""

from __future__ import annotations

import ipaddress

import pytest

from app.integrations.errors import SsrfBlocked
from app.integrations.http.ssrf import SsrfGuard, is_blocked_address
from tests.integrations.support import HOST, PUBLIC_IP, fixed_resolver

BLOCKED = [
    "10.0.0.1", "10.255.255.255", "172.16.0.1", "172.31.255.254", "192.168.1.1", "127.0.0.1",
    "127.1.2.3", "0.0.0.0",  # noqa: S104 "169.254.169.254", "169.254.1.1", "100.64.0.1", "100.127.255.255",
    "224.0.0.1", "239.255.255.250", "255.255.255.255", "240.0.0.1", "198.18.0.1", "192.0.0.1",
    "::1", "::", "fe80::1", "fd00::1", "fd00:ec2::254", "fc00::1", "ff02::1", "64:ff9b::a00:1",
    "2002:c000:204::1", "2001::1", "::ffff:10.0.0.1", "::ffff:127.0.0.1", "::ffff:169.254.169.254",
]  # fmt: skip
ALLOWED = ["93.184.216.34", "8.8.8.8", "1.1.1.1", "2606:2800:220:1:248:1893:25c8:1946"]

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("address", BLOCKED)
def test_blocked_addresses(address: str) -> None:
    assert is_blocked_address(ipaddress.ip_address(address))


@pytest.mark.parametrize("address", ALLOWED)
def test_public_addresses_are_allowed(address: str) -> None:
    assert not is_blocked_address(ipaddress.ip_address(address))


def guard(**kwargs: object) -> SsrfGuard:
    return SsrfGuard([HOST, "10.0.0.5", "localhost"], resolver=fixed_resolver(), **kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        (f"http://{HOST}/x", "scheme_not_allowed"),
        (f"ftp://{HOST}/x", "scheme_not_allowed"),
        ("file:///etc/passwd", "scheme_not_allowed"),
        ("https://evil.example.net/x", "host_not_allowed"),
        (f"https://sub.{HOST}/x", "host_not_allowed"),
        (f"https://{HOST}.evil.net/x", "host_not_allowed"),
        (f"https://user:pw@{HOST}/x", "userinfo"),
        (f"https://{HOST}@evil.net/x", "userinfo"),
        (f"https://{HOST}:8443/x", "port_not_allowed"),
        (f"https://{HOST}:notaport/x", "malformed_url"),
        ("https:///x", "host_not_allowed"),
    ],
)
def test_url_rules(url: str, reason: str) -> None:
    with pytest.raises(SsrfBlocked) as caught:
        guard().check_url(url)
    assert caught.value.reason == reason


def test_allowed_url_and_case_and_trailing_dot() -> None:
    assert guard().check_url(f"https://{HOST.upper()}./x") == (HOST, 443)


def test_empty_allow_list_denies_everything() -> None:
    with pytest.raises(SsrfBlocked):
        SsrfGuard([]).check_url(f"https://{HOST}/x")


@pytest.mark.parametrize(
    "address",
    ["10.0.0.5", "172.16.5.5", "192.168.0.9", "127.0.0.1", "169.254.169.254", "::1", "fd00::5"],
)
async def test_dns_resolving_to_blocked_address_is_refused(address: str) -> None:
    g = SsrfGuard([HOST], resolver=fixed_resolver({HOST: [address]}))
    with pytest.raises(SsrfBlocked) as caught:
        await g.validate(f"https://{HOST}/x")
    assert caught.value.reason == "blocked_address"


async def test_one_blocked_answer_among_public_ones_refuses_the_host() -> None:
    g = SsrfGuard([HOST], resolver=fixed_resolver({HOST: [PUBLIC_IP, "10.0.0.1"]}))
    with pytest.raises(SsrfBlocked):
        await g.validate(f"https://{HOST}/x")


async def test_ip_literal_on_allow_list_is_still_range_checked() -> None:
    with pytest.raises(SsrfBlocked):
        await guard().validate("https://10.0.0.5/x")


async def test_dns_failure_is_refused() -> None:
    async def failing(host: str, port: int) -> list[str]:
        raise OSError("nxdomain")

    with pytest.raises(SsrfBlocked) as caught:
        await SsrfGuard([HOST], resolver=failing).validate(f"https://{HOST}/x")
    assert caught.value.reason == "dns_failure"


async def test_valid_url_resolves_to_public_address() -> None:
    host, port, addresses = await guard().validate(f"https://{HOST}/x")
    assert (host, port, [str(a) for a in addresses]) == (HOST, 443, [PUBLIC_IP])


async def test_loopback_http_only_with_explicit_test_opt_in() -> None:
    open_guard = SsrfGuard(
        ["localhost"],
        resolver=fixed_resolver({"localhost": ["127.0.0.1"]}),
        allow_loopback_http=True,
        loopback_ports=[8099],
    )
    assert (await open_guard.validate("http://localhost:8099/x"))[1] == 8099
    with pytest.raises(SsrfBlocked):
        await SsrfGuard(
            ["localhost"], resolver=fixed_resolver({"localhost": ["127.0.0.1"]})
        ).validate("https://localhost/x")


@pytest.mark.loopback
async def test_system_resolver_resolves_localhost_without_connecting() -> None:
    from app.integrations.http.ssrf import system_resolver

    assert set(await system_resolver("localhost", 443)) & {"127.0.0.1", "::1"}


@pytest.mark.parametrize("port", [6379, 5432, 8025, 80, 8100])
async def test_loopback_http_is_limited_to_the_explicit_ports(port: int) -> None:
    open_guard = SsrfGuard(["127.0.0.1"], allow_loopback_http=True, loopback_ports=[8099])
    assert (await open_guard.validate("http://127.0.0.1:8099/x"))[1] == 8099
    with pytest.raises(SsrfBlocked) as caught:
        open_guard.check_url(f"http://127.0.0.1:{port}/x")
    assert caught.value.reason == "port_not_allowed"


async def test_loopback_http_without_ports_allows_nothing() -> None:
    open_guard = SsrfGuard(["127.0.0.1"], allow_loopback_http=True)
    with pytest.raises(SsrfBlocked):
        open_guard.check_url("http://127.0.0.1:8099/x")
