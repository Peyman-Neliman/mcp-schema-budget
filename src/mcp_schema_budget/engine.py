"""Audit rule engine evaluating MTB001-MTB008 across parsed MCP files."""

from __future__ import annotations

import re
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
    SkillGroupMetrics,
    ToolMetrics,
)
from mcp_schema_budget.parser import parse_mcp_file
from mcp_schema_budget.redactor import redact_text
from mcp_schema_budget.rules import RULES_BY_ID
from mcp_schema_budget.tokenizer import ESTIMATOR_ID

_CAMEL_BOUNDARY_1 = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL_BOUNDARY_2 = re.compile(r"([A-Z]+)([A-Z][a-z])")
_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9]+")
_NAMESPACE_SEP_RE = re.compile(r"(?:::|__|[:/.])")

_BULK_VERBS = frozenset({"list", "search", "query", "find", "export", "dump", "scan"})
_COLLECTIVE_FETCH_TARGETS = frozenset(
    {
        "all",
        "batch",
        "bulk",
        "collection",
        "data",
        "feed",
        "history",
        "inbox",
        "list",
        "log",
        "logs",
        "metrics",
        "queue",
        "results",
        "stream",
        "timeline",
        "traces",
    }
)
_BOUNDING_EXACT_PARAMS = frozenset(
    {
        "limit",
        "per_page",
        "cursor",
        "offset",
        "top_k",
        "topk",
        "count",
        "size",
        "first",
        "last",
        "head",
        "tail",
        "take",
        "skip",
        "window",
        "budget",
        "page",
        "pages",
        "pagination",
        "paging",
        "paginate",
        "next_token",
        "continuation_token",
        "top",
        "max",
        "num",
        "n",
        "after",
        "before",
        "rows",
    }
)
_BOUNDING_SUFFIXES = (
    "_limit",
    "_cursor",
    "_offset",
    "_count",
    "_size",
    "_budget",
    "_window",
    "_per_page",
)
_SINGLE_ID_EXACT = frozenset({"id", "uuid", "guid"})


def _tokenize_identifier(name: str) -> list[str]:
    step1 = _CAMEL_BOUNDARY_1.sub(r"\1_\2", name)
    step2 = _CAMEL_BOUNDARY_2.sub(r"\1_\2", step1)
    return [tok.lower() for tok in _NON_ALNUM_RE.split(step2) if tok]


def _is_bounding_param(param_name: str) -> bool:
    tokens = _tokenize_identifier(param_name)
    if not tokens:
        return False
    norm = "_".join(tokens)
    return (
        norm in _BOUNDING_EXACT_PARAMS
        or norm.startswith("max_")
        or norm.startswith(("page", "num_", "limit_"))
        or norm.endswith(_BOUNDING_SUFFIXES)
    )


def _has_single_entity_id(required_params: tuple[str, ...]) -> bool:
    for param in required_params:
        norm = "_".join(_tokenize_identifier(param))
        if norm in _SINGLE_ID_EXACT or norm.endswith("_id"):
            return True
    return False


def _is_bulk_retrieval_name(name: str, required_params: tuple[str, ...]) -> bool:
    segments = [seg for seg in _NAMESPACE_SEP_RE.split(name) if seg]
    if not segments:
        return False
    tokens = _tokenize_identifier(segments[-1])
    if not tokens:
        return False
    if len(segments) > 1 and len(tokens) == 1 and tokens[0] not in _BULK_VERBS:
        # "list.issues" / "search/repos": a bare verb segment followed by a bare noun.
        prev = _tokenize_identifier(segments[-2])
        return len(prev) == 1 and prev[0] in _BULK_VERBS
    first = tokens[0]
    if first in _BULK_VERBS:
        return not (first in {"query", "find"} and _has_single_entity_id(required_params))
    if first == "get" and len(tokens) >= 2 and tokens[1] == "all":
        return True
    if first == "fetch" and len(tokens) >= 2:
        rest = tokens[1:]
        last = rest[-1]
        is_plural = last.endswith("s") and not last.endswith(("ss", "us", "is"))
        return "all" in rest or last in _COLLECTIVE_FETCH_TARGETS or is_plural
    return False


def _is_unbounded_bulk_retrieval_tool(tool: ToolMetrics) -> bool:
    if not tool.has_object_schema or tool.schema_unresolved:
        return False
    if not _is_bulk_retrieval_name(tool.name, tool.required_param_names):
        return False
    names = tool.bound_hint_names or tool.param_names
    return not any(_is_bounding_param(param) for param in names)


def _is_enabled(rule_id: str, thresholds: BudgetThresholds) -> bool:
    return rule_id not in thresholds.disabled_rules


