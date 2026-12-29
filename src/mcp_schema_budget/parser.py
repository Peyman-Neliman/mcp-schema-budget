"""Read-only, UTF-8 BOM-safe parsers for MCP tools/list, resources/list, configs, and skills."""

from __future__ import annotations

import json
import ntpath
import posixpath
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from mcp_schema_budget._paths import is_network_path, safe_resolve
from mcp_schema_budget.markdown import is_markdown_input, parse_markdown_file
from mcp_schema_budget.models import (
    BudgetThresholds,
    InputError,
    ParsedSource,
    ResourceMetrics,
    ServerConfigOverhead,
    SkillGroupMetrics,
    ToolMetrics,
)
from mcp_schema_budget.redactor import redact_args, redact_path, redact_text, sanitize_output
from mcp_schema_budget.tokenizer import estimate_json_tokens

MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MiB read safety bound
_MAX_SCHEMA_WALK_DEPTH = 64


@dataclass
class _SchemaStats:
    param_count: int = 0
    max_depth: int = 0
    max_param_desc_chars: int = 0
    verbose_param_count: int = 0
    has_object_schema: bool = False
    param_names: tuple[str, ...] = ()
    required_param_names: tuple[str, ...] = ()
    bound_hint_names: tuple[str, ...] = ()
    schema_unresolved: bool = False


_COMBINATOR_KEYS = ("allOf", "anyOf", "oneOf")
_MAX_SCOPE_NODES = 32


def _display_path(path: Path) -> str:
    """Return a clean, redacted forward-slash path for deterministic output."""
    return redact_text(redact_path(str(path))).replace("\\", "/")


def _clean_resource_text(text: str) -> str:
    """Redact secrets/home paths and strip terminal/bidi controls and line breaks."""
    cleaned = text.strip()
    if "%" in cleaned:
        decoded = unquote(cleaned)
        if redact_text(decoded) != decoded:
            # A home path or secret hides behind percent-encoding: show the decoded, redacted form.
            cleaned = decoded
    return sanitize_output(redact_text(cleaned)).replace("\n", "?").replace("\t", " ")


def _safe_basename(command: str) -> str:
    """Extract only the executable basename without leaking directory paths."""
    cleaned = command.strip()
    if not cleaned:
        return ""
    if "\\" in cleaned or (len(cleaned) >= 2 and cleaned[1] == ":"):
        return redact_text(ntpath.basename(cleaned))
    return redact_text(posixpath.basename(cleaned))


def _walk_schema(
    node: Any,
    *,
    depth: int,
    max_desc_chars: int,
    stats: _SchemaStats,
    guard: int = 0,
) -> None:
    if guard > _MAX_SCHEMA_WALK_DEPTH or not isinstance(node, dict):
        return

    if depth > stats.max_depth:
        stats.max_depth = depth

    props = node.get("properties")
    if isinstance(props, dict):
        for prop_schema in props.values():
            if isinstance(prop_schema, dict):
                desc = prop_schema.get("description")
                if isinstance(desc, str):
                    dlen = len(desc.strip())
                    if dlen > stats.max_param_desc_chars:
                        stats.max_param_desc_chars = dlen
                    if dlen > max_desc_chars:
                        stats.verbose_param_count += 1
                _walk_schema(
                    prop_schema,
                    depth=depth + 1,
                    max_desc_chars=max_desc_chars,
                    stats=stats,
                    guard=guard + 1,
                )

    items = node.get("items")
    if isinstance(items, dict):
        next_depth = depth + 1 if "items" in items else depth
        _walk_schema(
            items,
            depth=next_depth,
            max_desc_chars=max_desc_chars,
            stats=stats,
            guard=guard + 1,
        )

    add_props = node.get("additionalProperties")
    if isinstance(add_props, dict):
        _walk_schema(
            add_props,
            depth=depth + 1,
            max_desc_chars=max_desc_chars,
            stats=stats,
            guard=guard + 1,
        )

    for combinator in ("anyOf", "oneOf", "allOf"):
        branches = node.get(combinator)
        if isinstance(branches, list):
            for branch in branches:
                if isinstance(branch, dict):
                    _walk_schema(
                        branch,
                        depth=depth,
                        max_desc_chars=max_desc_chars,
                        stats=stats,
                        guard=guard + 1,
                    )


