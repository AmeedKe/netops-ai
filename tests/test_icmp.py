"""Deterministic unit tests for ICMP ping diagnostics."""

from __future__ import annotations

import subprocess
from typing import Any
from unittest.mock import patch

import pytest

from netops_ai.network import PingResult, PingStatus, check_ping

_WINDOWS_SUCCESS_OUTPUT = """\
Pinging 127.0.0.1 with 32 bytes of data:
Reply from 127.0.0.1: bytes=32 time<1ms TTL=128
Reply from 127.0.0.1: bytes=32 time=2ms TTL=128

Ping statistics for 127.0.0.1:
    Packets: Sent = 2, Received = 2, Lost = 0 (0% loss),
Approximate round trip times in milli-seconds:
    Minimum = 1ms, Maximum = 3ms, Average = 2ms
"""

_WINDOWS_PARTIAL_OUTPUT = """\
Pinging 192.0.2.1 with 32 bytes of data:
Reply from 192.0.2.1: bytes=32 time=10ms TTL=64
Request timed out.
Reply from 192.0.2.1: bytes=32 time=30ms TTL=64
Request timed out.

Ping statistics for 192.0.2.1:
    Packets: Sent = 4, Received = 2, Lost = 2 (50% loss),
Approximate round trip times in milli-seconds:
    Minimum = 10ms, Maximum = 30ms, Average = 20ms
"""

_WINDOWS_NO_REPLY_OUTPUT = """\
Pinging 192.0.2.1 with 32 bytes of data:
Request timed out.
Request timed out.
Request timed out.
Request timed out.

Ping statistics for 192.0.2.1:
    Packets: Sent = 4, Received = 0, Lost = 4 (100% loss),
"""

_WINDOWS_DEST_UNREACHABLE_OUTPUT = """\
Pinging 192.0.2.1 with 32 bytes of data:
Reply from 10.0.0.1: Destination host unreachable.
Reply from 10.0.0.1: Destination host unreachable.
Reply from 10.0.0.1: Destination host unreachable.
Reply from 10.0.0.1: Destination host unreachable.

Ping statistics for 192.0.2.1:
    Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),
"""

_WINDOWS_TTL_EXPIRED_OUTPUT = """\
Pinging 192.0.2.1 with 32 bytes of data:
Reply from 10.0.0.1: TTL expired in transit.
Reply from 10.0.0.1: TTL expired in transit.
Reply from 10.0.0.1: TTL expired in transit.
Reply from 10.0.0.1: TTL expired in transit.

Ping statistics for 192.0.2.1:
    Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),
"""

_WINDOWS_MIXED_REPLIES_AND_ERRORS_OUTPUT = """\
Pinging 192.0.2.1 with 32 bytes of data:
Reply from 192.0.2.1: bytes=32 time=2ms TTL=64
Reply from 10.0.0.1: Destination host unreachable.
Reply from 192.0.2.1: bytes=32 time=4ms TTL=64
Reply from 10.0.0.1: Destination host unreachable.

Ping statistics for 192.0.2.1:
    Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),
Approximate round trip times in milli-seconds:
    Minimum = 2ms, Maximum = 4ms, Average = 3ms
"""

_LINUX_SUCCESS_OUTPUT = """\
PING 127.0.0.1 (127.0.0.1) 56(84) bytes of data.
64 bytes from 127.0.0.1: icmp_seq=1 ttl=64 time=0.042 ms

--- 127.0.0.1 ping statistics ---
4 packets transmitted, 4 received, 0% packet loss, time 3005ms
rtt min/avg/max/mdev = 0.042/0.055/0.071/0.012 ms
"""

_LINUX_PARTIAL_OUTPUT = """\
--- 192.0.2.1 ping statistics ---
4 packets transmitted, 1 received, 75% packet loss, time 3002ms
rtt min/avg/max/mdev = 12.500/12.500/12.500/0.000 ms
"""

_LINUX_NO_REPLY_OUTPUT = """\
--- 192.0.2.1 ping statistics ---
4 packets transmitted, 0 received, 100% packet loss, time 3055ms
"""


