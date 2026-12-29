# Synthetic Examples

All examples in this directory are 100% synthetic and contain zero real credentials or personal paths.

- `lean_tools.json`: Compact 3-tool MCP `tools/list` export (`workspace` server) with bounded retrieval parameters that stays well within all token, verbosity, schema-depth, and payload budgets (`PASS`, exit `0`).
- `bloated_tools.json`: Synthetic multi-server MCP catalog (`crm` + `infra`) illustrating monolithic tool schemas, verbose descriptions, deep JSON Schema nesting, excessive parameters, a duplicate tool name (`fetch_record`), and a missing description—triggering `MTB001`–`MTB005` cleanly (`OVER_BUDGET`, exit `1`).
- `connector_skills.json`: Synthetic catalog combining MCP helpdesk tools and auto-injected connector skill manifests (`workspace_suite`, `calendar_plugin`, and disabled `legacy_sync`)—demonstrating `MTB007` (connector skill token bloat) and `MTB008` (unbounded bulk-retrieval tool schema).
- `unbounded_resources.json`: Synthetic filesystem MCP catalog combining an unbounded `read_media_file` tool, a bounded `read_file` tool (`head`/`tail`), an 8 MiB `image/png` resource whose base64 wire payload exceeds the 10 MiB transport limit, a `file://` binary resource missing `size` metadata, and a small bounded `text/plain` resource—demonstrating `MTB009`.
- `skills/`: Synthetic Markdown Agent Skills (`lean/SKILL.md`, `bloated/SKILL.md`, `overlap/SKILL.md`) paired with `skills/tools.json`—demonstrating `MTB010` always-on frontmatter vs on-demand body token accounting and explicit Skill-vs-MCP overlap (`INFO`).
- `demo.gif`: 10-second animated terminal demo rendered from verbatim `mcp-schema-budget audit examples/lean_tools.json` and `mcp-schema-budget audit examples/bloated_tools.json --max-total-tokens 600` runs.
