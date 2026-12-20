# Security Policy

## Threat Model & Safety Guarantees

`mcp-schema-budget` is designed as an offline, strictly read-only MCP schema auditor:

1. **Zero Network Calls:** Never contacts external APIs, never downloads tokenizers, and never phones home.
2. **Zero Server Execution:** Never spawns MCP servers, never executes commands from `mcpServers`, and never runs subprocesses.
3. **Zero Filesystem Writes:** Strictly reads explicitly provided JSON paths (capped at 10 MiB per file) and emits results only to stdout/stderr.
4. **Secret & Home-Path Redaction:** Any secret-like tokens (`KEY`, `TOKEN`, `SECRET`, `PASS`, `AUTH`, `CREDENTIAL`, `BEARER`, `PRIVATE`, `DSN`, `WEBHOOK`, `COOKIE`), auth headers, provider token formats, URL credentials, and local user home paths (`C:\Users\<name>`, `/home/<name>`, `/Users/<name>`) are scrubbed before printing to `table`, `json`, `sarif`, or `stderr`, enforced by automated secret canary tests.
5. **Zero Runtime Dependencies:** Python standard library only.

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `0.1.x` | Yes |

## Reporting a Vulnerability

Please report security issues privately via GitHub Private Vulnerability Reporting:
`https://github.com/Peyman-Neliman/mcp-schema-budget/security/advisories/new`
