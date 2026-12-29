"""Command-line interface for mcp-schema-budget."""

from __future__ import annotations

import argparse
import contextlib
import math
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from mcp_schema_budget import __version__
from mcp_schema_budget.engine import audit_files
from mcp_schema_budget.formatters import (
    render_json,
    render_rules_json,
    render_rules_table,
    render_sarif,
    render_table,
)
from mcp_schema_budget.models import BudgetThresholds, ExitCode, InputError
from mcp_schema_budget.redactor import redact_text, sanitize_output
from mcp_schema_budget.rules import RULES, RULES_BY_ID


def configure_utf8_streams() -> None:
    """Ensure stdout/stderr emit UTF-8 cleanly on Windows cp1252 consoles."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(OSError):
                reconfigure(encoding="utf-8", errors="replace")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp-schema-budget",
        description=(
            "Offline, read-only CLI auditing MCP tools/list, resources/list, server configs, "
            "and connector skills for token bloat, unbounded payloads, and budget thresholds."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"mcp-schema-budget {__version__}",
    )

    subparsers = parser.add_subparsers(dest="subcommand")

    # audit subcommand
    audit_p = subparsers.add_parser(
        "audit",
        help=("Audit one or more MCP JSON files and/or Markdown Agent Skill / llms.txt files."),
    )
    audit_p.add_argument(
        "files",
        nargs="*",
        metavar="FILE",
        help=(
            "Zero or more MCP tools/list, resources/list, JSON-RPC, catalog, config JSON, "
            "or Markdown skill/llms.txt files (at least one FILE or --skills-dir required)."
        ),
    )
    audit_p.add_argument(
        "--skills-dir",
        action="append",
        default=[],
        metavar="DIR",
        help=(
            "Opt-in directory to walk safely (no symlinks/junctions) for SKILL.md (depth <= 6) "
            "and top-level llms.txt (may be repeated)."
        ),
    )
    audit_p.add_argument(
        "--max-total-tokens",
        type=int,
        default=4000,
        metavar="N",
        help="Maximum combined estimated token budget across all tools/configs (default: 4000).",
    )
    audit_p.add_argument(
        "--max-tool-tokens",
        type=int,
        default=500,
        metavar="N",
        help="Maximum estimated tokens allowed for a single tool definition (default: 500).",
    )
    audit_p.add_argument(
        "--max-desc-chars",
        type=int,
        default=300,
        metavar="N",
        help="Maximum characters allowed in a tool or parameter description (default: 300).",
    )
    audit_p.add_argument(
        "--max-params",
        type=int,
        default=12,
        metavar="N",
        help="Maximum top-level parameters allowed per tool inputSchema (default: 12).",
    )
    audit_p.add_argument(
        "--max-depth",
        type=int,
        default=4,
        metavar="N",
        help="Maximum JSON Schema nesting depth allowed per tool (default: 4).",
    )
    audit_p.add_argument(
        "--context-window",
        type=int,
        default=128000,
        metavar="N",
        help="Target LLM context window in tokens for share calculation (default: 128000).",
    )
    audit_p.add_argument(
        "--max-context-pct",
        type=float,
        default=5.0,
        metavar="PCT",
        help="Warn via MTB006 when schemas exceed PCT%% of --context-window (default: 5.0).",
    )
    audit_p.add_argument(
        "--max-skills-per-connector",
        type=int,
        default=10,
        metavar="N",
        help="Warn via MTB007 when a connector or plugin injects more than N skills (default: 10).",
    )
    audit_p.add_argument(
        "--max-skill-tokens",
        type=int,
        default=1500,
        metavar="N",
        help=(
            "Warn via MTB007 when JSON connector/plugin skills exceed N tokens individually or "
            "combined (default: 1500; unrelated to --max-skill-body-tokens for Markdown skills)."
        ),
    )
    audit_p.add_argument(
        "--max-skill-desc-tokens",
        type=int,
        default=120,
        metavar="N",
        help=(
            "Warn via MTB010 when a Markdown skill frontmatter description exceeds N always-on "
            "tokens (default: 120)."
        ),
    )
    audit_p.add_argument(
        "--max-skill-body-tokens",
        type=int,
        default=1500,
        metavar="N",
        help=(
            "Warn via MTB010 when a Markdown skill/doc or llms.txt body exceeds N on-demand "
            "tokens (default: 1500; unrelated to --max-skill-tokens for JSON connector skills)."
        ),
    )
    audit_p.add_argument(
        "--max-resource-bytes",
        type=int,
        default=10_485_760,
        metavar="N",
        help=(
            "Warn via MTB009 when a resource payload (base64-adjusted for binary/media MIME "
            "types) exceeds N bytes (default: 10485760 = 10 MiB)."
        ),
    )
    audit_p.add_argument(
        "--format",
        choices=("table", "json", "sarif"),
        default="table",
        help="Output format (default: table).",
    )
    audit_p.add_argument(
        "--strict",
        action="store_true",
        help="Treat warning findings (MTB003-MTB010) as failures (exit code 1).",
    )
    audit_p.add_argument(
        "--top",
        type=int,
        default=None,
        metavar="N",
        help="Show only the top N heaviest tools in output (budget still evaluates all tools).",
    )
    audit_p.add_argument(
        "--disable",
        action="append",
        default=[],
        metavar="RULE_ID",
        help="Disable a specific rule ID such as MTB003 (may be repeated).",
    )

    # rules subcommand
    rules_p = subparsers.add_parser(
        "rules",
        help="List all built-in diagnostic rules (MTB001-MTB010).",
    )
    rules_p.add_argument(
        "--format",
        choices=("table", "json"),
        default="table",
        help="Output format (default: table).",
    )

    # version subcommand
    subparsers.add_parser("version", help="Print the installed mcp-schema-budget version.")

    return parser


def _validate_thresholds(args: argparse.Namespace) -> BudgetThresholds:
    positive_int_flags = (
        ("--max-total-tokens", args.max_total_tokens),
        ("--max-tool-tokens", args.max_tool_tokens),
        ("--max-desc-chars", args.max_desc_chars),
        ("--max-params", args.max_params),
        ("--max-depth", args.max_depth),
        ("--context-window", args.context_window),
        ("--max-skills-per-connector", args.max_skills_per_connector),
        ("--max-skill-tokens", args.max_skill_tokens),
        ("--max-skill-desc-tokens", args.max_skill_desc_tokens),
        ("--max-skill-body-tokens", args.max_skill_body_tokens),
        ("--max-resource-bytes", args.max_resource_bytes),
    )
    for flag, value in positive_int_flags:
        if value < 1:
            raise InputError(f"{flag} must be a positive integer (got {value}).")

    if args.top is not None and args.top < 1:
        raise InputError(f"--top must be a positive integer (got {args.top}).")

    if (
        not math.isfinite(args.max_context_pct)
        or args.max_context_pct <= 0.0
        or args.max_context_pct > 100.0
    ):
        raise InputError(
            f"--max-context-pct must be between 0 (exclusive) and 100 (got {args.max_context_pct})."
        )

    disabled_rules: set[str] = set()
    for raw_rule in args.disable:
        rid = raw_rule.strip().upper()
        if rid not in RULES_BY_ID:
            raise InputError(
                f"Unknown rule ID '{redact_text(rid)}'. "
                "Run 'mcp-schema-budget rules' for valid IDs."
            )
        disabled_rules.add(rid)

    return BudgetThresholds(
        max_total_tokens=args.max_total_tokens,
        max_tool_tokens=args.max_tool_tokens,
        max_desc_chars=args.max_desc_chars,
        max_params=args.max_params,
        max_depth=args.max_depth,
        context_window=args.context_window,
        max_context_pct=args.max_context_pct,
        strict=bool(args.strict),
        top=args.top,
        disabled_rules=frozenset(disabled_rules),
        max_skills_per_connector=args.max_skills_per_connector,
        max_skill_tokens=args.max_skill_tokens,
        max_resource_bytes=args.max_resource_bytes,
        max_skill_desc_tokens=args.max_skill_desc_tokens,
        max_skill_body_tokens=args.max_skill_body_tokens,
    )


def _run_audit(args: argparse.Namespace) -> int:
    if not args.files and not args.skills_dir:
        print(
            "ERROR: At least one FILE or --skills-dir DIR is required.",
            file=sys.stderr,
        )
        return int(ExitCode.OPERATIONAL_ERROR)
    try:
        thresholds = _validate_thresholds(args)
    except InputError as exc:
        # Flag names and integers only; the secret redactor would turn
        # "--max-total-tokens must ..." into "--max-total-tokens [REDACTED] be ...".
        print(f"ERROR: {exc}", file=sys.stderr)
        return int(ExitCode.OPERATIONAL_ERROR)
    try:
        paths = [Path(raw) for raw in args.files]
        skills_dirs = [Path(raw) for raw in args.skills_dir]
        report = audit_files(
            paths,
            skills_dirs=skills_dirs,
            thresholds=thresholds,
            tool_version=__version__,
        )
    except InputError as exc:
        print(sanitize_output(f"ERROR: {redact_text(str(exc))}"), file=sys.stderr)
        return int(ExitCode.OPERATIONAL_ERROR)

    if args.format == "json":
        print(sanitize_output(render_json(report)))
    elif args.format == "sarif":
        print(sanitize_output(render_sarif(report)))
    else:
        print(sanitize_output(render_table(report)))

    return int(report.exit_code)


def _discard_stdout() -> None:
    """Point stdout at os.devnull so the interpreter's final flush cannot fail again."""
    with contextlib.suppress(OSError, ValueError):
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning POSIX/Windows exit code."""
    try:
        code = _main(argv)
        sys.stdout.flush()
        return code
    except BrokenPipeError:
        # The reader closed the pipe early (`| head`, `Select-Object -First 1`): stop quietly
        # instead of a traceback with exit 1, which CI would read as findings.
        _discard_stdout()
        return int(ExitCode.OPERATIONAL_ERROR)


def _main(argv: Sequence[str] | None = None) -> int:
    configure_utf8_streams()
    parser = build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else int(ExitCode.OPERATIONAL_ERROR)

    if args.subcommand == "version":
        print(f"mcp-schema-budget {__version__}")
        return int(ExitCode.CLEAN)

    if args.subcommand == "rules":
        if args.format == "json":
            print(sanitize_output(render_rules_json(RULES)))
        else:
            print(sanitize_output(render_rules_table(RULES)))
        return int(ExitCode.CLEAN)

    if args.subcommand == "audit":
        return _run_audit(args)

    parser.print_help()
    return int(ExitCode.CLEAN)


if __name__ == "__main__":
    raise SystemExit(main())
