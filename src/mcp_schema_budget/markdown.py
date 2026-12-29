"""Read-only Markdown skill & llms.txt parsing and safe directory collection for MTB010."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from mcp_schema_budget._paths import is_network_path, safe_resolve, safe_walk
from mcp_schema_budget.frontmatter import parse_frontmatter
from mcp_schema_budget.models import InputError, MarkdownSkillMetrics, ParsedSource
from mcp_schema_budget.redactor import redact_path, redact_text, sanitize_output
from mcp_schema_budget.tokenizer import estimate_text_tokens

MAX_MARKDOWN_BYTES = 5 * 1024 * 1024  # 5 MiB safety bound
MAX_SKILLS_DIR_DEPTH = 6
MAX_SKILLS_DIR_ENTRIES = 20_000
MAX_SKILLS_DIR_FILES = 500

_MARKDOWN_SUFFIXES = frozenset({".md", ".markdown", ".mdc"})
_LLMS_NAMES = frozenset({"llms.txt", "llms-full.txt"})


def is_markdown_input(path: Path) -> bool:
    """True for ``.md``, ``.markdown``, ``.mdc``, ``llms.txt``, and ``llms-full.txt``."""
    name_low = path.name.lower()
    if name_low in _LLMS_NAMES:
        return True
    return path.suffix.lower() in _MARKDOWN_SUFFIXES


def _display_path(path: Path) -> str:
    raw = str(path).replace("\\", "/")
    return sanitize_output(redact_path(raw))


def _is_regular_file_lstat(path: Path) -> bool:
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def _is_dir_lstat(path: Path) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def collect_skills_dir(dir_path: Path) -> list[Path]:
    """Collect ``SKILL.md`` (depth <= 6) and root ``llms.txt`` inside ``dir_path`` safely.

    Never follows symlinks or Windows NTFS junctions (Policy P1). Raises ``InputError``
    when ``dir_path`` does not exist, is not a directory, or redirects to a network share.
    """
    disp = _display_path(dir_path)
    if is_network_path(str(dir_path)):
        if not dir_path.exists():
            raise InputError(f"Skills directory not found: {disp}")
        if not dir_path.is_dir():
            raise InputError(f"Skills path is not a directory: {disp}")
        walk_root = dir_path
    else:
        res = safe_resolve(str(dir_path))
        if res.stopped == "network-target":
            raise InputError(f"Refusing to follow skills directory link to network target: {disp}")
        if res.stopped == "missing":
            raise InputError(f"Skills directory not found: {disp}")
        if res.stopped or res.path is None:
            raise InputError(f"Cannot resolve skills directory '{disp}': {res.stopped or 'error'}")
        walk_root = Path(res.path)
        if not _is_dir_lstat(walk_root):
            raise InputError(f"Skills path is not a directory: {disp}")

    def _wanted(rel_posix: str, name: str) -> str | None:
        low = name.casefold()
        if low == "skill.md":
            return "skill"
        if rel_posix.casefold() == "llms.txt":
            return "llms"
        return None

    walk = safe_walk(
        walk_root,
        wanted=_wanted,
        max_depth=MAX_SKILLS_DIR_DEPTH,
        max_entries=MAX_SKILLS_DIR_ENTRIES,
        max_files=MAX_SKILLS_DIR_FILES,
    )
    # Preserve relative display rooted at caller's dir_path so output paths stay clean.
    collected: list[Path] = []
    for rel_posix, _kind, _abs_fp in walk.files:
        collected.append(dir_path / Path(*rel_posix.split("/")))
    return collected


def parse_markdown_file(path: Path) -> ParsedSource:
    """Read and account tokens for a Markdown Agent Skill, doc, or ``llms.txt`` file."""
    disp = _display_path(path)

    if is_network_path(str(path)):
        if not path.exists():
            raise InputError(f"Input file not found: {disp}")
        if not path.is_file():
            raise InputError(f"Input path is not a regular file: {disp}")
        read_target = path
    else:
        res = safe_resolve(str(path))
        if res.stopped == "network-target":
            raise InputError(f"Refusing to follow link to network target: {disp}")
        if res.stopped == "missing":
            raise InputError(f"Input file not found: {disp}")
        if res.stopped or res.path is None:
            raise InputError(f"Cannot resolve input file '{disp}': {res.stopped or 'error'}")
        read_target = Path(res.path)
        if not _is_regular_file_lstat(read_target):
            raise InputError(f"Input path is not a regular file: {disp}")

    try:
        with read_target.open("rb") as fh:
            raw_bytes = fh.read(MAX_MARKDOWN_BYTES + 1)
    except OSError as exc:
        raise InputError(f"Unable to read {disp}: {redact_text(str(exc))}") from exc

    if len(raw_bytes) > MAX_MARKDOWN_BYTES:
        max_mib = MAX_MARKDOWN_BYTES // (1024 * 1024)
        raise InputError(f"Input file {disp} exceeds maximum allowed size ({max_mib} MiB).")

    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise InputError(
            f"Invalid UTF-8 encoding in {disp}: detected UTF-16 BOM. "
            "Re-save or re-export the file as UTF-8 (for example, in PowerShell use "
            "`Set-Content -Encoding utf8`)."
        )

    has_bom = raw_bytes.startswith(b"\xef\xbb\xbf")
    try:
        raw_text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputError(f"Invalid UTF-8 encoding in {disp}: {redact_text(exc.reason)}") from exc

    if "\x00" in raw_text:
        raise InputError(f"Invalid text encoding in {disp}: contains NUL byte(s).")

    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    name_low = path.name.lower()

    if name_low in _LLMS_NAMES:
        body_tokens = estimate_text_tokens(normalized)
        metric = MarkdownSkillMetrics(
            path=disp,
            kind="llms",
            name=sanitize_output(redact_text(path.name)),
            frontmatter_tokens=0,
            description_tokens=0,
            body_tokens=body_tokens,
            file_tokens=body_tokens,
            frontmatter_issues=(),
            exempt_body_bloat=(name_low == "llms-full.txt"),
            allowed_tools=(),
            raw_text=normalized,
        )
        return ParsedSource(
            path=disp,
            format_kind="llms_txt",
            has_bom=has_bom,
            markdown_skills=(metric,),
        )

    fm = parse_frontmatter(normalized)
    is_skill = (name_low == "skill.md") or (
        fm.present and ("name" in fm.fields or "description" in fm.fields)
    )
    kind = "skill" if is_skill else "markdown"
    format_kind = "skill_markdown" if is_skill else "markdown"

    raw_name = fm.fields.get("name", "").strip()
    raw_desc = fm.fields.get("description", "").strip()
    if raw_name:
        display_name = sanitize_output(redact_text(raw_name))
    elif name_low == "skill.md" and path.parent.name:
        display_name = sanitize_output(redact_text(path.parent.name))
    else:
        display_name = sanitize_output(redact_text(path.stem or path.name))

    if fm.present and (raw_name or raw_desc):
        preloaded_text = f"name: {raw_name}\ndescription: {raw_desc}"
        frontmatter_tokens = estimate_text_tokens(preloaded_text)
    else:
        frontmatter_tokens = 0

    description_tokens = estimate_text_tokens(raw_desc) if (fm.present and raw_desc) else 0
    body_tokens = estimate_text_tokens(fm.body)
    file_tokens = estimate_text_tokens(normalized)

    allowed_tools = fm.lists.get("allowed-tools", ())
    if not allowed_tools and "allowed-tools" in fm.fields:
        scalar = fm.fields["allowed-tools"].strip()
        if scalar:
            allowed_tools = tuple(
                part.strip() for part in scalar.replace(",", " ").split() if part.strip()
            )

    metric = MarkdownSkillMetrics(
        path=disp,
        kind=kind,
        name=display_name,
        frontmatter_tokens=frontmatter_tokens,
        description_tokens=description_tokens,
        body_tokens=body_tokens,
        file_tokens=file_tokens,
        frontmatter_issues=fm.issues,
        exempt_body_bloat=False,
        allowed_tools=allowed_tools,
        raw_text=normalized,
    )
    return ParsedSource(
        path=disp,
        format_kind=format_kind,
        has_bom=has_bom,
        markdown_skills=(metric,),
    )
