# NetOpsAI

AI-powered network automation, testing, and troubleshooting platform built with Python.

> **Project status:** Phase 6 (`v0.1.0`) includes a [two-node Docker SSH lab](labs/docker/README.md), a [Linux Containerlab link](labs/containerlab/README.md) validated on Ubuntu WSL2 and [SONiC VS diagnostics](labs/containerlab/sonic/README.md). See the lab guides for live results and limitations.

---

## Overview

NetOpsAI is a portfolio engineering project focused on **Software Automation Engineering** across networking, automated testing, Linux infrastructure, and AI-assisted diagnostics. It is designed to collect operational network state safely over SSH, validate network invariants with deterministic tests, persist findings, and assist engineers with structured troubleshooting workflows.

## Goals

- Build clean, modular, type-annotated Python tooling using a `src/` package layout.
- Enforce deterministic automated testing (`pytest`) and linting (`ruff`) from day one.
- Automate network state inspection and verification against local or authorized lab topologies (Containerlab / Docker).
- Expose structured diagnostics via a FastAPI service backed by PostgreSQL.
- Integrate an LLM provider through explicit, non-hardcoded configuration to summarize and reason over verified network telemetry.

## Technology Stack

- **Language & Packaging:** Python 3.11+ (targeting Python 3.12 in container/CI runtime), `setuptools`, `pyproject.toml`
- **Runtime Dependencies:** `paramiko`
- **Testing & Quality:** `pytest`, `ruff`
- **Lab & CI:** Docker Compose, GitHub Actions, optional Containerlab topology
- **Planned Core Stack:** FastAPI, PostgreSQL, LLM provider integration

## Development Roadmap

### Implemented
1. **Project Foundation:** `src/` package layout, `pyproject.toml`, `.gitignore`, `.gitattributes`, smoke test, and documentation.
2. **Continuous Integration:** GitHub Actions workflow running `ruff` and `pytest` across Python 3.11 and 3.12.
3. **Network Connectivity Engine:** TCP reachability checks (`check_tcp`), DNS resolution (`resolve_dns`), typed result models (`TcpCheckResult`, `DnsResolutionResult`, `ConnectionStatus`), input validation, and unit + loopback integration tests.
4. **ICMP Diagnostics & Concurrent Batch Testing:** OS-native IPv4 `ping` checks (`check_ping`, `PingResult`, `PingStatus`) for Windows and Linux, plus thread-pool batch execution (`run_tcp_checks`, `run_ping_checks`, `TcpCheckRequest`, `PingCheckRequest`).
5. **Configuration & Logging:** Environment-based `SshSettings` and `resolve_credentials()` loader (no hardcoded secrets) and standard Python logging.
6. **Secure SSH Automation & Device Inventory:** `SshClient` Protocol, `ParamikoSshClient` with `RejectPolicy` + `known_hosts`, bounded read-only diagnostic commands (`DiagnosticCommand`), and JSON `load_inventory()` validation.
7. **Network lab:** Two Ubuntu 24.04 SSH nodes on localhost ports 2223 and 2224, a manual smoke test outside pytest and CI, and a separate point-to-point Containerlab definition.
8. **Containerlab and SONiC:** Linux link failure and recovery tests, a routed SONiC VS topology, and a platform-specific SSH allowlist with separate live and mocked checks.

### Planned
9. **Automated Network Checks & Diagnostics:** Deterministic health/state parsers and verification rules.
10. **FastAPI & PostgreSQL Persistence:** REST API endpoints and database models/migrations.
11. **AI Troubleshooting Layer:** Provider-agnostic LLM analysis over collected telemetry.

## Usage Examples

> **Note:** Only test local or explicitly authorized network targets.

