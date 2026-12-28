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

# A user-name path segment. Spaces are allowed only when another path separator follows
# ("C:\Users\Jane Doe\x"), so free text like "C:\Users\bob is missing" keeps its tail.
_WIN_SEGMENT = r"(?:[^\\/\s\"'?#]+(?: [^\\/\s\"'?#]+)*(?=\\)|[^\\/\s\"'?#]+)"
_FWD_SEGMENT = r"(?:[^\\/\s\"'?#]+(?: [^\\/\s\"'?#]+)*(?=/)|[^\\/\s\"'?#]+)"
# `\\+` also matches the doubled backslashes of repr()/JSON-escaped paths, e.g. the
# "[Errno 13] Permission denied: 'C:\\\\Users\\\\bob\\\\x.json'" text of an OSError.
_WSL_UNC_HOME_RE = re.compile(
    r"(?i)\\\\+wsl(?:\$|\.localhost)\\+[^\\/\s\"'?#]+\\+home\\+" + _WIN_SEGMENT
)
_WSL_URI_HOME_RE = re.compile(
    r"(?i)(file://)/*wsl(?:\$|%24|\.localhost)/+[^\\/\s\"'?#]+/+home/+" + _FWD_SEGMENT
)
_WSL_FWD_HOME_RE = re.compile(
    r"(?i)//+wsl(?:\$|%24|\.localhost)/+[^\\/\s\"'?#]+/+home/+" + _FWD_SEGMENT
)
_UNC_ADMIN_SHARE_RE = re.compile(r"(?i)\\\\+[^\\/\s\"'?#]+\\+[A-Za-z]\$\\+Users\\+" + _WIN_SEGMENT)
_UNC_ADMIN_URI_RE = re.compile(
    r"(?i)(file://)/*[^\\/\s\"'?#]+/+[A-Za-z](?:\$|%24)/+Users/+" + _FWD_SEGMENT
)
_UNC_ADMIN_FWD_RE = re.compile(r"(?i)//+[^\\/\s\"'?#]+/+[A-Za-z](?:\$|%24)/+Users/+" + _FWD_SEGMENT)
_WIN_USER_PATH_RE = re.compile(r"(?i)[A-Za-z]:\\+Users\\+" + _WIN_SEGMENT)
_WIN_USER_FWD_RE = re.compile(r"(?i)[A-Za-z](?::|%3[Aa])/Users/" + _FWD_SEGMENT)
_POSIX_HOME_RE = re.compile(r"(?:/mnt/[A-Za-z])?/(?:home|Users)/" + _FWD_SEGMENT)

# C0/C1 controls (ANSI escapes start with ESC) and Unicode bidi controls ("Trojan Source")
# from input files must never reach a terminal or a JSON/SARIF viewer.
_UNSAFE_OUTPUT_RE = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069]"
)

_URL_CREDS_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)([^/\s:@\"']+:[^/\s@\"']+)@")
_QUERY_SIG_RE = re.compile(r"(?i)([?&](?:sig|signature|x-amz-signature)=)([^&\s\"'#]+)")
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
    """Replace absolute Windows/POSIX/WSL/URI user home prefixes with '~'."""
    if not path_text:
        return path_text
    out = _WSL_UNC_HOME_RE.sub("~", path_text)
    out = _WSL_URI_HOME_RE.sub(r"\1/~", out)
    out = _WSL_FWD_HOME_RE.sub("~", out)
    out = _UNC_ADMIN_SHARE_RE.sub("~", out)
    out = _UNC_ADMIN_URI_RE.sub(r"\1/~", out)
    out = _UNC_ADMIN_FWD_RE.sub("~", out)
    out = _WIN_USER_PATH_RE.sub("~", out)
    out = _WIN_USER_FWD_RE.sub("~", out)
    out = _POSIX_HOME_RE.sub("~", out)
    return out


# Invisible "smuggling" characters (Unicode Tags, variation selectors supplement,
# zero-width and filler characters) are dropped: an AI agent reading the report would
# still see a hidden instruction smuggled into a tool, resource or connector name.
_INVISIBLE_OUTPUT_RE = re.compile(
    "[\u00ad\u180e\u200b-\u200d\u2060-\u2064\u3164\ufeff\uffa0"
    "\U000e0000-\U000e007f\U000e0100-\U000e01ef]"
)


def strip_invisible_chars(text: str) -> str:
    """Remove invisible smuggling and zero-width characters."""
    return _INVISIBLE_OUTPUT_RE.sub("", text) if text else text


def sanitize_output(text: str) -> str:
    """Drop invisible characters; replace terminal and bidi controls (not tab/newline) with '?'."""
    return _UNSAFE_OUTPUT_RE.sub("?", strip_invisible_chars(text))


def redact_text(text: str) -> str:
    """Scrub user home paths and sensitive secret tokens from output messages."""
    if not text:
        return text
    # Invisible characters inside a value would dodge the patterns below.
    out = redact_path(strip_invisible_chars(text))
    out = _URL_CREDS_RE.sub(lambda m: f"{m.group(1)}{REDACTED}@", out)
    out = _QUERY_SIG_RE.sub(lambda m: f"{m.group(1)}{REDACTED}", out)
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
