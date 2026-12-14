"""Typed SSH client abstraction and Paramiko implementation for read-only diagnostics."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

import paramiko

from netops_ai.network.inventory import DeviceTarget
from netops_ai.network.ssh_models import (
    DevicePlatform,
    DiagnosticCommand,
    SshCommandResult,
    SshConnectionConfig,
    SshCredentials,
    SshStatus,
)

if TYPE_CHECKING:
    from netops_ai.config import SshSettings

logger = logging.getLogger("netops_ai.network.ssh")

_CHANNEL_READ_CHUNK_SIZE = 4096
_CHANNEL_POLL_INTERVAL_S = 0.01

ALLOWED_DIAGNOSTIC_COMMANDS: dict[DevicePlatform, dict[DiagnosticCommand, str]] = {
    DevicePlatform.LINUX: {
        DiagnosticCommand.SYSTEM_INFO: "uname -a",
        DiagnosticCommand.INTERFACES: "ip -br addr",
        DiagnosticCommand.ROUTING_TABLE: "ip route",
        DiagnosticCommand.UPTIME: "uptime",
    },
    DevicePlatform.CISCO_IOS: {
        DiagnosticCommand.SYSTEM_INFO: "show version",
        DiagnosticCommand.INTERFACES: "show ip interface brief",
        DiagnosticCommand.ROUTING_TABLE: "show ip route",
        DiagnosticCommand.UPTIME: "show version | include uptime",
    },
    DevicePlatform.SONIC: {
        DiagnosticCommand.SYSTEM_INFO: "cat /etc/sonic/sonic_version.yml",
        DiagnosticCommand.INTERFACES: "ip -br link show",
        DiagnosticCommand.INTERFACE_ADDRESSES: "ip -br address show",
        DiagnosticCommand.ROUTING_TABLE: "ip -4 route show",
        DiagnosticCommand.UPTIME: "uptime",
    },
}


class SshClient(Protocol):
    """Protocol defining a safe, read-only SSH diagnostic client."""

    def connect(self) -> None:
        """Establish and verify the SSH connection."""
        ...

    def run_diagnostic(
        self,
        platform: DevicePlatform,
        command: DiagnosticCommand,
    ) -> SshCommandResult:
        """Execute an allowed read-only diagnostic command."""
        ...

    def close(self) -> None:
        """Close the SSH connection and release resources."""
        ...

    def __enter__(self) -> SshClient: ...

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None: ...


class _BoundedBuffer:
    """Stores up to max_bytes of channel output while tracking truncation."""

    def __init__(self, max_bytes: int) -> None:
        self._max_bytes = max_bytes
        self._chunks: list[bytes] = []
        self._size = 0
        self.truncated = False

    def append(self, chunk: bytes) -> None:
        if not chunk:
            return
        if self._size < self._max_bytes:
            take = min(len(chunk), self._max_bytes - self._size)
            self._chunks.append(chunk[:take])
            self._size += take
            if len(chunk) > take:
                self.truncated = True
        else:
            self.truncated = True

    def decode(self) -> str:
        return b"".join(self._chunks).decode("utf-8", errors="replace")


def _elapsed_ms(start_monotonic: float) -> float:
    """Return elapsed milliseconds since start_monotonic."""
    return (time.monotonic() - start_monotonic) * 1000.0


def _remaining_seconds(deadline: float, message: str) -> float:
    """Return positive remaining seconds before deadline or raise TimeoutError."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError(message)
    return remaining


def _is_host_key_exception(exc: paramiko.SSHException) -> bool:
    """Return True if a Paramiko SSHException represents a host-key verification failure."""
    if isinstance(exc, paramiko.BadHostKeyException):
        return True
    message = str(exc).lower()
    return "known_hosts" in message or "host key" in message


def _exec_command_with_deadline(
    channel: paramiko.Channel,
    command: str,
    deadline: float,
    on_timeout: Callable[[], None],
) -> None:
    """Run channel.exec_command() with an absolute deadline.

    Paramiko's Channel.exec_command() calls Event.wait() without a timeout, so
    channel.settimeout() does not bound the server's exec-request acknowledgement.
    Running it on a helper thread and closing the channel/transport on deadline
    expiration attempts to unblock Event.wait() and reap the worker thread.
    """
    done = threading.Event()
    errors: list[BaseException] = []

    def _target() -> None:
        try:
            channel.exec_command(command)
        except BaseException as exc:  # noqa: BLE001 - propagated to caller
            errors.append(exc)
        finally:
            done.set()

    worker = threading.Thread(target=_target, name="netops-ssh-exec", daemon=True)
    worker.start()

    remaining = max(0.0, deadline - time.monotonic())
    if not done.wait(timeout=remaining):
        on_timeout()
        worker.join(timeout=0.5)
        if worker.is_alive():
            logger.warning("SSH exec helper thread remained alive after join timeout")
        raise TimeoutError("Command execution deadline exceeded")

    worker.join(timeout=0.5)
    if errors:
        raise errors[0]


