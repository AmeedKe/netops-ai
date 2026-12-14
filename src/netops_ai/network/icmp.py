"""ICMP ping diagnostics using the native operating system ping command."""

from __future__ import annotations

import ipaddress
import math
import os
import re
import subprocess
import sys

from netops_ai.network.models import PingResult, PingStatus

MIN_PING_COUNT = 1
MAX_PING_COUNT = 20
MIN_PING_TIMEOUT = 0.1
MAX_PING_TIMEOUT = 30.0
_DEFAULT_PACKET_INTERVAL_S = 1.0
_SUBPROCESS_DEADLINE_BUFFER_S = 5.0
_LOSS_PERCENT_TOLERANCE = 1.5

_WINDOWS_PACKET_RE = re.compile(
    r"Packets:\s*Sent\s*=\s*(\d+),\s*Received\s*=\s*(\d+),\s*Lost\s*=\s*(\d+)"
    r"\s*\((\d+(?:\.\d+)?)%\s*loss\)",
    re.IGNORECASE,
)
_WINDOWS_RTT_RE = re.compile(
    r"Minimum\s*=\s*(\d+(?:\.\d+)?)\s*ms,\s*Maximum\s*=\s*(\d+(?:\.\d+)?)\s*ms,"
    r"\s*Average\s*=\s*(\d+(?:\.\d+)?)\s*ms",
    re.IGNORECASE,
)
_WINDOWS_REPLY_OR_ERROR_LINE_RE = re.compile(
    r"^\s*(?:Reply from\s+\S+:|Request timed out\.?)",
    re.IGNORECASE | re.MULTILINE,
)

_LINUX_PACKET_RE = re.compile(
    r"(\d+)\s+packets transmitted,\s*(\d+)\s+received,(?:[^,]*,)*\s*"
    r"(\d+(?:\.\d+)?)%\s+packet loss",
    re.IGNORECASE,
)
_LINUX_RTT_RE = re.compile(
    r"(?:rtt|round-trip)\s+min/avg/max(?:/mdev)?\s*=\s*"
    r"(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)(?:/\d+(?:\.\d+)?)?\s*ms",
    re.IGNORECASE,
)


def _validate_ipv4(host: str) -> str:
    """Validate that host is an IPv4 literal and return its canonical form."""
    if not isinstance(host, str):
        raise ValueError("host must be a valid IPv4 address string")
    stripped = host.strip()
    try:
        return str(ipaddress.IPv4Address(stripped))
    except ipaddress.AddressValueError as exc:
        raise ValueError(f"host must be a valid IPv4 literal: {host!r}") from exc


def _validate_count(count: int) -> int:
    """Validate packet count within allowed bounds."""
    if (
        isinstance(count, bool)
        or not isinstance(count, int)
        or not (MIN_PING_COUNT <= count <= MAX_PING_COUNT)
    ):
        raise ValueError(
            f"count must be an integer between {MIN_PING_COUNT} and {MAX_PING_COUNT}"
        )
    return count


def _validate_timeout(timeout: float) -> float:
    """Validate per-packet timeout in seconds within allowed bounds."""
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or not (MIN_PING_TIMEOUT <= timeout <= MAX_PING_TIMEOUT)
    ):
        raise ValueError(
            f"timeout must be a finite number between {MIN_PING_TIMEOUT} and {MAX_PING_TIMEOUT}"
        )
    return float(timeout)


def _classify_packet_counts(sent: int, received: int) -> PingStatus:
    """Determine PingStatus from validated packet counters."""
    if sent <= 0 or received < 0 or received > sent:
        return PingStatus.PARSE_ERROR
    if received == 0:
        return PingStatus.NO_REPLY
    if received < sent:
        return PingStatus.PARTIAL_LOSS
    return PingStatus.SUCCESS


def _is_loss_consistent(sent: int, lost: int, parsed_loss: float) -> bool:
    """Verify parsed loss percentage is within [0, 100] and matches packet counts."""
    if sent <= 0 or lost < 0 or lost > sent:
        return False
    if not (0.0 <= parsed_loss <= 100.0):
        return False
    expected_loss = (lost / sent) * 100.0
    return abs(parsed_loss - expected_loss) <= _LOSS_PERCENT_TOLERANCE


def _validate_rtts(
    min_rtt: float,
    avg_rtt: float,
    max_rtt: float,
) -> bool:
    """Verify RTT metrics are finite, non-negative, and ordered min <= avg <= max."""
    if not all(math.isfinite(v) and v >= 0.0 for v in (min_rtt, avg_rtt, max_rtt)):
        return False
    return min_rtt <= avg_rtt <= max_rtt


