"""Byte-identical v0.3.0 JSON compatibility golden tests (Design Decision D7)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mcp_schema_budget import __version__
from mcp_schema_budget.cli import main

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DIR = Path(__file__).parent / "fixtures" / "golden_v030"
EXAMPLE_NAMES = (
    "bloated_tools",
    "connector_skills",
    "lean_tools",
    "unbounded_resources",
)


@pytest.mark.parametrize("name", EXAMPLE_NAMES)
def test_json_only_output_byte_identical_to_v030_golden(
    name: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """D7: JSON-only runs emit byte-identical output to v0.3.0 apart from tool_version."""
    monkeypatch.chdir(REPO_ROOT)
    expected = (
        (GOLDEN_DIR / f"{name}.json")
        .read_text(encoding="utf-8")
        .replace('"tool_version": "0.3.0"', f'"tool_version": "{__version__}"')
    )
    main(["audit", f"examples/{name}.json", "--format", "json"])
    actual = capsys.readouterr().out
    assert actual == expected

    # Confirm no Markdown-only keys appear on JSON-only runs
    doc = json.loads(actual)
    assert "markdown_skills" not in doc
    assert "combined_context_tokens" not in doc["summary"]
    assert "max_skill_desc_tokens" not in doc["thresholds"]
    assert all("markdown_skills_count" not in s for s in doc["sources"])
    assert all("skill_name" not in f for f in doc["findings"])


def test_markdown_run_emits_conditional_json_keys(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(REPO_ROOT)
    rc = main(
        [
            "audit",
            "examples/skills/tools.json",
            "--skills-dir",
            "examples/skills",
            "--format",
            "json",
        ]
    )
    assert rc == 0
    doc = json.loads(capsys.readouterr().out)
    assert "markdown_skills" in doc
    assert doc["summary"]["markdown_skills_count"] == 3
    assert "total_skill_frontmatter_tokens" in doc["summary"]
    assert "total_skill_body_tokens" in doc["summary"]
    assert doc["summary"]["combined_context_tokens"] == (
        doc["summary"]["total_tokens"] + doc["summary"]["total_skill_frontmatter_tokens"]
    )
    assert doc["thresholds"]["max_skill_desc_tokens"] == 120
    assert doc["thresholds"]["max_skill_body_tokens"] == 1500
    assert all("markdown_skills_count" in s for s in doc["sources"])
    assert all("skill_name" in f for f in doc["findings"])