def test_check_ping_windows_success_and_command_args() -> None:
    """Verify Windows ping argument construction and successful output parsing."""
    completed = subprocess.CompletedProcess(
        args=["ping"],
        returncode=0,
        stdout=_WINDOWS_SUCCESS_OUTPUT,
        stderr="",
    )

    with (
        patch("netops_ai.network.icmp.sys.platform", "win32"),
        patch("netops_ai.network.icmp.subprocess.run", return_value=completed) as mock_run,
    ):
        result = check_ping(" 127.0.0.1 ", count=2, timeout=1.5)

    mock_run.assert_called_once()
    call_args, call_kwargs = mock_run.call_args
    assert call_args[0] == ["ping", "-n", "2", "-w", "1500", "127.0.0.1"]
    assert call_kwargs["shell"] is False
    assert call_kwargs["timeout"] == pytest.approx(8.0)
    assert result == PingResult(
        host="127.0.0.1",
        status=PingStatus.SUCCESS,
        packets_sent=2,
        packets_received=2,
        packet_loss_percent=0.0,
        min_rtt_ms=1.0,
        avg_rtt_ms=2.0,
        max_rtt_ms=3.0,
        error=None,
    )


def test_check_ping_linux_success_and_c_locale() -> None:
    """Verify Linux ping uses C locale env and parses RTT min/avg/max."""
    completed = subprocess.CompletedProcess(
        args=["ping"],
        returncode=0,
        stdout=_LINUX_SUCCESS_OUTPUT,
        stderr="",
    )

    with (
        patch("netops_ai.network.icmp.sys.platform", "linux"),
        patch("netops_ai.network.icmp.subprocess.run", return_value=completed) as mock_run,
    ):
        result = check_ping("127.0.0.1", count=4, timeout=1.2)

    call_args, call_kwargs = mock_run.call_args
    assert call_args[0] == ["ping", "-c", "4", "-W", "2", "127.0.0.1"]
    assert call_kwargs["shell"] is False
    assert call_kwargs["env"]["LC_ALL"] == "C"
    assert call_kwargs["env"]["LANG"] == "C"
    assert result == PingResult(
        host="127.0.0.1",
        status=PingStatus.SUCCESS,
        packets_sent=4,
        packets_received=4,
        packet_loss_percent=0.0,
        min_rtt_ms=0.042,
        avg_rtt_ms=0.055,
        max_rtt_ms=0.071,
        error=None,
    )


@pytest.mark.parametrize(
    ("platform_name", "stdout", "returncode", "expected_status", "expected_rtts"),
    [
        ("win32", _WINDOWS_PARTIAL_OUTPUT, 1, PingStatus.PARTIAL_LOSS, (10.0, 20.0, 30.0)),
        ("win32", _WINDOWS_NO_REPLY_OUTPUT, 0, PingStatus.NO_REPLY, (None, None, None)),
        ("linux", _LINUX_PARTIAL_OUTPUT, 1, PingStatus.PARTIAL_LOSS, (12.5, 12.5, 12.5)),
        ("linux", _LINUX_NO_REPLY_OUTPUT, 1, PingStatus.NO_REPLY, (None, None, None)),
    ],
)
def test_check_ping_loss_scenarios(
    platform_name: str,
    stdout: str,
    returncode: int,
    expected_status: PingStatus,
    expected_rtts: tuple[float | None, float | None, float | None],
) -> None:
    """Verify partial/total loss classification ignores exit code when output is parsed."""
    completed = subprocess.CompletedProcess(
        args=["ping"],
        returncode=returncode,
        stdout=stdout,
        stderr="",
    )

    with (
        patch("netops_ai.network.icmp.sys.platform", platform_name),
        patch("netops_ai.network.icmp.subprocess.run", return_value=completed),
    ):
        result = check_ping("192.0.2.1", count=4, timeout=1.0)

    assert result.status is expected_status
    assert result.packets_sent == 4
    assert (result.min_rtt_ms, result.avg_rtt_ms, result.max_rtt_ms) == expected_rtts


@pytest.mark.parametrize(
    "stdout",
    [_WINDOWS_DEST_UNREACHABLE_OUTPUT, _WINDOWS_TTL_EXPIRED_OUTPUT],
)
def test_check_ping_windows_icmp_errors_never_return_success(stdout: str) -> None:
    """Verify Windows Received=4, Lost=0 with ICMP error replies yields NO_REPLY."""
    completed = subprocess.CompletedProcess(
        args=["ping"],
        returncode=0,
        stdout=stdout,
        stderr="",
    )

    with (
        patch("netops_ai.network.icmp.sys.platform", "win32"),
        patch("netops_ai.network.icmp.subprocess.run", return_value=completed),
    ):
        result = check_ping("192.0.2.1", count=4, timeout=1.0)

    assert result.status is PingStatus.NO_REPLY
    assert result.packets_sent == 4
    assert result.packets_received == 0
    assert result.packet_loss_percent == pytest.approx(100.0)
    assert result.min_rtt_ms is None
    assert result.avg_rtt_ms is None
    assert result.max_rtt_ms is None