def _windows_echo_reply_pattern(host: str) -> re.Pattern[str]:
    """Build a regex matching successful Windows Echo Reply lines from host."""
    return re.compile(
        rf"^\s*Reply from {re.escape(host)}:\s+bytes=\d+\s+"
        r"time[=<]\d+(?:\.\d+)?ms\s+TTL=\d+\b",
        re.IGNORECASE | re.MULTILINE,
    )


def _parse_windows_ping(
    host: str,
    stdout: str,
    stderr: str,
    returncode: int,
) -> PingResult:
    """Parse Windows ping output, counting only confirmed Echo Replies from target."""
    packet_match = _WINDOWS_PACKET_RE.search(stdout)
    if packet_match is None:
        if returncode != 0 and stderr.strip() and not stdout.strip():
            return PingResult(host=host, status=PingStatus.COMMAND_ERROR, error=stderr.strip())
        detail = stderr.strip() or "Unable to parse ping packet statistics from output"
        return PingResult(host=host, status=PingStatus.PARSE_ERROR, error=detail)

    sent = int(packet_match.group(1))
    raw_received = int(packet_match.group(2))
    lost = int(packet_match.group(3))
    parsed_loss = float(packet_match.group(4))

    if raw_received + lost != sent or not _is_loss_consistent(sent, lost, parsed_loss):
        return PingResult(
            host=host,
            status=PingStatus.PARSE_ERROR,
            error="Inconsistent Windows packet counters or loss percentage",
        )

    confirmed_replies = len(_windows_echo_reply_pattern(host).findall(stdout))
    if confirmed_replies > sent:
        return PingResult(
            host=host,
            status=PingStatus.PARSE_ERROR,
            error=f"Confirmed Echo Replies ({confirmed_replies}) exceed sent ({sent})",
        )

    # If Windows reports Received > 0 but no Echo Replies matched, require
    # recognizable reply/error lines so truncated/localized output is not misclassified.
    if raw_received > 0 and confirmed_replies == 0:
        if _WINDOWS_REPLY_OR_ERROR_LINE_RE.search(stdout) is None:
            return PingResult(
                host=host,
                status=PingStatus.PARSE_ERROR,
                error="Received packets reported without recognizable reply or ICMP error lines",
            )

    status = _classify_packet_counts(sent, confirmed_replies)
    effective_loss = round(((sent - confirmed_replies) / sent) * 100.0, 2)

    min_rtt: float | None = None
    avg_rtt: float | None = None
    max_rtt: float | None = None

    if confirmed_replies > 0:
        rtt_match = _WINDOWS_RTT_RE.search(stdout)
        if rtt_match is not None:
            min_rtt = float(rtt_match.group(1))
            max_rtt = float(rtt_match.group(2))
            avg_rtt = float(rtt_match.group(3))
            if not _validate_rtts(min_rtt, avg_rtt, max_rtt):
                return PingResult(
                    host=host,
                    status=PingStatus.PARSE_ERROR,
                    error="Inconsistent RTT metrics (expected 0 <= min <= avg <= max)",
                )

    return PingResult(
        host=host,
        status=status,
        packets_sent=sent,
        packets_received=confirmed_replies,
        packet_loss_percent=effective_loss,
        min_rtt_ms=min_rtt,
        avg_rtt_ms=avg_rtt,
        max_rtt_ms=max_rtt,
        error=None if status is PingStatus.SUCCESS else (stderr.strip() or None),
    )


