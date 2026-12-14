# NetOpsAI

AI-powered network automation, testing, and troubleshooting platform built with Python.

> **Project status:** Phase 8 adds [root cause analysis](#root-cause-analysis) to the [local diagnostics API](#local-diagnostics-api). See the [Docker SSH lab](labs/docker/README.md), [Linux Containerlab link](labs/containerlab/README.md) and [SONiC VS diagnostics](labs/containerlab/sonic/README.md) for lab setup and limitations.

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
- **Runtime:** Paramiko, FastAPI, Pydantic, Uvicorn, SQLAlchemy 2, psycopg, Alembic and PostgreSQL
- **Testing & Quality:** `pytest`, `ruff`
- **Lab & CI:** Docker Compose, GitHub Actions, optional Containerlab topology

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
9. **FastAPI and PostgreSQL:** Registered device diagnostics, explicit inventory import, migrations and persistent history.
10. **Root cause analysis:** Structured SSH evidence, offline troubleshooting rules and optional model-assisted summaries.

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

## Local diagnostics API

Run these PowerShell commands from the repository root with the virtual environment activated and Docker Desktop running. Check free space on the Windows drive and confirm ports `55432` and `8000` are available. If needed, set `POSTGRES_PORT` to another free port before starting Compose.

### Start PostgreSQL and FastAPI

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Set `POSTGRES_PASSWORD` to a unique random value in the ignored `.env` file or the process environment. Use a password manager and keep it out of shell history. Process variables take precedence. Compose uses the database name, user and password when initializing an empty volume. Editing these values later does not rotate an existing database password.

```powershell
docker --context desktop-linux compose config --quiet
docker --context desktop-linux compose up -d --wait db
python -m alembic upgrade head
python -m alembic current
python -m netops_ai.backend.import_inventory examples/inventory.example.json
python -m netops_ai.backend
```

The pinned PostgreSQL 16.15 Alpine image uses the `pgdata` named volume and a `pg_isready` health check. The process on Windows connects to `127.0.0.1:55432`. Uvicorn binds only to `127.0.0.1:8000`. Open [Swagger UI](http://127.0.0.1:8000/docs) or [the OpenAPI schema](http://127.0.0.1:8000/openapi.json).

Import only trusted inventories for authorized targets. Use a hostname or IP address without credentials, a scheme or an inline port. Device IDs use letters A–Z or a–z, digits and `-._~`. The path segments `.` and `..` are reserved. The CLI reuses `load_inventory` and inserts the whole file atomically. Identical entries are skipped. A conflicting device ID aborts the import to preserve the meaning of earlier runs. The example uses the manual SSH lab on port 2222. For the [two-node Docker lab](labs/docker/README.md), import `labs/docker/inventory.example.json` instead.

### Make requests

| Method and path | Behavior |
| --- | --- |
| `GET /health` | Check database connectivity and both tables |
| `GET /devices` | List devices in registration order |
| `GET /devices/{device_id}` | Fetch a public device record by its inventory ID |
| `POST /devices/{device_id}/diagnostics` | Execute one check and return the saved run |
| `POST /devices/{device_id}/analysis` | Analyze recent saved results without running diagnostics |
| `GET /diagnostics` | List runs newest ID first, optionally filtered by `device_id` |
| `GET /diagnostics/{run_id}` | Fetch one run by numeric ID |

Both list endpoints return arrays and accept `offset` (default 0) and `limit` (default 25, maximum 100). In another PowerShell terminal, with the manual lab running, use the following example.

```powershell
$api = 'http://127.0.0.1:8000'
Invoke-RestMethod "$api/health"
Invoke-RestMethod "$api/devices?limit=10&offset=0"
$device = "$api/devices/local-linux-1"
Invoke-RestMethod $device
$run = Invoke-RestMethod "$device/diagnostics" -Method Post -ContentType 'application/json' -Body '{"diagnostic_type":"tcp"}'
Invoke-RestMethod "$api/diagnostics/$($run.run_id)"
Invoke-RestMethod "$api/diagnostics?device_id=local-linux-1&limit=5"
```

Use `{"diagnostic_type":"dns"}` for OS name resolution or `{"diagnostic_type":"icmp"}` for an IPv4 literal. TCP uses the registered port. For SSH, configure the verified known-hosts file and credentials for the registered reference before starting the API, then use `{"diagnostic_type":"ssh","command":"uptime"}`. Linux, Cisco IOS and SONiC support `system_info`, `interfaces`, `routing_table` and `uptime`. Only SONiC supports `interface_addresses`. The service checks the platform allowlist and delegates to the existing strict SSH client. Request bodies cannot override targets, credentials or command text.

A completed request returns HTTP 201 even when the target refuses the connection or times out. Inspect `status` for the network outcome. Errors use `{"error":{"status":404,"message":"Device not found."}}`. Missing resources return 404, invalid or unsupported requests 422, exhausted capacity 429, and unavailable storage 503. A database failure after a check can prevent recording that outcome.

### Architecture and security

- `src/netops_ai/backend/` separates FastAPI routes and Pydantic schemas from the diagnostic service, repository, SQLAlchemy models and database configuration. Synchronous handlers run in worker threads. The repository releases its read session before network I/O and opens a new transaction to record the outcome.
- `devices` stores an integer primary key, unique inventory ID, host, port, platform, username, credential reference and UTC creation time. `diagnostic_runs` references the device key, indexes device history and stores type, status, JSONB metrics, elapsed milliseconds and UTC start/end times.
- One API process admits up to four concurrent checks. Each worker has a 20-second communication timeout covering network execution and name resolution. Process creation, cleanup and database operations can add time to the HTTP request. On timeout, the API terminates the local Windows Job Object or Linux process group. Local termination cannot guarantee remote SSH process termination.
- Workers inherit only selected operating-system settings. SSH workers also receive SSH settings and the credentials referenced by the registered device.
- The API omits usernames and credential references. Authentication material stays outside the database. SSH history includes command ID, exit status and truncation when available. Remote output and raw exception details are excluded. Access logging is disabled by the local launcher.
- **Local development only.** Anyone with local access can invoke diagnostics. Authentication, authorization, least-privilege database roles and transport security are required before production deployment. Keep both services on loopback and protect the database volume and `.env`. Windows can use published lab ports. Private WSL lab addresses require separately verified reachability.

### Test and stop

The default suite uses in-memory SQLite and mocked backend networking. With PostgreSQL running, use a database account allowed to create schemas for the opt-in migration test. It upgrades and downgrades a unique schema in a rolled-back transaction. Device I/O remains mocked. For a live persistence check, run the TCP example above, restart only the API and retrieve the same run ID.

```powershell
python -m pytest -q
python -m ruff check .
python -m alembic check
$env:NETOPS_TEST_POSTGRES = '1'
try { python -m pytest -q -m postgres } finally { Remove-Item Env:NETOPS_TEST_POSTGRES }
```

Stop Uvicorn with Ctrl+C, then run `docker --context desktop-linux compose down` to retain the named volume. Back up the database before a schema rollback. `python -m alembic downgrade base` drops the inventory and history tables.

## Root cause analysis

Use `POST /devices/{device_id}/analysis` with no body after importing the device. In [Swagger UI](http://127.0.0.1:8000/docs), select the analysis operation and supply only the inventory ID. With the local API running, the following PowerShell example reads saved evidence.

```powershell
$api = 'http://127.0.0.1:8000'
$report = Invoke-RestMethod "$api/devices/local-linux-1/analysis" -Method Post
$report | ConvertTo-Json -Depth 8
$report.evidence | ForEach-Object { Invoke-RestMethod "$api/diagnostics/$($_.run_id)" }
```

The endpoint returns 404 for an unregistered ID, 422 for extra inputs, and 200 with missing information for an empty or stale history. It does not initiate checks, store a new run, execute suggested commands or change device configuration.

### How to read a report

1. The repository reads up to 20 records for one device, newest completion first, and closes the session. The offline rules in `backend/analysis.py` use only checks from the last 15 minutes. They ignore future timestamps.
2. `evidence` identifies observed outcomes by run ID and completion time. `possible_root_causes` links each hypothesis to supporting IDs, severity, confidence and a suggested check. `recommended_steps` and `missing_information` summarize what an operator can verify. Severity indicates troubleshooting priority. Confidence describes support for the hypotheses and is qualitative.
3. The rules distinguish name resolution errors, connection refusals, timeouts, SSH authentication and host-key errors, packet loss, delay, interface state and route changes. Any reported loss and a mean ICMP round-trip time of at least 100 ms are investigation thresholds. They are not device-specific service guarantees.
4. More recent outcomes take precedence. Conflicting evidence lowers confidence and disables external interpretation. A silent ping alone cannot establish a device outage. A previously observed IPv4 default route disappearing from a complete later snapshot warrants review. A network may intentionally operate without a default route.

### Example scenarios

These examples use synthetic persisted records from the offline tests. IDs refer to the example records only.

| Recent evidence | Analysis | Recommended check |
| --- | --- | --- |
| #31 no ICMP reply, #32 TCP timeout | High severity, medium confidence. Filtering, a path outage or device unavailability could explain both failures. | Check management routing and reachability from a trusted location. |
| #47 no ICMP reply, #48 TCP success | Warning, low confidence. TCP reached a listener despite ICMP silence. | Review ICMP policy and the return path. |
| #71 IPv4 default present, #72 complete table with only a connected prefix | Warning, medium confidence. Destinations without a specific route may have lost connectivity. | Confirm whether the previous default route is still required. |

### SSH evidence and privacy

`network/ssh_parsing.py` handles existing Linux and SONiC commands inside the worker. It adds selected interface states, addresses, IPv4 prefixes, gateways, kernel or build version, SONiC commit prefix and uptime in minutes to the existing JSON result. No database migration or backfill is required. Local IP addresses and routes are operationally sensitive. Protect database access.

- Administrative state comes from explicit link flags. Linux brief address output normally leaves it unknown. The parser ignores MACs, hostnames, arbitrary configuration, stderr and free text.
- Parsing is limited to 32,768 characters, 64 nonempty lines, 512 characters per line and eight addresses per interface. Recognized fields in partial results may support positive observations. Missing routes require complete snapshots.
- Unsupported platforms, truncated output and partially recognized rows are flagged. Unrecognized output retains the same metadata-only format as older records. Analysis reports these gaps. Cisco IOS structured parsing, custom interface names, multipath routes and localized output have limited or no support.

### Optional model-assisted summary

The default `source` is `deterministic`. Offline analysis needs no key or internet access. To explicitly enable external requests, set the following in the ignored `.env` or process environment and restart the local API. Only enable an endpoint you trust. Requests may incur provider charges.

| Setting | Purpose |
| --- | --- |
| `NETOPS_LLM_ENABLED` | Set to `true` to opt in. Defaults to `false`. |
| `NETOPS_LLM_ENDPOINT` | Full Chat Completions endpoint. Defaults to `https://api.openai.com/v1/chat/completions`. Remote providers require HTTPS. HTTP is restricted to loopback. |
| `NETOPS_LLM_MODEL` | Required model name supporting JSON object responses and `max_completion_tokens`. |
| `NETOPS_LLM_API_KEY` | Required provider key, supplied through a protected environment. Never add it to the example file. |
| `NETOPS_LLM_TIMEOUT` | Socket timeout in seconds, from 0.5 to 15, default 5. This is not an overall HTTP deadline. |

The provider receives up to four candidate explanations with locally generated observations, possible causes, priorities and checks. Device identifiers, timestamps, addresses, credentials, topology details, record IDs and raw diagnostic text are excluded from the model input. The provider key is used only for HTTP authentication.

The model selects and orders supplied sentences to explain the evidence. The API checks each sentence against the allowed observations, hypotheses and matching actions. An accepted summary sets `source` to `llm_assisted`. The local engine retains control of evidence IDs, severity, confidence and recommendations. Empty, conflicting or unsupported evidence, provider failures and invalid responses use the deterministic report. Requests are limited to 8 KiB and responses to 16 KiB with a 300-token completion budget. There are no redirects or automatic retries.

Run `python -m pytest tests/test_ssh_parsing.py tests/test_analysis.py tests/test_analysis_api.py` for synthetic parser, correlation, API and mock provider scenarios. No live lab or paid provider is required.

## Continuous Integration

GitHub Actions CI is configured in [`.github/workflows/ci.yml`](.github/workflows/ci.yml). On every `push` to any branch and every `pull_request` targeting `main`, it runs on `ubuntu-latest` across a Python `3.11` and `3.12` matrix to install `.[dev]`, lint with `ruff check .`, and run `pytest -v`.

A separate Python 3.12 job starts a disposable PostgreSQL instance with a random password and runs the opt-in migration and persistence test. Live lab checks stay outside CI.