def test_check_ping_windows_mixed_echo_replies_and_unreachable() -> None:
    """Verify mixed Echo Replies and unreachable errors yield PARTIAL_LOSS."""
    completed = subprocess.CompletedProcess(
        args=["ping"],
        returncode=0,
        stdout=_WINDOWS_MIXED_REPLIES_AND_ERRORS_OUTPUT,
        stderr="",
    )

    with (
        patch("netops_ai.network.icmp.sys.platform", "win32"),
        patch("netops_ai.network.icmp.subprocess.run", return_value=completed),
    ):
        result = check_ping("192.0.2.1", count=4, timeout=1.0)

    assert result.status is PingStatus.PARTIAL_LOSS
    assert result.packets_sent == 4
    assert result.packets_received == 2
    assert result.packet_loss_percent == pytest.approx(50.0)
    assert (result.min_rtt_ms, result.avg_rtt_ms, result.max_rtt_ms) == (2.0, 3.0, 4.0)


def test_check_ping_windows_received_without_reply_lines_returns_parse_error() -> None:
    """Verify Windows Received > 0 without any reply/error lines yields PARSE_ERROR."""
    truncated = """\
Ping statistics for 192.0.2.1:
    Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),
"""
    completed = subprocess.CompletedProcess(
        args=["ping"],
        returncode=0,
        stdout=truncated,
        stderr="",
    )

    with (
        patch("netops_ai.network.icmp.sys.platform", "win32"),
        patch("netops_ai.network.icmp.subprocess.run", return_value=completed),
    ):
        result = check_ping("192.0.2.1", count=4, timeout=1.0)

    assert result.status is PingStatus.PARSE_ERROR
    assert result.packets_received is None


@pytest.mark.parametrize(
    ("platform_name", "stdout"),
    [
        (
            "win32",
            "Reply from 192.0.2.1: bytes=32 time=2ms TTL=64\n"
            "Packets: Sent = 1, Received = 1, Lost = 0 (50% loss),\n",
        ),
        (
            "win32",
            "Reply from 192.0.2.1: bytes=32 time=5ms TTL=64\n"
            "Packets: Sent = 1, Received = 1, Lost = 0 (0% loss),\n"
            "Minimum = 10ms, Maximum = 5ms, Average = 7ms\n",
        ),
        (
            "linux",
            "4 packets transmitted, 4 received, 50% packet loss, time 10ms\n",
        ),
        (
            "linux",
            "4 packets transmitted, 4 received, 0% packet loss, time 10ms\n"
            "rtt min/avg/max/mdev = 10.0/5.0/2.0/0.0 ms\n",
        ),
    ],
)
def test_check_ping_inconsistent_loss_or_rtts_return_parse_error(
    platform_name: str,
    stdout: str,
) -> None:
    """Verify inconsistent packet loss or RTT ordering yields PARSE_ERROR."""
    completed = subprocess.CompletedProcess(
        args=["ping"],
        returncode=0,
        stdout=stdout,
        stderr="",
    )

    with (
        patch("netops_ai.network.icmp.sys.platform", platform_name),
        patch("netops_ai.network.icmp.subprocess.run", return_value=completed),
    ):
        result = check_ping("192.0.2.1", count=4, timeout=1.0)

    assert result.status is PingStatus.PARSE_ERROR
    assert result.min_rtt_ms is None


@pytest.mark.parametrize(
    ("platform_name", "expected_min_deadline"),
    [
        ("win32", 24.2),
        ("linux", 25.0),
    ],
)
def test_check_ping_deadline_accounts_for_intervals_and_os_timeout_rounding(
    platform_name: str,
    expected_min_deadline: float,
) -> None:
    """Verify high packet count with low timeout does not compute a premature deadline."""
    completed = subprocess.CompletedProcess(
        args=["ping"],
        returncode=0,
        stdout=_LINUX_SUCCESS_OUTPUT if platform_name == "linux" else _WINDOWS_SUCCESS_OUTPUT,
        stderr="",
    )

    with (
        patch("netops_ai.network.icmp.sys.platform", platform_name),
        patch("netops_ai.network.icmp.subprocess.run", return_value=completed) as mock_run,
    ):
        check_ping("127.0.0.1", count=20, timeout=0.2)

    deadline = mock_run.call_args.kwargs["timeout"]
    assert deadline == pytest.approx(expected_min_deadline)


