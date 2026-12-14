"""Deterministic unit tests for SSH client abstraction and Paramiko implementation."""

from __future__ import annotations

import itertools
import logging
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import paramiko
import pytest

from netops_ai.config import SshSettings
from netops_ai.network import (
    ALLOWED_DIAGNOSTIC_COMMANDS,
    DevicePlatform,
    DeviceTarget,
    DiagnosticCommand,
    ParamikoSshClient,
    SshConnectionConfig,
    SshCredentials,
    SshStatus,
    run_device_diagnostic,
)


def _make_device() -> DeviceTarget:
    return DeviceTarget(
        device_id="local-linux-1",
        host="127.0.0.1",
        port=2222,
        platform=DevicePlatform.LINUX,
        username="netops",
        credential_ref="LOCAL_LINUX",
    )


def _make_settings(
    known_hosts: Path,
    *,
    max_output_bytes: int = 64,
    command_timeout: float = 8.0,
) -> SshSettings:
    return SshSettings(
        known_hosts_path=known_hosts,
        connect_timeout=5.0,
        auth_timeout=6.0,
        banner_timeout=7.0,
        command_timeout=command_timeout,
        max_output_bytes=max_output_bytes,
    )


def _make_credentials(username: str = "netops") -> SshCredentials:
    return SshCredentials(
        username=username,
        password="secret-password",
        key_filename="/keys/id_ed25519",
        passphrase="secret-passphrase",
    )


def _make_channel(
    stdout_chunks: list[bytes] | None = None,
    stderr_chunks: list[bytes] | None = None,
    *,
    exit_status: int | None = 0,
) -> MagicMock:
    out_q = list(stdout_chunks or [])
    err_q = list(stderr_chunks or [])
    channel = MagicMock(spec=paramiko.Channel)
    channel.closed = False

    def recv_ready() -> bool:
        return bool(out_q)

    def recv(_n: int) -> bytes:
        return out_q.pop(0) if out_q else b""

    def recv_stderr_ready() -> bool:
        return bool(err_q)

    def recv_stderr(_n: int) -> bytes:
        return err_q.pop(0) if err_q else b""

    def exit_status_ready() -> bool:
        if exit_status is None:
            return False
        return not out_q and not err_q

    type(channel).eof_received = property(lambda _self: not out_q and not err_q)
    channel.recv_ready.side_effect = recv_ready
    channel.recv.side_effect = recv
    channel.recv_stderr_ready.side_effect = recv_stderr_ready
    channel.recv_stderr.side_effect = recv_stderr
    channel.exit_status_ready.side_effect = exit_status_ready
    channel.recv_exit_status.return_value = -1 if exit_status is None else exit_status
    return channel


