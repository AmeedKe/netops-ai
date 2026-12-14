"""JSON-based network device inventory loader and validator."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from ipaddress import ip_address
from pathlib import Path
from typing import Any

from netops_ai.network.ssh_models import DevicePlatform

_CREDENTIAL_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_DEVICE_ID_RE = re.compile(r"[A-Za-z0-9._~-]+")
_HOST_LABEL_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_NUMERIC_LABEL_RE = re.compile(r"(?:[0-9]+|0[xX][0-9a-fA-F]+)")
_ALLOWED_TOP_LEVEL_KEYS = frozenset({"devices"})
_ALLOWED_DEVICE_KEYS = frozenset(
    {"device_id", "host", "port", "platform", "username", "credential_ref"}
)


class InventoryError(ValueError):
    """Raised when a device inventory file is invalid or contains unexpected fields."""


@dataclass(frozen=True, slots=True)
class DeviceTarget:
    """Authorized target device entry from the inventory."""

    device_id: str
    host: str
    port: int
    platform: DevicePlatform
    username: str
    credential_ref: str


def _require_non_empty_str(entry: dict[str, Any], key: str, index: int) -> str:
    """Extract and validate a non-empty string field from an inventory entry."""
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise InventoryError(f"devices[{index}].{key} must be a non-empty string")
    return value.strip()


def _valid_host(host: str) -> bool:
    """Accept IP literals or DNS names without URL components or inline credentials."""
    try:
        address = ip_address(host)
    except ValueError:
        pass
    else:
        if address.version == 6 and "%" in host:
            return bool(re.fullmatch(r"[A-Za-z0-9_.-]+", host.partition("%")[2]))
        return True

    try:
        name = host.encode("idna").decode("ascii").removesuffix(".")
    except UnicodeError:
        return False
    labels = name.split(".")
    # Do not let invalid IPs or abbreviated numeric addresses fall back to DNS.
    return (
        len(name) <= 253
        and all(_HOST_LABEL_RE.fullmatch(label) for label in labels)
        and not all(_NUMERIC_LABEL_RE.fullmatch(label) for label in labels)
    )


def _validate_device_entry(raw: Any, index: int) -> DeviceTarget:
    """Validate a single raw JSON device object and return a DeviceTarget."""
    if not isinstance(raw, dict):
        raise InventoryError(f"devices[{index}] must be a JSON object")

    extra_keys = sorted(set(raw.keys()) - _ALLOWED_DEVICE_KEYS)
    if extra_keys:
        raise InventoryError(f"devices[{index}] contains unexpected fields: {extra_keys}")

    device_id = _require_non_empty_str(raw, "device_id", index)
    if (
        device_id != raw["device_id"]
        or device_id in {".", ".."}
        or not _DEVICE_ID_RE.fullmatch(device_id)
    ):
        raise InventoryError(f"devices[{index}].device_id must be a URL-safe path segment")
    host = _require_non_empty_str(raw, "host", index)
    if host != raw["host"] or not _valid_host(host):
        raise InventoryError(f"devices[{index}].host must be a hostname or IP address")

    port = raw.get("port")
    if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
        raise InventoryError(f"devices[{index}].port must be an integer between 1 and 65535")

    platform_raw = _require_non_empty_str(raw, "platform", index).lower()
    try:
        platform = DevicePlatform(platform_raw)
    except ValueError as exc:
        supported = [p.value for p in DevicePlatform]
        raise InventoryError(
            f"devices[{index}].platform {platform_raw!r} is unsupported; "
            f"expected one of {supported}"
        ) from exc

    username = _require_non_empty_str(raw, "username", index)
    credential_ref = _require_non_empty_str(raw, "credential_ref", index)
    if not _CREDENTIAL_REF_RE.match(credential_ref):
        raise InventoryError(
            f"devices[{index}].credential_ref must be an alphanumeric/underscore/hyphen token"
        )

    return DeviceTarget(
        device_id=device_id,
        host=host,
        port=port,
        platform=platform,
        username=username,
        credential_ref=credential_ref,
    )


def load_inventory(path: Path | str) -> dict[str, DeviceTarget]:
    """Load and validate a JSON device inventory keyed by unique device_id."""
    inventory_path = Path(path)
    if not inventory_path.is_file():
        raise InventoryError(f"Inventory file not found: {inventory_path}")

    try:
        data = json.loads(inventory_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise InventoryError(f"Invalid JSON in inventory file {inventory_path}: {exc}") from exc

    if not isinstance(data, dict) or not isinstance(data.get("devices"), list):
        raise InventoryError("Inventory JSON must be an object with a 'devices' list")

    extra_top = sorted(set(data.keys()) - _ALLOWED_TOP_LEVEL_KEYS)
    if extra_top:
        raise InventoryError(f"Inventory JSON contains unexpected top-level keys: {extra_top}")

    devices: dict[str, DeviceTarget] = {}
    for idx, raw_entry in enumerate(data["devices"]):
        target = _validate_device_entry(raw_entry, idx)
        if target.device_id in devices:
            raise InventoryError(f"Duplicate device_id in inventory: {target.device_id!r}")
        devices[target.device_id] = target

    return devices