def _resolve_local_ref(root: dict[str, Any], ref: Any) -> dict[str, Any] | None:
    """Resolve a same-document `#/$defs/...` or `#/definitions/...` JSON Schema pointer."""
    if not isinstance(ref, str) or not ref.startswith(("#/$defs/", "#/definitions/")):
        return None
    node: Any = root
    for part in ref[2:].split("/"):
        if not isinstance(node, dict):
            return None
        node = node.get(part.replace("~1", "/").replace("~0", "~"))
    return node if isinstance(node, dict) else None


def _bounding_scope(schema: dict[str, Any]) -> tuple[tuple[str, ...], bool]:
    """Names that can bound a result set, and whether part of the schema stays unseen.

    Covers top-level properties, one nested object level (`options.limit`), local `$ref`s
    and allOf/anyOf/oneOf branches. An unresolvable `$ref` leaves the scope unknown.
    """
    names: list[str] = []
    unresolved = False
    nodes: list[dict[str, Any]] = [schema]
    idx = 0
    while idx < len(nodes) and idx < _MAX_SCOPE_NODES:
        node = nodes[idx]
        idx += 1
        if "$ref" in node:
            target = _resolve_local_ref(schema, node["$ref"])
            if target is None:
                unresolved = True
            elif all(target is not seen for seen in nodes):
                nodes.append(target)
        for key in _COMBINATOR_KEYS:
            branches = node.get(key)
            if isinstance(branches, list):
                nodes.extend(b for b in branches if isinstance(b, dict))
        props = node.get("properties")
        if not isinstance(props, dict):
            continue
        for raw_name, prop in props.items():
            names.append(redact_text(str(raw_name)))
            if not isinstance(prop, dict):
                continue
            nested = _resolve_local_ref(schema, prop["$ref"]) if "$ref" in prop else prop
            nested_props = nested.get("properties") if nested else None
            if isinstance(nested_props, dict):
                names.extend(redact_text(str(key)) for key in nested_props)
    return tuple(names), unresolved


def analyze_input_schema(schema: Any, *, max_desc_chars: int) -> _SchemaStats:
    """Measure top-level parameter count, nesting depth, and parameter descriptions."""
    stats = _SchemaStats()
    if not isinstance(schema, dict):
        return stats
    schema_type = schema.get("type")
    props = schema.get("properties")
    if isinstance(props, dict):
        stats.param_count = len(props)
        stats.has_object_schema = True
        stats.param_names = tuple(redact_text(str(k)) for k in props)
    elif (
        schema_type == "object"
        or (isinstance(schema_type, list) and "object" in schema_type)
        or (schema_type is None and not schema)
    ):
        stats.has_object_schema = True

    stats.bound_hint_names, stats.schema_unresolved = _bounding_scope(schema)

    raw_required = schema.get("required")
    if isinstance(raw_required, list):
        stats.required_param_names = tuple(
            redact_text(str(item)) for item in raw_required if isinstance(item, str)
        )
    _walk_schema(schema, depth=0, max_desc_chars=max_desc_chars, stats=stats)
    return stats


def _parse_tool_item(
    raw_tool: Any,
    *,
    server_name: str,
    source_path: str,
    index: int,
    thresholds: BudgetThresholds,
) -> ToolMetrics:
    if not isinstance(raw_tool, dict):
        raise InputError(f"Invalid tool entry #{index + 1} in {source_path}: expected JSON object.")

    raw_name = raw_tool.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise InputError(
            f"Invalid tool entry #{index + 1} in {source_path}: missing non-empty string 'name'."
        )

    clean_name = redact_text(raw_name.strip())
    clean_server = redact_text(server_name.strip() or "default")

    raw_desc = raw_tool.get("description")
    desc_text = raw_desc.strip() if isinstance(raw_desc, str) else ""
    has_description = bool(desc_text)
    description_chars = len(desc_text)

    schema = raw_tool.get("inputSchema")
    if schema is None and "input_schema" in raw_tool:
        schema = raw_tool.get("input_schema")
    schema_stats = analyze_input_schema(schema, max_desc_chars=thresholds.max_desc_chars)

    estimate = estimate_json_tokens(raw_tool)
    return ToolMetrics(
        name=clean_name,
        server=clean_server,
        source_path=source_path,
        tokens=estimate.tokens,
        json_bytes=estimate.json_bytes,
        char_count=estimate.char_count,
        param_count=schema_stats.param_count,
        schema_depth=schema_stats.max_depth,
        description_chars=description_chars,
        max_param_desc_chars=schema_stats.max_param_desc_chars,
        verbose_param_count=schema_stats.verbose_param_count,
        has_description=has_description,
        has_object_schema=schema_stats.has_object_schema,
        param_names=schema_stats.param_names,
        required_param_names=schema_stats.required_param_names,
        bound_hint_names=schema_stats.bound_hint_names,
        schema_unresolved=schema_stats.schema_unresolved,
    )