def _parse_linux_ping(
    host: str,
    stdout: str,
    stderr: str,
    returncode: int,
) -> PingResult:
    """Parse Linux C-locale ping output and validate loss and RTT consistency."""
    packet_match = _LINUX_PACKET_RE.search(stdout)
    if packet_match is None:
        if returncode != 0 and stderr.strip() and not stdout.strip():
            return PingResult(host=host, status=PingStatus.COMMAND_ERROR, error=stderr.strip())
        detail = stderr.strip() or "Unable to parse ping packet statistics from output"
        return PingResult(host=host, status=PingStatus.PARSE_ERROR, error=detail)

    sent = int(packet_match.group(1))
    received = int(packet_match.group(2))
    loss_percent = float(packet_match.group(3))
    status = _classify_packet_counts(sent, received)

    if status is PingStatus.PARSE_ERROR or not _is_loss_consistent(
        sent, sent - received, loss_percent
    ):
        return PingResult(
            host=host,
            status=PingStatus.PARSE_ERROR,
            error="Inconsistent Linux packet counters or loss percentage",
        )

    min_rtt: float | None = None
    avg_rtt: float | None = None
    max_rtt: float | None = None

    if received > 0:
        rtt_match = _LINUX_RTT_RE.search(stdout)
        if rtt_match is not None:
            min_rtt = float(rtt_match.group(1))
            avg_rtt = float(rtt_match.group(2))
            max_rtt = float(rtt_match.group(3))
            if not _validate_rtts(min_rtt, avg_rtt, max_rtt):
                return PingResult(
                    host=host,
                    status=PingStatus.PARSE_ERROR,
                    error="Inconsistent RTT metrics (expected 0 <= min <= avg <= max)",
                )

    return PingResult(
        host=host,
        status=status,
        packets_sent=sent,
        packets_received=received,
        packet_loss_percent=loss_percent,
        min_rtt_ms=min_rtt,
        avg_rtt_ms=avg_rtt,
        max_rtt_ms=max_rtt,
        error=None if status is PingStatus.SUCCESS else (stderr.strip() or None),
    )


def _build_ping_command(
    host: str,
    count: int,
    timeout: float,
    platform_name: str,
) -> tuple[list[str], dict[str, str] | None, str, float]:
    """Build OS-specific ping args, env, platform key, and effective timeout (s)."""
    if platform_name.startswith("win"):
        timeout_ms = max(1, round(timeout * 1000))
        effective_timeout_s = timeout_ms / 1000.0
        cmd = ["ping", "-n", str(count), "-w", str(timeout_ms), host]
        return cmd, None, "windows", effective_timeout_s

    if platform_name.startswith("linux"):
        timeout_sec = max(1, math.ceil(timeout))
        effective_timeout_s = float(timeout_sec)
        env = {**os.environ, "LC_ALL": "C", "LANG": "C"}
        cmd = ["ping", "-c", str(count), "-W", str(timeout_sec), host]
        return cmd, env, "linux", effective_timeout_s

    raise OSError(f"Unsupported platform for ICMP ping: {platform_name}")


def _compute_subprocess_deadline(count: int, effective_timeout_s: float) -> float:
    """Compute a safe subprocess deadline accounting for intervals and OS timeout."""
    interval_bound = (count - 1) * _DEFAULT_PACKET_INTERVAL_S + effective_timeout_s
    timeout_bound = count * effective_timeout_s
    return max(timeout_bound, interval_bound) + _SUBPROCESS_DEADLINE_BUFFER_S


def check_ping(host: str, count: int = 4, timeout: float = 2.0) -> PingResult:
    """Run an ICMP ping diagnostic against an IPv4 literal via OS ping.

    Notes:
        - A failed ICMP check (``NO_REPLY`` or ``TIMEOUT``) does not
          necessarily mean the host is offline; firewalls, ACLs, or rate limits
          commonly drop ICMP Echo Requests.
        - On Linux, ``LC_ALL=C`` and ``LANG=C`` are set for deterministic
          output. On Windows, ``ping.exe`` output follows the OS display
          language, so localized non-English output may yield ``PARSE_ERROR``.
    """
    validated_host = _validate_ipv4(host)
    validated_count = _validate_count(count)
    validated_timeout = _validate_timeout(timeout)

    try:
        cmd, env, os_key, effective_timeout_s = _build_ping_command(
            validated_host,
            validated_count,
            validated_timeout,
            sys.platform,
        )
    except OSError as exc:
        return PingResult(
            host=validated_host,
            status=PingStatus.COMMAND_ERROR,
            error=str(exc),
        )

    deadline = _compute_subprocess_deadline(validated_count, effective_timeout_s)

    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=deadline,
            check=False,
            shell=False,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        return PingResult(
            host=validated_host,
            status=PingStatus.TIMEOUT,
            error=str(exc),
        )
    except OSError as exc:
        return PingResult(
            host=validated_host,
            status=PingStatus.COMMAND_ERROR,
            error=str(exc),
        )

    if os_key == "windows":
        return _parse_windows_ping(
            validated_host,
            completed.stdout,
            completed.stderr,
            completed.returncode,
        )

    return _parse_linux_ping(
        validated_host,
        completed.stdout,
        completed.stderr,
        completed.returncode,
    )
