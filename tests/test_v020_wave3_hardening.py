"""Wave 3 pre-release hardening: v0.1.1 input compatibility, MTB008 bounds, redaction, output."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from mcp_schema_budget.cli import main
from mcp_schema_budget.engine import audit_files
from mcp_schema_budget.models import ExitCode
from mcp_schema_budget.redactor import redact_text, sanitize_output

FS_SERVER = {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "."]}


def _write_json(path: Path, data: Any) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _tool(name: str, schema: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "description": "Synthetic tool.", "inputSchema": schema}


def _mtb008_targets(tmp_path: Path, tools: list[dict[str, Any]]) -> set[str]:
    report = audit_files([_write_json(tmp_path / "tools.json", {"tools": tools})])
    return {f.tool_name or "" for f in report.findings if f.rule_id == "MTB008"}


@pytest.mark.parametrize(
    "extra",
    [
        {"plugins": ["prettier", "eslint"]},
        {"connectors": [{"id": "x"}]},
        {"plugins": {"a": True}},
        {"skills": [1, 2]},
    ],
)
def test_v011_configs_with_unrelated_skill_keys_still_audit(
    tmp_path: Path, extra: dict[str, Any]
) -> None:
    cfg = _write_json(tmp_path / "mcp.json", {"mcpServers": {"fs": FS_SERVER}, **extra})
    assert main(["audit", str(cfg)]) == int(ExitCode.CLEAN)
    report = audit_files([cfg])
    assert len(report.server_configs) == 1
    assert report.skill_groups == ()


def test_skills_inside_a_server_entry_with_tools_are_skipped_when_malformed(
    tmp_path: Path,
) -> None:
    data = {"servers": {"s": {"tools": [_tool("get_weather", {"type": "object"})], "skills": 7}}}
    report = audit_files([_write_json(tmp_path / "catalog.json", data)])
    assert [t.name for t in report.tools] == ["get_weather"]


def test_pure_skill_manifests_stay_strict(tmp_path: Path) -> None:
    for name, data in (
        ("s.json", {"skills": [None]}),
        ("c.json", {"connectors": {"x": 5}}),
        ("p.json", {"plugins": ["a"]}),
    ):
        assert main(["audit", str(_write_json(tmp_path / name, data))]) == int(
            ExitCode.OPERATIONAL_ERROR
        )


def test_mtb008_recognises_bounds_and_single_resource_calls(tmp_path: Path) -> None:
    integer = {"type": "integer"}
    string = {"type": "string"}
    tools = [
        _tool("list_messages", {"type": "object", "properties": {"top": integer}}),
        _tool("list_rows", {"type": "object", "properties": {"numResults": integer}}),
        _tool("list_items", {"type": "object", "properties": {"limit_per_page": integer}}),
        _tool("list_pages", {"type": "object", "properties": {"results_per_page": integer}}),
        _tool(
            "list_docs",
            {
                "type": "object",
                "properties": {"options": {"type": "object", "properties": {"limit": integer}}},
            },
        ),
        _tool(
            "search_ref",
            {
                "type": "object",
                "properties": {"opts": {"$ref": "#/$defs/Opts"}},
                "$defs": {"Opts": {"type": "object", "properties": {"max_hits": integer}}},
            },
        ),
        _tool(
            "search_all_of",
            {"type": "object", "allOf": [{"properties": {"limit": integer}}]},
        ),
        _tool("search_remote_ref", {"type": "object", "$ref": "https://example.com/s.json"}),
        _tool("fetch_url", {"type": "object", "properties": {"url": string}, "required": ["url"]}),
        _tool("fetch_issue", {"type": "object", "properties": {"number": integer}}),
        _tool("search__get_page", {"type": "object", "properties": {"url": string}}),
        _tool("scan.get_status", {"type": "object", "properties": {"id": string}}),
        _tool(
            "query_status",
            {"type": "object", "properties": {"job_id": string}, "required": ["job_id"]},
        ),
    ]
    assert _mtb008_targets(tmp_path, tools) == set()


def test_mtb008_still_flags_unbounded_bulk_tools(tmp_path: Path) -> None:
    string = {"type": "string"}
    tools = [
        _tool("list_directory", {"type": "object", "properties": {"path": string}}),
        _tool("mcp__github__list_commits", {"type": "object", "properties": {"repo": string}}),
        _tool("searchFiles", {"type": "object", "properties": {"pattern": string}}),
        _tool("list.issues", {"type": "object", "properties": {"repo": string}}),
        _tool("fetch_issues", {"type": "object", "properties": {"repo": string}}),
        _tool("query_database", {"type": "object", "properties": {"sql": string}}),
        _tool(
            "list_comments",
            {"type": "object", "properties": {"issue_id": string}, "required": ["issue_id"]},
        ),
    ]
    assert _mtb008_targets(tmp_path, tools) == {
        "list_directory",
        "mcp__github__list_commits",
        "searchFiles",
        "list.issues",
        "fetch_issues",
        "query_database",
        "list_comments",
    }


def test_wsl_unc_admin_share_spaced_and_repr_paths_are_redacted() -> None:
    for raw in (
        "\\\\wsl$\\Ubuntu\\home\\carol\\conn",
        "\\\\wsl.localhost\\Debian\\home\\carol\\conn",
        "\\\\\\\\wsl$\\\\Ubuntu\\\\home\\\\carol\\\\conn",
        "\\\\PC01\\C$\\Users\\carol\\conn",
        "C:\\Users\\Carol Smith\\conn",
        "[Errno 13] Permission denied: 'C:\\\\Users\\\\carol\\\\x.json'",
        "/mnt/c/Users/carol/conn",
    ):
        cleaned = redact_text(raw).lower()
        assert "carol" not in cleaned
        assert "smith" not in cleaned
    assert redact_text("C:\\Users\\bob is missing").endswith(" is missing")


def test_terminal_and_bidi_controls_never_reach_any_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    evil = "\u001b[31mX\u001b[0m\u202e"
    data = {
        "connectors": {f"conn {evil}": {"skills": ["s"] * 12}},
        "tools": [_tool(f"get_{evil}", {"type": "object"})],
    }
    cfg = _write_json(tmp_path / "evil.json", data)
    for fmt in ("table", "json", "sarif"):
        main(["audit", str(cfg), "--format", fmt])
        captured = capsys.readouterr()
        for stream in (captured.out, captured.err):
            assert "\u001b" not in stream
            assert "\u202e" not in stream
        if fmt != "table":
            json.loads(captured.out)
    assert sanitize_output("a\tb\nc\u0007\u2066") == "a\tb\nc??"


class _ClosedPipe(io.StringIO):
    def write(self, s: str) -> int:
        raise BrokenPipeError(32, "Broken pipe")

    def fileno(self) -> int:
        raise io.UnsupportedOperation("fileno")


def test_closed_downstream_pipe_exits_quietly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdout", _ClosedPipe())
    assert main(["rules"]) == int(ExitCode.OPERATIONAL_ERROR)
