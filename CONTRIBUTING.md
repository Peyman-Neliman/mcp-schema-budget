# Contributing to mcp-schema-budget

Thank you for contributing to **mcp-schema-budget**!

## Development Setup

Requires Python `>=3.10`. Use an isolated virtual environment:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

## Running Local Verification

```powershell
$env:PYTHONUTF8 = "1"
.venv\Scripts\ruff.exe check .
.venv\Scripts\ruff.exe format --check .
.venv\Scripts\mypy.exe --strict src tests
.venv\Scripts\pytest.exe --cov=src/mcp_schema_budget --cov-report=term-missing --cov-fail-under=90
.venv\Scripts\pip-audit.exe --local --skip-editable
```

## Contribution Guidelines

1. Keep runtime dependencies at **zero** (Python standard library only).
2. Preserve strict read-only behavior (zero network calls, zero subprocess spawning, zero filesystem writes).
3. Ensure all user paths and secret-like strings pass through `redactor.py` and add canary non-leak tests for any new output field.
4. Keep every rule (`MTB001`–`MTB006` and future rules) deterministic across Windows, Linux, and macOS.
