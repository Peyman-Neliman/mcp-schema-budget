"""Built-in diagnostic rule catalog (MTB001-MTB006) for mcp-schema-budget."""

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
)

RULES_BY_ID: dict[str, RuleSpec] = {rule.rule_id: rule for rule in RULES}
