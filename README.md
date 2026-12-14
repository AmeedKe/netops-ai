# NetOpsAI

AI-powered network automation, testing, and troubleshooting platform built with Python.

> **Project status:** Initial package foundation (`v0.1.0`). Networking, API, database, and AI troubleshooting modules will be added incrementally.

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

1. **Project Foundation:** `src/` package layout, `pyproject.toml`, `.gitignore`, smoke test, and documentation.
2. **Continuous Integration (Current):** GitHub Actions workflow running `ruff` and `pytest` across Python 3.11 and 3.12.
3. **Configuration & Logging:** Typed settings loader (environment-based, no hardcoded secrets) and structured logging.
4. **Network Device / SSH Abstraction:** Clean connection interface with mocked unit tests and safe local/lab targets.
5. **Automated Network Checks & Diagnostics:** Deterministic health/state parsers and verification rules.
6. **FastAPI & PostgreSQL Persistence:** REST API endpoints and database models/migrations.
7. **AI Troubleshooting Layer:** Provider-agnostic LLM analysis over collected telemetry.
8. **Containerization & Lab:** Dockerfile and Containerlab test topology.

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
