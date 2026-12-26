# Changelog

All notable changes to `mcp-schema-budget` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] - 2026-12-27

### Added
- Rule `MTB007` (`WARNING` default, `FAIL` under `--strict`, category `skills`): detects auto-injected connector/plugin skill bloat exceeding `--max-skills-per-connector` (default `10`) or `--max-skill-tokens` (default `1500`), individually or combined across multiple active connectors, while skipping disabled connectors.
- Rule `MTB008` (`WARNING` default, `FAIL` under `--strict`, category `payload`): flags unbounded bulk-retrieval tool schemas (`list_*`, `search_*`, `query_*`, `find_*`, `fetch_*`, `get_all_*`, `export_*`, `dump_*`, `scan_*`, including camelCase and namespaced names) whose object `inputSchema` lacks a limit, pagination, or payload-size cap parameter.
- Read-only parser support for top-level `{"skills": [...]}` manifests, `{"connectors": {...}}` / `{"plugins": {...}}` catalogs, and nested `"skills"` lists inside `servers.<name>` or `mcpServers.<name>`, with additive `skill_groups` and `total_skill_tokens` reporting across `table`, `json`, and `sarif`.
- Synthetic `examples/connector_skills.json` fixture demonstrating `MTB007` and `MTB008`, plus bounded `max_entries` parameter on `examples/lean_tools.json`'s `list_directory`.

### Changed
- Tightened read-only parser safety bound to a bounded 5 MiB read (`MAX_FILE_BYTES = 5 MiB`) before full memory load, and added an explicit UTF-16 BOM detection error with a UTF-8 re-encoding hint.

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