def _make_client_with_channel(channel: MagicMock) -> MagicMock:
    mock_client = MagicMock(spec=paramiko.SSHClient)
    mock_transport = MagicMock()
    mock_transport.open_session.return_value = channel
    mock_client.get_transport.return_value = mock_transport
    return mock_client


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (DiagnosticCommand.SYSTEM_INFO, "cat /etc/sonic/sonic_version.yml"),
        (DiagnosticCommand.INTERFACES, "ip -br link show"),
        (DiagnosticCommand.INTERFACE_ADDRESSES, "ip -br address show"),
        (DiagnosticCommand.ROUTING_TABLE, "ip -4 route show"),
        (DiagnosticCommand.UPTIME, "uptime"),
    ],
)
def test_sonic_mocked_diagnostics(
    tmp_path: Path, command: DiagnosticCommand, expected: str
) -> None:
    """Check exact SSH requests and output limits without a switch."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.touch()
    channel = _make_channel([b"mocked data"])
    client = _make_client_with_channel(channel)
    result = run_device_diagnostic(
        replace(_make_device(), platform=DevicePlatform.SONIC, port=2225),
        command,
        _make_settings(known_hosts, max_output_bytes=6),
        SshCredentials(username="netops", key_filename="test-key"),
        client_factory=lambda: client,
    )
    channel.exec_command.assert_called_once_with(expected)
    assert isinstance(client.set_missing_host_key_policy.call_args.args[0], paramiko.RejectPolicy)
    client.load_host_keys.assert_called_once_with(str(known_hosts))
    assert client.connect.call_args.kwargs["key_filename"] == "test-key"
    assert result.status is SshStatus.SUCCESS
    assert result.truncated and result.stdout == "mocked"
    channel.close.assert_called_once()
    client.close.assert_called_once()


def test_reject_raw_sonic_command_and_unsupported_platform_command(tmp_path: Path) -> None:
    known_hosts = tmp_path / "known_hosts"
    known_hosts.touch()
    client = _make_client_with_channel(_make_channel())
    config = SshConnectionConfig("127.0.0.1", 2225, known_hosts)
    with ParamikoSshClient(config, _make_credentials(), client_factory=lambda: client) as ssh:
        with pytest.raises(ValueError, match="predefined"):
            ssh.run_diagnostic(DevicePlatform.SONIC, "arbitrary")  # type: ignore[arg-type]
        for platform in (DevicePlatform.LINUX, DevicePlatform.CISCO_IOS):
            with pytest.raises(ValueError, match="Unsupported"):
                ssh.run_diagnostic(platform, DiagnosticCommand.INTERFACE_ADDRESSES)
        client.get_transport.assert_not_called()


def test_run_device_diagnostic_success_and_security_controls(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify strict host-key policy, timeouts, cleanup, and non-logging of secrets/output."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("127.0.0.1 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA\n", encoding="utf-8")

    channel = _make_channel([b"Linux router 6.8\n"], [], exit_status=0)
    mock_client = _make_client_with_channel(channel)

    caplog.set_level(logging.INFO, logger="netops_ai.network.ssh")

    result = run_device_diagnostic(
        _make_device(),
        DiagnosticCommand.SYSTEM_INFO,
        _make_settings(known_hosts),
        _make_credentials(),
        client_factory=lambda: mock_client,
    )

    assert isinstance(
        mock_client.set_missing_host_key_policy.call_args.args[0],
        paramiko.RejectPolicy,
    )
    mock_client.load_host_keys.assert_called_once_with(str(known_hosts))
    mock_client.connect.assert_called_once_with(
        hostname="127.0.0.1",
        port=2222,
        username="netops",
        password="secret-password",
        key_filename="/keys/id_ed25519",
        passphrase="secret-passphrase",
        timeout=5.0,
        auth_timeout=6.0,
        banner_timeout=7.0,
        look_for_keys=False,
        allow_agent=False,
    )
    channel.exec_command.assert_called_once_with(
        ALLOWED_DIAGNOSTIC_COMMANDS[DevicePlatform.LINUX][DiagnosticCommand.SYSTEM_INFO],
    )
    channel.close.assert_called_once()
    mock_client.close.assert_called_once()

    assert result.status is SshStatus.SUCCESS
    assert result.exit_status == 0
    assert result.stdout == "Linux router 6.8\n"
    assert result.truncated is False
    assert result.error is None

    log_text = caplog.text
    assert "secret-password" not in log_text
    assert "secret-passphrase" not in log_text
    assert "Linux router 6.8" not in log_text


def test_run_device_diagnostic_large_concurrent_stdout_and_stderr_truncates_without_deadlock(
    tmp_path: Path,
) -> None:
    """Verify both stdout and stderr are drained fairly and bounded without deadlock."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    stdout_chunks = [b"OUT-" * 200, b"MORE-" * 200]
    stderr_chunks = [b"ERR-" * 200, b"WARN-" * 200]
    channel = _make_channel(stdout_chunks, stderr_chunks, exit_status=0)
    mock_client = _make_client_with_channel(channel)

    result = run_device_diagnostic(
        _make_device(),
        DiagnosticCommand.SYSTEM_INFO,
        _make_settings(known_hosts, max_output_bytes=32),
        _make_credentials(),
        client_factory=lambda: mock_client,
    )

    assert result.status is SshStatus.SUCCESS
    assert result.truncated is True
    assert len(result.stdout.encode("utf-8")) == 32
    assert len(result.stderr.encode("utf-8")) == 32
    # Both queues were completely drained before exit status was read
    assert channel.recv.call_count == 2
    assert channel.recv_stderr.call_count == 2
    channel.close.assert_called_once()


