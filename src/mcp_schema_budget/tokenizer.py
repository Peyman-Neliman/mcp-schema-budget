"""Deterministic offline BPE-style token estimator for MCP JSON tool schemas.

Uses stdlib-only regex pre-tokenization tuned for compact JSON structure,
identifiers, numbers, punctuation, and UTF-8 multi-byte text—requiring zero
external tokenizer downloads or network calls.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any

ESTIMATOR_ID = "deterministic-bpe-heuristic-v1"

# Ordered pre-tokenizer matching compact JSON structural bigrams/trigrams,
# camelCase/snake_case word pieces, 1-3 digit numbers, punctuation, and non-ASCII text.
_TOKEN_RE = re.compile(
    r'":{"|":"|","|":\["|"\],"|"}|{"|\["|"\]|":|,"|},|],|}}|]]'
    r"|[ _-]?[A-Z]?[a-z]+"
    r"|[ _-]?[A-Z]+(?![a-z])"
    r"|[0-9]+"
    r"|\s+"
    r"|[^\x00-\x7f]+"
    r"|."
)


@dataclass(frozen=True)
class TokenEstimate:
    """Deterministic offline token, byte, and character counts."""

    tokens: int
    json_bytes: int
    char_count: int


def estimate_text_tokens(text: str) -> int:
    """Estimate BPE-style token count for a string deterministically offline."""
    if not text:
        return 0

    total = 0
    for match in _TOKEN_RE.finditer(text):
        piece = match.group(0)
        first = piece[0]

        if not piece.isascii():
            total += max(1, math.ceil(len(piece.encode("utf-8")) / 1.5))
        elif first.isdigit():
            total += max(1, math.ceil(len(piece) / 3))
        elif piece.isspace():
            total += max(1, math.ceil(len(piece) / 4))
        elif len(piece) <= 9 or (first in '{}"[],:' and not piece[-1].isalnum()):
            total += 1
        else:
            total += math.ceil(len(piece) / 5)

    return total


def estimate_json_tokens(obj: Any) -> TokenEstimate:
    """Serialize any JSON-compatible object to compact JSON and estimate tokens."""
    compact = json.dumps(obj, separators=(",", ":"), ensure_ascii=False)
    return TokenEstimate(
        tokens=estimate_text_tokens(compact),
        json_bytes=len(compact.encode("utf-8")),
        char_count=len(compact),
    )
