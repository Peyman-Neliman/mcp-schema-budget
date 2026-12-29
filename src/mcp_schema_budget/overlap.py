"""Deterministic Skill-vs-MCP overlap matcher for MTB010.

Matches only explicit identifiers (never prose words):
  1. ``mcp__<server>__<tool>`` references whose server is mounted;
  2. ``allowed-tools`` entries equal to a qualified name or a mounted tool name;
  3. backticked spans equal to a distinctive mounted tool name;
  4. skill ``name`` equal to a mounted server name after normalisation.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

_QUALIFIED_RE = re.compile(r"\bmcp__([A-Za-z0-9-]+(?:_[A-Za-z0-9-]+)*?)__([A-Za-z0-9_.-]+)")
_BACKTICK_RE = re.compile(r"`([^`\n]{1,128})`")
_CAMEL_RE = re.compile(r"[a-z][A-Z]")
_NORM_RE = re.compile(r"[^a-z0-9]+")
_NAME_SUFFIXES = ("mcpserver", "server", "mcp", "skill", "tools", "tool")
MAX_MATCHES = 5


def normalize_name(name: str) -> str:
    """Normalize a skill or MCP server name by stripping punctuation and common suffixes."""
    norm = _NORM_RE.sub("", name.lower())
    for suffix in _NAME_SUFFIXES:
        if norm.endswith(suffix) and len(norm) > len(suffix):
            norm = norm[: -len(suffix)]
            break
    return norm


def is_distinctive_tool_name(name: str) -> bool:
    """True when ``name`` is specific enough to match inside backticks without prose noise."""
    return any(c in name for c in "_-.") or bool(_CAMEL_RE.search(name)) or len(name) >= 12


def find_overlaps(
    *,
    skill_name: str,
    text: str,
    allowed_tools: Iterable[str],
    tool_names: Iterable[str],
    server_names: Iterable[str],
) -> list[str]:
    """Return up to ``MAX_MATCHES`` explicit Skill-vs-MCP overlap evidence labels."""
    servers = {normalize_name(s): s for s in server_names if s}
    all_tools = {t for t in tool_names if t}
    distinctive_tools = {t for t in all_tools if is_distinctive_tool_name(t)}
    hits: list[str] = []

    def add(evidence: str) -> None:
        if evidence not in hits and len(hits) < MAX_MATCHES:
            hits.append(evidence)

    for m in _QUALIFIED_RE.finditer(text):
        if normalize_name(m.group(1)) in servers:
            add(f"qualified:mcp__{m.group(1)}__{m.group(2)}")
    for entry in allowed_tools:
        for m in _QUALIFIED_RE.finditer(entry):
            if normalize_name(m.group(1)) in servers:
                add(f"allowed-tools:mcp__{m.group(1)}__{m.group(2)}")
        if entry in all_tools:
            add(f"allowed-tools:{entry}")
    for m in _BACKTICK_RE.finditer(text):
        span = m.group(1).strip()
        if span in distinctive_tools:
            add(f"tool-ref:{span}")
    norm_skill = normalize_name(skill_name)
    if norm_skill and norm_skill in servers:
        add(f"server-name:{servers[norm_skill]}")
    return hits