def test_run_device_diagnostic_continuous_output_hits_deadline(tmp_path: Path) -> None:
    """Verify a command continuously producing output times out at absolute deadline."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    channel = MagicMock(spec=paramiko.Channel)
    channel.closed = False
    channel.recv_ready.return_value = True
    channel.recv.return_value = b"stream-data\n"
    channel.recv_stderr_ready.return_value = False
    channel.exit_status_ready.return_value = False
    mock_client = _make_client_with_channel(channel)

    with patch(
        "netops_ai.network.ssh_client.time.monotonic",
        side_effect=itertools.chain([0.0, 0.5, 1.0, 2.0, 3.0], itertools.repeat(10.0)),
    ):
        result = run_device_diagnostic(
            _make_device(),
            DiagnosticCommand.UPTIME,
            _make_settings(known_hosts, command_timeout=8.0),
            _make_credentials(),
            client_factory=lambda: mock_client,
        )

    assert result.status is SshStatus.TIMEOUT
    channel.close.assert_called_once()
    mock_client.close.assert_called_once()


def test_run_device_diagnostic_genuinely_blocked_exec_command_times_out_and_cleans_up(
    tmp_path: Path,
) -> None:
    """Verify a genuinely blocking exec_command() hits deadline, unblocks, and cleans up."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    unblock_event = threading.Event()
    exec_started = threading.Event()
    exec_exited = threading.Event()

    channel = MagicMock(spec=paramiko.Channel)
    channel.closed = False

    def blocking_exec(_cmd: str) -> None:
        exec_started.set()
        unblock_event.wait(timeout=5.0)
        exec_exited.set()

    def close_channel() -> None:
        channel.closed = True
        unblock_event.set()

    channel.exec_command.side_effect = blocking_exec
    channel.close.side_effect = close_channel
    mock_client = _make_client_with_channel(channel)

    result = run_device_diagnostic(
        _make_device(),
        DiagnosticCommand.UPTIME,
        _make_settings(known_hosts, command_timeout=0.05),
        _make_credentials(),
        client_factory=lambda: mock_client,
    )

    assert exec_started.is_set()
    assert exec_exited.wait(timeout=1.0)
    assert result.status is SshStatus.TIMEOUT
    channel.close.assert_called()
    mock_client.close.assert_called()


def test_run_device_diagnostic_deadline_expired_immediately_after_worker_start(
    tmp_path: Path,
) -> None:
    """Verify immediate deadline expiration after worker.start() still runs cleanup."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    unblock_event = threading.Event()
    channel = MagicMock(spec=paramiko.Channel)
    channel.closed = False
    channel.exec_command.side_effect = lambda _cmd: unblock_event.wait(timeout=5.0)

    def close_channel() -> None:
        channel.closed = True
        unblock_event.set()

    channel.close.side_effect = close_channel
    mock_client = _make_client_with_channel(channel)

    with patch(
        "netops_ai.network.ssh_client.time.monotonic",
        side_effect=itertools.chain([0.0, 1.0, 2.0, 3.0], itertools.repeat(10.0)),
    ):
        result = run_device_diagnostic(
            _make_device(),
            DiagnosticCommand.UPTIME,
            _make_settings(known_hosts, command_timeout=8.0),
            _make_credentials(),
            client_factory=lambda: mock_client,
        )

    assert result.status is SshStatus.TIMEOUT
    channel.close.assert_called()
    mock_client.close.assert_called()


def test_run_device_diagnostic_exit_status_arrives_before_remaining_output(
    tmp_path: Path,
) -> None:
    """Verify draining continues after exit_status_ready() until EOF and all data arrives."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    channel = MagicMock(spec=paramiko.Channel)
    channel.closed = False
    # Poll 1: exit_status_ready=True, eof_received=False, no data yet
    # Poll 2: exit_status_ready=True, late stdout & stderr arrive
    # Poll 3: exit_status_ready=True, eof_received=True, buffers empty -> done
    out_chunks = [b"", b"late-stdout\n"]
    err_chunks = [b"", b"late-stderr\n"]
    eof_states = [False, False, True]

    channel.recv_ready.side_effect = lambda: bool(out_chunks and out_chunks[0])
    channel.recv.side_effect = lambda _n: out_chunks.pop(0) if out_chunks else b""
    channel.recv_stderr_ready.side_effect = lambda: bool(err_chunks and err_chunks[0])
    channel.recv_stderr.side_effect = lambda _n: err_chunks.pop(0) if err_chunks else b""
    channel.exit_status_ready.return_value = True
    channel.recv_exit_status.return_value = 0

    def advance_eof(_self: object) -> bool:
        if len(out_chunks) == 2 and not out_chunks[0]:
            out_chunks.pop(0)
            err_chunks.pop(0)
        return eof_states.pop(0) if len(eof_states) > 1 else eof_states[0]

    type(channel).eof_received = property(advance_eof)
    mock_client = _make_client_with_channel(channel)

    result = run_device_diagnostic(
        _make_device(),
        DiagnosticCommand.SYSTEM_INFO,
        _make_settings(known_hosts, command_timeout=2.0),
        _make_credentials(),
        client_factory=lambda: mock_client,
    )

    assert result.status is SshStatus.SUCCESS
    assert result.stdout == "late-stdout\n"
    assert result.stderr == "late-stderr\n"
    channel.close.assert_called_once()


