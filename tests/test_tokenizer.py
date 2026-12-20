"""Unit tests for the deterministic offline BPE-style token estimator."""

from __future__ import annotations

from mcp_schema_budget.tokenizer import ESTIMATOR_ID, estimate_json_tokens, estimate_text_tokens


def test_estimate_text_tokens_empty_and_basic_words() -> None:
    assert ESTIMATOR_ID == "deterministic-bpe-heuristic-v1"
    assert estimate_text_tokens("") == 0
    assert estimate_text_tokens("hello") == 1
    assert estimate_text_tokens("read_file") == 2
    assert estimate_text_tokens("queryUserRecords") == 3
    assert estimate_text_tokens("queryEnterpriseRecords") == 4
    assert estimate_text_tokens("supercalifragilistic") >= 4


def test_estimate_text_tokens_numbers_whitespace_and_unicode() -> None:
    assert estimate_text_tokens("123") == 1
    assert estimate_text_tokens("123456") == 2
    assert estimate_text_tokens("        ") == 2
    # Multi-byte UTF-8 (CJK & emoji) accounts for higher UTF-8 byte cost
    cjk_tokens = estimate_text_tokens("ツール予算")
    assert cjk_tokens >= 5
    # Non-JSON standalone punctuation
    assert estimate_text_tokens("!@#") == 3


def test_estimate_json_tokens_is_deterministic_and_exact() -> None:
    payload = {
        "name": "read_file",
        "description": "Read a workspace file.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Relative path."}},
            "required": ["path"],
        },
    }
    first = estimate_json_tokens(payload)
    second = estimate_json_tokens(payload)
    assert first == second
    assert first.tokens > 20
    assert first.json_bytes == first.char_count  # pure ASCII payload
    assert 3.0 <= (first.char_count / first.tokens) <= 5.5
