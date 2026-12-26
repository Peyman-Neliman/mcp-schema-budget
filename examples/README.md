# Synthetic Examples

All examples in this directory are 100% synthetic and contain zero real credentials or personal paths.

- `lean_tools.json`: Compact 3-tool MCP `tools/list` export (`workspace` server) with bounded retrieval parameters that stays well within all token, verbosity, schema-depth, and payload budgets (`PASS`, exit `0`).
- `bloated_tools.json`: Synthetic multi-server MCP catalog (`crm` + `infra`) illustrating monolithic tool schemas, verbose descriptions, deep JSON Schema nesting, excessive parameters, a duplicate tool name (`fetch_record`), and a missing description—triggering `MTB001`–`MTB005` cleanly (`OVER_BUDGET`, exit `1`).
- `connector_skills.json`: Synthetic catalog combining MCP helpdesk tools and auto-injected connector skill manifests (`workspace_suite`, `calendar_plugin`, and disabled `legacy_sync`)—demonstrating `MTB007` (connector skill token bloat) and `MTB008` (unbounded bulk-retrieval tool schema).
- `demo.gif`: 10-second animated terminal demo rendered from verbatim `mcp-schema-budget audit examples/lean_tools.json` and `mcp-schema-budget audit examples/bloated_tools.json --max-total-tokens 600` runs.