def _parse_tools_array(
    raw_tools: Any,
    *,
    server_name: str,
    source_path: str,
    thresholds: BudgetThresholds,
) -> list[ToolMetrics]:
    if not isinstance(raw_tools, list):
        raise InputError(f"Invalid 'tools' field in {source_path}: expected JSON array.")
    return [
        _parse_tool_item(
            item,
            server_name=server_name,
            source_path=source_path,
            index=idx,
            thresholds=thresholds,
        )
        for idx, item in enumerate(raw_tools)
    ]


def _parse_resource_item(
    raw_resource: Any,
    *,
    server_name: str,
    source_path: str,
    index: int,
    is_template: bool,
) -> ResourceMetrics:
    kind_label = "resourceTemplate" if is_template else "resource"
    if not isinstance(raw_resource, dict):
        raise InputError(
            f"Invalid {kind_label} entry #{index + 1} in {source_path}: expected JSON object."
        )

    if is_template:
        raw_uri = (
            raw_resource.get("uriTemplate")
            or raw_resource.get("uri_template")
            or raw_resource.get("uri")
        )
        uri_field = "uriTemplate"
    else:
        raw_uri = raw_resource.get("uri")
        uri_field = "uri"

    if not isinstance(raw_uri, str) or not raw_uri.strip():
        raise InputError(
            f"Invalid {kind_label} entry #{index + 1} in {source_path}: "
            f"missing non-empty string '{uri_field}'."
        )

    clean_uri = _clean_resource_text(raw_uri)
    raw_name = raw_resource.get("name")
    clean_name = (
        _clean_resource_text(raw_name)
        if isinstance(raw_name, str) and raw_name.strip()
        else clean_uri
    )
    clean_server = _clean_resource_text(server_name or "default") or "default"

    raw_mime = raw_resource.get("mimeType")
    if raw_mime is None and "mime_type" in raw_resource:
        raw_mime = raw_resource.get("mime_type")
    clean_mime = (
        _clean_resource_text(raw_mime) if isinstance(raw_mime, str) and raw_mime.strip() else None
    )

    raw_size = raw_resource.get("size")
    declared_size_bytes = (
        raw_size
        if isinstance(raw_size, int) and not isinstance(raw_size, bool) and raw_size >= 0
        else None
    )

    estimate = estimate_json_tokens(raw_resource)
    return ResourceMetrics(
        name=clean_name,
        uri=clean_uri,
        server=clean_server,
        source_path=source_path,
        mime_type=clean_mime,
        declared_size_bytes=declared_size_bytes,
        is_template=is_template,
        tokens=estimate.tokens,
        json_bytes=estimate.json_bytes,
        char_count=estimate.char_count,
    )


def _parse_resources_array(
    raw_resources: Any,
    *,
    server_name: str,
    source_path: str,
    is_template: bool,
) -> list[ResourceMetrics]:
    field_name = "resourceTemplates" if is_template else "resources"
    if not isinstance(raw_resources, list):
        raise InputError(f"Invalid '{field_name}' field in {source_path}: expected JSON array.")
    return [
        _parse_resource_item(
            item,
            server_name=server_name,
            source_path=source_path,
            index=idx,
            is_template=is_template,
        )
        for idx, item in enumerate(raw_resources)
    ]


def _parse_resources_array_leniently(
    raw_resources: Any,
    *,
    server_name: str,
    source_path: str,
    is_template: bool,
    lenient: bool,
) -> list[ResourceMetrics] | None:
    """Parse a resources array; skip unrelated/malformed shapes when `lenient` is set."""
    try:
        return _parse_resources_array(
            raw_resources,
            server_name=server_name,
            source_path=source_path,
            is_template=is_template,
        )
    except InputError:
        if lenient:
            return None
        raise


