"""Edge-case and linear-time test matrix for the stdlib YAML frontmatter reader (A.3)."""

from __future__ import annotations

import time

import pytest

from mcp_schema_budget.frontmatter import parse_frontmatter


def _norm(raw: bytes) -> str:
    return raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def test_basic_and_body_split() -> None:
    fm = parse_frontmatter("---\nname: pdf-tools\ndescription: Extract PDF text.\n---\n# Body\nx\n")
    assert fm.present and fm.fields == {"name": "pdf-tools", "description": "Extract PDF text."}
    assert fm.body == "# Body\nx\n" and fm.body_start_line == 5


def test_crlf_and_bom() -> None:
    fm = parse_frontmatter(
        _norm(b"\xef\xbb\xbf---\r\nname: a\r\ndescription: b c\r\n---\r\nbody\r\n")
    )
    assert fm.fields == {"name": "a", "description": "b c"} and fm.body == "body\n"


def test_quoted_scalars_and_escapes() -> None:
    fm = parse_frontmatter(
        '---\nname: "pdf"\ndescription: "Say \\"hi\\" \\u00e9 \\x41 # not a comment"\n'
        "license: 'It''s MIT'\n---\n"
    )
    assert fm.fields["description"] == 'Say "hi" \u00e9 A # not a comment'
    assert fm.fields["license"] == "It's MIT"


def test_multiline_quoted_and_plain() -> None:
    fm = parse_frontmatter(
        '---\ndescription: "first line\n  second line"\nnote: plain one\n  plain two # c\n---\n'
    )
    assert fm.fields["description"] == "first line second line"
    assert fm.fields["note"] == "plain one plain two"


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("|", "line1\nline2\n"),
        ("|-", "line1\nline2"),
        (">", "line1 line2\n"),
        (">-", "line1 line2"),
        ("|2", "line1\nline2\n"),
    ],
)
def test_block_scalars(header: str, expected: str) -> None:
    fm = parse_frontmatter(f"---\ndescription: {header}\n  line1\n  line2\n\nname: x\n---\n")
    assert fm.fields["description"] == expected
    assert fm.fields["name"] == "x"


def test_lists_flow_and_nested_map() -> None:
    fm = parse_frontmatter(
        "---\nallowed-tools:\n  - Read\n  - 'Bash(git:*)'\ntags: [a, 'b', c]\n"
        'metadata:\n  author: x\n  version: "1.0"\n---\n'
    )
    assert fm.lists["allowed-tools"] == ("Read", "Bash(git:*)")
    assert fm.lists["tags"] == ("a", "b", "c")
    assert "author: x" in fm.fields["metadata"]


@pytest.mark.parametrize(
    ("text", "issue"),
    [
        ("---\nname: a\ndescription: b\n", "frontmatter-unclosed"),
        ('---\ndescription: "never closed\n---\n', "unterminated-quote:description"),
        ("---\nname: a\nname: b\n---\n", "duplicate-key:name"),
        ("---\n\tname: a\n---\n", "tab-indent:2"),
        ("---\njust text\n---\n", "unparsed-line:2"),
    ],
)
def test_malformed_inputs_never_raise(text: str, issue: str) -> None:
    fm = parse_frontmatter(text)
    assert issue in fm.issues


def test_not_frontmatter() -> None:
    for text in (
        "# Title\n---\nname: x\n---\n",
        "",
        "\n---\nname: x\n---\n",
        "----\nname: x\n----\n",
    ):
        fm = parse_frontmatter(text)
        assert not fm.present and fm.body == text


def test_dashes_inside_body_and_values() -> None:
    fm = parse_frontmatter("---\ndescription: a --- b\n---\nbody\n---\nmore\n")
    assert fm.fields["description"] == "a --- b" and fm.body == "body\n---\nmore\n"


def test_duplicate_keeps_last_and_comment_lines() -> None:
    fm = parse_frontmatter("---\n# comment\nname: a\nname: b\n---\n")
    assert fm.fields["name"] == "b"


@pytest.mark.parametrize(
    "text",
    [
        "---\ndescription: " + "x" * 60_000 + "\n---\n",
        '---\ndescription: "' + "\\" * 60_000 + '"\n---\n',
        "---\n" + "a: b\n" * 999 + "---\n",
        "---\n" + "- x\n" * 20_000,
        "---\ndescription: |\n" + "  y\n" * 15_000 + "---\n",
        "---\n" + "---\n" * 20_000,
    ],
)
def test_linear_time(text: str) -> None:
    best = float("inf")
    for _ in range(3):
        t0 = time.perf_counter()
        parse_frontmatter(text)
        best = min(best, time.perf_counter() - t0)
    assert best < 0.5
