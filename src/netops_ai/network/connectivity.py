"""TCP connectivity and DNS resolution checks using the Python standard library."""

from __future__ import annotations

import contextlib
import math
import socket
import time

from netops_ai.network.models import (
    ConnectionStatus,
    DnsResolutionResult,
    TcpCheckResult,
)


def _validate_host(host: str) -> str:
    """Validate and normalize a hostname or IP address string."""
    if not isinstance(host, str):
        raise ValueError("host must be a non-empty string")
    stripped = host.strip()
    if not stripped or any(ch.isspace() for ch in stripped):
        raise ValueError("host must be a non-empty string without whitespace")
    return stripped


def _validate_port(port: int) -> int:
    """Validate that port is an integer in the valid TCP range 1-65535."""
    if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
        raise ValueError("port must be an integer between 1 and 65535")
    return port


def _validate_timeout(timeout: float) -> float:
    """Validate that timeout is a positive, finite number in seconds."""
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError("timeout must be a positive finite number")
    return float(timeout)


def _elapsed_ms(start_time: float) -> float:
    """Return elapsed milliseconds since start_time using perf_counter."""
    return (time.perf_counter() - start_time) * 1000.0


def check_tcp(host: str, port: int, timeout: float = 5.0) -> TcpCheckResult:
    """Attempt a TCP connection to (host, port) and return a structured result.

    Note:
        - When ``host`` is a hostname rather than an IP literal,
          ``socket.create_connection()`` performs name resolution before the TCP
          handshake, so ``connection_time_ms`` may include resolution time and is
          not equivalent to ICMP ping latency.
        - The ``timeout`` argument to ``socket.create_connection()`` is not a
          guaranteed total operation deadline; name resolution and multiple
          resolved addresses may increase the overall duration.
        - When multiple resolved addresses are attempted, the reported error may
          represent only the last failed connection attempt.
    """
    validated_host = _validate_host(host)
    validated_port = _validate_port(port)
    validated_timeout = _validate_timeout(timeout)

    start = time.perf_counter()
    try:
        with contextlib.closing(
            socket.create_connection(
                (validated_host, validated_port),
                timeout=validated_timeout,
            )
        ):
            return TcpCheckResult(
                host=validated_host,
                port=validated_port,
                status=ConnectionStatus.SUCCESS,
                connection_time_ms=_elapsed_ms(start),
            )
    except ConnectionRefusedError as exc:
        status = ConnectionStatus.CONNECTION_REFUSED
        error_msg = str(exc)
    except TimeoutError as exc:
        status = ConnectionStatus.TIMEOUT
        error_msg = str(exc) or f"Connection timed out after {validated_timeout}s"
    except socket.gaierror as exc:
        status = ConnectionStatus.DNS_ERROR
        error_msg = str(exc)
    except OSError as exc:
        status = ConnectionStatus.NETWORK_ERROR
        error_msg = str(exc)

    return TcpCheckResult(
        host=validated_host,
        port=validated_port,
        status=status,
        connection_time_ms=_elapsed_ms(start),
        error=error_msg,
    )


def resolve_dns(host: str) -> DnsResolutionResult:
    """Resolve a host into unique IPv4 and IPv6 addresses via getaddrinfo().

    Note:
        ``socket.getaddrinfo()`` uses the operating system's name resolution
        mechanism, which may include DNS, local hosts files, and caching.
    """
    validated_host = _validate_host(host)

    try:
        addr_info = socket.getaddrinfo(validated_host, None)
    except socket.gaierror as exc:
        return DnsResolutionResult(
            host=validated_host,
            ipv4_addresses=(),
            ipv6_addresses=(),
            status=ConnectionStatus.DNS_ERROR,
            error=str(exc),
        )
    except OSError as exc:
        return DnsResolutionResult(
            host=validated_host,
            ipv4_addresses=(),
            ipv6_addresses=(),
            status=ConnectionStatus.NETWORK_ERROR,
            error=str(exc),
        )

    ipv4: dict[str, None] = {}
    ipv6: dict[str, None] = {}
    for family, _, _, _, sockaddr in addr_info:
        ip = str(sockaddr[0])
        if family == socket.AF_INET:
            ipv4[ip] = None
        elif family == socket.AF_INET6:
            ipv6[ip] = None

    return DnsResolutionResult(
        host=validated_host,
        ipv4_addresses=tuple(ipv4),
        ipv6_addresses=tuple(ipv6),
        status=ConnectionStatus.SUCCESS,
    )
