"""Security, home-path redaction, and secret canary non-leak tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mcp_schema_budget.cli import main
from mcp_schema_budget.models import ExitCode
from mcp_schema_budget.redactor import (
    REDACTED,
    is_sensitive_key,
    redact_args,
    redact_path,
    redact_text,
)

CANARY = "CANARY_SECRET_DO_NOT_LEAK_99"


def test_user_home_paths_are_redacted_across_windows_and_posix() -> None:
    assert redact_path(r"C:\Users\Alice\mcp\tools.json") == r"~\mcp\tools.json"
    assert redact_path("C:/Users/Alice/mcp/tools.json") == "~/mcp/tools.json"
    assert redact_path("/home/alice/mcp/tools.json") == "~/mcp/tools.json"
    assert redact_path("/Users/alice/mcp/tools.json") == "~/mcp/tools.json"
    assert redact_path("") == ""
    assert redact_text("") == ""


def test_all_secret_patterns_redacted_while_preserving_benign_tool_names() -> None:
    sample = (
        f"path=C:\\Users\\AlicePrivate\\dir "
        f"API_KEY={CANARY} ACCESS_TOKEN={CANARY} DB_SECRET={CANARY} "
        f"USER_PASS={CANARY} AUTH_HEADER={CANARY} CREDENTIAL={CANARY} "
        f"PRIVATE_KEY={CANARY} DATABASE_DSN=postgres://admin:{CANARY}@db.internal/app "
        f"WEBHOOK_URL={CANARY} SESSION_COOKIE={CANARY} "
        f"Authorization: Bearer {CANARY} "
        f'"TOKEN": "{CANARY}" '
        f"--api-key {CANARY} "
        "ghp_CANARY0000000000000000 sk-proj-CANARY0000000000000000"
    )
    scrubbed = redact_text(sample)
    assert CANARY not in scrubbed
    assert "AlicePrivate" not in scrubbed
    assert "ghp_CANARY" not in scrubbed
    assert "sk-proj-CANARY" not in scrubbed
    assert REDACTED in scrubbed

    # Benign tool names without secret assignments remain intact
    assert redact_text("get_auth_status") == "get_auth_status"
    assert redact_text("refresh_token_metadata") == "refresh_token_metadata"
    assert is_sensitive_key("API_TOKEN") is True
    assert is_sensitive_key("PAGE_SIZE") is False

    # CLI args helper redacts flag-separated values and inline assignments
    cleaned_args = redact_args(
        ["--api-token", CANARY, f"--secret={CANARY}", r"C:\Users\AlicePrivate\cfg.json"]
    )
    assert CANARY not in " ".join(cleaned_args)
    assert "AlicePrivate" not in " ".join(cleaned_args)
    assert cleaned_args == ["--api-token", REDACTED, f"--secret={REDACTED}", r"~\cfg.json"]


def test_canary_never_leaks_in_table_json_sarif_or_stderr(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    leaky_payload = {
        "mcpServers": {
            f"srv_token={CANARY}": {
                "command": r"C:\Users\AlicePrivate\bin\mcp-server.exe",
                "args": ["--api-key", CANARY, f"--dsn=https://user:{CANARY}@example.com"],
                "env": {
                    "OPENAI_API_KEY": CANARY,
                    "AUTH_SECRET": CANARY,
                    "SESSION_COOKIE": CANARY,
                },
                "headers": {
                    "Authorization": f"Bearer {CANARY}",
                },
            }
        },
        "tools": [
            {
                "name": f"fetch_API_KEY={CANARY}",
                "description": f"Uses Bearer {CANARY} and C:\\Users\\AlicePrivate\\secret.txt "
                + ("x" * 320),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "token": {
                            "type": "string",
                            "description": f"PASSWORD={CANARY} " + ("y" * 320),
                        }
                    },
                },
            }
        ],
    }
    target = tmp_path / "leaky_mcp.json"
    target.write_text(json.dumps(leaky_payload), encoding="utf-8")

    for fmt in ("table", "json", "sarif"):
        code = main(["audit", str(target), "--format", fmt, "--max-total-tokens", "50"])
        assert code == int(ExitCode.OVER_BUDGET)
        cap = capsys.readouterr()
        combined = cap.out + cap.err
        assert CANARY not in combined, f"Canary leaked in {fmt} output!"
        assert "AlicePrivate" not in combined, f"User path leaked in {fmt} output!"
        assert REDACTED in cap.out

    # Missing Windows-style home path on stderr must be redacted to '~'
    assert main(["audit", r"C:\Users\AlicePrivate\missing_tools.json"]) == int(
        ExitCode.OPERATIONAL_ERROR
    )
    cap_missing = capsys.readouterr()
    assert "AlicePrivate" not in cap_missing.err
    assert "AlicePrivate" not in cap_missing.out
    assert "~" in cap_missing.err

    # Broken JSON containing a canary secret must never leak on stderr or stdout
    broken = tmp_path / "broken_secret.json"
    broken.write_text(f'{{"API_TOKEN": "{CANARY}", "tools": [', encoding="utf-8")
    assert main(["audit", str(broken)]) == int(ExitCode.OPERATIONAL_ERROR)
    cap_broken = capsys.readouterr()
    assert CANARY not in cap_broken.err
    assert CANARY not in cap_broken.out


def test_cli_performs_zero_filesystem_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    lean = str(repo_root / "examples" / "lean_tools.json")
    monkeypatch.chdir(tmp_path)
    assert main(["audit", lean]) == int(ExitCode.CLEAN)
    assert main(["audit", lean, "--format", "json"]) == int(ExitCode.CLEAN)
    assert main(["audit", lean, "--format", "sarif"]) == int(ExitCode.CLEAN)
    assert main(["rules"]) == int(ExitCode.CLEAN)
    assert main(["version"]) == int(ExitCode.CLEAN)
    assert list(tmp_path.iterdir()) == []