def _is_entry_disabled(cfg: dict[str, Any]) -> bool:
    if bool(cfg.get("disabled", False)):
        return True
    return cfg.get("enabled") is False


def _parse_skill_group(
    raw_skills: Any,
    *,
    connector_name: str,
    source_path: str,
    disabled: bool = False,
) -> SkillGroupMetrics:
    clean_connector = redact_text(connector_name.strip() or "unnamed")
    normalized: list[Any] = []

    if isinstance(raw_skills, list):
        for idx, item in enumerate(raw_skills):
            if isinstance(item, str):
                normalized.append(redact_text(item))
            elif isinstance(item, dict):
                normalized.append(item)
            else:
                raise InputError(
                    f"Invalid skill entry #{idx + 1} for '{clean_connector}' in {source_path}: "
                    "expected JSON object or string."
                )
    elif isinstance(raw_skills, dict):
        for raw_key, skill_val in raw_skills.items():
            clean_key = redact_text(str(raw_key).strip() or "unnamed")
            if isinstance(skill_val, str):
                normalized.append({"name": clean_key, "description": redact_text(skill_val)})
            elif isinstance(skill_val, dict):
                entry = dict(skill_val)
                entry.setdefault("name", clean_key)
                normalized.append(entry)
            else:
                raise InputError(
                    f"Invalid skill entry '{clean_key}' for '{clean_connector}' "
                    f"in {source_path}: expected JSON object or string."
                )
    else:
        raise InputError(
            f"Invalid 'skills' field for '{clean_connector}' in {source_path}: "
            "expected JSON array or object."
        )

    total_tokens = 0
    total_bytes = 0
    total_chars = 0
    for entry in normalized:
        est = estimate_json_tokens(entry)
        total_tokens += est.tokens
        total_bytes += est.json_bytes
        total_chars += est.char_count

    return SkillGroupMetrics(
        connector=clean_connector,
        source_path=source_path,
        skill_count=len(normalized),
        tokens=0 if disabled else total_tokens,
        json_bytes=total_bytes,
        char_count=total_chars,
        disabled=disabled,
        status="DISABLED" if disabled else "OK",
    )


def _parse_skill_group_leniently(
    raw_skills: Any,
    *,
    connector_name: str,
    source_path: str,
    disabled: bool,
    lenient: bool,
) -> SkillGroupMetrics | None:
    """Parse a skills payload; skip it (instead of aborting) when `lenient` is set."""
    try:
        return _parse_skill_group(
            raw_skills,
            connector_name=connector_name,
            source_path=source_path,
            disabled=disabled,
        )
    except InputError:
        if lenient:
            return None
        raise


def _parse_connector_map(
    raw_map: Any,
    *,
    field_name: str,
    source_path: str,
) -> list[SkillGroupMetrics]:
    if not isinstance(raw_map, dict):
        raise InputError(f"Invalid '{field_name}' field in {source_path}: expected JSON object.")

    singular = field_name[:-1] if field_name.endswith("s") else field_name
    groups: list[SkillGroupMetrics] = []
    for raw_name, raw_payload in raw_map.items():
        clean_name = redact_text(str(raw_name).strip() or "unnamed")
        if isinstance(raw_payload, list):
            groups.append(
                _parse_skill_group(
                    raw_payload,
                    connector_name=clean_name,
                    source_path=source_path,
                )
            )
        elif isinstance(raw_payload, dict):
            disabled = _is_entry_disabled(raw_payload)
            raw_skills = raw_payload.get("skills", [])
            groups.append(
                _parse_skill_group(
                    raw_skills,
                    connector_name=clean_name,
                    source_path=source_path,
                    disabled=disabled,
                )
            )
        else:
            raise InputError(
                f"Invalid {singular} entry '{clean_name}' in {source_path}: "
                "expected JSON object or array."
            )
    return groups


