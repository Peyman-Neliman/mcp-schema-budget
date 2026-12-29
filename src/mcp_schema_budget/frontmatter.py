"""Stdlib-only YAML frontmatter reader for SKILL.md and agent Markdown files.

Handles the subset real Agent Skill files use: ``key: value`` scalars (plain, 'single',
"double"), block scalars (``|`` / ``>`` with ``-``/``+`` chomping and optional indent
digit), multi-line plain and quoted scalars, ``- item`` lists, ``[flow, lists]``, nested
maps (kept raw), comments, duplicate keys, tabs, and unclosed fences. Every line is
visited once so the cost is strictly linear in the frontmatter size.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_FRONTMATTER_LINES = 1000
MAX_FRONTMATTER_CHARS = 64 * 1024

_KEY_RE = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.-]*)[ \t]*:(?:[ \t]+(.*))?$")
_NESTED_KEY_RE = re.compile(r"^[ \t]+[A-Za-z0-9_.-]+[ \t]*:(?:[ \t]|$)")
_BLOCK_HEADER_RE = re.compile(r"^([|>])([+-]?)([1-9]?)([+-]?)[ \t]*(?:#.*)?$")
_DQ_ESCAPES = {
    "0": "\0",
    "a": "\a",
    "b": "\b",
    "t": "\t",
    "\t": "\t",
    "n": "\n",
    "v": "\v",
    "f": "\f",
    "r": "\r",
    "e": "\x1b",
    " ": " ",
    '"': '"',
    "/": "/",
    "\\": "\\",
    "N": "\x85",
    "_": "\xa0",
    "L": "\u2028",
    "P": "\u2029",
}
_HEX_LEN = {"x": 2, "u": 4, "U": 8}


@dataclass(frozen=True)
class Frontmatter:
    """Parsed YAML frontmatter fields, list fields, body text, and non-fatal issues."""

    present: bool
    fields: dict[str, str] = field(default_factory=dict)
    lists: dict[str, tuple[str, ...]] = field(default_factory=dict)
    raw: str = ""
    body: str = ""
    body_start_line: int = 1
    issues: tuple[str, ...] = ()


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _strip_plain_comment(value: str) -> str:
    idx = value.find(" #")
    if idx == -1:
        idx = value.find("\t#")
    return (value[:idx] if idx != -1 else value).strip()


def _decode_double(text: str) -> tuple[str, int | None]:
    """Decode a double-quoted scalar body; return (value, index after closing quote)."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            return "".join(out), i + 1
        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            if nxt in _HEX_LEN:
                digits = text[i + 2 : i + 2 + _HEX_LEN[nxt]]
                if len(digits) == _HEX_LEN[nxt] and all(
                    c in "0123456789abcdefABCDEF" for c in digits
                ):
                    code = int(digits, 16)
                    out.append(chr(code) if code <= 0x10FFFF else "\ufffd")
                    i += 2 + _HEX_LEN[nxt]
                    continue
            out.append(_DQ_ESCAPES.get(nxt, "\\" + nxt))
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out), None


