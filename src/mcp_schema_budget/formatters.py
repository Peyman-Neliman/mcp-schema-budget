"""Output formatters for mcp-schema-budget: ASCII table, JSON, and SARIF 2.1.0."""

from __future__ import annotations

import json
from typing import Any

from mcp_schema_budget.models import AuditReport, ResourceMetrics, RuleSpec, Severity, ToolMetrics
from mcp_schema_budget.rules import RULES

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
TOOL_INFO_URI = "https://github.com/Peyman-Neliman/mcp-schema-budget"


def _sarif_level(severity: Severity) -> str:
    if severity is Severity.ERROR:
        return "error"
    if severity is Severity.WARNING:
        return "warning"
    return "note"


def _fmt_ctx_window(tokens: int) -> str:
    if tokens >= 1000 and tokens % 1000 == 0:
        return f"{tokens // 1000}k"
    return f"{tokens:,}"


def _visible_tools(report: AuditReport) -> tuple[ToolMetrics, ...]:
    top = report.thresholds.top
    if top is not None and top < len(report.tools):
        return report.tools[:top]
    return report.tools


def _fmt_resource_size(resource: ResourceMetrics) -> str:
    if resource.declared_size_bytes is not None:
        return f"{resource.declared_size_bytes:,}"
    if resource.is_template:
        return "template"
    return "unknown"