def _parse_server_config_entry(
    raw_name: str,
    raw_cfg: Any,
    *,
    source_path: str,
) -> ServerConfigOverhead:
    if not isinstance(raw_cfg, dict):
        raise InputError(
            f"Invalid server entry '{redact_text(raw_name)}' in {source_path}: expected object."
        )

    clean_server = redact_text(raw_name.strip() or "unnamed")
    disabled = _is_entry_disabled(raw_cfg)

    command = raw_cfg.get("command")
    url = raw_cfg.get("url")
    raw_transport = raw_cfg.get("transport") or raw_cfg.get("type")
    if isinstance(raw_transport, str) and raw_transport.strip():
        transport = redact_text(raw_transport.strip().lower())
    elif isinstance(command, str) and command.strip():
        transport = "stdio"
    elif isinstance(url, str) and url.strip():
        transport = "sse" if "/sse" in url.lower() else "http"
    else:
        transport = "unknown"

    raw_args = raw_cfg.get("args")
    args_list = [str(a) for a in raw_args] if isinstance(raw_args, list) else []
    sanitized_args = redact_args(args_list)

    raw_env = raw_cfg.get("env")
    env_keys = sorted(redact_text(str(k)) for k in raw_env) if isinstance(raw_env, dict) else []

    raw_headers = raw_cfg.get("headers")
    header_keys = (
        sorted(redact_text(str(k)) for k in raw_headers) if isinstance(raw_headers, dict) else []
    )

    sanitized_descriptor: dict[str, Any] = {
        "mcpServer": clean_server,
        "transport": transport,
    }
    if isinstance(command, str) and command.strip():
        sanitized_descriptor["command"] = _safe_basename(command)
    if sanitized_args:
        sanitized_descriptor["args"] = sanitized_args
    if env_keys:
        sanitized_descriptor["envKeys"] = env_keys
    if header_keys:
        sanitized_descriptor["headerKeys"] = header_keys
    if disabled:
        sanitized_descriptor["disabled"] = True

    est = estimate_json_tokens(sanitized_descriptor)
    return ServerConfigOverhead(
        server=clean_server,
        source_path=source_path,
        transport=transport,
        disabled=disabled,
        env_key_count=len(env_keys),
        arg_count=len(sanitized_args),
        tokens=0 if disabled else est.tokens,
        json_bytes=est.json_bytes,
        char_count=est.char_count,
    )


def parse_mcp_file(path: Path, thresholds: BudgetThresholds | None = None) -> ParsedSource:
    """Read and parse a single MCP JSON or Markdown Agent Skill/llms.txt file (read-only)."""
    if is_markdown_input(path):
        return parse_markdown_file(path)
    try:
        return _parse_mcp_file(path, thresholds)
    except RecursionError:
        # json.loads/json.dumps recurse per nesting level: ~1,000 levels on Python 3.10/3.11,
        # far more on 3.12+. Report a clean input error (exit 2) instead of a traceback (exit 1).
        raise InputError(
            f"JSON nesting in {_display_path(path)} is too deep to analyze safely."
        ) from None


