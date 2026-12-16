"""The suite-wide outbound socket block (NFR-TST-002, AC-049)."""

from __future__ import annotations

import socket

import pytest

from tests.no_network import OutboundNetworkBlocked


def test_outbound_tcp_connect_fails() -> None:
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock,
        pytest.raises(OutboundNetworkBlocked),
    ):
        sock.connect(("93.184.216.34", 443))


def test_outbound_ipv6_connect_ex_fails() -> None:
    with (
        socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as sock,
        pytest.raises(OutboundNetworkBlocked),
    ):
        sock.connect_ex(("2606:2800:220:1:248:1893:25c8:1946", 443))


def test_create_connection_to_a_public_name_fails_at_dns() -> None:
    with pytest.raises(OutboundNetworkBlocked, match="DNS lookup"):
        socket.create_connection(("example.com", 443), timeout=1)


def test_loopback_is_blocked_without_the_marker() -> None:
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock,
        pytest.raises(OutboundNetworkBlocked),
    ):
        sock.connect(("127.0.0.1", 9))


@pytest.mark.loopback
def test_loopback_is_allowed_with_the_marker() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(1)
        assert sock.connect_ex(("127.0.0.1", 9)) != 0  # allowed through the guard; nothing listens


def test_unix_sockets_are_not_blocked() -> None:
    a, b = socket.socketpair()
    a.close()
    b.close()
