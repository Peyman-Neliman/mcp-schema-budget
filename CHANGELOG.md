# Changelog

All notable changes to `mcp-schema-budget` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.4.0] - 2026-12-29

### Added
- **Rule `MTB010` (`category=skills`):** Native Markdown Agent Skill (`SKILL.md`, `*.md`, `*.markdown`, `*.mdc`) and `llms.txt` token budgeting and Skill-vs-MCP overlap auditing:
  - **Stdlib-only YAML frontmatter parser (`frontmatter.py`):** Linear-time parser supporting plain/single/double-quoted scalars, block scalars (`|`, `>`, chomping, indent digits), dash/flow lists, nested maps, duplicate-key tracking, and malformed-input issue reporting (`frontmatter_issues` exposed without extra findings).
  - **`skill-frontmatter-bloat` (`WARNING`, exit 1 under `--strict`):** Flags Markdown skills whose always-on preloaded `description` exceeds `--max-skill-desc-tokens` (default `120`).
  - **`skill-body-bloat` (`WARNING`, exit 1 under `--strict`):** Flags Markdown skills, docs, or `llms.txt` whose on-demand body exceeds `--max-skill-body-tokens` (default `1500`; `llms-full.txt` exempt).
  - **`skill-mcp-overlap` (`INFO`, never fails `--strict`):** Explicit-identifier matcher (`overlap.py`) catching `mcp__<server>__<tool>`, `allowed-tools`, distinctive backticked tool names, and normalized skill-vs-server name collisions when MCP sources are audited alongside Markdown skills.
- **Opt-in `--skills-dir DIR` (repeatable):** Network-safe lstat-first walker (`_paths.py`, Policy P1) collecting `SKILL.md` (depth <= 6) and top-level `llms.txt` while skipping symlinks, Windows NTFS junctions, and mapped remote drives (`GetDriveTypeW == 4`).
- **Conditional additive output (D7/D8):** JSON-only audits remain **byte-identical** to `v0.3.0` (enforced by golden-file tests); when Markdown sources are present, JSON adds `markdown_skills`, `summary.markdown_skills_count`, `summary.total_skill_frontmatter_tokens`, `summary.total_skill_body_tokens`, `summary.combined_context_tokens`, `thresholds.max_skill_desc_tokens`, `thresholds.max_skill_body_tokens`, `sources[].markdown_skills_count`, and `findings[].skill_name`, while `summary.total_tokens` remains strictly MCP-only. Tables render a conditional `SKILL FILES` section; SARIF adds the `MTB010` rule descriptor and `properties.skillName` / `properties.category`.
- Synthetic `examples/skills/` fixture (`lean`, `bloated`, `overlap`, `tools.json`) and test suites (`test_v040_frontmatter.py`, `test_v040_markdown_skills.py`, `test_v040_json_golden.py`).

### Changed
- `audit` positional `FILE` changed from `nargs="+"` to `nargs="*"` so `--skills-dir DIR` can be audited standalone (at least one `FILE` or `--skills-dir` is still required; missing both exits `2`).
- **Upgrade notes:** No change for JSON-only audits; `--strict` CI runs that explicitly pass Markdown skills or `--skills-dir` can now fail on `MTB010` frontmatter/body bloat warnings (`skill-mcp-overlap` is `INFO` and does not fail `--strict`).

### Fixed (pre-release audit)
- `_paths._get_drive_type()` now uses a cross-platform `if sys.platform == "win32": ... else: return 0` guard so `mypy --strict` passes on Windows, Linux, and macOS alike.

## [0.3.0] - 2026-12-28

