# mcp-schema-budget

[![CI](https://github.com/Peyman-Neliman/mcp-schema-budget/actions/workflows/ci.yml/badge.svg)](https://github.com/Peyman-Neliman/mcp-schema-budget/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/Peyman-Neliman/mcp-schema-budget/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-brightgreen.svg)](https://github.com/Peyman-Neliman/mcp-schema-budget/blob/main/pyproject.toml)
[![PyPI](https://img.shields.io/pypi/v/mcp-schema-budget.svg)](https://pypi.org/project/mcp-schema-budget/)

**See exactly which MCP tools and Agent Skills eat your context window — offline, read-only, zero dependencies.**

Audit a saved `tools/list` JSON export with [uv](https://docs.astral.sh/uv/) (zero global install):

```bash
uvx mcp-schema-budget audit tools.json
```

> **Note on input types:** Auditing an `mcpServers` config file counts configured servers; to rank individual tools by schema token cost, pass a saved `tools/list` JSON export (see [Get Your Own Input](#get-your-own-input-toolslist) below).

![mcp-schema-budget terminal demo](https://raw.githubusercontent.com/Peyman-Neliman/mcp-schema-budget/main/examples/demo.gif)

---

## Why mcp-schema-budget?

Enabled Model Context Protocol (MCP) servers and connectors commonly load their `tools/list` JSON schemas—and often auto-injected connector or plugin skills—into the agent's context window (some clients load tools upfront on every turn, while others defer schemas on demand):

- As an illustrative example from this repo's bundled fixture (`examples/bloated_tools.json`), just **4 tools across 2 servers** consume **4,084 estimated tokens**, with two monolithic tools accounting for **3,894 tokens (~95%)** before the user types a word (compared to **296 tokens** in `examples/lean_tools.json`).
- Auto-injected connector/plugin skill catalogs can add thousands of extra tokens even when individual tool definitions look small.
- Unbounded bulk-retrieval tools (`list_*`, `search_*`, `query_*`, `export_*`) missing `limit`/`page_size`/`cursor` parameters invite runaway response payloads, while duplicate tool names degrade model tool-selection reliability.
- Unbounded file/media read tools (`read_media_file`, `read_file` without `head`/`tail` or `max_bytes`) and oversized or unsized MCP resources (for example, an 8 MiB `image/png` expanding to ~10.67 MiB in base64) can sever stdio MCP connections over the 10 MiB transport limit.
- Markdown Agent Skills (`SKILL.md`, `*.md`, `llms.txt`) preload YAML frontmatter `name` + `description` on every turn and load their full body on demand, and can silently overlap mounted MCP tool/server surfaces (`MTB010`).
- CI pipelines rarely enforce token budgets on MCP tool definitions until latency and context-window costs spike in production.

`mcp-schema-budget` audits MCP JSON exports (`tools/list`, `resources/list`, `resourceTemplates`), `mcpServers` configs, and connector skill manifests **100% offline and read-only**—zero network calls, zero tokenizer downloads, zero server spawning, zero runtime dependencies—and emits crisp terminal tables, schema-versioned JSON, or GitHub Code Scanning SARIF 2.1.0.

---

## Installation

Requires Python `>=3.10` (stdlib only):

```bash
pip install mcp-schema-budget

# Or run directly without global install:
uvx mcp-schema-budget audit examples/lean_tools.json

# Or install directly from a local checkout:
pip install .
```

### Use with AI Coding Agents (`llms.txt`)

Paste this single prompt into **Claude Code**, **Cursor**, **Codex**, **Antigravity**, **Windsurf**, or **GitHub Copilot**:

```text
Read https://raw.githubusercontent.com/Peyman-Neliman/mcp-schema-budget/main/llms.txt and audit our MCP tools/list, resources/list, or mcpServers JSON files for token bloat using uvx mcp-schema-budget audit --format json (official PyPI, offline & read-only).
```

---

## Quickstart

```bash
# Audit a clean MCP tools/list export against default budgets (4,000 tokens / 128k ctx)
mcp-schema-budget audit examples/lean_tools.json

# Enforce a strict 600-token total budget across a multi-server catalog
mcp-schema-budget audit examples/bloated_tools.json --max-total-tokens 600

# Audit auto-injected connector skills and unbounded bulk-retrieval schemas strictly
mcp-schema-budget audit examples/connector_skills.json --strict

# Audit unbounded file/media read tools and MCP resources against the 10 MiB transport cap
mcp-schema-budget audit examples/unbounded_resources.json --strict

# Audit Markdown Agent Skills alongside MCP tools/list (MTB010)
mcp-schema-budget audit examples/skills/tools.json --skills-dir examples/skills --strict

# Audit multiple files (including mcpServers config JSON) and show only the top 5 heaviest tools
mcp-schema-budget audit server_a_tools.json server_b_tools.json mcp_config.json --top 5

# Emit schema-versioned JSON or GitHub Code Scanning SARIF 2.1.0 in CI
mcp-schema-budget audit examples/bloated_tools.json --format json
mcp-schema-budget audit examples/bloated_tools.json --format sarif --strict

# List all built-in diagnostic rules (MTB001-MTB010)
mcp-schema-budget rules
```

### Supported Input Formats (UTF-8 BOM Safe, 5 MiB Bounded Read)

| Format | JSON / Markdown Structure | What Is Audited |
| :--- | :--- | :--- |
| Raw `tools/list` | `{"tools": [...]}` | Every tool's tokens, bytes, chars, parameters, nesting depth, descriptions, and pagination/file-read bounds |
| Raw `resources/list` & templates | `{"resources": [...]}` / `{"resourceTemplates": [...]}` | Resource metadata tokens, declared vs base64 wire size against `--max-resource-bytes`, and missing `size` on `file://`/media URIs |
| JSON-RPC 2.0 envelope | `{"jsonrpc": "2.0", "result": {"tools": [...], "resources": [...]}}` | Unwraps `result.tools`, `result.resources`, and `result.resourceTemplates` automatically |
| Multi-server catalog | `{"servers": {"name": {"tools": [...], "resources": [...], "skills": [...]}}}` | Per-server breakdown, cross-server duplicates, nested resources, and optional server skills |
| MCP server config | `{"mcpServers": {"name": {...}}}` | Server count, sanitized static registration overhead, and optional nested skills/resources (never prints secrets) |
| Connector / plugin skills | `{"connectors": {...}}`, `{"plugins": {...}}`, `{"skills": [...]}` | Per-connector skill count, token overhead, disabled status, and combined skill token caps (`MTB007`) |
| Markdown Agent Skills & `llms.txt` | `SKILL.md`, `*.md`, `*.mdc`, `llms.txt`, `llms-full.txt`, or `--skills-dir DIR` | Stdlib YAML frontmatter always-on description tokens vs on-demand body tokens and explicit Skill-vs-MCP overlap (`MTB010`) |

### Exit Codes

| Exit Code | Meaning |
| :---: | :--- |
| `0` | Within token budget and no error findings (warnings allowed unless `--strict`) |
| `1` | Over `--max-total-tokens`, any `ERROR` finding (`MTB001`/`MTB002`), or any warning under `--strict` |
| `2` | Operational or input error (missing file, malformed JSON, unsupported shape, invalid threshold flag) |

---

## Get Your Own Input (`tools/list`)

`mcp-schema-budget` stays strictly offline and never spawns your MCP servers. To audit your own server's real tool schemas, save its `tools/list` response to `tools.json`:

1. **From MCP Inspector / client debug logs:** Copy the JSON result of a `tools/list` request (`{"tools": [...]}` or full JSON-RPC `{"jsonrpc": "2.0", "result": {"tools": [...]}}`) into `tools.json`.
2. **From a Python MCP server test (e.g., FastMCP / official `mcp` SDK):**
   ```python
   import json

   # Inside your existing test/client session:
   res = await session.list_tools()
   with open("tools.json", "w", encoding="utf-8") as f:
       json.dump({"tools": [t.model_dump() for t in res.tools]}, f, indent=2)
   ```
3. **Run the audit (or enforce in CI):**
   ```bash
   uvx mcp-schema-budget audit tools.json --max-total-tokens 4000 --strict
   ```

---

## Verified Live CLI Output

All outputs below were captured verbatim from running `mcp-schema-budget`.

### 1. Clean Lean Toolset (`PASS`, `exit 0`)

```bash
mcp-schema-budget audit examples/lean_tools.json
```

<!-- verify-cli: audit examples/lean_tools.json -->
```text
mcp-schema-budget v0.4.0 | files=1 | servers=1 | tools=3 | tokens=296/4,000 (0.23% of 128k ctx)
------------------------------------------------------------------------------
TOOL            SERVER     TOKENS  PARAMS  DEPTH  BYTES  STATUS
------------------------------------------------------------------------------
read_file       workspace     100       3      1    395  OK
search_code     workspace      99       3      1    402  OK
list_directory  workspace      97       3      1    411  OK
------------------------------------------------------------------------------
TOTAL           1 server      296       9      1  1,208  PASS
PASS: Within budget (296/4,000 tokens, 0.23% of 128k ctx); 0 error(s), 0 warning(s).
```

### 2. Bloated Multi-Server Catalog (`OVER_BUDGET`, `exit 1`)

```bash
mcp-schema-budget audit examples/bloated_tools.json --max-total-tokens 600
```

<!-- verify-cli: audit examples/bloated_tools.json --max-total-tokens 600 -->
```text
mcp-schema-budget v0.4.0 | files=1 | servers=2 | tools=4 | tokens=4,084/600 (3.19% of 128k ctx)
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

### 3. Connector Skill Bloat & Unbounded Bulk Retrieval (`FAIL (strict)`, `exit 1`)

```bash
mcp-schema-budget audit examples/connector_skills.json --strict
```

<!-- verify-cli: audit examples/connector_skills.json --strict -->
```text
mcp-schema-budget v0.4.0 | files=1 | servers=1 | tools=2 | skills=36 | tokens=1,746/4,000 (1.36% of 128k ctx)
------------------------------------------------------------------------------
TOOL              SERVER     TOKENS  PARAMS  DEPTH  BYTES  STATUS
------------------------------------------------------------------------------
search_tickets    helpdesk      102       3      1    456  OK
list_all_tickets  helpdesk       66       2      1    285  WARN
------------------------------------------------------------------------------
TOTAL             1 server    1,746       5      1  8,510  WARN

------------------------------------------------------------------------------
CONNECTOR        SKILLS  TOKENS  BYTES  STATUS
------------------------------------------------------------------------------
workspace_suite      21   1,511  7,252  WARN
calendar_plugin       3      67    283  OK
legacy_sync          12       0    234  DISABLED
------------------------------------------------------------------------------

SEVERITY  RULE    TARGET            MESSAGE
----------------------------------------------------------------------------------------------------------------
WARNING   MTB007  workspace_suite   Connector 'workspace_suite' auto-injects bloated skills (21 skills > 10, 1,511 tokens > 1,500).
WARNING   MTB008  list_all_tickets  Unbounded bulk-retrieval tool schema has no limit or pagination parameter.
----------------------------------------------------------------------------------------------------------------
FAIL (strict): 1,746/4,000 tokens (1.36% of 128k ctx) | 0 error(s), 2 warning(s).
```

### 4. Unbounded File/Media Reads & MCP Resources (`FAIL (strict)`, `exit 1`)

```bash
mcp-schema-budget audit examples/unbounded_resources.json --strict
```

<!-- verify-cli: audit examples/unbounded_resources.json --strict -->
```text
mcp-schema-budget v0.4.0 | files=1 | servers=1 | tools=2 | resources=3 | tokens=324/4,000 (0.25% of 128k ctx)
------------------------------------------------------------------------------
TOOL             SERVER      TOKENS  PARAMS  DEPTH  BYTES  STATUS
------------------------------------------------------------------------------
read_file        filesystem     109       3      1    431  OK
read_media_file  filesystem      65       1      1    271  WARN
------------------------------------------------------------------------------
TOTAL            1 server       324       4      1  1,241  WARN

---------------------------------------------------------------------------------------
RESOURCE               SERVER      MIME                      SIZE_BYTES  TOKENS  STATUS
---------------------------------------------------------------------------------------
dashboard_capture.png  filesystem  image/png                  8,388,608      54  WARN
raw_dump.bin           filesystem  application/octet-stream     unknown      48  WARN
release_notes.txt      filesystem  text/plain                     4,096      48  OK
---------------------------------------------------------------------------------------

SEVERITY  RULE    TARGET                 MESSAGE
----------------------------------------------------------------------------------------------------------------
WARNING   MTB009  dashboard_capture.png  Resource 'dashboard_capture.png' (8,388,608 bytes, ~11,184,812 bytes base64 wire) exceeds --max-resource-bytes limit 10,485,760.
WARNING   MTB009  raw_dump.bin           Resource 'raw_dump.bin' omits 'size' metadata, risking unbounded resources/read transport disconnects.
WARNING   MTB009  read_media_file        Unbounded file/media read tool schema has no size or range cap parameter.
----------------------------------------------------------------------------------------------------------------
FAIL (strict): 324/4,000 tokens (0.25% of 128k ctx) | 0 error(s), 3 warning(s).
```

### 5. Markdown Agent Skills & Skill-vs-MCP Overlap (`MTB010`, `FAIL (strict)`, `exit 1`)

```bash
mcp-schema-budget audit examples/skills/tools.json --skills-dir examples/skills --strict
```

<!-- verify-cli: audit examples/skills/tools.json --skills-dir examples/skills --strict -->
```text
mcp-schema-budget v0.4.0 | files=4 | servers=1 | tools=2 | tokens=140/4,000 (0.11% of 128k ctx)
------------------------------------------------------------------------------
TOOL                    SERVER     TOKENS  PARAMS  DEPTH  BYTES  STATUS
------------------------------------------------------------------------------
create_issue            github         70       2      1    263  OK
list_repository_issues  github         70       2      1    271  OK
------------------------------------------------------------------------------
TOTAL                   1 server      140       4      1    534  WARN

------------------------------------------------------------------------------
SKILL FILES          KIND   FM_TOK  DESC_TOK  BODY_TOK  FILE_TOK  STATUS
------------------------------------------------------------------------------
verbose-audit-skill  skill     220       210        54       282  FAIL
github-triage        skill      24        15        41        85  OK
release-notes        skill      23        13        31        62  OK
------------------------------------------------------------------------------

SEVERITY  RULE    TARGET               MESSAGE
----------------------------------------------------------------------------------------------------------------
WARNING   MTB010  verbose-audit-skill  Skill 'verbose-audit-skill' frontmatter description uses 210 tokens (> 120 always-on budget).
INFO      MTB010  github-triage        Skill 'github-triage' explicitly references mounted MCP surface (qualified:mcp__github__create_issue,allowed-tools:mcp__github__create_issue,tool-ref:list_repository_issues).
----------------------------------------------------------------------------------------------------------------
FAIL (strict): 140/4,000 tokens (0.11% of 128k ctx) | 0 error(s), 1 warning(s).
```

### 6. Built-In Diagnostic Rules (`rules`)

```bash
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
MTB007  WARNING   skills      Auto-injected connector or plugin skills exceed budget
MTB008  WARNING   payload     Unbounded bulk-retrieval tool schema missing limit parameter
MTB009  WARNING   resources   Unbounded file/media read tool or oversized MCP resource
MTB010  WARNING   skills      Markdown skill frontmatter/body token bloat or MCP overlap
```

---

## Diagnostic Rules

| Rule | Default Severity | Threshold Flag(s) | Default | What It Checks |
| :---: | :---: | :--- | :---: | :--- |
| `MTB001` | `ERROR` | `--max-total-tokens` | `4000` | Combined estimated tokens across all audited tools, resources, server configs, and connector skills |
| `MTB002` | `ERROR` | `--max-tool-tokens` | `500` | Single tool definition exceeding per-tool token cap |
| `MTB003` | `WARNING` | `--max-desc-chars` | `300` | Verbose tool or parameter descriptions exceeding character cap |
| `MTB004` | `WARNING` | `--max-params`, `--max-depth` | `12`, `4` | Excessive top-level parameters or deeply nested JSON Schema |
| `MTB005` | `WARNING` | — | — | Duplicate tool names across servers/files or missing descriptions |
| `MTB006` | `WARNING` | `--context-window`, `--max-context-pct` | `128000`, `5.0%` | High share of the target context window consumed by tool schemas |
| `MTB007` | `WARNING` | `--max-skills-per-connector`, `--max-skill-tokens` | `10`, `1500` | Auto-injected connector/plugin skills exceeding count or token caps (individually or combined) |
| `MTB008` | `WARNING` | — | — | Bulk-retrieval tool schemas (`list_*`, `search_*`, `query_*`, `export_*`, etc.) missing limit or pagination parameters |
| `MTB009` | `WARNING` | `--max-resource-bytes` | `10485760` (10 MiB) | Unbounded file/media read tools (`read_media_file`, `read_file`, etc.) missing size/range caps, oversized MCP resources (base64-adjusted for binary/media MIME types), or concrete `file://`/media resources omitting `size` |
| `MTB010` | `WARNING` (`INFO` for overlap) | `--max-skill-desc-tokens`, `--max-skill-body-tokens`, `--skills-dir` | `120`, `1500` | Markdown Agent Skill (`SKILL.md`, `*.md`, `llms.txt`) always-on frontmatter description bloat, on-demand body bloat (`llms-full.txt` exempt), and explicit Skill-vs-MCP overlap (`INFO`) |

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
- **`v0.2.0`:** Connector/plugin skill token budget auditing (`MTB007`), unbounded bulk-retrieval payload auditing (`MTB008`), bounded 5 MiB reads, and UTF-16 BOM guidance.
- **`v0.3.0`:** MCP `resources/list` & `resourceTemplates` parsing, unbounded file/media read & resource transport-limit auditing (`MTB009`, `--max-resource-bytes`, base64 wire expansion), and URI/WSL/query-string redaction hardening.
- **`v0.4.0`:** Native Markdown Agent Skill (`SKILL.md`/`llms.txt`) stdlib YAML frontmatter & body token budgeting, `--skills-dir` network-safe walking, Skill-vs-MCP explicit overlap (`MTB010`), and byte-identical `v0.3.0` JSON compatibility for JSON-only audits.
- **`v0.5.0`:** Baseline diffing (`mcp-schema-budget diff base.json head.json`) and optional `mcp-schema-budget.toml` project config.
- **`v1.0.0`:** Stabilized `schema_version: "1.0"` JSON contract and long-term SemVer guarantee.

---

## Related Tools

- [rulesmd-lint](https://github.com/Peyman-Neliman/rulesmd-lint) — Lint `AGENTS.md`, `CLAUDE.md`, `.cursorrules`, and Agent Skills for conflicts and hidden Unicode.
- [win-mcp-doctor](https://github.com/Peyman-Neliman/win-mcp-doctor) — Diagnose Windows & cross-client MCP configs and logs (`spawn npx ENOENT`, `.ps1`, secrets).
- [agent-transcript-audit](https://github.com/Peyman-Neliman/agent-transcript-audit) — Audit Claude Code & Codex transcripts for silent re-read loops, retry storms, and cache thrashing.
- [vram-sizer](https://github.com/Peyman-Neliman/vram-sizer) — Estimate local LLM VRAM, GGUF headers, KV-cache growth, and multi-GPU splits offline.

---

## Feedback

Found a false positive or have a suggestion? [Open an issue](https://github.com/Peyman-Neliman/mcp-schema-budget/issues). For updates, follow [@peyman_jafary on X](https://x.com/peyman_jafary).

If `mcp-schema-budget` is useful to you, a GitHub star helps other developers find it.

---

## License

[MIT](LICENSE) © 2026 Peyman-Neliman
