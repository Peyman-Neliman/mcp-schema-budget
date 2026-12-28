"""Core immutable data models for mcp-schema-budget."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntEnum


class Severity(str, Enum):
    """Diagnostic severity levels aligned with SARIF 2.1.0."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"

    @property
    def rank(self) -> int:
        if self is Severity.ERROR:
            return 0
        if self is Severity.WARNING:
            return 1
        return 2


class ExitCode(IntEnum):
    """CLI process exit codes."""

    CLEAN = 0
    OVER_BUDGET = 1
    OPERATIONAL_ERROR = 2


class InputError(ValueError):
    """Raised when an input file or CLI threshold argument is invalid."""


@dataclass(frozen=True)
class RuleSpec:
    """Metadata describing a built-in budget or schema diagnostic rule."""

    rule_id: str
    title: str
    default_severity: Severity
    category: str
    summary: str
    remediation: str
    help_uri: str


@dataclass(frozen=True)
class BudgetThresholds:
    """Deterministic budget thresholds and audit flags."""

    max_total_tokens: int = 4000
    max_tool_tokens: int = 500
    max_desc_chars: int = 300
    max_params: int = 12
    max_depth: int = 4
    context_window: int = 128000
    max_context_pct: float = 5.0
    strict: bool = False
    top: int | None = None
    disabled_rules: frozenset[str] = frozenset()
    max_skills_per_connector: int = 10
    max_skill_tokens: int = 1500
    max_resource_bytes: int = 10_485_760


@dataclass(frozen=True)
class ToolMetrics:
    """Token and schema complexity metrics for a single MCP tool definition."""

    name: str
    server: str
    source_path: str
    tokens: int
    json_bytes: int
    char_count: int
    param_count: int
    schema_depth: int
    description_chars: int
    max_param_desc_chars: int
    verbose_param_count: int
    has_description: bool
    status: str = "OK"
    has_object_schema: bool = False
    param_names: tuple[str, ...] = ()
    required_param_names: tuple[str, ...] = ()
    bound_hint_names: tuple[str, ...] = ()
    schema_unresolved: bool = False


@dataclass(frozen=True)
class SkillGroupMetrics:
    """Token and count metrics for auto-injected connector or plugin skills."""

    connector: str
    source_path: str
    skill_count: int
    tokens: int
    json_bytes: int
    char_count: int
    disabled: bool = False
    status: str = "OK"


@dataclass(frozen=True)
class ResourceMetrics:
    """Token, metadata, and transport-size metrics for an MCP resource or template."""

    name: str
    uri: str
    server: str
    source_path: str
    mime_type: str | None
    declared_size_bytes: int | None
    is_template: bool
    tokens: int
    json_bytes: int
    char_count: int
    status: str = "OK"


@dataclass(frozen=True)
class ServerConfigOverhead:
    """Sanitized static config overhead metrics for a single mcpServers entry."""

    server: str
    source_path: str
    transport: str
    disabled: bool
    env_key_count: int
    arg_count: int
    tokens: int
    json_bytes: int
    char_count: int


@dataclass(frozen=True)
class ParsedSource:
    """Parsed tools, resources, static server configs, and/or connector skills from one file."""

    path: str
    format_kind: str
    has_bom: bool
    tools: tuple[ToolMetrics, ...] = ()
    server_configs: tuple[ServerConfigOverhead, ...] = ()
    server_names: tuple[str, ...] = ()
    skill_groups: tuple[SkillGroupMetrics, ...] = ()
    resources: tuple[ResourceMetrics, ...] = ()


@dataclass(frozen=True)
class Finding:
    """Single immutable diagnostic finding (all values pre-redacted)."""

    rule_id: str
    severity: Severity
    message: str
    path: str
    tool_name: str | None = None
    server_name: str | None = None
    remediation: str = ""
    evidence: str | None = None
    resource_name: str | None = None

    def sort_key(self) -> tuple[int, str, str, str, str]:
        return (
            self.severity.rank,
            self.rule_id,
            self.path.lower(),
            (self.tool_name or self.resource_name or self.server_name or "").lower(),
            self.message.lower(),
        )


@dataclass(frozen=True)
class AuditReport:
    """Complete immutable audit report ready for table, JSON, or SARIF rendering."""

    tool_version: str
    estimator: str
    sources: tuple[ParsedSource, ...]
    tools: tuple[ToolMetrics, ...]
    server_configs: tuple[ServerConfigOverhead, ...]
    findings: tuple[Finding, ...]
    thresholds: BudgetThresholds
    total_tool_tokens: int
    total_config_tokens: int
    total_tokens: int
    total_json_bytes: int
    total_chars: int
    servers_count: int
    context_share_pct: float
    skill_groups: tuple[SkillGroupMetrics, ...] = ()
    total_skill_tokens: int = 0
    resources: tuple[ResourceMetrics, ...] = ()
    total_resource_tokens: int = 0

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.severity is Severity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity is Severity.WARNING)

    @property
    def info_count(self) -> int:
        return sum(1 for f in self.findings if f.severity is Severity.INFO)

    @property
    def over_budget(self) -> bool:
        return self.total_tokens > self.thresholds.max_total_tokens

    @property
    def exit_code(self) -> ExitCode:
        if self.over_budget or self.error_count > 0:
            return ExitCode.OVER_BUDGET
        if self.thresholds.strict and self.warning_count > 0:
            return ExitCode.OVER_BUDGET
        return ExitCode.CLEAN

    @property
    def status_label(self) -> str:
        if self.over_budget:
            return "OVER_BUDGET"
        if self.error_count > 0 or (self.thresholds.strict and self.warning_count > 0):
            return "FAIL"
        if self.warning_count > 0:
            return "WARN"
        return "PASS"