def _drain_channel_with_deadline(
    channel: paramiko.Channel,
    max_output_bytes: int,
    deadline: float,
) -> tuple[str, str, bool, int | None]:
    """Fairly drain stdout/stderr until channel EOF/closure and exit status or deadline."""
    stdout_buf = _BoundedBuffer(max_output_bytes)
    stderr_buf = _BoundedBuffer(max_output_bytes)

    while True:
        remaining = _remaining_seconds(deadline, "Command execution deadline exceeded")
        did_work = False

        if channel.recv_ready():
            chunk = channel.recv(_CHANNEL_READ_CHUNK_SIZE)
            if chunk:
                stdout_buf.append(chunk)
                did_work = True

        if channel.recv_stderr_ready():
            chunk = channel.recv_stderr(_CHANNEL_READ_CHUNK_SIZE)
            if chunk:
                stderr_buf.append(chunk)
                did_work = True

        streams_finished = bool(channel.eof_received or channel.closed)
        status_settled = bool(channel.exit_status_ready() or channel.closed)
        if streams_finished and status_settled:
            if not channel.recv_ready() and not channel.recv_stderr_ready():
                break

        if not did_work:
            time.sleep(min(_CHANNEL_POLL_INTERVAL_S, remaining))

    exit_status: int | None = None
    if channel.exit_status_ready():
        raw_status = channel.recv_exit_status()
        if raw_status >= 0:
            exit_status = raw_status

    return (
        stdout_buf.decode(),
        stderr_buf.decode(),
        stdout_buf.truncated or stderr_buf.truncated,
        exit_status,
    )


class ParamikoSshClient:
    """Paramiko-backed SSH client enforcing strict host-key verification and deadlines.

    Limitations:
        - Closing a channel on deadline expiration stops local reading, but does
          not guarantee termination of the remote process.
        - Cisco IOS exec-channel compatibility has not yet been verified against
          a live Cisco IOS device.
    """

    def __init__(
        self,
        config: SshConnectionConfig,
        credentials: SshCredentials,
        *,
        client_factory: Callable[[], paramiko.SSHClient] | None = None,
    ) -> None:
        self._config = config
        self._credentials = credentials
        self._client_factory = client_factory or paramiko.SSHClient
        self._client: paramiko.SSHClient | None = None

    def connect(self) -> None:
        """Connect to the target host using known_hosts and RejectPolicy."""
        if not self._config.known_hosts_path.is_file():
            raise paramiko.SSHException(
                f"known_hosts file not found: {self._config.known_hosts_path}"
            )

        client = self._client_factory()
        try:
            client.set_missing_host_key_policy(paramiko.RejectPolicy())
            client.load_host_keys(str(self._config.known_hosts_path))
            client.connect(
                hostname=self._config.host,
                port=self._config.port,
                username=self._credentials.username,
                password=self._credentials.password,
                key_filename=self._credentials.key_filename,
                passphrase=self._credentials.passphrase,
                timeout=self._config.connect_timeout,
                auth_timeout=self._config.auth_timeout,
                banner_timeout=self._config.banner_timeout,
                look_for_keys=False,
                allow_agent=False,
            )
        except Exception:
            client.close()
            raise

        self._client = client

    def run_diagnostic(
        self,
        platform: DevicePlatform,
        command: DiagnosticCommand,
    ) -> SshCommandResult:
        """Execute a predefined read-only diagnostic command within an absolute deadline."""
        if self._client is None:
            raise RuntimeError("SSH client is not connected")

        if not isinstance(command, DiagnosticCommand):
            raise ValueError("Expected a predefined diagnostic command")
        cmd_str = ALLOWED_DIAGNOSTIC_COMMANDS[platform].get(command)
        if cmd_str is None:
            raise ValueError(f"Unsupported diagnostic {command.value} for {platform.value}")
        start = time.monotonic()
        deadline = start + self._config.command_timeout
        channel: paramiko.Channel | None = None

        try:
            transport = self._client.get_transport()
            if transport is None:
                raise paramiko.SSHException("SSH transport is not available")

            remaining = _remaining_seconds(deadline, "Command execution deadline exceeded")
            channel = transport.open_session(timeout=remaining)
            channel.settimeout(_remaining_seconds(deadline, "Command execution deadline exceeded"))

            def _abort_on_timeout() -> None:
                if channel is not None:
                    channel.close()
                self.close()

            _exec_command_with_deadline(channel, cmd_str, deadline, _abort_on_timeout)

            out_text, err_text, truncated, exit_status = _drain_channel_with_deadline(
                channel,
                self._config.max_output_bytes,
                deadline,
            )
        except TimeoutError as exc:
            self.close()
            return SshCommandResult(
                host=self._config.host,
                port=self._config.port,
                command_name=command.value,
                status=SshStatus.TIMEOUT,
                duration_ms=_elapsed_ms(start),
                error=str(exc) or f"Command timed out after {self._config.command_timeout}s",
            )
        except (paramiko.SSHException, OSError) as exc:
            return SshCommandResult(
                host=self._config.host,
                port=self._config.port,
                command_name=command.value,
                status=SshStatus.COMMAND_FAILED,
                duration_ms=_elapsed_ms(start),
                error=str(exc),
            )
        finally:
            if channel is not None:
                channel.close()

        if exit_status is None:
            return SshCommandResult(
                host=self._config.host,
                port=self._config.port,
                command_name=command.value,
                status=SshStatus.COMMAND_FAILED,
                exit_status=None,
                stdout=out_text,
                stderr=err_text,
                truncated=truncated,
                duration_ms=_elapsed_ms(start),
                error="Remote command ended without reporting an exit status",
            )

        status = SshStatus.SUCCESS if exit_status == 0 else SshStatus.COMMAND_FAILED
        error = None if exit_status == 0 else f"Remote command exited with status {exit_status}"

        return SshCommandResult(
            host=self._config.host,
            port=self._config.port,
            command_name=command.value,
            status=status,
            exit_status=exit_status,
            stdout=out_text,
            stderr=err_text,
            truncated=truncated,
            duration_ms=_elapsed_ms(start),
            error=error,
        )

    def close(self) -> None:
        """Close the underlying Paramiko client if open."""
        if self._client is not None:
            try:
                self._client.close()
            finally:
                self._client = None

    def __enter__(self) -> ParamikoSshClient:
        self.connect()
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()


