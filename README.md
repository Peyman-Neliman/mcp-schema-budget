# mcp-schema-budget

[![CI](https://github.com/Peyman-Neliman/mcp-schema-budget/actions/workflows/ci.yml/badge.svg)](https://github.com/Peyman-Neliman/mcp-schema-budget/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/Peyman-Neliman/mcp-schema-budget/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-brightgreen.svg)](https://github.com/Peyman-Neliman/mcp-schema-budget/blob/main/pyproject.toml)

**Offline, read-only CLI auditing MCP `tools/list` JSON and server configs for tool-schema token bloat, verbose descriptions, and context budget thresholds.**

![mcp-schema-budget terminal demo](https://raw.githubusercontent.com/Peyman-Neliman/mcp-schema-budget/main/examples/demo.gif)

---

## Why mcp-schema-budget?

Every enabled Model Context Protocol (MCP) server injects its full `tools/list` JSON schemas into the LLM system prompt on **every single turn**:

- A handful of monolithic "mega-tools" with 15+ parameters, deep JSON Schema nesting, and prose-length descriptions can silently burn **4,000–25,000+ tokens** before the user types a single word.
- Duplicate tool names across servers degrade tool-selection reliability, while missing descriptions leave models guessing.
- CI pipelines rarely enforce token budgets on MCP tool definitions until latency and context-window costs spike in production.

`mcp-schema-budget` audits MCP JSON exports and `mcpServers` configs **100% offline and read-only**—zero network calls, zero tokenizer downloads, zero server spawning, zero runtime dependencies—and emits crisp terminal tables, schema-versioned JSON, or GitHub Code Scanning SARIF 2.1.0.

---

## Installation

Requires Python `>=3.10` (stdlib only):

```powershell
pip install mcp-schema-budget

# Or install directly from a local checkout:
pip install .
```

---

## Quickstart

```powershell
# Audit a clean MCP tools/list export against default budgets (4,000 tokens / 128k ctx)
mcp-schema-budget audit examples/lean_tools.json

# Enforce a strict 600-token total budget across a multi-server catalog
mcp-schema-budget audit examples/bloated_tools.json --max-total-tokens 600

# Audit multiple files (including mcpServers config JSON) and show only the top 5 heaviest tools
mcp-schema-budget audit server_a_tools.json server_b_tools.json mcp_config.json --top 5

# Emit schema-versioned JSON or GitHub Code Scanning SARIF 2.1.0 in CI
mcp-schema-budget audit examples/bloated_tools.json --format json
mcp-schema-budget audit examples/bloated_tools.json --format sarif --strict

# List all built-in diagnostic rules (MTB001-MTB006)
mcp-schema-budget rules
```

### Supported Input Formats (UTF-8 BOM Safe)

| Format | JSON Structure | What Is Audited |
| :--- | :--- | :--- |
| Raw `tools/list` | `{"tools": [...]}` | Every tool's tokens, bytes, chars, parameters, nesting depth, and descriptions |
| JSON-RPC 2.0 envelope | `{"jsonrpc": "2.0", "result": {"tools": [...]}}` | Unwraps `result.tools` automatically |
| Multi-server catalog | `{"servers": {"name": {"tools": [...]}}}` | Per-server breakdown + cross-server duplicate tool name detection |
| MCP server config | `{"mcpServers": {"name": {...}}}` | Server count + sanitized static registration & config overhead (never prints secrets) |

### Exit Codes

| Exit Code | Meaning |
| :---: | :--- |
| `0` | Within token budget and no error findings (warnings allowed unless `--strict`) |
| `1` | Over `--max-total-tokens`, any `ERROR` finding (`MTB001`/`MTB002`), or any warning under `--strict` |
| `2` | Operational or input error (missing file, malformed JSON, unsupported shape, invalid threshold flag) |

---

## Verified Live CLI Output

All outputs below were captured verbatim from running `mcp-schema-budget`.

### 1. Clean Lean Toolset (`PASS`, `exit 0`)

```powershell
mcp-schema-budget audit examples/lean_tools.json
```

<!-- verify-cli: audit examples/lean_tools.json -->
```text
mcp-schema-budget v0.1.0 | files=1 | servers=1 | tools=3 | tokens=276/4,000 (0.22% of 128k ctx)
------------------------------------------------------------------------------
TOOL            SERVER     TOKENS  PARAMS  DEPTH  BYTES  STATUS
------------------------------------------------------------------------------
read_file       workspace     100       3      1    395  OK
search_code     workspace      99       3      1    402  OK
list_directory  workspace      77       2      1    325  OK
------------------------------------------------------------------------------
TOTAL           1 server      276       8      1  1,122  PASS
PASS: Within budget (276/4,000 tokens, 0.22% of 128k ctx); 0 error(s), 0 warning(s).
```

### 2. Bloated Multi-Server Catalog (`OVER_BUDGET`, `exit 1`)

```powershell
mcp-schema-budget audit examples/bloated_tools.json --max-total-tokens 600
```

<!-- verify-cli: audit examples/bloated_tools.json --max-total-tokens 600 -->
```text
mcp-schema-budget v0.1.0 | files=1 | servers=2 | tools=4 | tokens=4,084/600 (3.19% of 128k ctx)
------------------------------------------------------------------------------
TOOL                      SERVER     TOKENS  PARAMS  DEPTH   BYTES  STATUS
------------------------------------------------------------------------------
query_enterprise_records  crm         1,959      21      6   8,581  OVER
deploy_cloud_pipeline     infra       1,935      12      2   8,295  OVER
fetch_record              crm           123       3      1     504  WARN
fetch_record              infra          67       2      1     266  WARN
------------------------------------------------------------------------------
TOTAL                     2 servers   4,084      38      6  17,646  OVER

SEVERITY  RULE    TARGET                    MESSAGE
-----------------------------------------------------------------------------------------------------------
ERROR     MTB001  <total>                   Total 4,084 tokens exceeds budget 600 (+3,484).
ERROR     MTB002  deploy_cloud_pipeline     1,935 tokens exceeds per-tool cap 500.
ERROR     MTB002  query_enterprise_records  1,959 tokens exceeds per-tool cap 500.
WARNING   MTB003  query_enterprise_records  Verbose description (tool=472, 1 param max=322 > 300 chars).
WARNING   MTB004  query_enterprise_records  Excessive schema complexity (21 params > 12, depth 6 > 4).
WARNING   MTB005  fetch_record              Duplicate tool name (2 occurrences across servers: crm, infra).
WARNING   MTB005  fetch_record              Missing tool description.
-----------------------------------------------------------------------------------------------------------
OVER_BUDGET: 4,084/600 tokens (3.19% of 128k ctx) | 3 error(s), 4 warning(s).
```

### 3. Built-In Diagnostic Rules (`rules`)

```powershell
mcp-schema-budget rules
```

<!-- verify-cli: rules -->
```text
RULE    SEVERITY  CATEGORY    TITLE
------------------------------------------------------------------------------
MTB001  ERROR     budget      Total tool-schema token budget exceeded
MTB002  ERROR     budget      Single tool definition exceeds per-tool token cap
MTB003  WARNING   verbosity   Verbose tool or parameter description
MTB004  WARNING   complexity  Excessive parameters or deeply nested JSON schema
MTB005  WARNING   hygiene     Duplicate tool name or missing description
MTB006  WARNING   context     High context-window share consumed by tool schemas
```

---

## Diagnostic Rules

| Rule | Default Severity | Threshold Flag(s) | Default | What It Checks |
| :---: | :---: | :--- | :---: | :--- |
| `MTB001` | `ERROR` | `--max-total-tokens` | `4000` | Combined estimated tokens across all audited tools and active server configs |
| `MTB002` | `ERROR` | `--max-tool-tokens` | `500` | Single tool definition exceeding per-tool token cap |
| `MTB003` | `WARNING` | `--max-desc-chars` | `300` | Verbose tool or parameter descriptions exceeding character cap |
| `MTB004` | `WARNING` | `--max-params`, `--max-depth` | `12`, `4` | Excessive top-level parameters or deeply nested JSON Schema |
| `MTB005` | `WARNING` | — | — | Duplicate tool names across servers/files or missing descriptions |
| `MTB006` | `WARNING` | `--context-window`, `--max-context-pct` | `128000`, `5.0%` | High share of the target context window consumed by tool schemas |

---

## Deterministic Offline Token Estimation

`mcp-schema-budget` uses a transparent, deterministic offline BPE-style heuristic (`deterministic-bpe-heuristic-v1`) over canonical compact JSON (`json.dumps(..., separators=(",", ":"))`) combining:

- Compact JSON structural punctuation merging (`{"`, `":"`, `","`, `"}`, etc.),
- CamelCase and snake_case subword chunking,
- 1–3 digit numeric chunking and multi-byte UTF-8 scaling,
- Reported alongside exact compact **JSON bytes** and **character counts**.

Because it requires zero external tokenizer files or API calls, estimates are 100% reproducible across Windows, Linux, and macOS CI runners. Actual provider token counts (`cl100k_base`, `o200k_base`, Claude, Gemini) may vary slightly due to provider-specific tool wrapper framing.

---

## Security & Privacy Guarantees

- **Strictly offline & read-only:** Never makes network calls, never spawns MCP servers, never reads external user paths automatically, and never writes files.
- **Secret & home-path redaction:** Secret-like assignments (`KEY`, `TOKEN`, `SECRET`, `PASS`, `AUTH`, `CREDENTIAL`, `BEARER`, `PRIVATE`, `DSN`, `WEBHOOK`, `COOKIE`), auth headers, URL credentials, provider token formats, and local home paths (`C:\Users\<name>`, `/home/<name>`, `/Users/<name>`) are scrubbed before printing in `table`, `json`, `sarif`, and `stderr`. See [`SECURITY.md`](SECURITY.md).

---

## Roadmap to `v1.0.0`

- **`v0.1.0`:** Core `audit`, `rules`, and `version` CLI; raw `tools/list`, JSON-RPC 2.0, multi-server catalog, and `mcpServers` config support; deterministic offline estimator; `MTB001`–`MTB006`; `table`/`json`/`sarif` outputs.
- **`v0.2.0`:** Baseline diffing (`mcp-schema-budget diff base.json head.json`) to catch per-PR token regressions and schema bloat deltas in CI.
- **`v0.5.0`:** Optional config file (`mcp-schema-budget.toml`) for per-server budgets, allowlists, and custom provider framing profiles.
- **`v1.0.0`:** Stabilized `schema_version: "1.0"` JSON contract and long-term SemVer guarantee.

---

## License

[MIT](LICENSE) © 2026 Peyman-Neliman
