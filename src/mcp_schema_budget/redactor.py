"""Privacy path redaction and secret scrubbing utilities."""

from __future__ import annotations

import re

REDACTED = "[REDACTED]"

_SENSITIVE_KEY_WORDS = (
    "KEY",
    "TOKEN",
    "SECRET",
    "PASS",
    "AUTH",
    "CREDENTIAL",
    "BEARER",
    "PRIVATE",
    "DSN",
    "WEBHOOK",
    "COOKIE",
)

_SENSITIVE_KEY_PATTERN = "|".join(_SENSITIVE_KEY_WORDS)
_SENSITIVE_KEY_RE = re.compile(rf"(?i)(?:{_SENSITIVE_KEY_PATTERN})")

_WIN_USER_PATH_RE = re.compile(r"(?i)[A-Za-z]:\\Users\\[^\\/\s\"']+")
_WIN_USER_FWD_RE = re.compile(r"(?i)[A-Za-z]:/Users/[^\\/\s\"']+")
_POSIX_HOME_RE = re.compile(r"/(?:home|Users)/[^/\s\"']+")

_URL_CREDS_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)([^/\s:@\"']+:[^/\s@\"']+)@")
_AUTH_SCHEME_RE = re.compile(r"(?i)\b(Bearer|Basic|Token)\s+(\[REDACTED\]|[^\s\"',;\]}]+)")
_JSON_SECRET_KV_RE = re.compile(
    rf"""(?i)("([^"]*(?:{_SENSITIVE_KEY_PATTERN})[^"]*)"\s*:\s*")([^"]*)(")"""
)
_SECRET_KV_RE = re.compile(
    rf"(?i)(--?[A-Z0-9_.-]*(?:{_SENSITIVE_KEY_PATTERN})[A-Z0-9_.-]*"
    rf"|\b[A-Z0-9_.-]*(?:{_SENSITIVE_KEY_PATTERN})[A-Z0-9_.-]*)"
    r"""\s*([:=])\s*(\[REDACTED\]|"[^"]*"|'[^']*'|[^\s,;&"'\]]+)"""
)
_CLI_SECRET_FLAG_RE = re.compile(
    rf"(?i)(--?[A-Za-z0-9_-]*(?:{_SENSITIVE_KEY_PATTERN})[A-Za-z0-9_-]*)"
    r"""\s+(\[REDACTED\]|[^\s"';,]+)"""
)
_PROVIDER_TOKEN_RE = re.compile(
    r"\b(?:hf_[A-Za-z0-9]{12,}|gh[pousr]_[A-Za-z0-9]{12,}|github_pat_[A-Za-z0-9_]{12,}|"
    r"sk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{20,}|"
    r"xox[baprs]-[0-9A-Za-z-]{10,}|npm_[A-Za-z0-9]{20,}|pypi-AgEI[A-Za-z0-9_-]{20,})\b"
)


def is_sensitive_key(key: str) -> bool:
    """Return True if a config or parameter key name indicates a secret."""
    return bool(_SENSITIVE_KEY_RE.search(key))


def redact_path(path_text: str) -> str:
    """Replace absolute Windows/POSIX user home prefixes with '~'."""
    if not path_text:
        return path_text
    out = _WIN_USER_PATH_RE.sub("~", path_text)
    out = _WIN_USER_FWD_RE.sub("~", out)
    out = _POSIX_HOME_RE.sub("~", out)
    return out


def redact_text(text: str) -> str:
    """Scrub user home paths and sensitive secret tokens from output messages."""
    if not text:
        return text
    out = redact_path(text)
    out = _URL_CREDS_RE.sub(lambda m: f"{m.group(1)}{REDACTED}@", out)
    out = _AUTH_SCHEME_RE.sub(lambda m: f"{m.group(1)} {REDACTED}", out)
    out = _JSON_SECRET_KV_RE.sub(lambda m: f"{m.group(1)}{REDACTED}{m.group(4)}", out)
    out = _SECRET_KV_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", out)
    out = _CLI_SECRET_FLAG_RE.sub(lambda m: f"{m.group(1)} {REDACTED}", out)
    out = _PROVIDER_TOKEN_RE.sub(REDACTED, out)
    return out


def redact_args(args: list[str]) -> list[str]:
    """Redact secret flags, key=value pairs, and user paths in CLI argument lists."""
    sanitized: list[str] = []
    redact_next = False
    for raw in args:
        if redact_next:
            sanitized.append(REDACTED)
            redact_next = False
            continue
        cleaned = redact_text(raw)
        if (
            cleaned.startswith("-")
            and "=" not in cleaned
            and ":" not in cleaned
            and is_sensitive_key(cleaned)
        ):
            redact_next = True
        sanitized.append(cleaned)
    return sanitized