def _decode_single(text: str) -> tuple[str, int | None]:
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "'":
            if i + 1 < n and text[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            return "".join(out), i + 1
        out.append(ch)
        i += 1
    return "".join(out), None


def _fold(lines: list[str]) -> str:
    """YAML line folding: single newlines become spaces, blank lines become newlines."""
    parts: list[str] = []
    for ln in lines:
        stripped = ln.strip()
        if not stripped:
            parts.append("\n")
        else:
            if parts and parts[-1] not in ("\n",):
                parts.append(" ")
            parts.append(stripped)
    return "".join(parts).strip(" ")


def parse_frontmatter(text: str) -> Frontmatter:
    """Split ``text`` (BOM-free, LF newlines) into frontmatter fields and body."""
    lines = text.split("\n")
    if not lines or lines[0].rstrip(" \t") != "---":
        return Frontmatter(present=False, body=text, body_start_line=1)

    close = -1
    limit = min(len(lines), MAX_FRONTMATTER_LINES + 1)
    size = 0
    for idx in range(1, limit):
        if lines[idx].rstrip(" \t") in ("---", "..."):
            close = idx
            break
        size += len(lines[idx]) + 1
        if size > MAX_FRONTMATTER_CHARS:
            break
    if close == -1:
        return Frontmatter(
            present=False, body=text, body_start_line=1, issues=("frontmatter-unclosed",)
        )

    block = lines[1:close]
    fields: dict[str, str] = {}
    lists: dict[str, tuple[str, ...]] = {}
    issues: list[str] = []
    seen: set[str] = set()

    def store(key: str, value: str) -> None:
        if key in seen:
            issues.append(f"duplicate-key:{key}")
        seen.add(key)
        fields[key] = value
        lists.pop(key, None)

    i = 0
    n = len(block)
    while i < n:
        line = block[i]
        if "\t" in line[: _indent(line)]:
            issues.append(f"tab-indent:{i + 2}")
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if _indent(line) > 0:
            issues.append(f"unparsed-line:{i + 2}")
            i += 1
            continue
        km = _KEY_RE.match(line)
        if not km:
            issues.append(f"unparsed-line:{i + 2}")
            i += 1
            continue
        key, value = km.group(1), (km.group(2) or "")
        i += 1
        cont: list[str] = []
        while i < n and (not block[i].strip() or _indent(block[i]) > 0):
            cont.append(block[i])
            i += 1
        while cont and not cont[-1].strip():
            cont.pop()

        stripped = value.strip()
        header = _BLOCK_HEADER_RE.match(stripped)
        if header:
            chomp = header.group(2) or header.group(4)
            content = list(cont)
            nonblank = [ln for ln in content if ln.strip()]
            base = (
                int(header.group(3))
                if header.group(3)
                else (min(_indent(ln) for ln in nonblank) if nonblank else 0)
            )
            body_lines = [ln[base:] if ln.strip() else "" for ln in content]
            if header.group(1) == "|":
                val = "\n".join(body_lines)
            else:
                val = _fold(body_lines).replace(" \n ", "\n")
            if chomp == "-":
                val = val.rstrip("\n")
            elif chomp == "+":
                val = val + "\n"
            else:
                val = val.rstrip("\n") + ("\n" if val.strip() else "")
            store(key, val)
        elif stripped.startswith('"'):
            joined = (
                " ".join([stripped[1:], *(ln.strip() for ln in cont)]) if cont else stripped[1:]
            )
            val, end = _decode_double(joined)
            if end is None:
                issues.append(f"unterminated-quote:{key}")
            store(key, val)
        elif stripped.startswith("'"):
            joined = (
                " ".join([stripped[1:], *(ln.strip() for ln in cont)]) if cont else stripped[1:]
            )
            val, end = _decode_single(joined)
            if end is None:
                issues.append(f"unterminated-quote:{key}")
            store(key, val)
        elif stripped.startswith("[") and stripped.rstrip().endswith("]"):
            items = [p.strip().strip("'\"") for p in stripped[1:-1].split(",")]
            store(key, stripped)
            lists[key] = tuple(p for p in items if p)
        elif not stripped and cont and cont[0].lstrip().startswith("- "):
            items = [
                ln.strip()[2:].strip().strip("'\"") for ln in cont if ln.strip().startswith("- ")
            ]
            store(key, " ".join(items))
            lists[key] = tuple(items)
        elif not stripped and cont and _NESTED_KEY_RE.match(cont[0]):
            store(key, "\n".join(ln.strip() for ln in cont))
        else:
            first = _strip_plain_comment(stripped)
            rest = [_strip_plain_comment(c) if c.strip() else c for c in cont]
            store(key, _fold([first, *rest]) if cont else first)

    body = "\n".join(lines[close + 1 :])
    return Frontmatter(
        present=True,
        fields=fields,
        lists=lists,
        raw="\n".join(block),
        body=body,
        body_start_line=close + 2,
        issues=tuple(issues),
    )