def test_run_device_diagnostic_missing_exit_status_returns_command_failed(
    tmp_path: Path,
) -> None:
    """Verify channel closing without exit status never reports SUCCESS."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    channel = _make_channel([b"partial output"], [], exit_status=None)
    channel.closed = True
    mock_client = _make_client_with_channel(channel)

    result = run_device_diagnostic(
        _make_device(),
        DiagnosticCommand.UPTIME,
        _make_settings(known_hosts),
        _make_credentials(),
        client_factory=lambda: mock_client,
    )

    assert result.status is SshStatus.COMMAND_FAILED
    assert result.exit_status is None
    channel.recv_exit_status.assert_not_called()
    channel.close.assert_called_once()


def test_run_device_diagnostic_stalled_exec_command_ack_times_out(tmp_path: Path) -> None:
    """Verify stalled exec_command acknowledgement returns TIMEOUT and cleans up."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    channel = _make_channel()
    channel.exec_command.side_effect = TimeoutError("exec acknowledgement timed out")
    mock_client = _make_client_with_channel(channel)

    result = run_device_diagnostic(
        _make_device(),
        DiagnosticCommand.UPTIME,
        _make_settings(known_hosts),
        _make_credentials(),
        client_factory=lambda: mock_client,
    )

    assert result.status is SshStatus.TIMEOUT
    channel.close.assert_called_once()
    mock_client.close.assert_called_once()


def test_run_device_diagnostic_auth_failure(tmp_path: Path) -> None:
    """Verify AuthenticationException maps to AUTH_ERROR and closes client."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    mock_client = MagicMock(spec=paramiko.SSHClient)
    mock_client.connect.side_effect = paramiko.AuthenticationException("Authentication failed.")

    result = run_device_diagnostic(
        _make_device(),
        DiagnosticCommand.UPTIME,
        _make_settings(known_hosts),
        _make_credentials(),
        client_factory=lambda: mock_client,
    )

    assert result.status is SshStatus.AUTH_ERROR
    assert result.exit_status is None
    assert result.error is not None
    assert "secret-password" not in result.error
    assert "secret-passphrase" not in result.error
    assert mock_client.close.call_count >= 1


def test_run_device_diagnostic_unknown_and_mismatched_host_keys(tmp_path: Path) -> None:
    """Verify unknown and mismatched host keys map to HOST_KEY_ERROR."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    unknown_exc = paramiko.SSHException("Server '127.0.0.1' not found in known_hosts")
    mismatch_exc = paramiko.BadHostKeyException(
        "127.0.0.1",
        paramiko.PKey(),
        paramiko.PKey(),
    )

    for exc in (unknown_exc, mismatch_exc):
        mock_client = MagicMock(spec=paramiko.SSHClient)
        mock_client.connect.side_effect = exc

        result = run_device_diagnostic(
            _make_device(),
            DiagnosticCommand.UPTIME,
            _make_settings(known_hosts),
            _make_credentials(),
            client_factory=lambda client=mock_client: client,
        )
        assert result.status is SshStatus.HOST_KEY_ERROR
        assert mock_client.close.call_count >= 1


def test_run_device_diagnostic_missing_known_hosts_file(tmp_path: Path) -> None:
    """Verify missing known_hosts file fails closed with HOST_KEY_ERROR."""
    missing_kh = tmp_path / "does_not_exist"
    mock_client = MagicMock(spec=paramiko.SSHClient)

    result = run_device_diagnostic(
        _make_device(),
        DiagnosticCommand.UPTIME,
        _make_settings(missing_kh),
        _make_credentials(),
        client_factory=lambda: mock_client,
    )

    assert result.status is SshStatus.HOST_KEY_ERROR
    mock_client.connect.assert_not_called()