def audit_sources(
    sources: Sequence[ParsedSource],
    *,
    thresholds: BudgetThresholds | None = None,
    tool_version: str = __version__,
) -> AuditReport:
    """Evaluate MTB001-MTB008 over pre-parsed MCP sources and build an AuditReport."""
    th = thresholds or BudgetThresholds()

    raw_tools: list[ToolMetrics] = []
    server_configs: list[ServerConfigOverhead] = []
    raw_skill_groups: list[SkillGroupMetrics] = []
    all_servers: list[str] = []

    for src in sources:
        raw_tools.extend(src.tools)
        server_configs.extend(src.server_configs)
        raw_skill_groups.extend(src.skill_groups)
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

        if _is_enabled("MTB008", th) and _is_unbounded_bulk_retrieval_tool(tool):
            spec = RULES_BY_ID["MTB008"]
            findings.append(
                Finding(
                    rule_id="MTB008",
                    severity=spec.default_severity,
                    message=(
                        "Unbounded bulk-retrieval tool schema has no limit or pagination parameter."
                    ),
                    path=tool.source_path,
                    tool_name=tool.name,
                    server_name=tool.server,
                    remediation=spec.remediation,
                    evidence=f"params={tool.param_count}",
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

    # Connector/plugin auto-injected skill budget evaluation (MTB007)
    scored_skill_groups: list[SkillGroupMetrics] = []
    any_single_connector_over_tokens = False
    active_skill_groups = 0
    for grp in raw_skill_groups:
        if grp.disabled:
            scored_skill_groups.append(replace(grp, status="DISABLED"))
            continue
        active_skill_groups += 1
        over_count = grp.skill_count > th.max_skills_per_connector
        over_tokens = grp.tokens > th.max_skill_tokens
        if _is_enabled("MTB007", th) and (over_count or over_tokens):
            spec = RULES_BY_ID["MTB007"]
            parts = []
            if over_count:
                parts.append(f"{grp.skill_count:,} skills > {th.max_skills_per_connector:,}")
            if over_tokens:
                parts.append(f"{grp.tokens:,} tokens > {th.max_skill_tokens:,}")
                any_single_connector_over_tokens = True
            detail = ", ".join(parts)
            findings.append(
                Finding(
                    rule_id="MTB007",
                    severity=spec.default_severity,
                    message=redact_text(
                        f"Connector '{grp.connector}' auto-injects bloated skills ({detail})."
                    ),
                    path=grp.source_path,
                    tool_name=None,
                    server_name=grp.connector,
                    remediation=spec.remediation,
                    evidence=detail,
                )
            )
            scored_skill_groups.append(replace(grp, status="WARN"))
        else:
            scored_skill_groups.append(replace(grp, status="OK"))

    scored_skill_groups.sort(
        key=lambda g: (-g.tokens, -g.skill_count, g.connector.lower(), g.source_path)
    )

    total_tool_tokens = sum(t.tokens for t in scored_tools)
    total_config_tokens = sum(c.tokens for c in server_configs)
    total_skill_tokens = sum(g.tokens for g in scored_skill_groups)
    total_tokens = total_tool_tokens + total_config_tokens + total_skill_tokens
    total_json_bytes = (
        sum(t.json_bytes for t in scored_tools)
        + sum(c.json_bytes for c in server_configs)
        + sum(g.json_bytes for g in scored_skill_groups)
    )
    total_chars = (
        sum(t.char_count for t in scored_tools)
        + sum(c.char_count for c in server_configs)
        + sum(g.char_count for g in scored_skill_groups)
    )
    servers_count = len(dict.fromkeys(all_servers))
    context_share_pct = round((total_tokens / th.context_window) * 100.0, 2)

    primary_path = sources[0].path if sources else "<input>"

    # Combined multi-connector skill token cap (MTB007)
    if (
        _is_enabled("MTB007", th)
        and active_skill_groups > 1
        and total_skill_tokens > th.max_skill_tokens
        and not any_single_connector_over_tokens
    ):
        spec = RULES_BY_ID["MTB007"]
        findings.append(
            Finding(
                rule_id="MTB007",
                severity=spec.default_severity,
                message=(
                    f"Combined skills across {active_skill_groups} connectors consume "
                    f"{total_skill_tokens:,} tokens (> {th.max_skill_tokens:,})."
                ),
                path=primary_path,
                tool_name=None,
                server_name=None,
                remediation=spec.remediation,
                evidence=(
                    f"connectors={active_skill_groups}, "
                    f"total_skill_tokens={total_skill_tokens}, "
                    f"max_skill_tokens={th.max_skill_tokens}"
                ),
            )
        )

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
        skill_groups=tuple(scored_skill_groups),
        total_skill_tokens=total_skill_tokens,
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