def render_table(report: AuditReport) -> str:
    """Render a crisp, deterministic ASCII table suitable for terminals and CI logs."""
    ctx_lbl = _fmt_ctx_window(report.thresholds.context_window)
    skills_segment = (
        f" | skills={sum(g.skill_count for g in report.skill_groups):,}"
        if report.skill_groups
        else ""
    )
    resources_segment = f" | resources={len(report.resources):,}" if report.resources else ""
    lines: list[str] = [
        f"mcp-schema-budget v{report.tool_version} | files={len(report.sources)} | "
        f"servers={report.servers_count} | tools={len(report.tools)}"
        f"{skills_segment}{resources_segment} | "
        f"tokens={report.total_tokens:,}/{report.thresholds.max_total_tokens:,} "
        f"({report.context_share_pct:.2f}% of {ctx_lbl} ctx)"
    ]

    visible = _visible_tools(report)
    if visible:
        tool_w = max(len("TOOL"), len("TOTAL"), *(len(t.name) for t in visible))
        srv_w = max(len("SERVER"), 9, *(len(t.server) for t in visible))
        tok_w = max(len("TOKENS"), len(f"{report.total_tokens:,}"))
        par_w = max(len("PARAMS"), len(str(sum(t.param_count for t in report.tools))))
        dep_w = max(len("DEPTH"), 5)
        byt_w = max(len("BYTES"), len(f"{report.total_json_bytes:,}"))

        header = (
            f"{'TOOL':<{tool_w}}  {'SERVER':<{srv_w}}  {'TOKENS':>{tok_w}}  "
            f"{'PARAMS':>{par_w}}  {'DEPTH':>{dep_w}}  {'BYTES':>{byt_w}}  STATUS"
        )
        sep = "-" * max(len(header), 78)
        lines.append(sep)
        lines.append(header)
        lines.append(sep)

        for t in visible:
            lines.append(
                f"{t.name:<{tool_w}}  {t.server:<{srv_w}}  {t.tokens:>{tok_w},}  "
                f"{t.param_count:>{par_w}}  {t.schema_depth:>{dep_w}}  "
                f"{t.json_bytes:>{byt_w},}  {t.status}"
            )

        if len(visible) < len(report.tools):
            lines.append(f"... showing top {len(visible)} of {len(report.tools)} tools by tokens")

        total_params = sum(t.param_count for t in report.tools)
        max_depth = max((t.schema_depth for t in report.tools), default=0)
        srv_summary = (
            f"{report.servers_count} server"
            if report.servers_count == 1
            else f"{report.servers_count} servers"
        )
        total_status = (
            "OVER" if report.over_budget else ("WARN" if report.warning_count > 0 else "PASS")
        )
        if report.error_count > 0 and not report.over_budget:
            total_status = "FAIL"

        lines.append(sep)
        lines.append(
            f"{'TOTAL':<{tool_w}}  {srv_summary:<{srv_w}}  {report.total_tokens:>{tok_w},}  "
            f"{total_params:>{par_w}}  {max_depth:>{dep_w}}  "
            f"{report.total_json_bytes:>{byt_w},}  {total_status}"
        )

    if report.server_configs:
        if visible:
            lines.append("")
        srv_w = max(len("SERVER"), *(len(c.server) for c in report.server_configs))
        tr_w = max(len("TRANSPORT"), *(len(c.transport) for c in report.server_configs))
        cfg_header = (
            f"{'SERVER':<{srv_w}}  {'TRANSPORT':<{tr_w}}  "
            f"{'ARGS':>4}  {'ENV_KEYS':>8}  {'TOKENS':>6}  {'BYTES':>6}  STATUS"
        )
        cfg_sep = "-" * max(len(cfg_header), 78)
        lines.append(cfg_sep)
        lines.append(cfg_header)
        lines.append(cfg_sep)
        for cfg in report.server_configs:
            cfg_status = "DISABLED" if cfg.disabled else "OK"
            lines.append(
                f"{cfg.server:<{srv_w}}  {cfg.transport:<{tr_w}}  "
                f"{cfg.arg_count:>4}  {cfg.env_key_count:>8}  "
                f"{cfg.tokens:>6,}  {cfg.json_bytes:>6,}  {cfg_status}"
            )
        lines.append(cfg_sep)

    if report.skill_groups:
        if visible or report.server_configs:
            lines.append("")
        conn_w = max(len("CONNECTOR"), *(len(g.connector) for g in report.skill_groups))
        sk_w = max(
            len("SKILLS"),
            *(len(f"{g.skill_count:,}") for g in report.skill_groups),
        )
        stok_w = max(
            len("TOKENS"),
            len(f"{report.total_skill_tokens:,}"),
            *(len(f"{g.tokens:,}") for g in report.skill_groups),
        )
        sbyt_w = max(
            len("BYTES"),
            *(len(f"{g.json_bytes:,}") for g in report.skill_groups),
        )
        sk_header = (
            f"{'CONNECTOR':<{conn_w}}  {'SKILLS':>{sk_w}}  "
            f"{'TOKENS':>{stok_w}}  {'BYTES':>{sbyt_w}}  STATUS"
        )
        sk_sep = "-" * max(len(sk_header), 78)
        lines.append(sk_sep)
        lines.append(sk_header)
        lines.append(sk_sep)
        for grp in report.skill_groups:
            lines.append(
                f"{grp.connector:<{conn_w}}  {grp.skill_count:>{sk_w},}  "
                f"{grp.tokens:>{stok_w},}  {grp.json_bytes:>{sbyt_w},}  {grp.status}"
            )
        lines.append(sk_sep)

    if report.resources:
        if visible or report.server_configs or report.skill_groups:
            lines.append("")
        res_w = max(len("RESOURCE"), *(len(r.name) for r in report.resources))
        rsrv_w = max(len("SERVER"), *(len(r.server) for r in report.resources))
        mime_vals = [r.mime_type or "-" for r in report.resources]
        mime_w = max(len("MIME"), *(len(m) for m in mime_vals))
        size_vals = [_fmt_resource_size(r) for r in report.resources]
        size_w = max(len("SIZE_BYTES"), *(len(s) for s in size_vals))
        rtok_w = max(
            len("TOKENS"),
            len(f"{report.total_resource_tokens:,}"),
            *(len(f"{r.tokens:,}") for r in report.resources),
        )
        r_header = (
            f"{'RESOURCE':<{res_w}}  {'SERVER':<{rsrv_w}}  {'MIME':<{mime_w}}  "
            f"{'SIZE_BYTES':>{size_w}}  {'TOKENS':>{rtok_w}}  STATUS"
        )
        r_sep = "-" * max(len(r_header), 78)
        lines.append(r_sep)
        lines.append(r_header)
        lines.append(r_sep)
        for res, mime_val, size_val in zip(report.resources, mime_vals, size_vals, strict=True):
            lines.append(
                f"{res.name:<{res_w}}  {res.server:<{rsrv_w}}  {mime_val:<{mime_w}}  "
                f"{size_val:>{size_w}}  {res.tokens:>{rtok_w},}  {res.status}"
            )
        lines.append(r_sep)

    if report.markdown_skills:
        lines.append("")
        sk_w = max(len("SKILL FILES"), *(len(m.name) for m in report.markdown_skills))
        knd_w = max(len("KIND"), *(len(m.kind) for m in report.markdown_skills))
        fm_w = max(
            len("FM_TOK"), *(len(f"{m.frontmatter_tokens:,}") for m in report.markdown_skills)
        )
        desc_w = max(
            len("DESC_TOK"), *(len(f"{m.description_tokens:,}") for m in report.markdown_skills)
        )
        body_w = max(len("BODY_TOK"), *(len(f"{m.body_tokens:,}") for m in report.markdown_skills))
        file_w = max(len("FILE_TOK"), *(len(f"{m.file_tokens:,}") for m in report.markdown_skills))
        m_header = (
            f"{'SKILL FILES':<{sk_w}}  {'KIND':<{knd_w}}  {'FM_TOK':>{fm_w}}  "
            f"{'DESC_TOK':>{desc_w}}  {'BODY_TOK':>{body_w}}  {'FILE_TOK':>{file_w}}  STATUS"
        )
        m_sep = "-" * max(len(m_header), 78)
        lines.append(m_sep)
        lines.append(m_header)
        lines.append(m_sep)
        for m in report.markdown_skills:
            lines.append(
                f"{m.name:<{sk_w}}  {m.kind:<{knd_w}}  {m.frontmatter_tokens:>{fm_w},}  "
                f"{m.description_tokens:>{desc_w},}  {m.body_tokens:>{body_w},}  "
                f"{m.file_tokens:>{file_w},}  {m.status}"
            )
        lines.append(m_sep)

    if report.findings:
        lines.append("")
        sev_w = max(len("SEVERITY"), *(len(f.severity.value.upper()) for f in report.findings))
        rule_w = max(len("RULE"), *(len(f.rule_id) for f in report.findings))
        targets = [
            f.tool_name or f.resource_name or f.skill_name or f.server_name or "<total>"
            for f in report.findings
        ]
        tgt_w = max(len("TARGET"), *(len(t) for t in targets))

        f_header = f"{'SEVERITY':<{sev_w}}  {'RULE':<{rule_w}}  {'TARGET':<{tgt_w}}  MESSAGE"
        max_f_len = max(
            len(f_header),
            *(sev_w + 2 + rule_w + 2 + tgt_w + 2 + len(f.message) for f in report.findings),
        )
        f_sep = "-" * min(112, max(max_f_len, 78))
        lines.append(f_header)
        lines.append(f_sep)
        for finding, tgt in zip(report.findings, targets, strict=True):
            lines.append(
                f"{finding.severity.value.upper():<{sev_w}}  {finding.rule_id:<{rule_w}}  "
                f"{tgt:<{tgt_w}}  {finding.message}"
            )
        lines.append(f_sep)

    mode = " (strict)" if report.thresholds.strict and report.exit_code != 0 else ""
    status_lbl = report.status_label
    if status_lbl == "PASS":
        lines.append(
            f"PASS: Within budget ({report.total_tokens:,}/{report.thresholds.max_total_tokens:,} "
            f"tokens, {report.context_share_pct:.2f}% of {ctx_lbl} ctx); "
            f"{report.error_count} error(s), {report.warning_count} warning(s)."
        )
    else:
        lines.append(
            f"{status_lbl}{mode}: {report.total_tokens:,}/{report.thresholds.max_total_tokens:,} "
            f"tokens ({report.context_share_pct:.2f}% of {ctx_lbl} ctx) | "
            f"{report.error_count} error(s), {report.warning_count} warning(s)."
        )

    return "\n".join(lines)


