"""Built-in diagnostic rule catalog (MTB001-MTB010) for mcp-schema-budget."""

from __future__ import annotations

from mcp_schema_budget.models import RuleSpec, Severity

_DOC_BASE = "https://github.com/Peyman-Neliman/mcp-schema-budget#diagnostic-rules"

RULES: tuple[RuleSpec, ...] = (
    RuleSpec(
        rule_id="MTB001",
        title="Total tool-schema token budget exceeded",
        default_severity=Severity.ERROR,
        category="budget",
        summary=(
            "Combined estimated tokens across all audited MCP tool schemas and static "
            "server configs exceed --max-total-tokens (default: 4000)."
        ),
        remediation=(
            "Disable unused MCP servers, split bloated toolsets by workflow, or shorten "
            "verbose descriptions and nested parameter schemas."
        ),
        help_uri=f"{_DOC_BASE}-mtb001",
    ),
    RuleSpec(
        rule_id="MTB002",
        title="Single tool definition exceeds per-tool token cap",
        default_severity=Severity.ERROR,
        category="budget",
        summary=(
            "An individual MCP tool schema exceeds --max-tool-tokens (default: 500), "
            "consuming disproportionate prompt context on every turn."
        ),
        remediation=(
            "Split monolithic mega-tools into focused single-purpose tools and trim "
            "redundant JSON Schema prose or repetitive enum documentation."
        ),
        help_uri=f"{_DOC_BASE}-mtb002",
    ),
    RuleSpec(
        rule_id="MTB003",
        title="Verbose tool or parameter description",
        default_severity=Severity.WARNING,
        category="verbosity",
        summary=(
            "A tool description or parameter description exceeds --max-desc-chars "
            "(default: 300 characters)."
        ),
        remediation=(
            "Tighten descriptions to concise, action-oriented summaries and move "
            "long usage manuals into external documentation or MCP resources."
        ),
        help_uri=f"{_DOC_BASE}-mtb003",
    ),
    RuleSpec(
        rule_id="MTB004",
        title="Excessive parameters or deeply nested JSON schema",
        default_severity=Severity.WARNING,
        category="complexity",
        summary=(
            "A tool inputSchema exceeds --max-params (default: 12 top-level parameters) "
            "or --max-depth (default: 4 nesting levels)."
        ),
        remediation=(
            "Flatten nested filter objects, remove rarely used optional flags, or split "
            "multi-mode operations into distinct tools."
        ),
        help_uri=f"{_DOC_BASE}-mtb004",
    ),
    RuleSpec(
        rule_id="MTB005",
        title="Duplicate tool name or missing description",
        default_severity=Severity.WARNING,
        category="hygiene",
        summary=(
            "Tool names collide across audited servers/files, or a tool definition "
            "omits a non-empty description."
        ),
        remediation=(
            "Namespace duplicate tools per server to prevent model routing ambiguity "
            "and add a brief one-sentence description to every tool."
        ),
        help_uri=f"{_DOC_BASE}-mtb005",
    ),
    RuleSpec(
        rule_id="MTB006",
        title="High context-window share consumed by tool schemas",
        default_severity=Severity.WARNING,
        category="context",
        summary=(
            "Total estimated tool-schema tokens exceed --max-context-pct (default: 5.0%) "
            "of --context-window (default: 128000 tokens)."
        ),
        remediation=(
            "Reduce enabled tool definitions or load specialized MCP servers on demand "
            "to preserve usable conversation and code context."
        ),
        help_uri=f"{_DOC_BASE}-mtb006",
    ),
    RuleSpec(
        rule_id="MTB007",
        title="Auto-injected connector or plugin skills exceed budget",
        default_severity=Severity.WARNING,
        category="skills",
        summary=(
            "A connector, plugin, or MCP server auto-injects more skills than "
            "--max-skills-per-connector (default: 10) or consumes more skill tokens than "
            "--max-skill-tokens (default: 1500), individually or combined."
        ),
        remediation=(
            "Disable unused connectors or plugins, trim auto-injected skill manifests, "
            "or load connector skills lazily on demand."
        ),
        help_uri=f"{_DOC_BASE}-mtb007",
    ),
    RuleSpec(
        rule_id="MTB008",
        title="Unbounded bulk-retrieval tool schema missing limit parameter",
        default_severity=Severity.WARNING,
        category="payload",
        summary=(
            "A bulk-retrieval tool (list, search, query, find, fetch, get_all, export, "
            "dump, or scan) defines an object inputSchema with no limit, pagination, "
            "or payload-size bounding parameter."
        ),
        remediation=(
            "Add an explicit limit, page_size, cursor, offset, or max_* parameter with "
            "a safe default cap to bound response payload size."
        ),
        help_uri=f"{_DOC_BASE}-mtb008",
    ),
    RuleSpec(
        rule_id="MTB009",
        title="Unbounded file/media read tool or oversized MCP resource",
        default_severity=Severity.WARNING,
        category="resources",
        summary=(
            "A file or media read tool omits a size/range cap parameter, or an MCP "
            "resource exceeds --max-resource-bytes (default: 10 MiB, base64-adjusted "
            "for binary/media MIME types) or omits 'size' metadata on a file/media URI."
        ),
        remediation=(
            "Add an explicit size or range cap (max_bytes, head/tail, start_line/end_line, "
            "or byte_offset/length) to file/media read tools, declare accurate 'size' "
            "metadata on resources, and bound payloads below the transport limit."
        ),
        help_uri=f"{_DOC_BASE}-mtb009",
    ),
    RuleSpec(
        rule_id="MTB010",
        title="Markdown skill frontmatter/body token bloat or MCP overlap",
        default_severity=Severity.WARNING,
        category="skills",
        summary=(
            "A Markdown Agent Skill (SKILL.md), agent doc, or llms.txt exceeds "
            "--max-skill-desc-tokens (default: 120) in preloaded frontmatter description "
            "or --max-skill-body-tokens (default: 1500) in on-demand body tokens "
            "(llms-full.txt exempt), or explicitly overlaps mounted MCP tools/servers "
            "(reported as INFO)."
        ),
        remediation=(
            "Keep YAML frontmatter descriptions concise (~100 tokens), split oversized "
            "skill bodies into referenced sub-docs, and verify whether overlapping skills "
            "and MCP servers duplicate routing responsibility."
        ),
        help_uri=f"{_DOC_BASE}-mtb010",
    ),
)

RULES_BY_ID: dict[str, RuleSpec] = {rule.rule_id: rule for rule in RULES}