def test_check_ping_subprocess_timeout() -> None:
    """Verify subprocess.TimeoutExpired maps to TIMEOUT with no fabricated metrics."""
    exc = subprocess.TimeoutExpired(cmd=["ping"], timeout=7.0)

    with (
        patch("netops_ai.network.icmp.sys.platform", "linux"),
        patch("netops_ai.network.icmp.subprocess.run", side_effect=exc),
    ):
        result = check_ping("192.0.2.1", count=1, timeout=2.0)

    assert result.status is PingStatus.TIMEOUT
    assert result.packets_sent is None
    assert result.packets_received is None
    assert result.min_rtt_ms is None
    assert result.error is not None and "timed out" in result.error.lower()


def test_check_ping_missing_executable() -> None:
    """Verify missing ping binary maps to COMMAND_ERROR."""
    with (
        patch("netops_ai.network.icmp.sys.platform", "linux"),
        patch(
            "netops_ai.network.icmp.subprocess.run",
            side_effect=FileNotFoundError("ping not found"),
        ),
    ):
        result = check_ping("127.0.0.1")

    assert result.status is PingStatus.COMMAND_ERROR
    assert result.packets_sent is None
    assert result.error is not None and "ping not found" in result.error


def test_check_ping_command_error_on_nonzero_stderr() -> None:
    """Verify non-zero exit with stderr and no stdout maps to COMMAND_ERROR."""
    completed = subprocess.CompletedProcess(
        args=["ping"],
        returncode=2,
        stdout="",
        stderr="ping: socket: Operation not permitted",
    )

    with (
        patch("netops_ai.network.icmp.sys.platform", "linux"),
        patch("netops_ai.network.icmp.subprocess.run", return_value=completed),
    ):
        result = check_ping("127.0.0.1")

    assert result.status is PingStatus.COMMAND_ERROR
    assert result.error == "ping: socket: Operation not permitted"


def test_check_ping_unsupported_platform() -> None:
    """Verify unsupported platforms return COMMAND_ERROR without executing subprocess."""
    with (
        patch("netops_ai.network.icmp.sys.platform", "darwin"),
        patch("netops_ai.network.icmp.subprocess.run") as mock_run,
    ):
        result = check_ping("127.0.0.1")

    mock_run.assert_not_called()
    assert result.status is PingStatus.COMMAND_ERROR
    assert result.error is not None and "Unsupported platform" in result.error


@pytest.mark.parametrize("platform_name", ["win32", "linux"])
def test_check_ping_malformed_or_localized_output_returns_parse_error(platform_name: str) -> None:
    """Verify unparseable or localized output returns PARSE_ERROR without fabricating metrics."""
    completed = subprocess.CompletedProcess(
        args=["ping"],
        returncode=0,
        stdout="Unexpected localized ping output",
        stderr="",
    )

    with (
        patch("netops_ai.network.icmp.sys.platform", platform_name),
        patch("netops_ai.network.icmp.subprocess.run", return_value=completed),
    ):
        result = check_ping("127.0.0.1")

    assert result.status is PingStatus.PARSE_ERROR
    assert result.packets_sent is None
    assert result.packets_received is None
    assert result.min_rtt_ms is None
    assert result.error is not None


@pytest.mark.parametrize(
    ("host", "count", "timeout"),
    [
        ("", 4, 2.0),
        ("localhost", 4, 2.0),
        ("::1", 4, 2.0),
        ("999.999.999.999", 4, 2.0),
        (12345, 4, 2.0),
        ("127.0.0.1", 0, 2.0),
        ("127.0.0.1", 21, 2.0),
        ("127.0.0.1", True, 2.0),
        ("127.0.0.1", "4", 2.0),
        ("127.0.0.1", 4, 0.05),
        ("127.0.0.1", 4, 31.0),
        ("127.0.0.1", 4, float("nan")),
        ("127.0.0.1", 4, float("inf")),
        ("127.0.0.1", 4, True),
    ],
)
def test_check_ping_invalid_inputs_raise_value_error(
    host: Any,
    count: Any,
    timeout: Any,
) -> None:
    """Verify invalid IPv4 host, count, or timeout raise ValueError before subprocess."""
    with patch("netops_ai.network.icmp.subprocess.run") as mock_run:
        with pytest.raises(ValueError):
            check_ping(host, count=count, timeout=timeout)
    mock_run.assert_not_called()