def test_run_device_diagnostic_connection_timeout(tmp_path: Path) -> None:
    """Verify connect timeout maps to TIMEOUT and closes client."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    connect_timeout_client = MagicMock(spec=paramiko.SSHClient)
    connect_timeout_client.connect.side_effect = TimeoutError("timed out")

    res_conn = run_device_diagnostic(
        _make_device(),
        DiagnosticCommand.UPTIME,
        _make_settings(known_hosts),
        _make_credentials(),
        client_factory=lambda: connect_timeout_client,
    )
    assert res_conn.status is SshStatus.TIMEOUT
    assert connect_timeout_client.close.call_count >= 1


def test_run_device_diagnostic_nonzero_exit_status_never_success(tmp_path: Path) -> None:
    """Verify nonzero remote exit code yields COMMAND_FAILED, never SUCCESS."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    channel = _make_channel([], [b"command not found\n"], exit_status=127)
    mock_client = _make_client_with_channel(channel)

    result = run_device_diagnostic(
        _make_device(),
        DiagnosticCommand.INTERFACES,
        _make_settings(known_hosts),
        _make_credentials(),
        client_factory=lambda: mock_client,
    )

    assert result.status is SshStatus.COMMAND_FAILED
    assert result.exit_status == 127
    assert result.stderr == "command not found\n"
    assert result.error is not None
    channel.close.assert_called_once()


def test_run_device_diagnostic_connection_error(tmp_path: Path) -> None:
    """Verify OSError during connect maps to CONNECTION_ERROR."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    mock_client = MagicMock(spec=paramiko.SSHClient)
    mock_client.connect.side_effect = OSError("Connection refused")

    result = run_device_diagnostic(
        _make_device(),
        DiagnosticCommand.UPTIME,
        _make_settings(known_hosts),
        _make_credentials(),
        client_factory=lambda: mock_client,
    )

    assert result.status is SshStatus.CONNECTION_ERROR
    assert mock_client.close.call_count >= 1


def test_run_device_diagnostic_rejects_mismatched_credential_username(tmp_path: Path) -> None:
    """Verify credentials.username must match device.username before connecting."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")
    mock_client = MagicMock(spec=paramiko.SSHClient)

    with pytest.raises(ValueError, match="does not match") as exc_info:
        run_device_diagnostic(
            _make_device(),
            DiagnosticCommand.UPTIME,
            _make_settings(known_hosts),
            _make_credentials(username="wrong-user"),
            client_factory=lambda: mock_client,
        )

    assert "secret-password" not in str(exc_info.value)
    assert "secret-passphrase" not in str(exc_info.value)
    mock_client.connect.assert_not_called()


def test_paramiko_ssh_client_context_manager_and_disconnected_guard(tmp_path: Path) -> None:
    """Verify ParamikoSshClient context manager lifecycle and disconnected guard."""
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("placeholder\n", encoding="utf-8")

    config = SshConnectionConfig(host="127.0.0.1", port=22, known_hosts_path=known_hosts)
    channel = _make_channel([b"up 1 day\n"], [], exit_status=0)
    mock_client = _make_client_with_channel(channel)

    ssh = ParamikoSshClient(config, _make_credentials(), client_factory=lambda: mock_client)
    with pytest.raises(RuntimeError, match="not connected"):
        ssh.run_diagnostic(DevicePlatform.LINUX, DiagnosticCommand.UPTIME)

    with patch.object(ssh, "close", wraps=ssh.close) as spy_close:
        with ssh as connected:
            res = connected.run_diagnostic(DevicePlatform.LINUX, DiagnosticCommand.UPTIME)
            assert res.status is SshStatus.SUCCESS
        spy_close.assert_called_once()
    channel.close.assert_called_once()
    mock_client.close.assert_called_once()


@pytest.mark.parametrize(
    "module_name",
    [
        "netops_ai.config",
        "netops_ai.network",
        "netops_ai.network.ssh_client",
    ],
)
def test_independent_module_imports_have_no_circular_dependencies(module_name: str) -> None:
    """Verify each module can be imported first in a fresh Python process."""
    completed = subprocess.run(
        [sys.executable, "-c", f"import {module_name}"],
        capture_output=True,
        text=True,
        check=False,
        timeout=10.0,
    )
    assert completed.returncode == 0, completed.stderr