### Added
- Rule `MTB009` (`WARNING` default, `FAIL` under `--strict`, category `resources`): flags unbounded file/media/binary read tools (`read_media_file`, `read_file`, `read_multiple_files`, `read_binary*`, `read_image*`, `read_audio*`, `read_video*`, `get_file_contents`, `load_file*`, `download_file*`) missing a size/range cap (`max_bytes`, `head`/`tail`, `start_line`/`end_line`, `byte_offset`/`length`, `chunk_size`, `range`, etc.), and audits MCP resources for transport-limit overflows (with base64 wire expansion `((size + 2) // 3) * 4` for binary/media MIME types) or missing `size` metadata on concrete `file://` and media/binary resources.
- CLI threshold flag `--max-resource-bytes N` (default: `10485760` = 10 MiB, matching the MCP stdio transport limit) with positive-integer validation (exit code `2` on invalid values).
- Read-only parser support for MCP `resources/list` and `resourceTemplates` across top-level `{"resources": [...]}`, `{"resourceTemplates": [...]}`, JSON-RPC 2.0 `result.resources` / `result.resourceTemplates` envelopes (standalone or alongside `tools`), and nested `servers.<name>` / `mcpServers.<name>` entries, staying lenient on unrelated non-list `"resources"` keys in mixed configs.
- Conditional `RESOURCE` summary table in `table` output (rendered only when resources are present), plus additive `resources`, `summary.resources_count`, `summary.total_resource_tokens`, `sources[].resources_count`, `findings[].resource_name`, and `thresholds.max_resource_bytes` fields in JSON output and `MTB009` rule/property metadata in SARIF 2.1.0.
- Synthetic `examples/unbounded_resources.json` fixture demonstrating `MTB009` across unbounded `read_media_file`, bounded `read_file` (`head`/`tail`), an 8 MiB `image/png` resource exceeding 10 MiB over base64 wire encoding, a `file://` binary resource missing `size`, and a bounded `text/plain` resource.
- Pre-storage sanitization and redaction of resource `uri`, `name`, and `mime_type` covering `file:///C:/Users/<name>/...`, `file://///wsl$/<distro>/home/<name>/...`, admin-share URIs, percent-encoded drive letters, query-string secret/signature parameters, and ANSI ESC/Unicode bidi control characters across `table`, `json`, and `sarif`.

### Fixed (pre-release audit)
- A JSON number longer than 4,300 digits is reported as malformed input (exit code `2`) instead of crashing with a traceback.
- `MTB009` no longer counts a start position alone (`offset`, `start_line`, `byte_offset`, ...) as a read bound; an end, length or size cap is required.
- Resource URIs that hide a home path or secret behind percent-encoding (`Us%65rs`, `%5C`) are shown decoded and redacted.
- Invisible Unicode Tag, zero-width and filler characters are removed from all output and ignored by redaction.

### Changed
- Upgrade note: `--strict` CI pipelines can newly fail (`exit 1`) on `MTB009` warnings for unbounded file/media read tools or oversized/unsized MCP resources; pass `--disable MTB009` to retain the v0.2.0 gate while adding size/range caps. JSON reports remain backward-compatible under `schema_version` `1.0` (additive keys only; `total_resource_tokens` is `0` for tool-only inputs).

## [0.2.0] - 2026-12-27

### Added
- Rule `MTB007` (`WARNING` default, `FAIL` under `--strict`, category `skills`): detects auto-injected connector/plugin skill bloat exceeding `--max-skills-per-connector` (default `10`) or `--max-skill-tokens` (default `1500`), individually or combined across multiple active connectors, while skipping disabled connectors.
- Rule `MTB008` (`WARNING` default, `FAIL` under `--strict`, category `payload`): flags unbounded bulk-retrieval tool schemas (`list_*`, `search_*`, `query_*`, `find_*`, `fetch_*`, `get_all_*`, `export_*`, `dump_*`, `scan_*`, including camelCase and namespaced names) whose object `inputSchema` lacks a limit, pagination, or payload-size cap parameter.
- Read-only parser support for top-level `{"skills": [...]}` manifests, `{"connectors": {...}}` / `{"plugins": {...}}` catalogs, and nested `"skills"` lists inside `servers.<name>` or `mcpServers.<name>`, with additive `skill_groups` and `total_skill_tokens` reporting across `table`, `json`, and `sarif`.
- `MTB008` boundary handling: limits nested one level deep (`options.limit`), behind local `$ref`s or in `allOf`/`anyOf`/`oneOf` branches count; schemas with an unresolvable `$ref` are skipped; `top`, `max`, `num`/`num_*`, `n`, `after`/`before`, `rows`, `limit_*` and `*_per_page` count as bounds; single-resource `fetch_<thing>` and `query`/`find` calls keyed by a required `*_id` are not bulk; namespaced names (`server__tool`, `list.issues`) are judged by the tool segment.
- Synthetic `examples/connector_skills.json` fixture demonstrating `MTB007` and `MTB008`, plus bounded `max_entries` parameter on `examples/lean_tools.json`'s `list_directory`.

