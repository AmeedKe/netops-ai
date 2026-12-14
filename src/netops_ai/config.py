"""Environment-based configuration and standard logging setup for NetOpsAI."""

from __future__ import annotations

import logging
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from netops_ai.network.ssh_models import SshCredentials

CREDENTIAL_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}

MAX_SSH_TIMEOUT_S = 120.0
MAX_SSH_OUTPUT_BYTES = 1_048_576  # 1 MiB


class ConfigurationError(ValueError):
    """Raised when required configuration or credential references are missing or invalid."""


@dataclass(frozen=True, slots=True)
class SshSettings:
    """Non-secret SSH operational settings loaded from environment variables."""

    known_hosts_path: Path
    connect_timeout: float = 10.0
    auth_timeout: float = 10.0
    banner_timeout: float = 10.0
    command_timeout: float = 15.0
    max_output_bytes: int = 65536
    log_level: str = "INFO"


def _parse_bounded_float(raw: str | None, default: float, name: str, max_val: float) -> float:
    """Parse a positive finite float within (0, max_val] from an environment string."""
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a positive number") from exc
    if not math.isfinite(value) or value <= 0 or value > max_val:
        raise ConfigurationError(f"{name} must be a finite number in (0, {max_val}]")
    return value


def _parse_bounded_int(raw: str | None, default: int, name: str, max_val: int) -> int:
    """Parse a positive integer within [1, max_val] from an environment string."""
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a positive integer") from exc
    if value <= 0 or value > max_val:
        raise ConfigurationError(f"{name} must be an integer between 1 and {max_val}")
    return value


def load_ssh_settings(env: Mapping[str, str] | None = None) -> SshSettings:
    """Load SSH operational settings from environment variables."""
    source = os.environ if env is None else env

    known_hosts_raw = source.get("NETOPS_KNOWN_HOSTS_PATH", "").strip()
    if not known_hosts_raw:
        raise ConfigurationError("NETOPS_KNOWN_HOSTS_PATH is required and must be non-empty")

    log_level = source.get("NETOPS_LOG_LEVEL", "INFO").strip().upper()
    if log_level not in _VALID_LOG_LEVELS:
        raise ConfigurationError(
            f"NETOPS_LOG_LEVEL must be one of {sorted(_VALID_LOG_LEVELS)}"
        )

    return SshSettings(
        known_hosts_path=Path(known_hosts_raw),
        connect_timeout=_parse_bounded_float(
            source.get("NETOPS_SSH_CONNECT_TIMEOUT"),
            10.0,
            "NETOPS_SSH_CONNECT_TIMEOUT",
            MAX_SSH_TIMEOUT_S,
        ),
        auth_timeout=_parse_bounded_float(
            source.get("NETOPS_SSH_AUTH_TIMEOUT"),
            10.0,
            "NETOPS_SSH_AUTH_TIMEOUT",
            MAX_SSH_TIMEOUT_S,
        ),
        banner_timeout=_parse_bounded_float(
            source.get("NETOPS_SSH_BANNER_TIMEOUT"),
            10.0,
            "NETOPS_SSH_BANNER_TIMEOUT",
            MAX_SSH_TIMEOUT_S,
        ),
        command_timeout=_parse_bounded_float(
            source.get("NETOPS_SSH_COMMAND_TIMEOUT"),
            15.0,
            "NETOPS_SSH_COMMAND_TIMEOUT",
            MAX_SSH_TIMEOUT_S,
        ),
        max_output_bytes=_parse_bounded_int(
            source.get("NETOPS_SSH_MAX_OUTPUT_BYTES"),
            65536,
            "NETOPS_SSH_MAX_OUTPUT_BYTES",
            MAX_SSH_OUTPUT_BYTES,
        ),
        log_level=log_level,
    )


def resolve_credentials(
    credential_ref: str,
    username: str,
    env: Mapping[str, str] | None = None,
) -> SshCredentials:
    """Resolve SSH credentials for a credential_ref from environment variables.

    Expected environment variables for ``credential_ref`` (normalized to uppercase
    with hyphens replaced by underscores):
      - ``NETOPS_CRED_<REF>_KEY_PATH`` (optional)
      - ``NETOPS_CRED_<REF>_PASSPHRASE`` (optional)
      - ``NETOPS_CRED_<REF>_PASSWORD`` (optional)

    At least one of key path or password must be present.
    """
    if not isinstance(credential_ref, str) or not CREDENTIAL_REF_RE.match(credential_ref.strip()):
        raise ConfigurationError("credential_ref must be an alphanumeric/underscore/hyphen token")
    if not isinstance(username, str) or not username.strip():
        raise ConfigurationError("username must be a non-empty string")

    source = os.environ if env is None else env
    prefix = f"NETOPS_CRED_{credential_ref.strip().upper().replace('-', '_')}_"

    key_path = source.get(f"{prefix}KEY_PATH", "").strip() or None
    passphrase = source.get(f"{prefix}PASSPHRASE") or None
    password = source.get(f"{prefix}PASSWORD") or None

    if key_path is None and password is None:
        raise ConfigurationError(
            f"No SSH credentials configured for reference {credential_ref!r}"
        )

    return SshCredentials(
        username=username.strip(),
        password=password,
        key_filename=key_path,
        passphrase=passphrase,
    )


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure and return the netops_ai package logger."""
    normalized = level.strip().upper()
    if normalized not in _VALID_LOG_LEVELS:
        raise ConfigurationError(f"Invalid log level: {level!r}")

    logger = logging.getLogger("netops_ai")
    logger.setLevel(getattr(logging, normalized))
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        logger.addHandler(handler)
    return logger
