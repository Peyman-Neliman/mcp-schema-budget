"""Allow execution via `python -m mcp_tool_budget`."""

from __future__ import annotations

from mcp_tool_budget.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
