"""Tests for v0.2.0 connector/plugin skill budgets (MTB007) and unbounded retrieval (MTB008)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mcp_schema_budget import parser as parser_mod
from mcp_schema_budget.cli import main
from mcp_schema_budget.engine import audit_files
from mcp_schema_budget.models import BudgetThresholds, ExitCode, InputError
from mcp_schema_budget.parser import parse_mcp_file
from mcp_schema_budget.redactor import REDACTED

REPO_ROOT = Path(__file__).resolve().parents[1]
CANARY = "CANARY_V020_SECRET_DO_NOT_LEAK_77"


def _write_json(path: Path, data: Any) -> Path:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def _make_skill(idx: int, *, words: int = 8) -> dict[str, Any]:
    return {
        "name": f"skill_{idx}",
        "description": " ".join(f"detail{idx}_{w}" for w in range(words)),
        "prompt": " ".join(f"instruction{idx}_{w}" for w in range(words)),
    }


def test_parse_all_skill_container_shapes(tmp_path: Path) -> None:
    # 1. Top-level {"skills": [...]} with string and object items
    top_skills = _write_json(
        tmp_path / "top_skills.json",
        {
            "connector": "mail_connector",
            "skills": [
                "triage_inbox: Classify unread messages.",
                {"name": "draft_reply", "description": "Draft a concise reply.", "prompt": "Reply"},
            ],
        },
    )
    parsed_top = parse_mcp_file(top_skills)
    assert parsed_top.format_kind == "skills"
    assert len(parsed_top.skill_groups) == 1
    assert parsed_top.skill_groups[0].connector == "mail_connector"
    assert parsed_top.skill_groups[0].skill_count == 2
    assert parsed_top.skill_groups[0].tokens > 0

    # 2. Top-level {"connectors": ...} and {"plugins": ...} with list, dict, empty, disabled
    multi_conn = _write_json(
        tmp_path / "connectors_plugins.json",
        {
            "connectors": {
                "crm_dict": {
                    "skills": {
                        "sync_leads": "Sync CRM leads into the active workspace.",
                        "summarize_account": {
                            "description": "Summarize recent account history.",
                            "schema": {"type": "object", "properties": {"id": {"type": "string"}}},
                        },
                    }
                },
                "bare_list": ["quick_note", "quick_tag"],
                "empty_conn": {"enabled": True},
            },
            "plugins": {
                "off_plugin": {
                    "enabled": False,
                    "skills": [_make_skill(i) for i in range(15)],
                }
            },
        },
    )
    parsed_multi = parse_mcp_file(multi_conn)
    assert parsed_multi.format_kind == "mixed"
    by_conn = {g.connector: g for g in parsed_multi.skill_groups}
    assert set(by_conn) == {"crm_dict", "bare_list", "empty_conn", "off_plugin"}
    assert by_conn["crm_dict"].skill_count == 2
    assert by_conn["bare_list"].skill_count == 2
    assert by_conn["empty_conn"].skill_count == 0
    assert by_conn["empty_conn"].tokens == 0
    assert by_conn["off_plugin"].disabled is True
    assert by_conn["off_plugin"].tokens == 0

    # 3. Nested "skills" inside mcpServers.<name> and servers.<name>
    nested = _write_json(
        tmp_path / "nested_skills.json",
        {
            "mcpServers": {
                "github": {
                    "command": "npx",
                    "args": ["-y", "mcp-github"],
                    "skills": ["triage_pr", "summarize_diff"],
                },
                "disabled_mcp": {
                    "command": "node",
                    "disabled": True,
                    "skills": [_make_skill(i) for i in range(20)],
                },
            },
            "servers": {
                "docs_only_skills": {
                    "skills": [{"name": "summarize_doc", "description": "Summarize page."}]
                },
                "tools_and_skills": {
                    "tools": [
                        {
                            "name": "read_doc",
                            "description": "Read a doc.",
                            "inputSchema": {"type": "object", "properties": {}},
                        }
                    ],
                    "skills": ["rewrite_doc"],
                },
            },
        },
    )
    parsed_nested = parse_mcp_file(nested)
    assert parsed_nested.format_kind == "mixed"
    assert len(parsed_nested.tools) == 1
    assert len(parsed_nested.server_configs) == 2
    nested_by_conn = {g.connector: g for g in parsed_nested.skill_groups}
    assert set(nested_by_conn) == {
        "github",
        "disabled_mcp",
        "docs_only_skills",
        "tools_and_skills",
    }
    assert nested_by_conn["github"].skill_count == 2
    assert nested_by_conn["disabled_mcp"].disabled is True
    assert nested_by_conn["disabled_mcp"].tokens == 0
    assert nested_by_conn["docs_only_skills"].skill_count == 1
    assert nested_by_conn["tools_and_skills"].skill_count == 1


def test_mtb007_single_connector_count_and_token_bloat_and_disabled_skip(tmp_path: Path) -> None:
    payload = {
        "connectors": {
            "bloated_suite": {"skills": [_make_skill(i, words=20) for i in range(12)]},
            "small_helper": {"skills": [_make_skill(0, words=3)]},
            "disabled_suite": {
                "disabled": True,
                "skills": [_make_skill(i, words=25) for i in range(30)],
            },
        }
    }
    f = _write_json(tmp_path / "skills.json", payload)

    report = audit_files([f], thresholds=BudgetThresholds(max_total_tokens=10000))
    mtb007 = [finding for finding in report.findings if finding.rule_id == "MTB007"]
    assert len(mtb007) == 1
    assert mtb007[0].server_name == "bloated_suite"
    assert "12 skills > 10" in mtb007[0].message
    assert report.total_skill_tokens == report.total_tokens
    assert report.total_skill_tokens > 0
    assert report.exit_code is ExitCode.CLEAN
    assert report.status_label == "WARN"

    by_conn = {g.connector: g for g in report.skill_groups}
    assert by_conn["bloated_suite"].status == "WARN"
    assert by_conn["small_helper"].status == "OK"
    assert by_conn["disabled_suite"].status == "DISABLED"
    assert by_conn["disabled_suite"].tokens == 0

    # Under --strict, MTB007 fails with exit code 1
    strict_report = audit_files(
        [f],
        thresholds=BudgetThresholds(max_total_tokens=10000, strict=True),
    )
    assert strict_report.exit_code is ExitCode.OVER_BUDGET
    assert strict_report.status_label == "FAIL"


def test_mtb007_combined_multi_connector_threshold_and_total_budget(tmp_path: Path) -> None:
    # Two connectors each under max_skills_per_connector=10 and under max_skill_tokens=400,
    # but their combined skill tokens exceed 400!
    f = _write_json(
        tmp_path / "multi_conn.json",
        {
            "connectors": {
                "alpha": {"skills": [_make_skill(i, words=12) for i in range(4)]},
                "beta": {"skills": [_make_skill(i, words=12) for i in range(4)]},
            }
        },
    )
    probe = parse_mcp_file(f)
    per_conn = probe.skill_groups[0].tokens
    combined = sum(g.tokens for g in probe.skill_groups)
    assert per_conn < combined

    # Set cap strictly between single-connector tokens and combined tokens
    cap = per_conn + 5
    assert cap < combined
    report = audit_files(
        [f],
        thresholds=BudgetThresholds(
            max_total_tokens=10000,
            max_skills_per_connector=10,
            max_skill_tokens=cap,
        ),
    )
    mtb007 = [finding for finding in report.findings if finding.rule_id == "MTB007"]
    assert len(mtb007) == 1
    assert mtb007[0].server_name is None
    assert "Combined skills across 2 connectors" in mtb007[0].message

    # total_skill_tokens feeds directly into total_tokens (MTB001 triggers if over budget)
    over_report = audit_files(
        [f],
        thresholds=BudgetThresholds(max_total_tokens=cap, max_skill_tokens=10000),
    )
    assert over_report.over_budget is True
    assert any(finding.rule_id == "MTB001" for finding in over_report.findings)


def test_mtb008_unbounded_vs_bounded_bulk_retrieval_tools(tmp_path: Path) -> None:
    f = _write_json(
        tmp_path / "retrieval_tools.json",
        {
            "server": "data",
            "tools": [
                # Unbounded snake_case & camelCase & empty object & namespaced -> MUST flag
                {
                    "name": "list_orders",
                    "description": "List customer orders.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"customer_id": {"type": "string"}},
                    },
                },
                {
                    "name": "searchDocs",
                    "description": "Search workspace documentation.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                    },
                },
                {
                    "name": "query_events",
                    "description": "Query telemetry events.",
                    "inputSchema": {"type": "object"},
                },
                {
                    "name": "findUsers",
                    "description": "Find matching users.",
                    "inputSchema": {},
                },
                {
                    "name": "fetch_logs",
                    "description": "Fetch application logs.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"service": {"type": "string"}},
                    },
                },
                {
                    "name": "getAllRepos",
                    "description": "Return all repositories.",
                    "inputSchema": {"type": "object", "properties": {}},
                },
                {
                    "name": "export_audit_rows",
                    "description": "Export audit rows.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"table": {"type": "string"}},
                    },
                },
                {
                    "name": "dump_metrics",
                    "description": "Dump raw metrics.",
                    "inputSchema": {"type": "object", "properties": {}},
                },
                {
                    "name": "crm:scan_accounts",
                    "description": "Scan CRM accounts.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"region": {"type": "string"}},
                    },
                },
                # Bounded variants -> MUST NOT flag
                {
                    "name": "list_files",
                    "description": "List files with a limit.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string"},
                            "limit": {"type": "integer"},
                        },
                    },
                },
                {
                    "name": "search_issues",
                    "description": "Search issues with camelCase pageSize.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string"},
                            "pageSize": {"type": "integer"},
                        },
                    },
                },
                {
                    "name": "query_vectors",
                    "description": "Query vectors with top_k.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "embedding": {"type": "string"},
                            "top_k": {"type": "integer"},
                        },
                    },
                },
                {
                    "name": "fetch_messages",
                    "description": "Fetch messages with cursor.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "channel": {"type": "string"},
                            "cursor": {"type": "string"},
                        },
                    },
                },
                {
                    "name": "export_logs",
                    "description": "Export logs with max_bytes.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "service": {"type": "string"},
                            "max_bytes": {"type": "integer"},
                        },
                    },
                },
                # Single-record point fetch & non-bulk verb & non-object schema -> MUST NOT flag
                {
                    "name": "fetch_record",
                    "description": "Fetch one record by ID.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"record_id": {"type": "string"}},
                        "required": ["record_id"],
                    },
                },
                {
                    "name": "create_issue",
                    "description": "Create a new issue.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"title": {"type": "string"}},
                    },
                },
                {
                    "name": "list_no_schema",
                    "description": "Tool omitting inputSchema entirely.",
                },
                {
                    "name": "list_string_schema",
                    "description": "Non-object schema.",
                    "inputSchema": {"type": "string"},
                },
            ],
        },
    )

    report = audit_files([f])
    flagged = {finding.tool_name for finding in report.findings if finding.rule_id == "MTB008"}
    assert flagged == {
        "list_orders",
        "searchDocs",
        "query_events",
        "findUsers",
        "fetch_logs",
        "getAllRepos",
        "export_audit_rows",
        "dump_metrics",
        "crm:scan_accounts",
    }
    assert report.exit_code is ExitCode.CLEAN
    assert report.status_label == "WARN"

    strict_report = audit_files([f], thresholds=BudgetThresholds(strict=True))
    assert strict_report.exit_code is ExitCode.OVER_BUDGET
    assert strict_report.status_label == "FAIL"

    # Disabling MTB008 suppresses all payload findings
    disabled_report = audit_files(
        [f],
        thresholds=BudgetThresholds(disabled_rules=frozenset({"MTB008"})),
    )
    assert all(finding.rule_id != "MTB008" for finding in disabled_report.findings)


def test_bundled_connector_skills_example_and_cli_outputs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    example = str(REPO_ROOT / "examples" / "connector_skills.json")

    # Default run: WARN (exit 0) with connector table & MTB007 + MTB008
    assert main(["audit", example]) == int(ExitCode.CLEAN)
    table_out = capsys.readouterr().out
    assert "CONNECTOR" in table_out
    assert "workspace_suite" in table_out
    assert "DISABLED" in table_out
    assert "MTB007" in table_out
    assert "MTB008" in table_out

    # --strict run: FAIL (exit 1)
    assert main(["audit", example, "--strict"]) == int(ExitCode.OVER_BUDGET)
    strict_out = capsys.readouterr().out
    assert "FAIL (strict):" in strict_out

    # JSON output includes additive skill_groups & total_skill_tokens
    assert main(["audit", example, "--format", "json"]) == int(ExitCode.CLEAN)
    doc = json.loads(capsys.readouterr().out)
    assert doc["schema_version"] == "1.0"
    assert doc["thresholds"]["max_skills_per_connector"] == 10
    assert doc["thresholds"]["max_skill_tokens"] == 1500
    assert doc["summary"]["skill_groups_count"] == 3
    assert doc["summary"]["total_skill_tokens"] > 0
    assert (
        doc["summary"]["total_tokens"]
        == doc["summary"]["total_tool_tokens"]
        + doc["summary"]["total_config_tokens"]
        + doc["summary"]["total_skill_tokens"]
    )
    assert len(doc["skill_groups"]) == 3
    assert {f["rule_id"] for f in doc["findings"]} == {"MTB007", "MTB008"}

    # SARIF output includes MTB007 and MTB008 rule metadata and results
    assert main(["audit", example, "--format", "sarif"]) == int(ExitCode.CLEAN)
    sarif = json.loads(capsys.readouterr().out)
    rule_ids = {r["id"] for r in sarif["runs"][0]["tool"]["driver"]["rules"]}
    assert {"MTB007", "MTB008"}.issubset(rule_ids)
    result_rule_ids = {r["ruleId"] for r in sarif["runs"][0]["results"]}
    assert result_rule_ids == {"MTB007", "MTB008"}

    # Tool-only table output stays clean without CONNECTOR table
    lean = str(REPO_ROOT / "examples" / "lean_tools.json")
    assert main(["audit", lean]) == int(ExitCode.CLEAN)
    lean_out = capsys.readouterr().out
    assert "CONNECTOR" not in lean_out
    assert "| skills=" not in lean_out


def test_v020_cli_threshold_validation_utf16_bounded_read_and_recursion_errors(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lean = str(REPO_ROOT / "examples" / "lean_tools.json")

    # Invalid new CLI thresholds exit 2 cleanly without secret-redaction mangling
    for flag in ("--max-skills-per-connector", "--max-skill-tokens"):
        assert main(["audit", lean, flag, "0"]) == int(ExitCode.OPERATIONAL_ERROR)
        err = capsys.readouterr().err
        assert f"{flag} must be a positive integer (got 0)." in err

    # UTF-16 LE & UTF-16 BE BOM files emit a helpful UTF-8 conversion hint (exit 2)
    for encoding in ("utf-16-le", "utf-16-be"):
        bom = b"\xff\xfe" if encoding == "utf-16-le" else b"\xfe\xff"
        utf16_file = tmp_path / f"sample_{encoding}.json"
        utf16_file.write_bytes(bom + '{"tools": []}'.encode(encoding))
        assert main(["audit", str(utf16_file)]) == int(ExitCode.OPERATIONAL_ERROR)
        err = capsys.readouterr().err
        assert "UTF-16 BOM" in err
        assert "UTF-8" in err

    # Bounded read rejects oversized files even if stat size were bypassed
    assert parser_mod.MAX_FILE_BYTES == 5 * 1024 * 1024
    small = _write_json(tmp_path / "bounded.json", {"skills": ["a", "b", "c"]})
    monkeypatch.setattr(parser_mod, "MAX_FILE_BYTES", 10)
    with pytest.raises(InputError, match="maximum allowed size"):
        parse_mcp_file(small)

    # Invalid skill/connector shapes raise clean InputError
    bad_shapes: list[tuple[str, Any, str]] = [
        ("bad_skills_type.json", {"skills": 42}, "Invalid 'skills' field"),
        ("bad_skill_list_item.json", {"skills": [123]}, "Invalid skill entry"),
        ("bad_skill_dict_item.json", {"skills": {"a": 123}}, "Invalid skill entry"),
        ("bad_connectors_type.json", {"connectors": []}, "Invalid 'connectors' field"),
        ("bad_connector_entry.json", {"connectors": {"c": 99}}, "Invalid connector entry"),
        ("bad_plugins_entry.json", {"plugins": {"p": "nope"}}, "Invalid plugin entry"),
        ("bad_server_scalar.json", {"servers": {"s": 123}}, "Unsupported server entry"),
    ]
    monkeypatch.setattr(parser_mod, "MAX_FILE_BYTES", 5 * 1024 * 1024)
    for fname, payload, match in bad_shapes:
        p = _write_json(tmp_path / fname, payload)
        with pytest.raises(InputError, match=match):
            parse_mcp_file(p)

    # Deeply nested skill JSON hits RecursionError guard cleanly (exit 2)
    deep_skills = tmp_path / "deep_skills.json"
    deep_skills.write_text('{"skills":' + "[" * 50_000, encoding="utf-8")
    assert main(["audit", str(deep_skills)]) == int(ExitCode.OPERATIONAL_ERROR)
    err = capsys.readouterr().err
    assert "too deep to analyze safely" in err
    assert "Traceback" not in err


def test_v020_secret_and_home_path_canary_never_leaks_for_skills_and_payload(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    leaky = _write_json(
        tmp_path / "leaky_skills.json",
        {
            "servers": {
                f"srv_TOKEN={CANARY}": {
                    "tools": [
                        {
                            "name": f"list_API_KEY={CANARY}",
                            "description": (
                                f"Uses Bearer {CANARY} and C:\\Users\\AlicePrivate\\notes.txt"
                            ),
                            "inputSchema": {
                                "type": "object",
                                "properties": {
                                    f"filter_SECRET={CANARY}": {"type": "string"},
                                },
                            },
                        }
                    ]
                }
            },
            "connectors": {
                f"conn_API_KEY={CANARY}_C:\\Users\\AlicePrivate\\plugin": {
                    "skills": [
                        {
                            "name": f"skill_TOKEN={CANARY}_{i}",
                            "description": (
                                f"Authorization: Bearer {CANARY} "
                                f"path=C:\\Users\\AlicePrivate\\skill_{i}.md"
                            ),
                            "prompt": f"DATABASE_DSN=postgres://admin:{CANARY}@db.local/app",
                        }
                        for i in range(12)
                    ]
                }
            },
        },
    )

    for fmt in ("table", "json", "sarif"):
        code = main(["audit", str(leaky), "--format", fmt, "--strict"])
        assert code == int(ExitCode.OVER_BUDGET)
        cap = capsys.readouterr()
        combined = cap.out + cap.err
        assert CANARY not in combined, f"Canary leaked in {fmt} output!"
        assert "AlicePrivate" not in combined, f"Home path leaked in {fmt} output!"
        assert REDACTED in cap.out
        assert "MTB007" in cap.out
        assert "MTB008" in cap.out