def render_json(report: AuditReport) -> str:
    """Render deterministic schema-versioned JSON output.

    JSON-only audits stay byte-identical to v0.3.0 (apart from tool_version); Markdown
    skill fields are emitted only when at least one Markdown source is present (D7).
    """
    visible = _visible_tools(report)
    has_markdown = bool(report.markdown_skills)

    thresholds_obj: dict[str, Any] = {
        "max_total_tokens": report.thresholds.max_total_tokens,
        "max_tool_tokens": report.thresholds.max_tool_tokens,
        "max_desc_chars": report.thresholds.max_desc_chars,
        "max_params": report.thresholds.max_params,
        "max_depth": report.thresholds.max_depth,
        "context_window": report.thresholds.context_window,
        "max_context_pct": report.thresholds.max_context_pct,
        "max_skills_per_connector": report.thresholds.max_skills_per_connector,
        "max_skill_tokens": report.thresholds.max_skill_tokens,
        "max_resource_bytes": report.thresholds.max_resource_bytes,
        "top": report.thresholds.top,
        "disabled_rules": sorted(report.thresholds.disabled_rules),
    }
    if has_markdown:
        thresholds_obj["max_skill_desc_tokens"] = report.thresholds.max_skill_desc_tokens
        thresholds_obj["max_skill_body_tokens"] = report.thresholds.max_skill_body_tokens

    summary_obj: dict[str, Any] = {
        "files_audited": len(report.sources),
        "servers_count": report.servers_count,
        "tools_count": len(report.tools),
        "displayed_tools_count": len(visible),
        "server_configs_count": len(report.server_configs),
        "skill_groups_count": len(report.skill_groups),
        "skills_count": sum(g.skill_count for g in report.skill_groups),
        "resources_count": len(report.resources),
        "total_tool_tokens": report.total_tool_tokens,
        "total_config_tokens": report.total_config_tokens,
        "total_skill_tokens": report.total_skill_tokens,
        "total_resource_tokens": report.total_resource_tokens,
        "total_tokens": report.total_tokens,
        "total_json_bytes": report.total_json_bytes,
        "total_chars": report.total_chars,
        "context_share_pct": report.context_share_pct,
        "errors": report.error_count,
        "warnings": report.warning_count,
        "infos": report.info_count,
    }
    if has_markdown:
        summary_obj["markdown_skills_count"] = len(report.markdown_skills)
        summary_obj["total_skill_frontmatter_tokens"] = report.total_skill_frontmatter_tokens
        summary_obj["total_skill_body_tokens"] = report.total_skill_body_tokens
        summary_obj["combined_context_tokens"] = report.combined_context_tokens

    sources_list: list[dict[str, Any]] = []
    for s in report.sources:
        entry: dict[str, Any] = {
            "path": s.path,
            "format": s.format_kind,
            "has_bom": s.has_bom,
            "tools_count": len(s.tools),
            "server_configs_count": len(s.server_configs),
            "skill_groups_count": len(s.skill_groups),
            "resources_count": len(s.resources),
        }
        if has_markdown:
            entry["markdown_skills_count"] = len(s.markdown_skills)
        sources_list.append(entry)

    findings_list: list[dict[str, Any]] = []
    for f in report.findings:
        f_obj: dict[str, Any] = {
            "rule_id": f.rule_id,
            "severity": f.severity.value,
            "path": f.path,
            "tool_name": f.tool_name,
            "resource_name": f.resource_name,
            "server_name": f.server_name,
            "message": f.message,
            "remediation": f.remediation,
            "evidence": f.evidence,
        }
        if has_markdown:
            f_obj["skill_name"] = f.skill_name
        findings_list.append(f_obj)

    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "tool": "mcp-schema-budget",
        "tool_version": report.tool_version,
        "estimator": report.estimator,
        "status": report.status_label,
        "exit_code": int(report.exit_code),
        "strict": report.thresholds.strict,
        "thresholds": thresholds_obj,
        "summary": summary_obj,
        "sources": sources_list,
        "server_configs": [
            {
                "server": c.server,
                "source_path": c.source_path,
                "transport": c.transport,
                "disabled": c.disabled,
                "env_key_count": c.env_key_count,
                "arg_count": c.arg_count,
                "tokens": c.tokens,
                "json_bytes": c.json_bytes,
                "char_count": c.char_count,
            }
            for c in report.server_configs
        ],
        "skill_groups": [
            {
                "connector": g.connector,
                "source_path": g.source_path,
                "skill_count": g.skill_count,
                "tokens": g.tokens,
                "json_bytes": g.json_bytes,
                "char_count": g.char_count,
                "disabled": g.disabled,
                "status": g.status,
            }
            for g in report.skill_groups
        ],
        "resources": [
            {
                "name": r.name,
                "uri": r.uri,
                "server": r.server,
                "source_path": r.source_path,
                "mime_type": r.mime_type,
                "declared_size_bytes": r.declared_size_bytes,
                "is_template": r.is_template,
                "tokens": r.tokens,
                "json_bytes": r.json_bytes,
                "char_count": r.char_count,
                "status": r.status,
            }
            for r in report.resources
        ],
        "tools": [
            {
                "name": t.name,
                "server": t.server,
                "source_path": t.source_path,
                "tokens": t.tokens,
                "json_bytes": t.json_bytes,
                "char_count": t.char_count,
                "param_count": t.param_count,
                "schema_depth": t.schema_depth,
                "description_chars": t.description_chars,
                "max_param_desc_chars": t.max_param_desc_chars,
                "verbose_param_count": t.verbose_param_count,
                "has_description": t.has_description,
                "status": t.status,
            }
            for t in visible
        ],
        "findings": findings_list,
    }
    if has_markdown:
        payload["markdown_skills"] = [
            {
                "path": m.path,
                "kind": m.kind,
                "name": m.name,
                "frontmatter_tokens": m.frontmatter_tokens,
                "description_tokens": m.description_tokens,
                "body_tokens": m.body_tokens,
                "file_tokens": m.file_tokens,
                "frontmatter_issues": list(m.frontmatter_issues),
                "status": m.status,
            }
            for m in report.markdown_skills
        ]
    return json.dumps(payload, indent=2, ensure_ascii=False)


