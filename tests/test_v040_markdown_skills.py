"""Tests for v0.4.0 Markdown skill budgeting, --skills-dir, overlap matcher, and MTB010."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mcp_schema_budget import _paths, markdown
from mcp_schema_budget.cli import main
from mcp_schema_budget.engine import audit_files
from mcp_schema_budget.models import BudgetThresholds, ExitCode, InputError, Severity
from mcp_schema_budget.overlap import find_overlaps
from mcp_schema_budget.tokenizer import estimate_text_tokens

REPO_ROOT = Path(__file__).resolve().parents[1]
UNSAFE_CHAR_RE = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069"
    "\U000e0000-\U000e007f\U000e0100-\U000e01ef]"
)


def _words_for_exact_tokens(target_tokens: int) -> str:
    """Build deterministic plain text whose estimate_text_tokens equals target_tokens."""
    # Single ASCII word 'alpha' -> 1 token; ' alpha' -> 1 token.
    words = ["alpha"]
    while estimate_text_tokens(" ".join(words)) < target_tokens:
        words.append("alpha")
    text = " ".join(words)
    assert estimate_text_tokens(text) == target_tokens
    return text


def test_markdown_reader_validation_and_limits(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # No FILE and no --skills-dir -> exit 2
    assert main(["audit"]) == int(ExitCode.OPERATIONAL_ERROR)
    assert "required" in capsys.readouterr().err

    # Missing --skills-dir -> exit 2
    assert main(["audit", "--skills-dir", str(tmp_path / "missing")]) == int(
        ExitCode.OPERATIONAL_ERROR
    )
    capsys.readouterr()

    # Non-directory --skills-dir -> exit 2
    regular = tmp_path / "file.md"
    regular.write_text("# Doc\n", encoding="utf-8")
    assert main(["audit", "--skills-dir", str(regular)]) == int(ExitCode.OPERATIONAL_ERROR)
    capsys.readouterr()

    # Non-positive MTB010 thresholds -> exit 2
    for flag in ("--max-skill-desc-tokens", "--max-skill-body-tokens"):
        assert main(["audit", str(regular), flag, "0"]) == int(ExitCode.OPERATIONAL_ERROR)
        capsys.readouterr()

    # 5 MiB + 1 byte Markdown -> exit 2
    big_md = tmp_path / "big.md"
    big_md.write_bytes(b"a" * (markdown.MAX_MARKDOWN_BYTES + 1))
    with pytest.raises(InputError, match="5 MiB"):
        audit_files([big_md])

    # UTF-16 BOM -> exit 2 with PowerShell hint
    u16 = tmp_path / "SKILL.md"
    u16.write_bytes(b"\xff\xfe" + "# Skill\n".encode("utf-16-le"))
    with pytest.raises(InputError, match="UTF-16"):
        audit_files([u16])

    # Invalid UTF-8 -> exit 2
    bad_utf8 = tmp_path / "bad.md"
    bad_utf8.write_bytes(b"\x80\x81bad")
    with pytest.raises(InputError, match="Invalid UTF-8"):
        audit_files([bad_utf8])

    # NUL byte -> exit 2
    nul = tmp_path / "nul.md"
    nul.write_bytes(b"# Hi\x00there\n")
    with pytest.raises(InputError, match="NUL"):
        audit_files([nul])


def test_markdown_accounting_thresholds_and_llms_full_exemption(tmp_path: Path) -> None:
    desc_120 = _words_for_exact_tokens(120)
    desc_121 = _words_for_exact_tokens(121)
    body_1500 = _words_for_exact_tokens(1500)
    body_1501 = _words_for_exact_tokens(1501)

    ok_skill = tmp_path / "ok" / "SKILL.md"
    ok_skill.parent.mkdir()
    ok_skill.write_text(f"---\nname: ok-skill\ndescription: {desc_120}\n---\n{body_1500}")
    rep_ok = audit_files([ok_skill])
    assert rep_ok.findings == ()
    assert rep_ok.exit_code is ExitCode.CLEAN
    assert rep_ok.markdown_skills[0].description_tokens == 120
    assert rep_ok.markdown_skills[0].body_tokens == 1500
    assert rep_ok.markdown_skills[0].frontmatter_tokens > 120  # includes "name: ok-skill\ndesc..."

    bloat_skill = tmp_path / "bloat" / "SKILL.md"
    bloat_skill.parent.mkdir()
    bloat_skill.write_text(f"---\nname: bloat-skill\ndescription: {desc_121}\n---\n{body_1501}\n")
    rep_bloat = audit_files([bloat_skill], thresholds=BudgetThresholds(strict=True))
    mtb10 = [f for f in rep_bloat.findings if f.rule_id == "MTB010"]
    assert len(mtb10) == 2
    assert {f.evidence.split(":", 1)[0] for f in mtb10 if f.evidence} == {
        "skill-frontmatter-bloat",
        "skill-body-bloat",
    }
    assert all(f.severity is Severity.WARNING for f in mtb10)
    assert rep_bloat.exit_code is ExitCode.OVER_BUDGET  # --strict fails on WARNING

    # --disable MTB010 suppresses all MTB010 warnings
    rep_dis = audit_files(
        [bloat_skill],
        thresholds=BudgetThresholds(strict=True, disabled_rules=frozenset({"MTB010"})),
    )
    assert rep_dis.findings == ()
    assert rep_dis.exit_code is ExitCode.CLEAN

    # llms-full.txt is exempt from skill-body-bloat (Open Decision 4) and has 0 frontmatter tokens
    llms_full = tmp_path / "llms-full.txt"
    llms_full.write_text(_words_for_exact_tokens(2000) + "\n", encoding="utf-8")
    rep_full = audit_files([llms_full], thresholds=BudgetThresholds(strict=True))
    assert rep_full.markdown_skills[0].kind == "llms"
    assert rep_full.markdown_skills[0].frontmatter_tokens == 0
    assert rep_full.findings == ()
    assert rep_full.exit_code is ExitCode.CLEAN

    # Repo's own llms.txt passes cleanly with 0 MTB010 hits
    rep_own = audit_files([REPO_ROOT / "llms.txt"])
    assert [f for f in rep_own.findings if f.rule_id == "MTB010"] == []


def test_malformed_frontmatter_exposes_issues_without_extra_finding(tmp_path: Path) -> None:
    """Open Decision 9: frontmatter_issues exposed only; no extra MTB010 finding."""
    bad_fm = tmp_path / "SKILL.md"
    bad_fm.write_text("---\n\tbad: tab\nname: dup\nname: dup2\n---\n# Clean short body\n")
    rep = audit_files([bad_fm], thresholds=BudgetThresholds(strict=True))
    assert rep.findings == ()
    assert "duplicate-key:name" in rep.markdown_skills[0].frontmatter_issues
    assert "tab-indent:2" in rep.markdown_skills[0].frontmatter_issues


def test_overlap_matcher_tp_fp_severity_info_and_perf(tmp_path: Path) -> None:
    """A.5 overlap matrix + Open Decision 3 (INFO severity so --strict stays exit 0)."""
    tools = [
        "read_file",
        "write_file",
        "list_directory",
        "fetch",
        "search",
        "create_issue",
        "searchCode",
        "get_file_contents",
    ]
    servers = ["filesystem", "fetch", "github", "memory"]

    assert find_overlaps(
        skill_name="pr-helper",
        text="Use mcp__github__create_issue to file bugs.",
        allowed_tools=[],
        tool_names=tools,
        server_names=servers,
    ) == ["qualified:mcp__github__create_issue"]
    assert find_overlaps(
        skill_name="triage",
        text="Body.",
        allowed_tools=["mcp__github__create_issue", "Read"],
        tool_names=tools,
        server_names=servers,
    ) == ["allowed-tools:mcp__github__create_issue"]
    assert find_overlaps(
        skill_name="files",
        text="Call `read_file` then `write_file`.",
        allowed_tools=[],
        tool_names=tools,
        server_names=servers,
    ) == ["tool-ref:read_file", "tool-ref:write_file"]
    assert find_overlaps(
        skill_name="github-mcp",
        text="x",
        allowed_tools=[],
        tool_names=tools,
        server_names=servers,
    ) == ["server-name:github"]

    # Clean / non-overlapping cases (prose, generic backticks, unmounted servers, git CLI)
    assert (
        find_overlaps(
            skill_name="notes",
            text="Fetch the page and search memory for github links.",
            allowed_tools=[],
            tool_names=tools,
            server_names=servers,
        )
        == []
    )
    assert (
        find_overlaps(
            skill_name="web",
            text="Use `fetch` and `search` here.",
            allowed_tools=[],
            tool_names=tools,
            server_names=servers,
        )
        == []
    )
    assert (
        find_overlaps(
            skill_name="x",
            text="Use mcp__slack__post_message.",
            allowed_tools=[],
            tool_names=tools,
            server_names=servers,
        )
        == []
    )
    assert (
        find_overlaps(
            skill_name="commit-helper",
            text="Run `git commit -s`.",
            allowed_tools=[],
            tool_names=tools,
            server_names=servers,
        )
        == []
    )

    # End-to-end: overlap emits INFO -> --strict still exits 0!
    tools_json = tmp_path / "tools.json"
    tools_json.write_text(
        json.dumps(
            {
                "server": "github",
                "tools": [
                    {
                        "name": "create_issue",
                        "description": "Create an issue.",
                        "inputSchema": {"type": "object", "properties": {}},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "---\nname: pr-helper\ndescription: File GitHub issues.\n---\n"
        "Call mcp__github__create_issue.\n",
        encoding="utf-8",
    )
    # Without MCP inputs, overlap does not fire
    rep_alone = audit_files([skill_md])
    assert rep_alone.findings == ()

    # With MCP inputs, overlap emits INFO and --strict exits 0 (Open Decision 3)
    rep_both = audit_files([tools_json, skill_md], thresholds=BudgetThresholds(strict=True))
    mtb10 = [f for f in rep_both.findings if f.rule_id == "MTB010"]
    assert len(mtb10) == 1
    assert mtb10[0].severity is Severity.INFO
    assert (mtb10[0].evidence or "").startswith("skill-mcp-overlap:")
    assert rep_both.exit_code is ExitCode.CLEAN
    # D8: total_tokens excludes Markdown, combined_context_tokens includes frontmatter
    rep_json_only = audit_files([tools_json])
    assert rep_both.total_tokens == rep_json_only.total_tokens
    assert (
        rep_both.combined_context_tokens
        == rep_both.total_tokens + rep_both.total_skill_frontmatter_tokens
    )

    # Linear-time performance: 5,000 tools + 2,000 servers + 60 KB skill (best-of-3 < 0.5 s)
    big_tools = [f"tool_name_{i:04d}" for i in range(5000)]
    big_servers = [f"server_{i:04d}" for i in range(2000)]
    big_text = ("Normal prose with `tool_name_0001` and mcp__server_0001__x. " * 1100)[:62000]
    best = float("inf")
    hits = []
    for _ in range(3):
        t0 = time.perf_counter()
        hits = find_overlaps(
            skill_name="perf-test",
            text=big_text,
            allowed_tools=[],
            tool_names=big_tools,
            server_names=big_servers,
        )
        best = min(best, time.perf_counter() - t0)
    assert best < 0.5
    assert hits


def test_disjointness_from_mtb007_and_mtb001(tmp_path: Path) -> None:
    # 20 Markdown skills must NOT trigger MTB007; bloated Markdown must NOT trigger MTB001
    skills_dir = tmp_path / "many_skills"
    for i in range(15):
        d = skills_dir / f"s{i:02d}"
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            f"---\nname: s{i:02d}\ndescription: Lean skill {i}.\n---\nBody {i}.\n",
            encoding="utf-8",
        )
    (skills_dir / "README.md").write_text("# Not a skill\n", encoding="utf-8")
    (skills_dir / "llms.txt").write_text("# Index\n", encoding="utf-8")

    rep = audit_files(
        [],
        skills_dirs=[skills_dir],
        thresholds=BudgetThresholds(max_total_tokens=1, max_skills_per_connector=5),
    )
    # README.md is ignored by --skills-dir; 15 skills + 1 llms.txt = 16 markdown_skills
    assert len(rep.markdown_skills) == 16
    assert rep.total_tokens == 0
    assert [f for f in rep.findings if f.rule_id in {"MTB001", "MTB006", "MTB007"}] == []


def test_skills_dir_network_safety_and_windows_junction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Network link spy: zero OS calls on //nas
    fake_link = tmp_path / "SKILL.md"
    target_key = os.path.normcase(os.path.abspath(str(fake_link)))
    real_lstat = os.lstat
    real_readlink = os.readlink
    spy_calls: list[str] = []

    def fake_lstat(p: str | os.PathLike[str]) -> Any:
        sp = str(p)
        spy_calls.append(sp)
        if os.path.normcase(os.path.abspath(sp)) == target_key:
            return SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_reparse_tag=0)
        return real_lstat(p)

    def fake_readlink(p: str | os.PathLike[str]) -> str:
        if os.path.normcase(os.path.abspath(str(p))) == target_key:
            return r"\\nas\share\SKILL.md"
        return real_readlink(p)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    monkeypatch.setattr(os, "readlink", fake_readlink)
    with pytest.raises(InputError, match="network target"):
        audit_files([fake_link])
    assert not any("nas" in c.lower() for c in spy_calls)

    # Mapped remote drive stops with zero lstat calls (Open Decision 7)
    monkeypatch.setattr(_paths, "_get_drive_type", lambda root: 4 if root.startswith("Z:") else 3)
    spy_calls.clear()
    res = _paths.safe_resolve(r"Z:\skills\SKILL.md", windows=True)
    assert res.stopped == "network-target"
    assert spy_calls == []


@pytest.mark.skipif(os.name != "nt", reason="Real Windows NTFS junction test")
def test_real_windows_junction_skipped_in_skills_dir(tmp_path: Path) -> None:
    outside = tmp_path / "outside_skill"
    outside.mkdir()
    (outside / "SKILL.md").write_text("---\nname: escaped\n---\nBody.\n", encoding="utf-8")

    sdir = tmp_path / "skills_root"
    (sdir / "local").mkdir(parents=True)
    (sdir / "local" / "SKILL.md").write_text("---\nname: local\n---\nBody.\n", encoding="utf-8")
    junc = sdir / "linked"

    cmd_exe = shutil.which("cmd") or os.environ.get("COMSPEC", "cmd.exe")
    proc = subprocess.run(  # noqa: S603
        [cmd_exe, "/c", "mklink", "/J", str(junc), str(outside)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

    rep = audit_files([], skills_dirs=[sdir])
    assert [m.name for m in rep.markdown_skills] == ["local"]


def test_output_safety_tags_bidi_and_home_redaction(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tag = "".join(chr(0xE0000 + ord(c)) for c in "hidden")
    user_dir = tmp_path / "Users" / "canary_msb_user" / "skills" / "demo"
    user_dir.mkdir(parents=True)
    desc = _words_for_exact_tokens(130)
    (user_dir / "SKILL.md").write_text(
        f"---\nname: sk\u202e{tag}\x1b[31m\ndescription: {desc}\n---\n# Body\n",
        encoding="utf-8",
    )

    for fmt in ("table", "json", "sarif"):
        rc = main(["audit", "--skills-dir", str(user_dir.parent), "--format", fmt])
        assert rc == int(ExitCode.CLEAN)
        captured = capsys.readouterr()
        combined = captured.out + captured.err
        assert not UNSAFE_CHAR_RE.search(combined)
        if fmt == "sarif":
            sarif = json.loads(captured.out)
            r10 = [r for r in sarif["runs"][0]["results"] if r["ruleId"] == "MTB010"]
            assert r10 and r10[0]["properties"]["category"] == "skill-frontmatter-bloat"
