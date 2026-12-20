"""Audit rule engine evaluating MTB001-MTB006 across parsed MCP files."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from mcp_schema_budget import __version__
from mcp_schema_budget.models import (
    AuditReport,
    BudgetThresholds,
    Finding,
    ParsedSource,
    ServerConfigOverhead,
    Severity,
    ToolMetrics,
)
from mcp_schema_budget.parser import parse_mcp_file
from mcp_schema_budget.redactor import redact_text
from mcp_schema_budget.rules import RULES_BY_ID
from mcp_schema_budget.tokenizer import ESTIMATOR_ID


def _is_enabled(rule_id: str, thresholds: BudgetThresholds) -> bool:
    return rule_id not in thresholds.disabled_rules


def audit_sources(
    sources: Sequence[ParsedSource],
    *,
    thresholds: BudgetThresholds | None = None,
    tool_version: str = __version__,
) -> AuditReport:
    """Evaluate MTB001-MTB006 over pre-parsed MCP sources and build an AuditReport."""
    th = thresholds or BudgetThresholds()

    raw_tools: list[ToolMetrics] = []
    server_configs: list[ServerConfigOverhead] = []
    all_servers: list[str] = []

    for src in sources:
        raw_tools.extend(src.tools)
        server_configs.extend(src.server_configs)
        all_servers.extend(src.server_names)

    findings: list[Finding] = []
    tool_max_severity: dict[int, Severity] = {}

    def _record_tool_sev(idx: int, sev: Severity) -> None:
        prev = tool_max_severity.get(idx)
        if prev is None or sev.rank < prev.rank:
            tool_max_severity[idx] = sev

    # Per-tool rules: MTB002, MTB003, MTB004, MTB005 (missing description)
    name_to_indices: dict[str, list[int]] = defaultdict(list)
    for idx, tool in enumerate(raw_tools):
        name_to_indices[tool.name].append(idx)

        if _is_enabled("MTB002", th) and tool.tokens > th.max_tool_tokens:
            spec = RULES_BY_ID["MTB002"]
            findings.append(
                Finding(
                    rule_id="MTB002",
                    severity=spec.default_severity,
                    message=redact_text(
                        f"{tool.tokens:,} tokens exceeds per-tool cap {th.max_tool_tokens:,}."
                    ),
                    path=tool.source_path,
                    tool_name=tool.name,
                    server_name=tool.server,
                    remediation=spec.remediation,
                    evidence=f"tokens={tool.tokens}, cap={th.max_tool_tokens}",
                )
            )
            _record_tool_sev(idx, spec.default_severity)

        if _is_enabled("MTB003", th) and (
            tool.description_chars > th.max_desc_chars or tool.verbose_param_count > 0
        ):
            spec = RULES_BY_ID["MTB003"]
            parts: list[str] = []
            if tool.description_chars > th.max_desc_chars:
                parts.append(f"tool={tool.description_chars}")
            if tool.verbose_param_count > 0:
                parts.append(f"{tool.verbose_param_count} param max={tool.max_param_desc_chars}")
            detail = ", ".join(parts)
            findings.append(
                Finding(
                    rule_id="MTB003",
                    severity=spec.default_severity,
                    message=f"Verbose description ({detail} > {th.max_desc_chars} chars).",
                    path=tool.source_path,
                    tool_name=tool.name,
                    server_name=tool.server,
                    remediation=spec.remediation,
                    evidence=f"{detail}; limit={th.max_desc_chars}",
                )
            )
            _record_tool_sev(idx, spec.default_severity)

        if _is_enabled("MTB004", th) and (
            tool.param_count > th.max_params or tool.schema_depth > th.max_depth
        ):
            spec = RULES_BY_ID["MTB004"]
            parts = []
            if tool.param_count > th.max_params:
                parts.append(f"{tool.param_count} params > {th.max_params}")
            if tool.schema_depth > th.max_depth:
                parts.append(f"depth {tool.schema_depth} > {th.max_depth}")
            detail = ", ".join(parts)
            findings.append(
                Finding(
                    rule_id="MTB004",
                    severity=spec.default_severity,
                    message=redact_text(f"Excessive schema complexity ({detail})."),
                    path=tool.source_path,
                    tool_name=tool.name,
                    server_name=tool.server,
                    remediation=spec.remediation,
                    evidence=detail,
                )
            )
            _record_tool_sev(idx, spec.default_severity)

        if _is_enabled("MTB005", th) and not tool.has_description:
            spec = RULES_BY_ID["MTB005"]
            findings.append(
                Finding(
                    rule_id="MTB005",
                    severity=spec.default_severity,
                    message="Missing tool description.",
                    path=tool.source_path,
                    tool_name=tool.name,
                    server_name=tool.server,
                    remediation=spec.remediation,
                    evidence="description_chars=0",
                )
            )
            _record_tool_sev(idx, spec.default_severity)

    # Cross-tool / cross-server duplicate tool names (MTB005)
    if _is_enabled("MTB005", th):
        spec = RULES_BY_ID["MTB005"]
        for tool_name, indices in name_to_indices.items():
            if len(indices) > 1:
                first_tool = raw_tools[indices[0]]
                servers = sorted({raw_tools[i].server for i in indices})
                scope = (
                    f"servers: {', '.join(servers)}"
                    if len(servers) > 1
                    else f"server '{servers[0]}'"
                )
                findings.append(
                    Finding(
                        rule_id="MTB005",
                        severity=spec.default_severity,
                        message=(
                            f"Duplicate tool name ({len(indices)} occurrences across {scope})."
                        ),
                        path=first_tool.source_path,
                        tool_name=tool_name,
                        server_name=first_tool.server,
                        remediation=spec.remediation,
                        evidence=f"occurrences={len(indices)}",
                    )
                )
                for dup_idx in indices:
                    _record_tool_sev(dup_idx, spec.default_severity)

    # Finalize tool status and sort descending by token cost
    scored_tools: list[ToolMetrics] = []
    for idx, tool in enumerate(raw_tools):
        sev = tool_max_severity.get(idx)
        if sev is Severity.ERROR:
            status = "OVER"
        elif sev is Severity.WARNING:
            status = "WARN"
        else:
            status = "OK"
        scored_tools.append(replace(tool, status=status))

    scored_tools.sort(key=lambda t: (-t.tokens, t.name.lower(), t.server.lower(), t.source_path))

    total_tool_tokens = sum(t.tokens for t in scored_tools)
    total_config_tokens = sum(c.tokens for c in server_configs)
    total_tokens = total_tool_tokens + total_config_tokens
    total_json_bytes = sum(t.json_bytes for t in scored_tools) + sum(
        c.json_bytes for c in server_configs
    )
    total_chars = sum(t.char_count for t in scored_tools) + sum(
        c.char_count for c in server_configs
    )
    servers_count = len(dict.fromkeys(all_servers))
    context_share_pct = round((total_tokens / th.context_window) * 100.0, 2)

    primary_path = sources[0].path if sources else "<input>"

    # Aggregate budget rules: MTB001, MTB006
    if _is_enabled("MTB001", th) and total_tokens > th.max_total_tokens:
        spec = RULES_BY_ID["MTB001"]
        over_by = total_tokens - th.max_total_tokens
        findings.append(
            Finding(
                rule_id="MTB001",
                severity=spec.default_severity,
                message=(
                    f"Total {total_tokens:,} tokens exceeds budget {th.max_total_tokens:,} "
                    f"(+{over_by:,})."
                ),
                path=primary_path,
                tool_name=None,
                server_name=None,
                remediation=spec.remediation,
                evidence=f"total_tokens={total_tokens}, max_total_tokens={th.max_total_tokens}",
            )
        )

    if _is_enabled("MTB006", th) and context_share_pct > th.max_context_pct:
        spec = RULES_BY_ID["MTB006"]
        findings.append(
            Finding(
                rule_id="MTB006",
                severity=spec.default_severity,
                message=(
                    f"Tool schemas consume {context_share_pct:.2f}% of "
                    f"{th.context_window:,}-token context (> {th.max_context_pct:.1f}%)."
                ),
                path=primary_path,
                tool_name=None,
                server_name=None,
                remediation=spec.remediation,
                evidence=(
                    f"context_share_pct={context_share_pct:.2f}, "
                    f"context_window={th.context_window}, max_context_pct={th.max_context_pct:.1f}"
                ),
            )
        )

    findings.sort(key=lambda f: f.sort_key())

    return AuditReport(
        tool_version=tool_version,
        estimator=ESTIMATOR_ID,
        sources=tuple(sources),
        tools=tuple(scored_tools),
        server_configs=tuple(server_configs),
        findings=tuple(findings),
        thresholds=th,
        total_tool_tokens=total_tool_tokens,
        total_config_tokens=total_config_tokens,
        total_tokens=total_tokens,
        total_json_bytes=total_json_bytes,
        total_chars=total_chars,
        servers_count=servers_count,
        context_share_pct=context_share_pct,
    )


def audit_files(
    paths: Sequence[Path],
    *,
    thresholds: BudgetThresholds | None = None,
    tool_version: str = __version__,
) -> AuditReport:
    """Parse one or more MCP JSON files and run the full budget audit."""
    th = thresholds or BudgetThresholds()
    sources = [parse_mcp_file(path, thresholds=th) for path in paths]
    return audit_sources(sources, thresholds=th, tool_version=tool_version)
