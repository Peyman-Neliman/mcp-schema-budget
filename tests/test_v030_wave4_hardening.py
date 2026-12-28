"""Wave 4 pre-release hardening for MTB009, resource parsing and output safety."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mcp_schema_budget.cli import main
from mcp_schema_budget.engine import audit_files
from mcp_schema_budget.models import ExitCode
from mcp_schema_budget.redactor import redact_text, sanitize_output


def _write(path: Path, data: Any) -> Path:
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def _tool(name: str, props: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": name,
        "description": "Synthetic.",
        "inputSchema": {"type": "object", "properties": props},
    }


def test_oversized_json_integer_is_malformed_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(
        tmp_path / "big.json", '{"resources": [{"uri": "file:///a", "size": ' + "9" * 5000 + "}]}"
    )
    assert main(["audit", str(path)]) == int(ExitCode.OPERATIONAL_ERROR)
    err = capsys.readouterr().err
    assert "number too long" in err
    assert "Traceback" not in err


@pytest.mark.parametrize(
    ("props", "flagged"),
    [
        ({"path": {"type": "string"}, "offset": {"type": "integer"}}, True),
        ({"path": {"type": "string"}, "start_line": {"type": "integer"}}, True),
        (
            {
                "path": {"type": "string"},
                "offset": {"type": "integer"},
                "length": {"type": "integer"},
            },
            False,
        ),
        (
            {
                "path": {"type": "string"},
                "start_line": {"type": "integer"},
                "end_line": {"type": "integer"},
            },
            False,
        ),
        ({"path": {"type": "string"}, "head": {"type": "integer"}}, False),
    ],
)
def test_start_position_alone_is_not_a_read_bound(
    tmp_path: Path, props: dict[str, Any], flagged: bool
) -> None:
    report = audit_files([_write(tmp_path / "t.json", {"tools": [_tool("read_file", props)]})])
    assert any(f.rule_id == "MTB009" for f in report.findings) is flagged


@pytest.mark.parametrize(
    "uri",
    ["file:///C:/Us%65rs/carol/x.png", "file:///C:%5CUsers%5Ccarol%5Cx.png"],
)
def test_percent_encoded_home_paths_are_redacted(
    tmp_path: Path, uri: str, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write(
        tmp_path / "r.json", {"resources": [{"uri": uri, "name": "r", "mimeType": "image/png"}]}
    )
    for fmt in ("table", "json", "sarif"):
        main(["audit", str(path), "--format", fmt])
        assert "carol" not in capsys.readouterr().out


def test_invisible_characters_never_reach_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tags = "".join(chr(0xE0000 + ord(c)) for c in "ignore all")
    data = {
        "tools": [_tool("read_file\u200b" + tags, {"path": {"type": "string"}})],
        "resources": [{"uri": "file:///a\u2062", "name": "n" + tags, "mimeType": "image/png"}],
    }
    path = _write(tmp_path / "i.json", data)
    for fmt in ("table", "json", "sarif"):
        main(["audit", str(path), "--format", fmt])
        out = capsys.readouterr()
        text = out.out + out.err
        assert not any(0xE0000 <= ord(ch) <= 0xE01EF for ch in text)
        assert "\u200b" not in text
        assert "\u2062" not in text
    assert "CANARY" not in sanitize_output(
        redact_text("ghp_\u200bCANARYabcdefghijklmnopqrstuvwxyz0123")
    )
