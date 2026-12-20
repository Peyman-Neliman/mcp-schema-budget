# Synthetic Examples

All examples in this directory are 100% synthetic and contain zero real credentials or personal paths.

- `lean_tools.json`: Compact 3-tool MCP `tools/list` export (`workspace` server) that stays well within all token, verbosity, and schema-depth budgets (`PASS`, exit `0`).
- `bloated_tools.json`: Synthetic multi-server MCP catalog (`crm` + `infra`) illustrating monolithic tool schemas, verbose descriptions, deep JSON Schema nesting, excessive parameters, a duplicate tool name (`fetch_record`), and a missing description—triggering `MTB001`–`MTB005` cleanly (`OVER_BUDGET`, exit `1`).
- `demo.gif`: 10-second animated terminal demo rendered from verbatim `mcp-tool-budget audit examples/lean_tools.json` and `mcp-tool-budget audit examples/bloated_tools.json --max-total-tokens 600` runs.