### Changed
- Tightened read-only parser safety bound to a bounded 5 MiB read (`MAX_FILE_BYTES = 5 MiB`) before full memory load, and added an explicit UTF-16 BOM detection error with a UTF-8 re-encoding hint.
- Upgrade note: `--strict` pipelines can newly fail on `MTB007`/`MTB008` warnings; `--disable MTB008` keeps the v0.1.1 gate. JSON reports add `skill_groups`, `summary.skill_groups_count`, `summary.skills_count`, `summary.total_skill_tokens`, `sources[].skill_groups_count` and two threshold keys under `schema_version` `1.0` (additive only).

### Fixed
- Files that v0.1.1 audited (tools or `mcpServers`) no longer fail with exit code `2` when they also carry an unrelated `plugins`/`connectors` key or a malformed `skills` value; that part is skipped. Pure skill manifests stay strict.
- Home-path redaction now covers `\\wsl$\<distro>\home\<user>`, `\\wsl.localhost\<distro>\home\<user>`, admin shares (`\\host\C$\Users\<user>`), user names with spaces, and the doubled backslashes of `repr()` paths in OS error messages.
- Terminal control and Unicode bidi characters from tool, server, connector and skill names are replaced by `?` in all outputs.
- A downstream reader that closes the pipe early (`| head`, `Select-Object -First 1`) ends the run quietly with exit code `2` instead of a traceback with exit code `1`.

## [0.1.1] - 2026-12-20

### Fixed
- Pathologically nested JSON (e.g. 100,000 `[` or ~1,200-level schemas on Python 3.10/3.11) now fails cleanly with exit code `2` instead of a `RecursionError` traceback that exited `1` (the "over budget" code).
- Threshold validation errors are no longer mangled by secret redaction (`--max-total-tokens [REDACTED] be a positive integer` → `--max-total-tokens must be a positive integer`).

## [0.1.0] - 2026-12-20

### Added
- Zero-dependency, offline, read-only CLI (`mcp-schema-budget audit`, `rules`, `version`) auditing MCP `tools/list` JSON and `mcpServers` configs for token bloat and schema complexity.
- Support for raw `tools/list` JSON (`{"tools": [...]}`), JSON-RPC 2.0 envelopes (`{"jsonrpc": "2.0", "result": {"tools": [...]}}`), multi-server catalogs (`{"servers": {...}}`), and `mcpServers` config files (estimating sanitized static server registration overhead), all UTF-8 BOM safe.
- Deterministic offline BPE-style token estimator (`deterministic-bpe-heuristic-v1`) reporting estimated tokens alongside exact compact JSON byte and character counts.
- Six built-in diagnostic rules (`MTB001`–`MTB006`) covering total token budget, per-tool token caps, verbose descriptions, parameter count and nesting depth, duplicate tool names / missing descriptions, and context-window share thresholds.
- Terminal `table`, schema-versioned `json` (`schema_version: "1.0"`), and GitHub Code Scanning `sarif` (`2.1.0`) output formats with `--strict`, `--top`, and `--disable` controls.
- Home-path and secret-pattern redaction across `table`, `json`, `sarif`, and `stderr`, verified by automated canary non-leak tests, Windows UTF-8 stream reconfiguration, and hardened SHA-pinned CI/OIDC release workflows.
