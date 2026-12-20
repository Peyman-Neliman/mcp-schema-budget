"""Tests for the MTB001-MTB006 diagnostic engine and bundled example files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp_schema_budget.engine import audit_files
from mcp_schema_budget.models import BudgetThresholds, ExitCode, Severity

REPO_ROOT = Path(__file__).resolve().parents[1]


def _write_json(path: Path, data: Any) -> Path:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def test_bundled_examples_lean_and_bloated() -> None:
    lean = audit_files([REPO_ROOT / "examples" / "lean_tools.json"])
    assert lean.exit_code is ExitCode.CLEAN
    assert lean.status_label == "PASS"
    assert lean.findings == ()
    assert len(lean.tools) == 3
    assert all(t.status == "OK" for t in lean.tools)

    bloated = audit_files([REPO_ROOT / "examples" / "bloated_tools.json"])
    assert bloated.exit_code is ExitCode.OVER_BUDGET
    assert bloated.status_label == "OVER_BUDGET"
    rule_ids = {f.rule_id for f in bloated.findings}
    assert {"MTB001", "MTB002", "MTB003", "MTB004", "MTB005"}.issubset(rule_ids)
    assert "MTB006" not in rule_ids  # < 5% of 128k default context window


def test_mtb001_through_mtb006_individual_rules_and_strict_mode(tmp_path: Path) -> None:
    # Tool with warnings only (MTB003 verbose, MTB004 deep/params, MTB005 dup + missing desc)
    nested: dict[str, Any] = {"type": "string", "description": "x" * 350}
    for _ in range(5):
        nested = {"type": "object", "properties": {"child": nested}}
    props: dict[str, Any] = {f"p{i}": {"type": "string"} for i in range(13)}
    props["deep"] = nested

    f = _write_json(
        tmp_path / "warn_only.json",
        {
            "server": "demo",
            "tools": [
                {
                    "name": "complex_tool",
                    "description": "y" * 320,
                    "inputSchema": {"type": "object", "properties": props},
                },
                {
                    "name": "complex_tool",
                    "description": "",
                    "inputSchema": {"type": "object", "properties": {}},
                },
            ],
        },
    )

    # Relax token caps so only warnings fire, plus shrink context window so MTB006 triggers
    warn_th = BudgetThresholds(
        max_total_tokens=10000,
        max_tool_tokens=5000,
        context_window=2000,
        max_context_pct=5.0,
        strict=False,
    )
    report = audit_files([f], thresholds=warn_th)
    rule_ids = {finding.rule_id for finding in report.findings}
    assert rule_ids == {"MTB003", "MTB004", "MTB005", "MTB006"}
    assert report.error_count == 0
    assert report.warning_count >= 4
    assert report.exit_code is ExitCode.CLEAN
    assert report.status_label == "WARN"

    # With --strict, warnings become exit code 1 (FAIL)
    strict_th = BudgetThresholds(
        max_total_tokens=10000,
        max_tool_tokens=5000,
        context_window=2000,
        max_context_pct=5.0,
        strict=True,
    )
    strict_report = audit_files([f], thresholds=strict_th)
    assert strict_report.exit_code is ExitCode.OVER_BUDGET
    assert strict_report.status_label == "FAIL"


def test_mtb002_alone_fails_even_when_total_within_budget(tmp_path: Path) -> None:
    f = _write_json(
        tmp_path / "one_big.json",
        {
            "tools": [
                {
                    "name": "huge_tool",
                    "description": "Concise tool.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            f"field_{i}": {"type": "string", "description": "Short label."}
                            for i in range(10)
                        },
                    },
                }
            ]
        },
    )
    th = BudgetThresholds(max_total_tokens=5000, max_tool_tokens=50)
    report = audit_files([f], thresholds=th)
    assert report.over_budget is False
    assert report.exit_code is ExitCode.OVER_BUDGET
    assert report.status_label == "FAIL"
    assert [finding.rule_id for finding in report.findings] == ["MTB002"]
    assert report.tools[0].status == "OVER"


def test_disable_rules_and_severity_rank(tmp_path: Path) -> None:
    f = REPO_ROOT / "examples" / "bloated_tools.json"
    disabled = frozenset({"MTB001", "MTB002", "MTB003", "MTB004", "MTB005", "MTB006"})
    report = audit_files(
        [f],
        thresholds=BudgetThresholds(max_total_tokens=100000, disabled_rules=disabled),
    )
    assert report.findings == ()
    assert report.exit_code is ExitCode.CLEAN
    assert Severity.ERROR.rank < Severity.WARNING.rank < Severity.INFO.rank