def _parse_mcp_file(path: Path, thresholds: BudgetThresholds | None) -> ParsedSource:
    active_thresholds = thresholds or BudgetThresholds()
    disp = _display_path(path)

    read_target = path
    if is_network_path(str(path)):
        if not path.exists():
            raise InputError(f"Input file not found: {disp}")
        if not path.is_file():
            raise InputError(f"Input path is not a regular file: {disp}")
    else:
        res = safe_resolve(str(path))
        if res.stopped == "network-target":
            raise InputError(f"Refusing to follow link to network target: {disp}")
        if res.stopped == "missing":
            raise InputError(f"Input file not found: {disp}")
        if res.stopped or res.path is None:
            raise InputError(f"Cannot resolve input file '{disp}': {res.stopped or 'error'}")
        read_target = Path(res.path)
        if not read_target.is_file():
            raise InputError(f"Input path is not a regular file: {disp}")

    try:
        size = read_target.stat().st_size
    except OSError as exc:
        raise InputError(f"Unable to stat {disp}: {redact_text(str(exc))}") from exc

    if size > MAX_FILE_BYTES:
        max_mib = MAX_FILE_BYTES // (1024 * 1024)
        raise InputError(f"Input file {disp} exceeds maximum allowed size ({max_mib} MiB).")

    try:
        with read_target.open("rb") as fh:
            raw_bytes = fh.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        raise InputError(f"Unable to read {disp}: {redact_text(str(exc))}") from exc

    if len(raw_bytes) > MAX_FILE_BYTES:
        max_mib = MAX_FILE_BYTES // (1024 * 1024)
        raise InputError(f"Input file {disp} exceeds maximum allowed size ({max_mib} MiB).")

    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise InputError(
            f"Invalid UTF-8 encoding in {disp}: detected UTF-16 BOM. "
            "Re-save or re-export the file as UTF-8 (for example, in PowerShell use "
            "`Set-Content -Encoding utf8`)."
        )

    has_bom = raw_bytes.startswith(b"\xef\xbb\xbf")
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputError(f"Invalid UTF-8 encoding in {disp}: {redact_text(exc.reason)}") from exc

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise InputError(
            f"Malformed JSON in {disp} at line {exc.lineno}, column {exc.colno}: "
            f"{redact_text(exc.msg)}"
        ) from exc
    except ValueError as exc:  # e.g. an integer beyond sys.get_int_max_str_digits()
        raise InputError(
            f"Malformed JSON in {disp}: value out of range (number too long to convert)."
        ) from exc

    default_server = redact_text(path.stem or "default")
    tools: list[ToolMetrics] = []
    server_configs: list[ServerConfigOverhead] = []
    server_names: list[str] = []
    skill_groups: list[SkillGroupMetrics] = []
    resources: list[ResourceMetrics] = []
    kinds_found: list[str] = []

    if isinstance(data, list):
        kinds_found.append("tools_list")
        tools.extend(
            _parse_tools_array(
                data,
                server_name=default_server,
                source_path=disp,
                thresholds=active_thresholds,
            )
        )
        server_names.append(default_server)
    elif isinstance(data, dict):
        top_server = data.get("server") or data.get("serverName")
        resolved_server = (
            redact_text(top_server.strip())
            if isinstance(top_server, str) and top_server.strip()
            else default_server
        )

        # 1. JSON-RPC 2.0 envelope: {"jsonrpc": "2.0", "result": {"tools"|"resources"|...}}
        if "jsonrpc" in data:
            if "error" in data and "result" not in data:
                err_obj = data.get("error")
                err_msg = (
                    redact_text(str(err_obj.get("message", "unknown error")))
                    if isinstance(err_obj, dict)
                    else "JSON-RPC error response"
                )
                raise InputError(f"JSON-RPC error envelope in {disp}: {err_msg}")
            result = data.get("result")
            if not isinstance(result, dict) or not any(
                key in result for key in ("tools", "resources", "resourceTemplates")
            ):
                raise InputError(
                    f"JSON-RPC envelope in {disp} is missing a 'result.tools', "
                    "'result.resources', or 'result.resourceTemplates' array."
                )
            if "tools" in result:
                kinds_found.append("jsonrpc_tools_list")
                tools.extend(
                    _parse_tools_array(
                        result["tools"],
                        server_name=resolved_server,
                        source_path=disp,
                        thresholds=active_thresholds,
                    )
                )
            if "resources" in result:
                kinds_found.append("jsonrpc_resources_list")
                resources.extend(
                    _parse_resources_array(
                        result["resources"],
                        server_name=resolved_server,
                        source_path=disp,
                        is_template=False,
                    )
                )
            if "resourceTemplates" in result:
                kinds_found.append("jsonrpc_resource_templates_list")
                resources.extend(
                    _parse_resources_array(
                        result["resourceTemplates"],
                        server_name=resolved_server,
                        source_path=disp,
                        is_template=True,
                    )
                )
            server_names.append(resolved_server)

        # 2. Raw tools/list response: {"tools": [...]}
        if "tools" in data:
            kinds_found.append("tools_list")
            tools.extend(
                _parse_tools_array(
                    data["tools"],
                    server_name=resolved_server,
                    source_path=disp,
                    thresholds=active_thresholds,
                )
            )
            server_names.append(resolved_server)

        # 3. Multi-server catalog: {"servers": {"name": {"tools": [...], "skills": [...]}}}
        if "servers" in data:
            raw_servers = data["servers"]
            if not isinstance(raw_servers, dict):
                raise InputError(f"Invalid 'servers' field in {disp}: expected JSON object.")
            kinds_found.append("server_catalog")
            for srv_name, srv_payload in raw_servers.items():
                clean_srv = redact_text(str(srv_name).strip() or "unnamed")
                server_names.append(clean_srv)
                if isinstance(srv_payload, list):
                    tools.extend(
                        _parse_tools_array(
                            srv_payload,
                            server_name=clean_srv,
                            source_path=disp,
                            thresholds=active_thresholds,
                        )
                    )
                elif isinstance(srv_payload, dict):
                    handled = False
                    if "tools" in srv_payload:
                        tools.extend(
                            _parse_tools_array(
                                srv_payload["tools"],
                                server_name=clean_srv,
                                source_path=disp,
                                thresholds=active_thresholds,
                            )
                        )
                        handled = True
                    elif (
                        isinstance(srv_payload.get("result"), dict)
                        and "tools" in srv_payload["result"]
                    ):
                        tools.extend(
                            _parse_tools_array(
                                srv_payload["result"]["tools"],
                                server_name=clean_srv,
                                source_path=disp,
                                thresholds=active_thresholds,
                            )
                        )
                        handled = True
                    elif "command" in srv_payload or "url" in srv_payload:
                        server_configs.append(
                            _parse_server_config_entry(srv_name, srv_payload, source_path=disp)
                        )
                        handled = True

                    srv_result = srv_payload.get("result")
                    if isinstance(srv_result, dict):
                        if "resources" in srv_result:
                            srv_rpc_res = _parse_resources_array_leniently(
                                srv_result["resources"],
                                server_name=clean_srv,
                                source_path=disp,
                                is_template=False,
                                lenient=handled,
                            )
                            if srv_rpc_res is not None:
                                resources.extend(srv_rpc_res)
                                handled = True
                        if "resourceTemplates" in srv_result:
                            srv_rpc_tmpls = _parse_resources_array_leniently(
                                srv_result["resourceTemplates"],
                                server_name=clean_srv,
                                source_path=disp,
                                is_template=True,
                                lenient=handled,
                            )
                            if srv_rpc_tmpls is not None:
                                resources.extend(srv_rpc_tmpls)
                                handled = True

                    if "skills" in srv_payload:
                        srv_group = _parse_skill_group_leniently(
                            srv_payload["skills"],
                            connector_name=clean_srv,
                            source_path=disp,
                            disabled=_is_entry_disabled(srv_payload),
                            lenient=handled,
                        )
                        if srv_group is not None:
                            skill_groups.append(srv_group)
                        handled = True

                    if "resources" in srv_payload:
                        srv_res = _parse_resources_array_leniently(
                            srv_payload["resources"],
                            server_name=clean_srv,
                            source_path=disp,
                            is_template=False,
                            lenient=handled,
                        )
                        if srv_res is not None:
                            resources.extend(srv_res)
                            handled = True

                    if "resourceTemplates" in srv_payload:
                        srv_tmpls = _parse_resources_array_leniently(
                            srv_payload["resourceTemplates"],
                            server_name=clean_srv,
                            source_path=disp,
                            is_template=True,
                            lenient=handled,
                        )
                        if srv_tmpls is not None:
                            resources.extend(srv_tmpls)
                            handled = True

                    if not handled:
                        raise InputError(
                            f"Unsupported server entry '{clean_srv}' in {disp}: expected 'tools' "
                            "array, JSON-RPC 'result.tools', 'resources', 'skills', or server "
                            "config ('command'/'url')."
                        )
                else:
                    raise InputError(
                        f"Unsupported server entry '{clean_srv}' in {disp}: expected 'tools' "
                        "array, JSON-RPC 'result.tools', 'resources', 'skills', or server "
                        "config ('command'/'url')."
                    )

        # 4. MCP server config JSON: {"mcpServers": {...}}
        if "mcpServers" in data:
            raw_mcp = data["mcpServers"]
            if not isinstance(raw_mcp, dict):
                raise InputError(f"Invalid 'mcpServers' field in {disp}: expected JSON object.")
            kinds_found.append("mcp_servers_config")
            for srv_name, srv_cfg in raw_mcp.items():
                cfg_overhead = _parse_server_config_entry(srv_name, srv_cfg, source_path=disp)
                server_configs.append(cfg_overhead)
                server_names.append(cfg_overhead.server)
                if isinstance(srv_cfg, dict) and "skills" in srv_cfg:
                    cfg_group = _parse_skill_group_leniently(
                        srv_cfg["skills"],
                        connector_name=cfg_overhead.server,
                        source_path=disp,
                        disabled=cfg_overhead.disabled,
                        lenient=True,
                    )
                    if cfg_group is not None:
                        skill_groups.append(cfg_group)
                if isinstance(srv_cfg, dict) and not cfg_overhead.disabled:
                    if "resources" in srv_cfg:
                        cfg_res = _parse_resources_array_leniently(
                            srv_cfg["resources"],
                            server_name=cfg_overhead.server,
                            source_path=disp,
                            is_template=False,
                            lenient=True,
                        )
                        if cfg_res is not None:
                            resources.extend(cfg_res)
                    if "resourceTemplates" in srv_cfg:
                        cfg_tmpls = _parse_resources_array_leniently(
                            srv_cfg["resourceTemplates"],
                            server_name=cfg_overhead.server,
                            source_path=disp,
                            is_template=True,
                            lenient=True,
                        )
                        if cfg_tmpls is not None:
                            resources.extend(cfg_tmpls)

        # Files that already carry tools or server configs (all v0.1.1 inputs) treat a
        # malformed skills/connectors/plugins key as unrelated data instead of failing.
        has_core_content = bool(kinds_found or tools or server_configs)

        # 5. Top-level skills array/object: {"skills": [...] | {...}}
        if "skills" in data:
            top_connector = (
                data.get("connector")
                or data.get("plugin")
                or data.get("server")
                or data.get("serverName")
            )
            resolved_connector = (
                redact_text(top_connector.strip())
                if isinstance(top_connector, str) and top_connector.strip()
                else default_server
            )
            top_group = _parse_skill_group_leniently(
                data["skills"],
                connector_name=resolved_connector,
                source_path=disp,
                disabled=_is_entry_disabled(data),
                lenient=has_core_content,
            )
            if top_group is not None:
                kinds_found.append("skills")
                skill_groups.append(top_group)

        # 6. Top-level connectors/plugins maps: {"connectors": {...}} / {"plugins": {...}}
        for map_field in ("connectors", "plugins"):
            if map_field not in data:
                continue
            try:
                map_groups = _parse_connector_map(
                    data[map_field],
                    field_name=map_field,
                    source_path=disp,
                )
            except InputError:
                if not has_core_content:
                    raise
                continue
            kinds_found.append(map_field)
            skill_groups.extend(map_groups)

        # 7. Top-level MCP resources/list and resourceTemplates arrays
        has_non_resource_content = bool(kinds_found or tools or server_configs or skill_groups)
        if "resources" in data:
            top_res = _parse_resources_array_leniently(
                data["resources"],
                server_name=resolved_server,
                source_path=disp,
                is_template=False,
                lenient=has_non_resource_content,
            )
            if top_res is not None:
                kinds_found.append("resources")
                resources.extend(top_res)
                server_names.append(resolved_server)

        if "resourceTemplates" in data:
            top_tmpls = _parse_resources_array_leniently(
                data["resourceTemplates"],
                server_name=resolved_server,
                source_path=disp,
                is_template=True,
                lenient=has_non_resource_content,
            )
            if top_tmpls is not None:
                kinds_found.append("resource_templates")
                resources.extend(top_tmpls)
                server_names.append(resolved_server)

        if not kinds_found:
            raise InputError(
                f"Unsupported MCP JSON format in {disp}: expected 'tools', 'resources', "
                "'resourceTemplates', JSON-RPC 'result.tools'/'result.resources', 'servers', "
                "'mcpServers', 'skills', 'connectors', or 'plugins'."
            )
    else:
        raise InputError(f"Unsupported JSON root type in {disp}: expected object or array.")

    format_kind = kinds_found[0] if len(kinds_found) == 1 else "mixed"
    unique_servers = tuple(dict.fromkeys(server_names))
    return ParsedSource(
        path=disp,
        format_kind=format_kind,
        has_bom=has_bom,
        tools=tuple(tools),
        server_configs=tuple(server_configs),
        server_names=unique_servers,
        skill_groups=tuple(skill_groups),
        resources=tuple(resources),
    )
