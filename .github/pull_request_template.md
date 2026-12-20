## Summary

- What does this PR change and why?

## Quality & Safety Checklist

- [ ] Zero runtime dependencies preserved (stdlib-only)
- [ ] Strictly read-only (zero server spawning, zero filesystem writes, home-path & secret redaction preserved)
- [ ] `ruff check .` and `ruff format --check .` pass
- [ ] `mypy --strict src tests` passes
- [ ] `pytest --cov=src/mcp_schema_budget --cov-fail-under=90` passes offline
