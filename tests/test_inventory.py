"""Deterministic tests for JSON device inventory loading and validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from netops_ai.network import DevicePlatform, DeviceTarget, InventoryError, load_inventory


def test_load_sonic_lab_inventory() -> None:
    path = Path(__file__).resolve().parents[1] / "labs/containerlab/sonic/inventory.example.json"
    inventory = load_inventory(path)
    assert inventory == {
        "sw1": DeviceTarget(
            device_id="sw1",
            host="127.0.0.1",
            port=2225,
            platform=DevicePlatform.SONIC,
            username="netops",
            credential_ref="sonic_lab",
        )
    }


def test_load_example_inventory() -> None:
    """Verify examples/inventory.example.json loads and validates cleanly."""
    example_path = Path(__file__).resolve().parents[1] / "examples" / "inventory.example.json"
    inventory = load_inventory(example_path)

    assert set(inventory.keys()) == {"local-linux-1", "lab-router-1"}
    assert inventory["local-linux-1"] == DeviceTarget(
        device_id="local-linux-1",
        host="127.0.0.1",
        port=2222,
        platform=DevicePlatform.LINUX,
        username="netops",
        credential_ref="LOCAL_LINUX",
    )
    assert inventory["lab-router-1"].platform is DevicePlatform.CISCO_IOS


def test_load_inventory_rejects_duplicate_device_ids(tmp_path: Path) -> None:
    """Verify duplicate device_id entries raise InventoryError."""
    payload = {
        "devices": [
            {
                "device_id": "dup-1",
                "host": "127.0.0.1",
                "port": 22,
                "platform": "linux",
                "username": "netops",
                "credential_ref": "REF_A",
            },
            {
                "device_id": "dup-1",
                "host": "192.0.2.10",
                "port": 22,
                "platform": "linux",
                "username": "netops",
                "credential_ref": "REF_B",
            },
        ]
    }
    inv_file = tmp_path / "inventory.json"
    inv_file.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(InventoryError, match="Duplicate device_id"):
        load_inventory(inv_file)


@pytest.mark.parametrize(
    "extra_key",
    ["password", "private_key", "passphrase", "secret", "token", "unexpected_field"],
)
def test_load_inventory_rejects_unexpected_device_fields(
    tmp_path: Path,
    extra_key: str,
) -> None:
    """Verify inventory entries containing unexpected or secret fields are rejected."""
    payload = {
        "devices": [
            {
                "device_id": "dev-1",
                "host": "127.0.0.1",
                "port": 22,
                "platform": "linux",
                "username": "netops",
                "credential_ref": "REF_A",
                extra_key: "value",
            }
        ]
    }
    inv_file = tmp_path / "inventory.json"
    inv_file.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(InventoryError, match="unexpected fields"):
        load_inventory(inv_file)


def test_load_inventory_rejects_unexpected_top_level_keys(tmp_path: Path) -> None:
    """Verify inventory JSON rejects unexpected top-level keys."""
    inv_file = tmp_path / "inventory.json"
    inv_file.write_text(json.dumps({"devices": [], "extra": True}), encoding="utf-8")

    with pytest.raises(InventoryError, match="unexpected top-level"):
        load_inventory(inv_file)


@pytest.mark.parametrize(
    "overrides",
    [
        {"device_id": ""},
        {"device_id": "lab/a"},
        {"device_id": "lab\\a"},
        {"device_id": "lab%2Fa"},
        {"device_id": "lab?a"},
        {"device_id": "lab#a"},
        {"device_id": "lab a"},
        {"device_id": "lab\n"},
        {"device_id": "."},
        {"device_id": ".."},
        {"host": "bad host"},
        {"host": " host"},
        {"host": "admin:sensitive@example.invalid"},
        {"host": "ssh://admin@example.invalid"},
        {"host": "admin@example.invalid"},
        {"host": "example.invalid:22"},
        {"host": "example.invalid/path"},
        {"host": "host?query"},
        {"host": "a..b"},
        {"host": "-host"},
        {"host": "host-"},
        {"host": "x" * 64 + ".invalid"},
        {"host": "192.0.2.999"},
        {"host": "127.1"},
        {"host": "0x7f000001"},
        {"host": "1234:::abcd"},
        {"host": "fe80::1%user:sensitive@host"},
        {"port": 0},
        {"port": 70000},
        {"port": True},
        {"platform": "junos"},
        {"username": ""},
        {"credential_ref": ""},
        {"credential_ref": "bad ref"},
        {"credential_ref": "-leading-hyphen"},
    ],
)
def test_load_inventory_rejects_invalid_device_fields(
    tmp_path: Path,
    overrides: dict[str, Any],
) -> None:
    """Verify invalid device entries raise InventoryError."""
    base_entry: dict[str, Any] = {
        "device_id": "d1",
        "host": "127.0.0.1",
        "port": 22,
        "platform": "linux",
        "username": "u",
        "credential_ref": "R",
    }
    entry = {**base_entry, **overrides}
    inv_file = tmp_path / "inventory.json"
    inv_file.write_text(json.dumps({"devices": [entry]}), encoding="utf-8")

    with pytest.raises(InventoryError) as exc:
        load_inventory(inv_file)
    assert "sensitive" not in str(exc.value)


@pytest.mark.parametrize(
    "host", ["localhost", "edge-1.example.org.", "192.0.2.1", "2001:db8::1", "fe80::1%eth0"]
)
def test_valid_inventory_hosts_and_path_segments(tmp_path: Path, host: str) -> None:
    entry = {
        "device_id": "lab-1.core_2~a",
        "host": host,
        "port": 22,
        "platform": "linux",
        "username": "u",
        "credential_ref": "R",
    }
    path = tmp_path / "inventory.json"
    path.write_text(json.dumps({"devices": [entry]}), encoding="utf-8")
    assert load_inventory(path)["lab-1.core_2~a"].host == host


def test_load_inventory_missing_or_malformed_file(tmp_path: Path) -> None:
    """Verify missing or malformed JSON inventory files raise InventoryError."""
    with pytest.raises(InventoryError, match="not found"):
        load_inventory(tmp_path / "missing.json")

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(InventoryError, match="Invalid JSON"):
        load_inventory(bad_json)
