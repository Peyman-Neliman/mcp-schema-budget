"""Tests for v0.3.0 MCP resources/list parsing and unbounded file/media reads (MTB009)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mcp_schema_budget.cli import main
from mcp_schema_budget.engine import audit_files
from mcp_schema_budget.models import BudgetThresholds, ExitCode, InputError
from mcp_schema_budget.parser import parse_mcp_file
from mcp_schema_budget.redactor import REDACTED, redact_path, redact_text

REPO_ROOT = Path(__file__).resolve().parents[1]
CANARY = "CANARY_V030_RESOURCE_SECRET_88"


def _write_json(path: Path, data: Any) -> Path:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def _tool(name: str, schema: dict[str, Any] | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {"name": name, "description": "Synthetic file or media tool."}
    if schema is not None:
        item["inputSchema"] = schema
    return item


def test_mtb009_unbounded_vs_bounded_file_and_media_read_tools(tmp_path: Path) -> None:
    string = {"type": "string"}
    integer = {"type": "integer"}
    f = _write_json(
        tmp_path / "file_read_tools.json",
        {
            "server": "fs",
            "tools": [
                # Unbounded file/media read variants -> MUST flag MTB009
                _tool("read_media_file", {"type": "object", "properties": {"path": string}}),
                _tool("read_file", {"type": "object", "properties": {"path": string}}),
                _tool("read_multiple_files", {"type": "object", "properties": {"paths": string}}),
                _tool("read_binary_blob", {"type": "object", "properties": {"path": string}}),
                _tool("readImage", {"type": "object", "properties": {"path": string}}),
                _tool("read_audio_clip", {"type": "object", "properties": {"path": string}}),
                _tool("read_video_stream", {"type": "object", "properties": {"path": string}}),
                _tool("get_file_contents", {"type": "object", "properties": {"path": string}}),
                _tool("getFileContents", {"type": "object", "properties": {"path": string}}),
                _tool("load_file_data", {"type": "object", "properties": {"uri": string}}),
                _tool("download_file", {"type": "object", "properties": {"url": string}}),
                _tool(
                    "mcp__fs__read_media_file",
                    {"type": "object", "properties": {"path": string}},
                ),
                _tool("fs:readFile", {"type": "object", "properties": {"path": string}}),
                _tool("read.file", {"type": "object", "properties": {"path": string}}),
                _tool("read_media", {}),
                # Bounded variants -> MUST NOT flag MTB009
                _tool(
                    "read_file_head_tail",
                    {
                        "type": "object",
                        "properties": {"path": string, "head": integer, "tail": integer},
                    },
                ),
                _tool(
                    "read_media_file_capped",
                    {"type": "object", "properties": {"path": string, "max_bytes": integer}},
                ),
                _tool(
                    "read_file_lines",
                    {
                        "type": "object",
                        "properties": {
                            "path": string,
                            "start_line": integer,
                            "end_line": integer,
                        },
                    },
                ),
                _tool(
                    "read_binary_chunked",
                    {
                        "type": "object",
                        "properties": {
                            "path": string,
                            "byte_offset": integer,
                            "length": integer,
                        },
                    },
                ),
                _tool(
                    "download_file_ranged",
                    {
                        "type": "object",
                        "properties": {"url": string, "range": string},
                    },
                ),
                _tool(
                    "load_file_chunk",
                    {
                        "type": "object",
                        "properties": {"path": string, "chunk_size": integer},
                    },
                ),
                _tool(
                    "read_image_limited",
                    {
                        "type": "object",
                        "properties": {"path": string, "size_limit": integer},
                    },
                ),
                _tool(
                    "get_file_contents_max_len",
                    {
                        "type": "object",
                        "properties": {"path": string, "max_length": integer},
                    },
                ),
                _tool(
                    "read_file_nested_opts",
                    {
                        "type": "object",
                        "properties": {
                            "path": string,
                            "options": {"type": "object", "properties": {"max_chars": integer}},
                        },
                    },
                ),
                # Metadata / non-object / unresolved remote $ref -> MUST NOT flag
                _tool("get_file_info", {"type": "object", "properties": {"path": string}}),
                _tool("read_file_metadata", {"type": "object", "properties": {"path": string}}),
                _tool("read_file_no_schema", None),
                _tool("read_file_string_schema", {"type": "string"}),
                _tool(
                    "read_file_remote_ref",
                    {"type": "object", "$ref": "https://example.com/read.schema.json"},
                ),
            ],
        },
    )

    report = audit_files([f], thresholds=BudgetThresholds(max_total_tokens=100_000))
    mtb009_tools = {finding.tool_name for finding in report.findings if finding.rule_id == "MTB009"}
    mtb008_tools = {finding.tool_name for finding in report.findings if finding.rule_id == "MTB008"}

    assert mtb009_tools == {
        "read_media_file",
        "read_file",
        "read_multiple_files",
        "read_binary_blob",
        "readImage",
        "read_audio_clip",
        "read_video_stream",
        "get_file_contents",
        "getFileContents",
        "load_file_data",
        "download_file",
        "mcp__fs__read_media_file",
        "fs:readFile",
        "read.file",
        "read_media",
    }
    assert mtb008_tools == set()


def test_zero_overlap_between_mtb008_and_mtb009(tmp_path: Path) -> None:
    string = {"type": "string"}
    f = _write_json(
        tmp_path / "mixed_bulk_and_reads.json",
        {
            "server": "mixed",
            "tools": [
                _tool("list_files", {"type": "object", "properties": {"dir": string}}),
                _tool("search_files", {"type": "object", "properties": {"query": string}}),
                _tool("query_records", {"type": "object", "properties": {"sql": string}}),
                _tool("find_assets", {"type": "object", "properties": {"tag": string}}),
                _tool("fetch_logs", {"type": "object", "properties": {"service": string}}),
                _tool("get_all_files", {"type": "object", "properties": {"dir": string}}),
                _tool("export_files", {"type": "object", "properties": {"dir": string}}),
                _tool("dump_blobs", {"type": "object", "properties": {"bucket": string}}),
                _tool("scan_media", {"type": "object", "properties": {"bucket": string}}),
                _tool("read_media_file", {"type": "object", "properties": {"path": string}}),
                _tool("read_file", {"type": "object", "properties": {"path": string}}),
                _tool("get_file_contents", {"type": "object", "properties": {"path": string}}),
                _tool("download_file", {"type": "object", "properties": {"path": string}}),
            ],
        },
    )

    report = audit_files([f], thresholds=BudgetThresholds(max_total_tokens=100_000))
    mtb008 = {finding.tool_name for finding in report.findings if finding.rule_id == "MTB008"}
    mtb009 = {finding.tool_name for finding in report.findings if finding.rule_id == "MTB009"}

    assert mtb008 == {
        "list_files",
        "search_files",
        "query_records",
        "find_assets",
        "fetch_logs",
        "get_all_files",
        "export_files",
        "dump_blobs",
        "scan_media",
    }
    assert mtb009 == {"read_media_file", "read_file", "get_file_contents", "download_file"}
    assert mtb008.isdisjoint(mtb009)


def test_parse_resources_list_templates_jsonrpc_and_lenient_mixed(tmp_path: Path) -> None:
    # 1. Raw top-level {"resources": [...]} and {"resourceTemplates": [...]}
    raw_res = _write_json(
        tmp_path / "raw_resources.json",
        {
            "server": "vault",
            "resources": [
                {
                    "uri": "file:///workspace/a.txt",
                    "name": "a.txt",
                    "mimeType": "text/plain",
                    "size": 128,
                },
                {
                    "uri": "file:///workspace/unnamed.bin",
                    "mime_type": "application/octet-stream",
                    "size": 64,
                },
            ],
            "resourceTemplates": [
                {
                    "uriTemplate": "file:///workspace/{path}",
                    "name": "Workspace Template",
                    "mimeType": "text/plain",
                }
            ],
        },
    )
    parsed_raw = parse_mcp_file(raw_res)
    assert parsed_raw.format_kind == "mixed"
    assert parsed_raw.server_names == ("vault",)
    assert len(parsed_raw.resources) == 3
    assert parsed_raw.resources[0].name == "a.txt"
    assert parsed_raw.resources[0].declared_size_bytes == 128
    assert parsed_raw.resources[0].is_template is False
    assert parsed_raw.resources[1].name == "file:///workspace/unnamed.bin"
    assert parsed_raw.resources[1].mime_type == "application/octet-stream"
    assert parsed_raw.resources[2].is_template is True
    assert parsed_raw.resources[2].uri == "file:///workspace/{path}"

    # 2. JSON-RPC 2.0 envelopes: resources only, resourceTemplates only, and combined with tools
    rpc_res = _write_json(
        tmp_path / "rpc_resources.json",
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "resources": [
                    {"uri": "file:///workspace/doc.md", "name": "doc.md", "size": 512},
                ]
            },
        },
    )
    parsed_rpc = parse_mcp_file(rpc_res)
    assert parsed_rpc.format_kind == "jsonrpc_resources_list"
    assert len(parsed_rpc.resources) == 1

    rpc_tmpls = _write_json(
        tmp_path / "rpc_templates.json",
        {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {
                "resourceTemplates": [
                    {"uriTemplate": "memo:///{id}", "name": "Memo template"},
                ]
            },
        },
    )
    parsed_tmpls = parse_mcp_file(rpc_tmpls)
    assert parsed_tmpls.format_kind == "jsonrpc_resource_templates_list"
    assert len(parsed_tmpls.resources) == 1
    assert parsed_tmpls.resources[0].is_template is True

    rpc_combo = _write_json(
        tmp_path / "rpc_combo.json",
        {
            "jsonrpc": "2.0",
            "id": 3,
            "result": {
                "tools": [_tool("ping", {"type": "object", "properties": {}})],
                "resources": [{"uri": "file:///workspace/x.txt", "name": "x.txt", "size": 10}],
                "resourceTemplates": [{"uriTemplate": "file:///{p}", "name": "files"}],
            },
        },
    )
    parsed_combo = parse_mcp_file(rpc_combo)
    assert parsed_combo.format_kind == "mixed"
    assert len(parsed_combo.tools) == 1
    assert len(parsed_combo.resources) == 2

    # 3. Nested inside servers.<name> (direct, JSON-RPC result, and resources-only) + mcpServers
    nested = _write_json(
        tmp_path / "nested_resources.json",
        {
            "servers": {
                "srv_res_only": {
                    "resources": [{"uri": "file:///workspace/r1.txt", "name": "r1.txt", "size": 5}]
                },
                "srv_rpc_res": {
                    "result": {
                        "resources": [
                            {"uri": "file:///workspace/r2.txt", "name": "r2.txt", "size": 5}
                        ],
                        "resourceTemplates": [{"uriTemplate": "file:///{k}", "name": "k"}],
                    }
                },
                "srv_mixed_bad_res": {
                    "tools": [_tool("ping", {"type": "object"})],
                    "resources": {"cpu": "2", "memory": "1Gi"},
                    "resourceTemplates": "unrelated",
                },
            },
            "mcpServers": {
                "enabled_srv": {
                    "command": "node",
                    "resources": [{"uri": "file:///workspace/r3.txt", "name": "r3.txt", "size": 8}],
                    "resourceTemplates": [{"uriTemplate": "file:///{m}", "name": "m"}],
                },
                "disabled_srv": {
                    "command": "node",
                    "disabled": True,
                    "resources": [{"uri": "file:///workspace/ignored.bin", "name": "ignored.bin"}],
                },
                "k8s_style_srv": {
                    "command": "node",
                    "resources": {"limits": {"memory": "512Mi"}},
                },
            },
        },
    )
    parsed_nested = parse_mcp_file(nested)
    assert len(parsed_nested.tools) == 1
    names = {r.name for r in parsed_nested.resources}
    assert names == {"r1.txt", "r2.txt", "k", "r3.txt", "m"}
    assert "ignored.bin" not in names

    # 4. Top-level mixed config with unrelated non-list "resources" stays valid
    mixed_unrelated = _write_json(
        tmp_path / "mixed_unrelated.json",
        {
            "mcpServers": {"fs": {"command": "node"}},
            "resources": {"cpu": "4", "memory": "4Gi"},
            "resourceTemplates": ["not-a-dict"],
        },
    )
    parsed_unrelated = parse_mcp_file(mixed_unrelated)
    assert len(parsed_unrelated.server_configs) == 1
    assert parsed_unrelated.resources == ()

    # 5. Pure malformed resource manifests fail strictly with InputError (exit 2)
    for fname, payload in (
        ("bad_res_type.json", {"resources": {"cpu": "2"}}),
        ("bad_res_item.json", {"resources": ["not-an-object"]}),
        ("bad_res_no_uri.json", {"resources": [{"name": "missing_uri"}]}),
        ("bad_tmpl_type.json", {"resourceTemplates": 123}),
        ("bad_tmpl_no_uri.json", {"resourceTemplates": [{"name": "missing_template"}]}),
    ):
        p = _write_json(tmp_path / fname, payload)
        with pytest.raises(InputError):
            parse_mcp_file(p)


def test_mtb009_resource_base64_wire_limit_and_missing_size(tmp_path: Path) -> None:
    eight_mib = 8 * 1024 * 1024  # 8,388,608 B -> base64 wire = 11,184,812 B (> 10 MiB!)
    one_mib = 1 * 1024 * 1024  # 1,048,576 B -> base64 wire = 1,398,104 B (<= 10 MiB)
    eleven_mib = 11 * 1024 * 1024  # 11,534,336 B text (> 10 MiB)

    f = _write_json(
        tmp_path / "resources_audit.json",
        {
            "server": "media",
            "resources": [
                {
                    "uri": "file:///workspace/photo_8mib.png",
                    "name": "photo_8mib.png",
                    "mimeType": "image/png",
                    "size": eight_mib,
                },
                {
                    "uri": "file:///workspace/thumb_1mib.png",
                    "name": "thumb_1mib.png",
                    "mimeType": "image/png",
                    "size": one_mib,
                },
                {
                    "uri": "file:///workspace/unbounded.dat",
                    "name": "unbounded.dat",
                    "mimeType": "application/octet-stream",
                },
                {
                    "uri": "file:///workspace/missing_size_file.txt",
                    "name": "missing_size_file.txt",
                    "mimeType": "text/plain",
                },
                {
                    "uri": "s3://bucket/video.mp4",
                    "name": "video.mp4",
                    "mimeType": "video/mp4",
                },
                {
                    "uri": "file:///workspace/huge_log.txt",
                    "name": "huge_log.txt",
                    "mimeType": "text/plain",
                    "size": eleven_mib,
                },
                {
                    "uri": "file:///workspace/empty.png",
                    "name": "empty.png",
                    "mimeType": "image/png",
                    "size": 0,
                },
                {
                    "uri": "file:///workspace/bool_size.pdf",
                    "name": "bool_size.pdf",
                    "mimeType": "application/pdf",
                    "size": True,
                },
                {
                    "uri": "https://api.example.com/health",
                    "name": "health_status",
                    "mimeType": "application/json",
                },
            ],
            "resourceTemplates": [
                {
                    "uriTemplate": "file:///workspace/{path}",
                    "name": "workspace_template",
                    "mimeType": "image/png",
                }
            ],
        },
    )

    report = audit_files([f], thresholds=BudgetThresholds(max_total_tokens=100_000))
    mtb009 = [finding for finding in report.findings if finding.rule_id == "MTB009"]
    flagged_names = {finding.resource_name for finding in mtb009}

    assert flagged_names == {
        "photo_8mib.png",
        "unbounded.dat",
        "missing_size_file.txt",
        "video.mp4",
        "huge_log.txt",
        "bool_size.pdf",
    }
    assert "thumb_1mib.png" not in flagged_names
    assert "empty.png" not in flagged_names
    assert "health_status" not in flagged_names
    assert "workspace_template" not in flagged_names

    # Verify base64 expansion note on 8 MiB PNG vs plain byte message on 11 MiB text
    by_name = {finding.resource_name: finding for finding in mtb009}
    png_finding = by_name["photo_8mib.png"]
    assert "8,388,608 bytes" in png_finding.message
    assert "11,184,812 bytes base64 wire" in png_finding.message
    assert "10,485,760" in png_finding.message

    txt_finding = by_name["huge_log.txt"]
    assert "11,534,336 bytes" in txt_finding.message
    assert "base64" not in txt_finding.message

    missing_finding = by_name["missing_size_file.txt"]
    assert "omits 'size' metadata" in missing_finding.message
    assert "resources/read" in missing_finding.message

    # Custom --max-resource-bytes: raising to 12 MiB clears photo_8mib.png and huge_log.txt
    relaxed = audit_files(
        [f],
        thresholds=BudgetThresholds(
            max_total_tokens=100_000,
            max_resource_bytes=12 * 1024 * 1024,
        ),
    )
    relaxed_names = {
        finding.resource_name for finding in relaxed.findings if finding.rule_id == "MTB009"
    }
    assert "photo_8mib.png" not in relaxed_names
    assert "huge_log.txt" not in relaxed_names

    # Tightening --max-resource-bytes to 1 MiB flags thumb_1mib.png due to base64 expansion!
    tight = audit_files(
        [f],
        thresholds=BudgetThresholds(
            max_total_tokens=100_000,
            max_resource_bytes=one_mib,
        ),
    )
    tight_names = {
        finding.resource_name for finding in tight.findings if finding.rule_id == "MTB009"
    }
    assert "thumb_1mib.png" in tight_names


def test_cli_unbounded_resources_example_flags_and_disable(
    capsys: pytest.CaptureFixture[str],
) -> None:
    example = str(REPO_ROOT / "examples" / "unbounded_resources.json")

    # Default run: WARN (exit 0) with RESOURCE table and MTB009 findings
    assert main(["audit", example]) == int(ExitCode.CLEAN)
    table_out = capsys.readouterr().out
    assert "| resources=3" in table_out
    assert "RESOURCE" in table_out
    assert "dashboard_capture.png" in table_out
    assert "raw_dump.bin" in table_out
    assert "release_notes.txt" in table_out
    assert "MTB009" in table_out
    assert "read_media_file" in table_out

    # --strict run: FAIL (exit 1)
    assert main(["audit", example, "--strict"]) == int(ExitCode.OVER_BUDGET)
    strict_out = capsys.readouterr().out
    assert "FAIL (strict):" in strict_out

    # --disable MTB009 suppresses all MTB009 warnings -> PASS (exit 0 even under --strict)
    assert main(["audit", example, "--strict", "--disable", "MTB009"]) == int(ExitCode.CLEAN)
    disabled_out = capsys.readouterr().out
    assert "MTB009" not in disabled_out
    assert "PASS: Within budget" in disabled_out

    # JSON output includes additive resources, total_resource_tokens, resources_count,
    # max_resource_bytes
    assert main(["audit", example, "--format", "json"]) == int(ExitCode.CLEAN)
    doc = json.loads(capsys.readouterr().out)
    assert doc["schema_version"] == "1.0"
    assert doc["thresholds"]["max_resource_bytes"] == 10_485_760
    assert doc["summary"]["resources_count"] == 3
    assert doc["summary"]["total_resource_tokens"] > 0
    assert (
        doc["summary"]["total_tokens"]
        == doc["summary"]["total_tool_tokens"]
        + doc["summary"]["total_config_tokens"]
        + doc["summary"]["total_skill_tokens"]
        + doc["summary"]["total_resource_tokens"]
    )
    assert doc["sources"][0]["resources_count"] == 3
    assert len(doc["resources"]) == 3
    assert {f["rule_id"] for f in doc["findings"]} == {"MTB009"}

    # SARIF 2.1.0 includes MTB009 rule metadata and results with resourceName / toolName
    assert main(["audit", example, "--format", "sarif"]) == int(ExitCode.CLEAN)
    sarif = json.loads(capsys.readouterr().out)
    rule_ids = {r["id"] for r in sarif["runs"][0]["tool"]["driver"]["rules"]}
    assert "MTB009" in rule_ids
    results = sarif["runs"][0]["results"]
    assert len(results) == 3
    assert all(r["ruleId"] == "MTB009" for r in results)
    assert any(r["properties"].get("resourceName") == "dashboard_capture.png" for r in results)
    assert any(r["properties"].get("toolName") == "read_media_file" for r in results)

    # Tool-only example MUST NOT show RESOURCE table or | resources=
    lean = str(REPO_ROOT / "examples" / "lean_tools.json")
    assert main(["audit", lean]) == int(ExitCode.CLEAN)
    lean_out = capsys.readouterr().out
    assert "RESOURCE" not in lean_out
    assert "| resources=" not in lean_out

    # Invalid --max-resource-bytes exits 2 cleanly without secret-redaction mangling
    for bad_val in ("0", "-100"):
        assert main(["audit", example, "--max-resource-bytes", bad_val]) == int(
            ExitCode.OPERATIONAL_ERROR
        )
        err = capsys.readouterr().err
        assert f"--max-resource-bytes must be a positive integer (got {bad_val})." in err


def test_v030_redaction_control_chars_uri_paths_and_canaries_across_outputs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Direct path redaction checks covering file:/// Windows, WSL UNC URI, admin share URI,
    # percent-encoded drive colon, and query-string secrets
    for raw_uri in (
        "file:///C:/Users/SecretUser/img.png",
        "file:///C%3A/Users/SecretUser/img.png",
        "file://///wsl$/Ubuntu/home/SecretUser/img.png",
        "file://///wsl.localhost/Debian/home/SecretUser/img.png",
        "file:////PC01/C$/Users/SecretUser/img.png",
        "file:///home/SecretUser/img.png",
        "file:///Users/SecretUser/img.png",
        "//wsl$/Ubuntu/home/SecretUser/img.png",
        "//PC01/C$/Users/SecretUser/img.png",
    ):
        redacted = redact_path(raw_uri)
        assert "SecretUser" not in redacted
        assert "~" in redacted
        if raw_uri.startswith("file://"):
            assert redacted.startswith("file://")

    qs_redacted = redact_text(
        f"file:///C:/Users/SecretUser/img.png?token={CANARY}&api_key={CANARY}&sig={CANARY}"
    )
    assert "SecretUser" not in qs_redacted
    assert CANARY not in qs_redacted
    assert REDACTED in qs_redacted

    evil = "\u001b[31mEVIL\u001b[0m\u202e\u2066"
    leaky = _write_json(
        tmp_path / "leaky_resources.json",
        {
            "server": f"srv_{evil}",
            "tools": [
                {
                    "name": f"read_media_file_TOKEN={CANARY}_{evil}",
                    "description": f"Loads file:///C:/Users/SecretUser/media.png?token={CANARY}",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"path": {"type": "string"}},
                    },
                }
            ],
            "resources": [
                {
                    "uri": (
                        f"file:///C:/Users/SecretUser/img.png?token={CANARY}&sig={CANARY}{evil}"
                    ),
                    "name": f"img_API_KEY={CANARY}_{evil}\nFORGED_ROW",
                    "mimeType": f"image/png{evil}",
                    "size": 8 * 1024 * 1024,
                },
                {
                    "uri": f"file://///wsl$/Ubuntu/home/SecretUser/blob.bin?access_token={CANARY}",
                    "name": f"wsl_blob_{evil}",
                    "mimeType": "application/octet-stream",
                },
            ],
            "resourceTemplates": [
                {
                    "uriTemplate": f"file:///C:/Users/SecretUser/{{file}}?secret={CANARY}",
                    "name": f"tmpl_{evil}",
                    "mimeType": "text/plain",
                }
            ],
        },
    )

    # Verify pre-storage sanitization & redaction directly from parse_mcp_file()
    parsed = parse_mcp_file(leaky)
    assert len(parsed.resources) == 3
    for res in parsed.resources:
        for field_val in (res.name, res.uri, res.mime_type or "", res.server):
            assert "SecretUser" not in field_val
            assert CANARY not in field_val
            assert "\u001b" not in field_val
            assert "\u202e" not in field_val
            assert "\u2066" not in field_val
            assert "\n" not in field_val

    # Verify across table, json, and sarif outputs
    for fmt in ("table", "json", "sarif"):
        code = main(["audit", str(leaky), "--format", fmt, "--strict"])
        assert code == int(ExitCode.OVER_BUDGET)
        cap = capsys.readouterr()
        combined = cap.out + cap.err
        assert "SecretUser" not in combined, f"Home path leaked in {fmt}!"
        assert CANARY not in combined, f"Canary secret leaked in {fmt}!"
        assert "\u001b" not in combined, f"ANSI ESC leaked in {fmt}!"
        assert "\u202e" not in combined, f"RLO bidi char leaked in {fmt}!"
        assert "\u2066" not in combined, f"LRI bidi char leaked in {fmt}!"
        assert REDACTED in cap.out
        assert "MTB009" in cap.out
        if fmt != "table":
            json.loads(cap.out)
