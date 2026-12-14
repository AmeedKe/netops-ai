"""Unit and loopback integration tests for network connectivity checks."""

from __future__ import annotations

import socket
from typing import Any
from unittest.mock import Mock, patch

import pytest

from netops_ai.network import (
    ConnectionStatus,
    DnsResolutionResult,
    TcpCheckResult,
    check_tcp,
    resolve_dns,
)


def test_check_tcp_success_closes_socket_and_measures_time() -> None:
    """Verify successful check_tcp returns SUCCESS, closes socket, and computes elapsed ms."""
    mock_sock = Mock()

    with (
        patch("netops_ai.network.connectivity.socket.create_connection", return_value=mock_sock)
        as mock_create,
        patch(
            "netops_ai.network.connectivity.time.perf_counter",
            side_effect=[10.0, 10.025],
        ),
    ):
        result = check_tcp(" 127.0.0.1 ", 22, timeout=3.0)

    mock_create.assert_called_once_with(("127.0.0.1", 22), timeout=3.0)
    mock_sock.close.assert_called_once()
    assert result == TcpCheckResult(
        host="127.0.0.1",
        port=22,
        status=ConnectionStatus.SUCCESS,
        connection_time_ms=pytest.approx(25.0),
        error=None,
    )


@pytest.mark.parametrize(
    ("exc", "expected_status"),
    [
        (ConnectionRefusedError("Connection refused"), ConnectionStatus.CONNECTION_REFUSED),
        (TimeoutError("timed out"), ConnectionStatus.TIMEOUT),
        (socket.gaierror(-2, "Name or service not known"), ConnectionStatus.DNS_ERROR),
        (OSError(101, "Network is unreachable"), ConnectionStatus.NETWORK_ERROR),
    ],
)
def test_check_tcp_exception_mapping(exc: OSError, expected_status: ConnectionStatus) -> None:
    """Verify socket exceptions map to the expected ConnectionStatus values."""
    with (
        patch("netops_ai.network.connectivity.socket.create_connection", side_effect=exc),
        patch(
            "netops_ai.network.connectivity.time.perf_counter",
            side_effect=[1.0, 1.01],
        ),
    ):
        result = check_tcp("router.lab.local", 443, timeout=2.0)

    assert result.host == "router.lab.local"
    assert result.port == 443
    assert result.status is expected_status
    assert result.connection_time_ms == pytest.approx(10.0)
    assert result.error is not None and result.error != ""


@pytest.mark.parametrize(
    ("host", "port", "timeout"),
    [
        ("", 80, 1.0),
        ("   ", 80, 1.0),
        ("bad host", 80, 1.0),
        ("127.0.0.1", 0, 1.0),
        ("127.0.0.1", -1, 1.0),
        ("127.0.0.1", 65536, 1.0),
        ("127.0.0.1", True, 1.0),
        ("127.0.0.1", "80", 1.0),
        ("127.0.0.1", 80, 0),
        ("127.0.0.1", 80, -0.5),
        ("127.0.0.1", 80, float("nan")),
        ("127.0.0.1", 80, float("inf")),
        ("127.0.0.1", 80, float("-inf")),
        ("127.0.0.1", 80, True),
    ],
)
def test_check_tcp_invalid_inputs_raise_value_error(
    host: Any,
    port: Any,
    timeout: Any,
) -> None:
    """Verify invalid host, port, or timeout values raise ValueError before network I/O."""
    with patch("netops_ai.network.connectivity.socket.create_connection") as mock_create:
        with pytest.raises(ValueError):
            check_tcp(host, port, timeout=timeout)
    mock_create.assert_not_called()


def test_resolve_dns_deduplicates_ipv4_and_ipv6() -> None:
    """Verify resolve_dns returns unique IPv4 and IPv6 addresses in discovery order."""
    fake_addrinfo = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.10", 0)),
        (socket.AF_INET, socket.SOCK_DGRAM, 17, "", ("192.0.2.10", 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.20", 0)),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::1", 0, 0, 0)),
        (socket.AF_INET6, socket.SOCK_DGRAM, 17, "", ("2001:db8::1", 0, 0, 0)),
    ]

    with patch("netops_ai.network.connectivity.socket.getaddrinfo", return_value=fake_addrinfo):
        result = resolve_dns(" core-sw1.lab.local ")

    assert result == DnsResolutionResult(
        host="core-sw1.lab.local",
        ipv4_addresses=("192.0.2.10", "192.0.2.20"),
        ipv6_addresses=("2001:db8::1",),
        status=ConnectionStatus.SUCCESS,
        error=None,
    )


@pytest.mark.parametrize(
    ("exc", "expected_status"),
    [
        (socket.gaierror(-2, "Name or service not known"), ConnectionStatus.DNS_ERROR),
        (OSError(101, "Network is unreachable"), ConnectionStatus.NETWORK_ERROR),
    ],
)
def test_resolve_dns_error_handling(exc: OSError, expected_status: ConnectionStatus) -> None:
    """Verify resolve_dns captures DNS and OS errors in a structured DnsResolutionResult."""
    with patch("netops_ai.network.connectivity.socket.getaddrinfo", side_effect=exc):
        result = resolve_dns("nonexistent.lab.local")

    assert result.host == "nonexistent.lab.local"
    assert result.ipv4_addresses == ()
    assert result.ipv6_addresses == ()
    assert result.status is expected_status
    assert result.error is not None and result.error != ""


@pytest.mark.parametrize("bad_host", ["", "   ", "invalid host"])
def test_resolve_dns_invalid_host_raises_value_error(bad_host: str) -> None:
    """Verify resolve_dns rejects empty or whitespace-containing hosts."""
    with patch("netops_ai.network.connectivity.socket.getaddrinfo") as mock_getaddrinfo:
        with pytest.raises(ValueError):
            resolve_dns(bad_host)
    mock_getaddrinfo.assert_not_called()


def test_check_tcp_loopback_integration() -> None:
    """Integration test against an ephemeral local TCP listening socket on loopback."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]

        result = check_tcp("127.0.0.1", port, timeout=2.0)

    assert result.host == "127.0.0.1"
    assert result.port == port
    assert result.status is ConnectionStatus.SUCCESS
    assert result.connection_time_ms >= 0.0
    assert result.error is None
