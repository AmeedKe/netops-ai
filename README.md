# NetOpsAI

AI-powered network automation, testing, and troubleshooting platform built with Python.

> **Project status:** Phase 2 (`v0.1.0`) — Package foundation, GitHub Actions CI, and the standard-library Network Connectivity Engine are implemented. SSH, FastAPI, PostgreSQL, Docker, Containerlab, and AI troubleshooting modules are planned.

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
- **Testing & Quality:** `pytest`, `ruff`
- **Planned Core Stack:** FastAPI, PostgreSQL, SSH automation, Docker, Containerlab, GitHub Actions, LLM provider integration

## Development Roadmap

### Implemented
1. **Project Foundation:** `src/` package layout, `pyproject.toml`, `.gitignore`, `.gitattributes`, smoke test, and documentation.
2. **Continuous Integration:** GitHub Actions workflow running `ruff` and `pytest` across Python 3.11 and 3.12.
3. **Network Connectivity Engine:** TCP reachability checks (`check_tcp`), DNS resolution (`resolve_dns`), typed result models (`TcpCheckResult`, `DnsResolutionResult`, `ConnectionStatus`), input validation, and unit + loopback integration tests.

### Planned
4. **Configuration & Logging:** Typed settings loader (environment-based, no hardcoded secrets) and structured logging.
5. **Network Device / SSH Abstraction:** Clean connection interface with mocked unit tests and safe local/lab targets.
6. **Automated Network Checks & Diagnostics:** Deterministic health/state parsers and verification rules.
7. **FastAPI & PostgreSQL Persistence:** REST API endpoints and database models/migrations.
8. **AI Troubleshooting Layer:** Provider-agnostic LLM analysis over collected telemetry.
9. **Containerization & Lab:** Dockerfile and Containerlab test topology.

## Usage Examples

> **Note:** Only test local or explicitly authorized network targets.

```python
from netops_ai.network import check_tcp, resolve_dns

dns_result = resolve_dns("localhost")
print(dns_result.status, dns_result.ipv4_addresses, dns_result.ipv6_addresses)

tcp_result = check_tcp("127.0.0.1", 8080, timeout=2.0)
print(tcp_result.status, f"{tcp_result.connection_time_ms:.2f} ms", tcp_result.error)
```

**Known behavior and limitations:**
- When `host` is a hostname rather than an IP literal, `check_tcp()` performs name resolution via `socket.create_connection()`, so `connection_time_ms` may include resolution time and is not equivalent to ICMP latency.
- The `socket.create_connection()` `timeout` is not a guaranteed total operation deadline; multiple resolved addresses and name resolution may increase the overall duration.
- When multiple addresses are attempted, the reported exception may represent only the last failed connection attempt.
- `resolve_dns()` delegates to `socket.getaddrinfo()`, which uses the operating system's name resolution mechanism (including DNS, local hosts files, and caching).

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
