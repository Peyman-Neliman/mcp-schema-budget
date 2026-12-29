"""CLI integration tests covering table, JSON, SARIF, rules, version, and validation."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from mcp_schema_budget import __version__
from mcp_schema_budget.cli import main
from mcp_schema_budget.formatters import render_sarif, render_table
from mcp_schema_budget.models import AuditReport, BudgetThresholds, ExitCode, Finding, Severity
from mcp_schema_budget.tokenizer import ESTIMATOR_ID

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_cli_version_rules_and_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["version"]) == int(ExitCode.CLEAN)
    assert capsys.readouterr().out.strip() == f"mcp-schema-budget {__version__}"

    assert main(["--version"]) == int(ExitCode.CLEAN)
    assert capsys.readouterr().out.strip() == f"mcp-schema-budget {__version__}"

    assert main([]) == int(ExitCode.CLEAN)
    assert "usage: mcp-schema-budget" in capsys.readouterr().out

    assert main(["rules"]) == int(ExitCode.CLEAN)
    rules_out = capsys.readouterr().out
    for idx in range(1, 11):
        assert f"MTB{idx:03d}" in rules_out

    assert main(["rules", "--format", "json"]) == int(ExitCode.CLEAN)
    rules_json = json.loads(capsys.readouterr().out)
    assert rules_json["schema_version"] == "1.0"
    assert len(rules_json["rules"]) == 10


def test_python_dash_m_entrypoint() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "mcp_schema_budget", "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stdout.strip() == f"mcp-schema-budget {__version__}"


def test_cli_audit_table_json_sarif_and_top(capsys: pytest.CaptureFixture[str]) -> None:
    lean_path = str(REPO_ROOT / "examples" / "lean_tools.json")
    bloated_path = str(REPO_ROOT / "examples" / "bloated_tools.json")

    # Table PASS
    assert main(["audit", lean_path]) == int(ExitCode.CLEAN)
    out_lean = capsys.readouterr().out
    assert "PASS: Within budget" in out_lean

    # JSON schema stability
    assert main(["audit", bloated_path, "--format", "json", "--top", "2"]) == int(
        ExitCode.OVER_BUDGET
    )
    doc = json.loads(capsys.readouterr().out)
    assert doc["schema_version"] == "1.0"
    assert doc["tool"] == "mcp-schema-budget"
    assert doc["estimator"] == ESTIMATOR_ID
    assert doc["status"] == "OVER_BUDGET"
    assert doc["summary"]["tools_count"] == 4
    assert doc["summary"]["displayed_tools_count"] == 2
    assert len(doc["tools"]) == 2
    assert doc["tools"][0]["tokens"] >= doc["tools"][1]["tokens"]

    # Table with --top displays truncation line
    assert main(["audit", bloated_path, "--top", "2", "--context-window", "32768"]) == int(
        ExitCode.OVER_BUDGET
    )
    top_table = capsys.readouterr().out
    assert "... showing top 2 of 4 tools by tokens" in top_table
    assert "32,768 ctx" in top_table

    # SARIF 2.1.0 validation
    assert main(["audit", bloated_path, "--format", "sarif"]) == int(ExitCode.OVER_BUDGET)
    sarif = json.loads(capsys.readouterr().out)
    assert sarif["version"] == "2.1.0"
    assert sarif["$schema"].endswith("sarif-2.1.0.json")
    run = sarif["runs"][0]
    assert run["tool"]["driver"]["name"] == "mcp-schema-budget"
    assert len(run["tool"]["driver"]["rules"]) == 10
    assert len(run["results"]) >= 6
    assert all("locations" in r and "ruleId" in r for r in run["results"])


def test_cli_audit_multi_file_with_mcp_servers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = tmp_path / "servers.json"
    cfg.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "git": {"command": "uvx", "args": ["mcp-server-git"]},
                    "off": {"command": "node", "disabled": True},
                }
            }
        ),
        encoding="utf-8",
    )
    lean_path = str(REPO_ROOT / "examples" / "lean_tools.json")
    assert main(["audit", lean_path, str(cfg)]) == int(ExitCode.CLEAN)
    out = capsys.readouterr().out
    assert "TRANSPORT" in out
    assert "DISABLED" in out
    assert "PASS: Within budget" in out


def test_cli_validation_errors_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    lean = str(REPO_ROOT / "examples" / "lean_tools.json")
    bad_invocations = [
        ["audit", lean, "--max-total-tokens", "0"],
        ["audit", lean, "--max-tool-tokens", "-5"],
        ["audit", lean, "--max-desc-chars", "0"],
        ["audit", lean, "--max-params", "0"],
        ["audit", lean, "--max-depth", "0"],
        ["audit", lean, "--context-window", "0"],
        ["audit", lean, "--top", "0"],
        ["audit", lean, "--max-context-pct", "0"],
        ["audit", lean, "--max-context-pct", "105"],
        ["audit", lean, "--disable", "MTB999"],
        ["audit", "--unknown-flag"],
    ]
    for argv in bad_invocations:
        assert main(argv) == int(ExitCode.OPERATIONAL_ERROR)
        capsys.readouterr()


def test_render_info_finding_sarif_note_level() -> None:
    report = AuditReport(
        tool_version=__version__,
        estimator=ESTIMATOR_ID,
        sources=(),
        tools=(),
        server_configs=(),
        findings=(
            Finding(
                rule_id="MTB006",
                severity=Severity.INFO,
                message="Informational note.",
                path="sample.json",
                remediation="None.",
            ),
        ),
        thresholds=BudgetThresholds(),
        total_tool_tokens=0,
        total_config_tokens=0,
        total_tokens=0,
        total_json_bytes=0,
        total_chars=0,
        servers_count=0,
        context_share_pct=0.0,
    )
    sarif = json.loads(render_sarif(report))
    assert sarif["runs"][0]["results"][0]["level"] == "note"
    assert "PASS:" in render_table(report)


def test_pathologically_deep_json_is_an_operational_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    deep = tmp_path / "deep.json"
    deep.write_text("[" * 100_000, encoding="utf-8")
    assert main(["audit", str(deep)]) == int(ExitCode.OPERATIONAL_ERROR)
    err = capsys.readouterr().err
    assert "too deep to analyze safely" in err
    assert "Traceback" not in err


def test_threshold_errors_are_not_mangled_by_secret_redaction(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tools = tmp_path / "tools.json"
    tools.write_text('{"tools": []}', encoding="utf-8")
    code = main(["audit", str(tools), "--max-total-tokens", "-5"])
    assert code == int(ExitCode.OPERATIONAL_ERROR)
    assert "--max-total-tokens must be a positive integer (got -5)." in capsys.readouterr().err
