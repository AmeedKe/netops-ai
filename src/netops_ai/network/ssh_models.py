"""Immutable data models and enums for SSH automation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class DevicePlatform(StrEnum):
    """Supported network device platforms for read-only diagnostics."""

    LINUX = "linux"
    CISCO_IOS = "cisco_ios"
    SONIC = "sonic"


class DiagnosticCommand(StrEnum):
    """Predefined read-only diagnostic commands allowed over SSH."""

    SYSTEM_INFO = "system_info"
    INTERFACES = "interfaces"
    INTERFACE_ADDRESSES = "interface_addresses"
    ROUTING_TABLE = "routing_table"
    UPTIME = "uptime"


class SshStatus(StrEnum):
    """Outcome status for SSH connection and diagnostic execution."""

    SUCCESS = "success"
    AUTH_ERROR = "auth_error"
    HOST_KEY_ERROR = "host_key_error"
    CONNECTION_ERROR = "connection_error"
    TIMEOUT = "timeout"
    COMMAND_FAILED = "command_failed"


class SshCredentials:
    """SSH authentication credentials (secrets excluded from repr, str, pickle, and asdict)."""

    __slots__ = ("username", "password", "key_filename", "passphrase")

    def __init__(
        self,
        username: str,
        password: str | None = None,
        key_filename: str | None = None,
        passphrase: str | None = None,
    ) -> None:
        object.__setattr__(self, "username", username)
        object.__setattr__(self, "password", password)
        object.__setattr__(self, "key_filename", key_filename)
        object.__setattr__(self, "passphrase", passphrase)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("SshCredentials is immutable")

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SshCredentials):
            return NotImplemented
        return (
            self.username == other.username
            and self.password == other.password
            and self.key_filename == other.key_filename
            and self.passphrase == other.passphrase
        )

    def __repr__(self) -> str:
        return (
            f"SshCredentials(username={self.username!r}, "
            f"key_filename={self.key_filename!r})"
        )

    def __str__(self) -> str:
        return repr(self)

    def __getstate__(self) -> object:
        raise TypeError("SshCredentials cannot be pickled")

    def to_redacted_dict(self) -> dict[str, str | bool | None]:
        """Return a safe, secret-free dictionary representation."""
        return {
            "username": self.username,
            "has_password": self.password is not None,
            "key_filename": self.key_filename,
            "has_passphrase": self.passphrase is not None,
        }


@dataclass(frozen=True, slots=True)
class SshConnectionConfig:
    """Connection, verification, and execution bounds for an SSH session."""

    host: str
    port: int
    known_hosts_path: Path
    connect_timeout: float = 10.0
    auth_timeout: float = 10.0
    banner_timeout: float = 10.0
    command_timeout: float = 15.0
    max_output_bytes: int = 65536


@dataclass(frozen=True, slots=True)
class SshCommandResult:
    """Structured result of executing an allowed read-only SSH diagnostic."""

    host: str
    port: int
    command_name: str
    status: SshStatus
    exit_status: int | None = None
    stdout: str = ""
    stderr: str = ""
    truncated: bool = False
    duration_ms: float = 0.0
    error: str | None = None
