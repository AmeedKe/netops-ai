"""Deterministic tests for environment configuration, credentials, and logging."""

from __future__ import annotations

import dataclasses
import logging
import pickle
from pathlib import Path

import pytest

from netops_ai.config import (
    ConfigurationError,
    SshSettings,
    configure_logging,
    load_ssh_settings,
    resolve_credentials,
)


def test_load_ssh_settings_defaults_and_overrides(tmp_path: Path) -> None:
    """Verify SshSettings loads defaults and overrides from environment mapping."""
    known_hosts = tmp_path / "known_hosts"
    settings = load_ssh_settings({"NETOPS_KNOWN_HOSTS_PATH": str(known_hosts)})

    assert settings == SshSettings(
        known_hosts_path=known_hosts,
        connect_timeout=10.0,
        auth_timeout=10.0,
        banner_timeout=10.0,
        command_timeout=15.0,
        max_output_bytes=65536,
        log_level="INFO",
    )

    custom = load_ssh_settings(
        {
            "NETOPS_KNOWN_HOSTS_PATH": str(known_hosts),
            "NETOPS_SSH_CONNECT_TIMEOUT": "3.5",
            "NETOPS_SSH_AUTH_TIMEOUT": "4.0",
            "NETOPS_SSH_BANNER_TIMEOUT": "5.0",
            "NETOPS_SSH_COMMAND_TIMEOUT": "12.0",
            "NETOPS_SSH_MAX_OUTPUT_BYTES": "1024",
            "NETOPS_LOG_LEVEL": "debug",
        }
    )
    assert custom.connect_timeout == 3.5
    assert custom.max_output_bytes == 1024
    assert custom.log_level == "DEBUG"


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"NETOPS_KNOWN_HOSTS_PATH": "   "},
        {"NETOPS_KNOWN_HOSTS_PATH": "/tmp/kh", "NETOPS_SSH_CONNECT_TIMEOUT": "0"},
        {"NETOPS_KNOWN_HOSTS_PATH": "/tmp/kh", "NETOPS_SSH_CONNECT_TIMEOUT": "121"},
        {"NETOPS_KNOWN_HOSTS_PATH": "/tmp/kh", "NETOPS_SSH_AUTH_TIMEOUT": "nan"},
        {"NETOPS_KNOWN_HOSTS_PATH": "/tmp/kh", "NETOPS_SSH_MAX_OUTPUT_BYTES": "-10"},
        {"NETOPS_KNOWN_HOSTS_PATH": "/tmp/kh", "NETOPS_SSH_MAX_OUTPUT_BYTES": "2000000"},
        {"NETOPS_KNOWN_HOSTS_PATH": "/tmp/kh", "NETOPS_LOG_LEVEL": "VERBOSE"},
    ],
)
def test_load_ssh_settings_invalid_raises_configuration_error(env: dict[str, str]) -> None:
    """Verify missing or invalid settings raise ConfigurationError."""
    with pytest.raises(ConfigurationError):
        load_ssh_settings(env)


def test_resolve_credentials_and_secret_redaction() -> None:
    """Verify credential resolution and that secrets never appear in repr()."""
    env = {
        "NETOPS_CRED_LAB_ROUTER_1_PASSWORD": "super-secret-password",
        "NETOPS_CRED_LAB_ROUTER_1_KEY_PATH": "/keys/id_ed25519",
        "NETOPS_CRED_LAB_ROUTER_1_PASSPHRASE": "key-passphrase",
    }
    creds = resolve_credentials("lab-router-1", "netops", env=env)

    assert creds.username == "netops"
    assert creds.password == "super-secret-password"
    assert creds.key_filename == "/keys/id_ed25519"
    assert creds.passphrase == "key-passphrase"

    for rendered in (repr(creds), str(creds)):
        assert "super-secret-password" not in rendered
        assert "key-passphrase" not in rendered

    redacted = creds.to_redacted_dict()
    assert redacted == {
        "username": "netops",
        "has_password": True,
        "key_filename": "/keys/id_ed25519",
        "has_passphrase": True,
    }

    with pytest.raises(TypeError, match="cannot be pickled"):
        pickle.dumps(creds)

    with pytest.raises(TypeError):
        dataclasses.asdict(creds)

    with pytest.raises(AttributeError, match="immutable"):
        creds.password = "other"  # type: ignore[misc]


def test_resolve_credentials_missing_raises_configuration_error() -> None:
    """Verify missing credentials for a credential_ref raise ConfigurationError."""
    with pytest.raises(ConfigurationError, match="LOCAL_LINUX"):
        resolve_credentials("LOCAL_LINUX", "netops", env={})


def test_configure_logging_sets_level() -> None:
    """Verify configure_logging configures the netops_ai logger level."""
    logger = configure_logging("WARNING")
    assert logger.name == "netops_ai"
    assert logger.level == logging.WARNING
