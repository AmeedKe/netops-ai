"""Authorize registered targets and bound blocking diagnostics outside DB sessions."""

import json
import os
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from ipaddress import AddressValueError, IPv4Address
from threading import BoundedSemaphore
from time import monotonic
from typing import Any

from netops_ai.backend.models import DiagnosticRun
from netops_ai.backend.process import run_worker
from netops_ai.backend.repository import Repository
from netops_ai.backend.schemas import DiagnosticRequest, RunRead
from netops_ai.network import ALLOWED_DIAGNOSTIC_COMMANDS, DeviceTarget

MAX_CONCURRENT = 4
DEADLINE_SECONDS = 20
_OS_ENV = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "PATHEXT",
    "TEMP",
    "TMP",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "LC_MESSAGES",
)
_SSH_ENV = (
    "NETOPS_KNOWN_HOSTS_PATH",
    "NETOPS_LOG_LEVEL",
    "NETOPS_SSH_CONNECT_TIMEOUT",
    "NETOPS_SSH_AUTH_TIMEOUT",
    "NETOPS_SSH_BANNER_TIMEOUT",
    "NETOPS_SSH_COMMAND_TIMEOUT",
    "NETOPS_SSH_MAX_OUTPUT_BYTES",
)


class UnsupportedDiagnostic(Exception):
    pass


class Busy(Exception):
    pass


def _worker_environment(target: DeviceTarget, request: DiagnosticRequest) -> dict[str, str]:
    names = list(_OS_ENV)
    if request.diagnostic_type == "ssh":
        names.extend(_SSH_ENV)
        ref = target.credential_ref.upper().replace("-", "_")
        for suffix in ("KEY_PATH", "PASSWORD", "PASSPHRASE"):
            names.append(f"NETOPS_CRED_{ref}_{suffix}")
    return {key: os.environ[key] for key in names if key in os.environ}


def execute(
    target: DeviceTarget, request: DiagnosticRequest, *, timeout: float = DEADLINE_SECONDS
) -> tuple[str, dict[str, Any]]:
    # A subprocess deadline also bounds system resolver calls, which have no Python timeout.
    try:
        output = run_worker(
            [sys.executable, "-m", "netops_ai.backend.worker"],
            payload=json.dumps([asdict(target), request.model_dump(mode="json")]).encode(),
            env=_worker_environment(target, request),
            timeout=timeout,
        )
        status, metrics = json.loads(output)
        return status, metrics
    except subprocess.TimeoutExpired:
        return "timeout", {}
    except (OSError, subprocess.CalledProcessError, ValueError):
        return "execution_error", {}


class DiagnosticService:
    def __init__(self, repository: Repository) -> None:
        self.repository = repository
        self.slots = BoundedSemaphore(MAX_CONCURRENT)

    def run(
        self, device_id: str, request: DiagnosticRequest, *, deadline: float | None = None
    ) -> RunRead | None:
        registered = self.repository.target(device_id)
        if registered is None:
            return None
        pk, target = registered
        if request.command and request.command not in ALLOWED_DIAGNOSTIC_COMMANDS[target.platform]:
            raise UnsupportedDiagnostic
        if request.diagnostic_type == "icmp":
            try:
                IPv4Address(target.host)
            except AddressValueError:
                raise UnsupportedDiagnostic from None

        if not self.slots.acquire(blocking=False):
            raise Busy
        try:
            started_at = datetime.now(UTC)
            start = monotonic()
            if deadline is None:
                status, result = execute(target, request)
            else:
                remaining = deadline - start
                if remaining <= 0:
                    raise TimeoutError
                status, result = execute(target, request, timeout=min(DEADLINE_SECONDS, remaining))
            duration_ms = (monotonic() - start) * 1000
            completed_at = datetime.now(UTC)
        finally:
            self.slots.release()

        if request.command:
            result["command"] = request.command.value
        return self.repository.save(
            DiagnosticRun(
                device_pk=pk,
                diagnostic_type=request.diagnostic_type,
                status=status,
                result=result,
                duration_ms=duration_ms,
                started_at=started_at,
                completed_at=completed_at,
            )
        )
