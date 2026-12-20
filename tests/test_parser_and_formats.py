"""Tests for MCP JSON format parsers, UTF-8 BOM safety, and schema metrics."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mcp_schema_budget import parser as parser_mod
from mcp_schema_budget.models import BudgetThresholds, InputError
from mcp_schema_budget.parser import analyze_input_schema, parse_mcp_file


def _write_json(path: Path, data: Any, *, bom: bool = False) -> Path:
    raw = json.dumps(data, indent=2).encode("utf-8")
    if bom:
        raw = b"\xef\xbb\xbf" + raw
    path.write_bytes(raw)
    return path


def test_parse_raw_tools_list_with_utf8_bom(tmp_path: Path) -> None:
    f = _write_json(
        tmp_path / "bom_tools.json",
        {
            "server": "files",
            "tools": [
                {
                    "name": "read_file",
                    "description": "Read UTF-8 file.",
                    "input_schema": {
                        "type": "object",
                        "properties": {"path": {"type": "string", "description": "File path."}},
                    },
                }
            ],
        },
        bom=True,
    )
    parsed = parse_mcp_file(f)
    assert parsed.has_bom is True
    assert parsed.format_kind == "tools_list"
    assert parsed.server_names == ("files",)
    assert len(parsed.tools) == 1
    assert parsed.tools[0].param_count == 1
    assert parsed.tools[0].schema_depth == 1


def test_parse_jsonrpc_envelope(tmp_path: Path) -> None:
    f = _write_json(
        tmp_path / "rpc.json",
        {
            "jsonrpc": "2.0",
            "id": 7,
            "result": {
                "tools": [
                    {
                        "name": "ping",
                        "description": "Check server liveness.",
                        "inputSchema": {"type": "object", "properties": {}},
                    }
                ]
            },
        },
    )
    parsed = parse_mcp_file(f)
    assert parsed.format_kind == "jsonrpc_tools_list"
    assert parsed.server_names == ("rpc",)
    assert len(parsed.tools) == 1
    assert parsed.tools[0].name == "ping"
    assert parsed.tools[0].schema_depth == 0


def test_parse_multi_server_catalog_variants(tmp_path: Path) -> None:
    f = _write_json(
        tmp_path / "catalog.json",
        {
            "servers": {
                "srv_dict": {
                    "tools": [{"name": "t1", "description": "Tool one.", "inputSchema": {}}]
                },
                "srv_list": [{"name": "t2", "description": "Tool two.", "inputSchema": {}}],
                "srv_rpc": {
                    "result": {
                        "tools": [{"name": "t3", "description": "Tool three.", "inputSchema": {}}]
                    }
                },
                "srv_cfg": {"command": "npx", "args": ["-y", "mcp-helper"]},
            }
        },
    )
    parsed = parse_mcp_file(f)
    assert parsed.format_kind == "server_catalog"
    assert len(parsed.tools) == 3
    assert len(parsed.server_configs) == 1
    assert parsed.server_configs[0].server == "srv_cfg"
    assert parsed.server_configs[0].transport == "stdio"


def test_parse_mcp_servers_config_and_bare_list_and_mixed(tmp_path: Path) -> None:
    cfg = _write_json(
        tmp_path / "claude_config.json",
        {
            "mcpServers": {
                "local_win": {
                    "command": r"C:\Users\Alice\tools\node.exe",
                    "args": ["server.js", "--port", "3000"],
                    "env": {"NODE_ENV": "production"},
                },
                "remote_sse": {
                    "url": "https://mcp.example.com/sse",
                    "headers": {"X-Workspace": "demo"},
                },
                "remote_http": {
                    "url": "https://mcp.example.com/rpc",
                },
                "explicit_transport": {
                    "transport": "streamable-http",
                    "url": "https://mcp.example.com/mcp",
                },
                "disabled_srv": {
                    "command": "/usr/local/bin/python3",
                    "disabled": True,
                },
                "minimal_srv": {},
            }
        },
    )
    parsed = parse_mcp_file(cfg)
    assert parsed.format_kind == "mcp_servers_config"
    assert len(parsed.server_configs) == 6
    by_name = {c.server: c for c in parsed.server_configs}
    assert by_name["local_win"].transport == "stdio"
    assert by_name["local_win"].tokens > 0
    assert by_name["remote_sse"].transport == "sse"
    assert by_name["remote_http"].transport == "http"
    assert by_name["explicit_transport"].transport == "streamable-http"
    assert by_name["disabled_srv"].disabled is True
    assert by_name["disabled_srv"].tokens == 0
    assert by_name["minimal_srv"].transport == "unknown"

    bare = _write_json(
        tmp_path / "bare.json",
        [{"name": "only_tool", "description": "Bare list tool.", "inputSchema": {}}],
    )
    parsed_bare = parse_mcp_file(bare)
    assert parsed_bare.format_kind == "tools_list"
    assert len(parsed_bare.tools) == 1

    mixed = _write_json(
        tmp_path / "mixed.json",
        {
            "tools": [{"name": "a", "description": "Tool A."}],
            "mcpServers": {"s1": {"command": "node"}},
        },
    )
    parsed_mixed = parse_mcp_file(mixed)
    assert parsed_mixed.format_kind == "mixed"
    assert len(parsed_mixed.tools) == 1
    assert len(parsed_mixed.server_configs) == 1


def test_analyze_input_schema_combinators_arrays_and_depth_guard() -> None:
    schema = {
        "type": "object",
        "properties": {
            "matrix": {
                "type": "array",
                "items": {"type": "array", "items": {"type": "number"}},
            },
            "dynamic": {
                "type": "object",
                "additionalProperties": {
                    "type": "object",
                    "properties": {"flag": {"type": "boolean"}},
                },
            },
            "choice": {
                "anyOf": [
                    {"type": "object", "properties": {"a": {"type": "string"}}},
                    {"type": "null"},
                ]
            },
        },
    }
    stats = analyze_input_schema(schema, max_desc_chars=50)
    assert stats.param_count == 3
    assert stats.max_depth == 3

    # Non-dict schema returns zeroed stats
    assert analyze_input_schema(None, max_desc_chars=50).param_count == 0

    # Deeply nested schema (>64 levels) terminates safely without RecursionError
    deep: dict[str, Any] = {"type": "string"}
    for _ in range(80):
        deep = {"type": "object", "properties": {"next": deep}}
    deep_stats = analyze_input_schema(deep, max_desc_chars=50)
    assert deep_stats.max_depth == 64


def test_parse_error_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Missing file
    with pytest.raises(InputError, match="not found"):
        parse_mcp_file(tmp_path / "missing.json")

    # Directory instead of file
    with pytest.raises(InputError, match="not a regular file"):
        parse_mcp_file(tmp_path)

    # Oversized file
    big = _write_json(tmp_path / "big.json", {"tools": []})
    monkeypatch.setattr(parser_mod, "MAX_FILE_BYTES", 5)
    with pytest.raises(InputError, match="maximum allowed size"):
        parse_mcp_file(big)
    monkeypatch.setattr(parser_mod, "MAX_FILE_BYTES", 10 * 1024 * 1024)

    # Invalid UTF-8
    bad_utf8 = tmp_path / "bad.bin"
    bad_utf8.write_bytes(b"\xff\xfe\xfd")
    with pytest.raises(InputError, match="Invalid UTF-8"):
        parse_mcp_file(bad_utf8)

    # Malformed JSON
    broken = tmp_path / "broken.json"
    broken.write_text('{"tools": [', encoding="utf-8")
    with pytest.raises(InputError, match="Malformed JSON"):
        parse_mcp_file(broken)

    # JSON-RPC error envelope & missing result.tools
    rpc_err = _write_json(
        tmp_path / "rpc_err.json",
        {"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "Method not found"}},
    )
    with pytest.raises(InputError, match="JSON-RPC error envelope"):
        parse_mcp_file(rpc_err)

    rpc_bad = _write_json(tmp_path / "rpc_bad.json", {"jsonrpc": "2.0", "id": 1, "result": {}})
    with pytest.raises(InputError, match=r"missing a 'result\.tools'"):
        parse_mcp_file(rpc_bad)

    # Unsupported formats & invalid fields
    cases: list[tuple[str, Any, str]] = [
        ("root_int.json", 42, "Unsupported JSON root type"),
        ("unknown_obj.json", {"foo": "bar"}, "Unsupported MCP JSON format"),
        ("bad_tools.json", {"tools": "not-a-list"}, "expected JSON array"),
        ("bad_tool_item.json", {"tools": [123]}, "expected JSON object"),
        ("no_name.json", {"tools": [{"description": "hi"}]}, "missing non-empty string 'name'"),
        ("bad_servers.json", {"servers": []}, "expected JSON object"),
        ("bad_srv_entry.json", {"servers": {"s": {"foo": 1}}}, "Unsupported server entry"),
        ("bad_mcp_srvs.json", {"mcpServers": []}, "expected JSON object"),
        ("bad_mcp_entry.json", {"mcpServers": {"s": "nope"}}, "expected object"),
    ]
    for fname, payload, match in cases:
        p = _write_json(tmp_path / fname, payload)
        with pytest.raises(InputError, match=match):
            parse_mcp_file(p, thresholds=BudgetThresholds())