def render_sarif(report: AuditReport) -> str:
    """Render SARIF 2.1.0 output compatible with GitHub Code Scanning."""
    sarif_rules = [
        {
            "id": r.rule_id,
            "name": "".join(
                word.capitalize() for word in r.title.replace("-", " ").replace("/", " ").split()
            ),
            "shortDescription": {"text": r.title},
            "fullDescription": {"text": r.summary},
            "help": {"text": r.remediation},
            "helpUri": r.help_uri,
            "defaultConfiguration": {"level": _sarif_level(r.default_severity)},
            "properties": {"tags": ["mcp", "token-budget", r.category]},
        }
        for r in RULES
    ]

    results: list[dict[str, Any]] = []
    for f in report.findings:
        props: dict[str, Any] = {"remediation": f.remediation}
        if f.tool_name:
            props["toolName"] = f.tool_name
        if f.resource_name:
            props["resourceName"] = f.resource_name
        if f.skill_name:
            props["skillName"] = f.skill_name
        if f.server_name:
            props["serverName"] = f.server_name
        if f.evidence:
            props["evidence"] = f.evidence
            if f.rule_id == "MTB010" and ":" in f.evidence:
                props["category"] = f.evidence.split(":", 1)[0]

        results.append(
            {
                "ruleId": f.rule_id,
                "level": _sarif_level(f.severity),
                "message": {"text": f.message},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": f.path.replace("\\", "/")},
                            "region": {"startLine": 1},
                        }
                    }
                ],
                "properties": props,
            }
        )

    sarif_doc: dict[str, Any] = {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "mcp-schema-budget",
                        "version": report.tool_version,
                        "informationUri": TOOL_INFO_URI,
                        "rules": sarif_rules,
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(sarif_doc, indent=2, ensure_ascii=False)


def render_rules_table(rules: tuple[RuleSpec, ...] = RULES) -> str:
    """Render all built-in MTB001-MTB010 diagnostic rules as a readable table."""
    id_w = max(len("RULE"), *(len(r.rule_id) for r in rules))
    sev_w = max(len("SEVERITY"), *(len(r.default_severity.value.upper()) for r in rules))
    cat_w = max(len("CATEGORY"), *(len(r.category) for r in rules))

    header = f"{'RULE':<{id_w}}  {'SEVERITY':<{sev_w}}  {'CATEGORY':<{cat_w}}  TITLE"
    sep = "-" * max(len(header) + 32, 78)
    lines = [header, sep]
    for r in rules:
        lines.append(
            f"{r.rule_id:<{id_w}}  {r.default_severity.value.upper():<{sev_w}}  "
            f"{r.category:<{cat_w}}  {r.title}"
        )
    return "\n".join(lines)


def render_rules_json(rules: tuple[RuleSpec, ...] = RULES) -> str:
    """Render all built-in MTB001-MTB010 diagnostic rules as JSON."""
    payload = {
        "schema_version": "1.0",
        "tool": "mcp-schema-budget",
        "rules": [
            {
                "rule_id": r.rule_id,
                "title": r.title,
                "default_severity": r.default_severity.value,
                "category": r.category,
                "summary": r.summary,
                "remediation": r.remediation,
                "help_uri": r.help_uri,
            }
            for r in rules
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)