```python
from netops_ai.network import (
    PingCheckRequest,
    TcpCheckRequest,
    check_ping,
    check_tcp,
    resolve_dns,
    run_ping_checks,
    run_tcp_checks,
)

dns_result = resolve_dns("localhost")
print(dns_result.status, dns_result.ipv4_addresses, dns_result.ipv6_addresses)

tcp_result = check_tcp("127.0.0.1", 8080, timeout=2.0)
print(tcp_result.status, f"{tcp_result.connection_time_ms:.2f} ms", tcp_result.error)

ping_result = check_ping("127.0.0.1", count=2, timeout=1.0)
print(ping_result.status, ping_result.packet_loss_percent, ping_result.avg_rtt_ms)

tcp_batch = run_tcp_checks([TcpCheckRequest("127.0.0.1", 8080, timeout=1.0)], max_workers=4)
ping_batch = run_ping_checks([PingCheckRequest("127.0.0.1", count=2, timeout=1.0)], max_workers=4)
```

#### Read-Only SSH Diagnostics & Inventory

```python
from netops_ai.config import load_ssh_settings, resolve_credentials
from netops_ai.network import DiagnosticCommand, load_inventory, run_device_diagnostic

settings = load_ssh_settings()
inventory = load_inventory("examples/inventory.example.json")
device = inventory["local-linux-1"]
creds = resolve_credentials(device.credential_ref, device.username)

ssh_result = run_device_diagnostic(device, DiagnosticCommand.SYSTEM_INFO, settings, creds)
print(ssh_result.status, ssh_result.exit_status, ssh_result.truncated)
```

**Known behavior and limitations:**
- When `host` is a hostname rather than an IP literal, `check_tcp()` performs name resolution via `socket.create_connection()`, so `connection_time_ms` may include resolution time and is not equivalent to ICMP latency.
- The `socket.create_connection()` `timeout` is not a guaranteed total operation deadline; multiple resolved addresses and name resolution may increase the overall duration.
- When multiple addresses are attempted, the reported exception may represent only the last failed connection attempt.
- `resolve_dns()` delegates to `socket.getaddrinfo()`, which uses the operating system's name resolution mechanism (including DNS, local hosts files, and caching).
- `check_ping()` currently supports IPv4 literals only; a failed ICMP check (`no_reply` or `timeout`) does not necessarily mean the host is offline (firewalls/ACLs often drop ICMP).
- `check_ping()` sets `LC_ALL=C` and `LANG=C` on Linux for deterministic output, whereas Windows `ping.exe` follows the OS display language and localized non-English Windows output may return `parse_error`.
- **SSH security & operational boundaries:** `ParamikoSshClient` enforces `RejectPolicy` against an explicit `known_hosts` file, disables ambient SSH agent/key discovery (`look_for_keys=False`, `allow_agent=False`), drains stdout/stderr concurrently with an absolute `time.monotonic()` deadline, bounds stored output to `max_output_bytes`, and only permits predefined read-only `DiagnosticCommand` values—never arbitrary remote shell execution or configuration changes. Raw credentials and command output are never logged by default.
- **SSH channel & platform limitations:** Closing an SSH channel locally on deadline expiration does not guarantee termination of the remote process. Additionally, Cisco IOS exec-channel compatibility has not yet been verified against a live Cisco IOS device.

## Installation & Local Development

### 1. Clone and create a virtual environment

```bash
git clone <your-repo-url>
cd netops-ai
python -m venv .venv
```

Activate the virtual environment:

- **Windows (PowerShell):**
  ```powershell
  .\.venv\Scripts\Activate.ps1
  ```
- **Linux / macOS:**
  ```bash
  source .venv/bin/activate
  ```

### 2. Install in editable mode with dev dependencies

```bash
pip install -e ".[dev]"
```

### 3. Run tests and linter

```bash
pytest
ruff check .
```

## Continuous Integration

GitHub Actions CI is configured in [`.github/workflows/ci.yml`](.github/workflows/ci.yml). On every `push` to any branch and every `pull_request` targeting `main`, it runs on `ubuntu-latest` across a Python `3.11` and `3.12` matrix to install `.[dev]`, lint with `ruff check .`, and run `pytest -v`.