def run_device_diagnostic(
    device: DeviceTarget,
    command: DiagnosticCommand,
    settings: SshSettings,
    credentials: SshCredentials,
    *,
    client_factory: Callable[[], paramiko.SSHClient] | None = None,
) -> SshCommandResult:
    """Connect to an authorized inventory device, run one diagnostic, and clean up."""
    if credentials.username != device.username:
        raise ValueError(
            f"Credential username {credentials.username!r} does not match "
            f"inventory device username {device.username!r}"
        )

    config = SshConnectionConfig(
        host=device.host,
        port=device.port,
        known_hosts_path=settings.known_hosts_path,
        connect_timeout=settings.connect_timeout,
        auth_timeout=settings.auth_timeout,
        banner_timeout=settings.banner_timeout,
        command_timeout=settings.command_timeout,
        max_output_bytes=settings.max_output_bytes,
    )
    client = ParamikoSshClient(config, credentials, client_factory=client_factory)
    start = time.monotonic()

    try:
        client.connect()
        result = client.run_diagnostic(device.platform, command)
    except paramiko.AuthenticationException as exc:
        result = SshCommandResult(
            host=device.host,
            port=device.port,
            command_name=command.value,
            status=SshStatus.AUTH_ERROR,
            duration_ms=_elapsed_ms(start),
            error=str(exc),
        )
    except TimeoutError as exc:
        result = SshCommandResult(
            host=device.host,
            port=device.port,
            command_name=command.value,
            status=SshStatus.TIMEOUT,
            duration_ms=_elapsed_ms(start),
            error=str(exc) or "SSH connection timed out",
        )
    except paramiko.SSHException as exc:
        status = (
            SshStatus.HOST_KEY_ERROR
            if _is_host_key_exception(exc)
            else SshStatus.CONNECTION_ERROR
        )
        result = SshCommandResult(
            host=device.host,
            port=device.port,
            command_name=command.value,
            status=status,
            duration_ms=_elapsed_ms(start),
            error=str(exc),
        )
    except OSError as exc:
        result = SshCommandResult(
            host=device.host,
            port=device.port,
            command_name=command.value,
            status=SshStatus.CONNECTION_ERROR,
            duration_ms=_elapsed_ms(start),
            error=str(exc),
        )
    finally:
        client.close()

    logger.info(
        "SSH diagnostic device=%s host=%s:%s command=%s status=%s duration_ms=%.2f",
        device.device_id,
        device.host,
        device.port,
        command.value,
        result.status.value,
        result.duration_ms,
    )
    return result
