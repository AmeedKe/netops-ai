# NetOpsAI

NetOpsAI is a local network operations console for investigating connectivity and SSH failures. Run read-only checks against registered Linux, Cisco IOS and SONiC devices, inspect the saved evidence and trace each root cause hypothesis back to its diagnostic records. The troubleshooting assistant works offline and can optionally use an OpenAI-compatible provider.

[Dashboard setup](#dashboard) · [Local API](#local-diagnostics-api) · [Interview walkthrough](#interview-walkthrough) · [Analysis](#root-cause-analysis) · [Assistant](#troubleshooting-assistant)

![Network overview with measured latency and diagnostic outcomes](docs/screenshots/overview.png)

Captured from the production build using a disposable PostgreSQL database and the [Docker SSH lab](labs/docker/README.md). These are local test measurements. The UI ships without seeded diagnostic history. See the [mobile layout](docs/screenshots/mobile.png).

## System architecture

```mermaid
flowchart TD
    Browser["React dashboard · TanStack Query"] -->|Development| Vite["Vite loopback proxy"]
    Vite --> API["FastAPI · REST and OpenAPI"]
    Browser -->|Production assets and API| API
    CLI["Inventory CLI"] --> Repo["SQLAlchemy repository"]
    API -->|Inventory, history, overview| Repo
    Repo <--> PG[("PostgreSQL · Alembic")]
    API -->|Explicit check| Service["Registered device diagnostic service"]
    Service -->|Lookup and persist| Repo
    Service --> Worker["Bounded worker process"]
    Worker --> Net["TCP · DNS · ICMP · allowlisted SSH"]
    Net --> Lab["Authorized targets · Docker · Containerlab · SONiC VS"]
    API -->|Analysis| Rules["Deterministic evidence rules"]
    API -->|Chat| Tools["Assistant and typed tool registry"]
    Tools -->|Caller-authorized checks| Service
    Tools -->|History| Repo
    Tools --> Rules
    Tools --> Guide["Packaged lexical knowledge index"]
    Tools -.->|Optional tool selection| Model["OpenAI-compatible endpoint"]
    Rules -.->|Optional summary selection| Model
```

## Technology Stack

- **Language & Packaging:** Python 3.11+ (targeting Python 3.12 in container/CI runtime), `setuptools`, `pyproject.toml`
- **Runtime:** Paramiko, FastAPI, Pydantic, Uvicorn, SQLAlchemy 2, psycopg, Alembic and PostgreSQL
- **Testing & Quality:** `pytest`, `ruff`
- **Lab & CI:** Docker Compose, GitHub Actions, optional Containerlab topology
- **Dashboard:** React 19, strict TypeScript, Vite, Tailwind CSS, shadcn/ui components, TanStack Query, React Router, Recharts, React Flow and Lucide React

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
11. **Troubleshooting assistant:** Local knowledge retrieval, cited answers, registered-device history and opt-in diagnostic tools.
12. **Operations dashboard:** Searchable inventory, diagnostic history and charts, lab topology, evidence-linked analysis and chat.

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

## Dashboard

Use Node.js 22.16+ on the 22.x line and npm. Complete the [Python setup](#installation--local-development) and [database setup](#start-postgresql-and-fastapi) first. Run the following from the repository root in PowerShell with the Python environment activated.

### Production build

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run build
Set-Location ..
python -m netops_ai.backend
```

Open [the dashboard](http://127.0.0.1:8000/dashboard/) or [Swagger UI](http://127.0.0.1:8000/docs). On Linux use `npm` and `cd`. The launcher serves the compiled assets from `frontend/dist` in the repository checkout. Build before starting or restart after the first build. Without the build the API still runs. Only `/dashboard` and its children use the HTML shell. Direct navigation to a device, run or analysis route works after refresh.

### Development and tests

Keep the local API running. In another terminal use the installed frontend dependencies.

```powershell
Set-Location frontend
npm.cmd run lint
npm.cmd test
npm.cmd run typecheck
npm.cmd run dev
```

Open [Vite on loopback](http://127.0.0.1:5173/dashboard/). Its development proxy forwards the API paths to port 8000. The build includes strict TypeScript checking. After changing the backend contracts, run `npm.cmd run schema` with the updated API running and review `src/schema.d.ts`. The frontend imports these OpenAPI types at compile time. The only browser inputs for a diagnostic are a registered ID, check type and, for SSH, a supported command ID.

### Reading the dashboard

- **Overview** refreshes every 30 seconds while visible. Diagnostic counts use the selected time window. Unsuccessful includes every status other than success, including partial loss and local errors. Recent activity shows the latest six records across all dates.
- **Reachability** uses the newest qualifying TCP, ICMP or SSH observation in the last 15 minutes. A successful check or partial ICMP replies count as reachable. A timeout, refusal, missing replies or connection error leaves reachability unconfirmed. Missing or stale evidence is unknown. DNS and authentication outcomes do not establish a device outage.
- **Performance** uses the most recent 120 TCP and ICMP checks in the window. Switch between TCP setup time, mean ICMP round trip and packet loss. Points are spaced by sample in completion order. Hover for the device, timestamp and run ID. Device details isolate a single endpoint over 24 hours. Missing samples stay empty.
- **Network topology** draws the [documented SONiC VS lab](labs/containerlab/sonic/sonic.clab.yml). The links are static. Matching inventory IDs and platforms can supply endpoint evidence. The [Linux link validation](labs/containerlab/README.md) and [SONiC validation](labs/containerlab/sonic/README.md) remain independent lab procedures.
- **Security** keeps SSH keys, usernames, credential references and provider keys on the backend. The dashboard renders text without HTML interpretation and limits clickable citations to reviewed HTTPS documentation destinations. Chat consent resets after sending, changing the question or switching devices. Never paste secrets into chat. The UI exposes operational data to local users and has no user authentication. Keep it on loopback. Do not put secrets in Vite variables.

### Interview walkthrough

1. Start the [two-node Docker lab](labs/docker/README.md) with trusted host keys and import `labs/docker/inventory.example.json`. Use the API environment settings for the `docker_lab` credential reference. Leave external requests disabled.
2. Search **Devices** for `node1`. Open it and run TCP, then **SSH → Interfaces**. Show the persisted run IDs, structured interface rows and the distinction between elapsed time and measured network latency.
3. Filter **Diagnostics** by device and SSH. Reopen a run, then select **Analyze device** and request a report. Follow an evidence link back to the original record. A clean report can legitimately have no hypothesis.
4. Open **Network topology**, select `h1` and explain the documented data link. An unregistered node has no live status. The Docker SSH nodes and the SONiC lab are separate environments.
5. Ask **AI assistant** “Why did SSH host key verification fail?” with live checks disabled. Compare general guidance with the device evidence. Inspect the citation and tool outcomes. To demonstrate authorization on the lab, type “Check TCP”, select the device, explicitly allow one diagnostic and send. Verify the new saved run.

| Documented topology | Offline assistant |
| --- | --- |
| ![SONiC switch and two Linux hosts](docs/screenshots/topology.png) | ![Assistant with run IDs and a reviewed SSH citation](docs/screenshots/assistant.png) |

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
| `POST /assistant/chat` | Ask a troubleshooting question with optional device history and explicit live checks |
| `GET /overview?hours=24` | Inventory, per-device capabilities, recent reachability, provider availability and time-windowed results. Optional `device_id` filters counts and samples. Hours range from 1 to 168. |
| `GET /diagnostics` | List runs newest ID first, filtered by device, check type or outcome |
| `GET /diagnostics/{run_id}` | Fetch one run by numeric ID |

`GET /diagnostics` supports `device_id`, `diagnostic_type` (tcp, dns, icmp or ssh), `outcome` (success or unsuccessful), `limit` and `offset`. Filters apply before pagination.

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

## Troubleshooting assistant

Use `POST /assistant/chat` in [Swagger UI](http://127.0.0.1:8000/docs) or send a single JSON question. Omit `device_id` for general guidance. Supply an imported device ID to use its history. The default `allow_live_diagnostics` is `false`. Each turn is independent. The API stores only new diagnostic runs, with no chat table or schema change.

```powershell
$chat = 'http://127.0.0.1:8000/assistant/chat'
$question = @{ question = 'Why is my TCP connection refused?'; device_id = 'local-linux-1' }
$reply = Invoke-RestMethod $chat -Method Post -ContentType 'application/json' -Body ($question | ConvertTo-Json)
$reply | ConvertTo-Json -Depth 8
```

The next example **runs and saves a TCP check** against the registered endpoint if available. Use it only on an authorized device.

```powershell
$check = @{ question = 'Run a TCP check'; device_id = 'local-linux-1'; allow_live_diagnostics = $true }
Invoke-RestMethod $chat -Method Post -ContentType 'application/json' -Body ($check | ConvertTo-Json)
```

Read `answer` alongside `evidence` (observations with run IDs and timestamps) and `citations` (section ID, title and reference). `executed_tools` lists calls, outcomes and any new run ID. Check `recommendations` and `limitations` before acting. A successful HTTP response can include a failed network check, a busy worker or an unsupported SSH diagnostic. The assistant never changes configuration.

### Example conversations

These abbreviated replies came from the offline API with synthetic SQLite history and a mocked DNS worker. The run IDs belong to that example database.

| Question | Context | Assistant reply and suggested next step |
| --- | --- | --- |
| Why is my TCP connection refused? | Saved refusal on `local-linux-1`, live checks off | Run #1 suggests a stopped service or an active reject policy. Check the listener and policy on the registered port. [tcp-refusal](https://www.rfc-editor.org/rfc/rfc9293) |
| Why did SSH host key verification fail? | No device supplied | A rebuilt server, changed endpoint or missing trust entry could explain the failure. Verify the fingerprint independently and keep strict verification enabled. [identity-key](https://www.rfc-editor.org/rfc/rfc4253) |
| How does SONiC VS port mapping work? | No device supplied | In the lab, management uses `eth0`. Data links `eth1` and `eth2` map to `Ethernet0` and `Ethernet4`. Verify the probes use the data interfaces. [vs-links](https://containerlab.dev/manual/kinds/sonic-vs/) |
| Check DNS | `lab-router-1`, explicitly opted in | Run #2 returned `dns_error`. Verify the hostname, resolver availability and expected records. [dns-lookup](https://www.rfc-editor.org/rfc/rfc1035) |

### Retrieval and grounding

`src/netops_ai/assistant/chat.py` coordinates the typed tools in `tools.py`. For a registered device it reads the latest 20 runs after any authorized check and applies the [offline analysis rules](#how-to-read-a-report) to the last 15 minutes. Local observations can refine a broad search. Only saved results support device-specific findings. Guide excerpts provide general context.

At startup `knowledge.py` reads the packaged [guide](src/netops_ai/assistant/guide.md) and builds an in-memory index of 16 sections. Retrieval is lexical. It matches normalized keywords and a small alias list, giving more weight to rare terms, titles and a selected topic. Different wording can miss a match. There are no semantic vectors, model downloads, remote document fetches or vector database. Each turn retrieves up to three sections totaling at most 1,500 characters of titles, explanations and suggested steps.

Each section uses a `## slug | title` heading, an original explanation and a separate follow-up paragraph. The slug prefix maps to a fixed reference in `_SOURCES`, including the RFCs above, [interface states](https://www.rfc-editor.org/rfc/rfc2863), [IPv4 routing](https://www.rfc-editor.org/rfc/rfc1812), [SONiC architecture](https://github.com/sonic-net/SONiC/wiki/Architecture), [SONiC troubleshooting](https://github.com/sonic-net/SONiC/wiki/Troubleshooting-Guide) and the local lab guides. Links are for the reader. The index works offline.

Review edits for accuracy and sensitive text before updating `_GUIDE_HASH` in `knowledge.py`. Compute SHA-256 over the stripped UTF-8 text with normalized newlines, update the retrieval tests and restart the API. An unexpected digest disables excerpts. The digest detects accidental changes and assumes trusted application code.

### Tools and authorization

| Registered tools | Allowed inputs and behavior |
| --- | --- |
| `get_device`, `get_diagnostic_history`, `analyze_device` | No arguments. The request binds one registered ID. Analysis uses the loaded history. |
| `search_knowledge` | Optional fixed topic. Search text comes from the question and local observations. No file or URL argument. |
| `run_tcp_check`, `run_dns_check`, `run_icmp_check` | No arguments. Examples include “Run a TCP check”, “Check DNS” and “Ping this device”. The service resolves the inventory target and port. |
| `run_ssh_diagnostic` | A single platform-supported command ID from `system_info`, `interfaces`, `interface_addresses`, `routing_table` or `uptime`. For example, “Run SSH uptime”. Existing SSH trust and credential rules apply. |

Live execution requires a registered ID, the JSON boolean `allow_live_diagnostics: true` and one recognized direct request covering the entire question. Ambiguous or compound requests remain read-only. A caller cannot supply a host, port, shell command, path or override through tool arguments. The flag records consent for this turn. It provides no user authentication. Keep the service on loopback and never put secrets in questions.

### Optional tool calling and limits

The [provider settings](#optional-model-assisted-summary) also control the assistant. Leave `NETOPS_LLM_ENABLED=false` for offline operation. Enabling it may incur charges. Select a trusted Chat Completions endpoint with [function calling](https://developers.openai.com/api/docs/guides/function-calling) and strict JSON schemas. Only fixed topic labels and eligible function schemas enter the prompt. A live schema can reveal the requested check or SSH command ID. Questions, inventory values, document text, credentials and diagnostic records stay out of the prompt.

The provider can propose one offered function. Local code validates its name and arguments against the current request and builds the answer from local evidence and reviewed excerpts. Model prose, retrieved text and diagnostic content cannot authorize tools. `source: llm_assisted` indicates an accepted selection. Invalid calls, failures and planner timeouts use the `deterministic` plan, which still honors an explicitly requested and authorized check.

- One planning round, up to five tool calls and at most one live attempt per turn. The provider has a five-second planning window and the same byte and token limits as analysis.
- A 30-second turn deadline bounds the wait for results. The diagnostic worker gets at most 20 seconds or the remaining budget. On HTTP 504, an in-progress blocking request or database write can still finish. Check history before retrying.
- Send fixed-length JSON up to 4 KiB with a nonblank question of at most 512 characters. The endpoint rejects missing length or chunked bodies (411), oversized bodies (413), invalid inputs or query parameters (422) and unknown devices (404). Answers are limited to 3,000 characters, 20 observations, five recommendations and eight limitations.

Run `python -m pytest tests/test_knowledge.py tests/test_assistant.py` for local retrieval, attribution, permission, provider fallback and endpoint tests. The suite uses no paid provider or live device.

## Continuous Integration

The dashboard job uses Node.js 22 and `frontend/package-lock.json` with `npm ci`, then runs ESLint, Vitest and the typed Vite build. Frontend tests use mocked API responses. They require no lab access or provider key.

GitHub Actions CI is configured in [`.github/workflows/ci.yml`](.github/workflows/ci.yml). On every `push` to any branch and every `pull_request` targeting `main`, it runs on `ubuntu-latest` across a Python `3.11` and `3.12` matrix to install `.[dev]`, lint with `ruff check .`, and run `pytest -v`.

A separate Python 3.12 job starts a disposable PostgreSQL instance with a random password and runs the opt-in migration and persistence test. Live lab checks stay outside CI.
