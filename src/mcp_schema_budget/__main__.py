"""Allow execution via `python -m mcp_schema_budget`."""

from __future__ import annotations

from mcp_schema_budget.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
