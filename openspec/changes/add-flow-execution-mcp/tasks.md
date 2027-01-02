# Tasks: Flow Authoring & Execution MCP Server

- [ ] 1. SDK upgrade & `docs_mcp` alignment `[backend]`
  - [ ] 1.1 Bump `mcp>=2.0,<3.0` and add `fastmcp>=4.2.10,<5.0` in `pyproject.toml` and `slim/pyproject.toml`, run `uv lock` + `uv lock --project slim`, and sync `.venv`
  - [ ] 1.2 Migrate `docs_mcp/server.py` to `MCPServer` + `run_stdio_async()` and update `docs_mcp` smoke tests

- [ ] 2. Core `docpipe` service prerequisites `[backend]`
  - [ ] 2.1 Update `ValidationService.validate_flow()` to forward `dag_flow.get("global_config", {})`, ensure alerts include `node_name`, and return `node_name`-keyed propagated features
  - [ ] 2.2 Make `OperatorMetadataService` metadata refresh thread-safe and add a `short_name`-keyed feature-to-operator lookup on `OperatorMetadata` / `OperatorMetadataService`
  - [ ] 2.3 Add `JobManagementService.create_ephemeral_job_run()` tracking ad-hoc runs under `flow_id="ephemeral:<uuid>"` with `metadata={"source": "mcp", "ephemeral": True}`
  - [ ] 2.4 Add a curated grouped failure-reason summary helper to `JobTrackerService` using `get_job(include_node_stats=True, include_batch_stats=True)`
  - [ ] 2.5 Implement shared secret scrubbing & `"***REDACTED***"` preservation helpers backed by `src/docpipe/core/operators/secret_fields.py`

- [ ] 3. FastMCP scaffold, OIDC auth & `/mcp` FastAPI mount `[backend]`
  - [ ] 3.1 Create `src/docpipe/mcp/` (`server.py`, `auth.py`, `schemas.py`, `curators.py`, `secrets.py`, `tools/`, `resources.py`, `prompts.py`, `__main__.py`), `MCPOAuthConfig` (`DOCPIPE_MCP_OAUTH_*`, reusing UI OIDC issuer/JWKS defaults with mismatch guard), and FastMCP `RemoteAuthProvider` + `JWTVerifier` wiring (no root-level `flow_mcp/` package)
  - [ ] 3.2 Implement JWT claim → canonical `oidc:<provider>:<subject>` `ActorContext` mapping via `docpipe.api.auth.role_mapping.resolve_role()`, RBAC guards (`VIEWER` vs `EDITOR`), `DOCPIPE_AUTH_ENABLED=false` fallback, and addon skip when `DOCPIPE_AUTH_ENABLED=true` without OIDC
  - [ ] 3.3 Mount FastMCP Streamable HTTP app (`json_response=False`, `transport_security`) at `/mcp` inside `src/docpipe/api/main.py` `lifespan()` with route unmount cleanup in `AsyncExitStack` (and add `docling-pipelines-mcp` entrypoint)
  - [ ] 3.4 Ensure server/library loggers stay isolated from MCP responses and add sanitized `{code, message, hint}` error wrapper

- [ ] 4. Discovery & authoring tools (`discover`, `read`, `verify`, `save`) + resources/prompts `[backend]`
  - [ ] 4.1 Implement `discover` across all 8 scopes with provider filtering and payload caps (`≤3 KB` / `≤6 KB`)
  - [ ] 4.2 Implement `read` with filtered pagination, Authoring JSON output, and secret masking (`"***REDACTED***"` vs preserved `vault://`/`${ENV_VAR}`)
  - [ ] 4.3 Implement `verify` with `node_name`-anchored diagnostics, propagated feature summaries, and zero DB side effects
  - [ ] 4.4 Implement `save` with `Role.EDITOR` + ownership checks, pre-validation, plaintext secret rejection, `"***REDACTED***"` preservation, and `FlowService` create/update
  - [ ] 4.5 Register MCP schema/template Resources (`docpipe://schema/*`, `docpipe://templates/*`) and workflow Prompts

- [ ] 5. Async execution, SSE `WatchLoop`, observation & cancel (`run`, `observe`, `cancel`) `[backend]`
  - [ ] 5.1 Implement `run` supporting saved `flow_id` and ephemeral `flow_definition` (`dry_run_limit=10`), path allowlist guards, per-user concurrency caps, and pre-orchestration failure status transitions
  - [ ] 5.2 Implement adaptive SSE `WatchLoop` (`ctx.report_progress` on node transitions + `30s`/`60s` heartbeats, disconnect-safe workers, clean `wait_seconds` handoff)
  - [ ] 5.3 Implement `observe` with filtered run history, ordered `NodeStats` metrics, deduplicated failure reasons, scrubbed optional flow snapshots, and `wait=true` SSE support
  - [ ] 5.4 Implement idempotent `cancel` tool enforcing `Role.EDITOR` + ownership via `JobManagementService.cancel_job_run()`

- [ ] 6. Verification & quality gates `[backend]`
  - [ ] 6.1 Add unit tests under `tests/unit/mcp/` for OIDC/RBAC/ownership enforcement, secret scrubbing & preservation, path allowlist guards, payload caps, and all 7 tool handlers
  - [ ] 6.2 Add integration tests under `tests/integration/mcp/` for FastAPI `/mcp` lifespan mount, `WatchLoop` SSE progress + disconnect safety, and `docs_mcp` `mcp>=2.0` compatibility
  - [ ] 6.3 End-to-end verification in Docker all-in-one stack exercising full ingest-to-vectordb flow (`discover` → `verify` → ephemeral `run` → `observe` → `save` → `read` → `cancel`)
  - [ ] 6.4 Run `uv run ruff check --fix .`, `uv run mypy .`, `uv run pytest`, and `openspec validate add-flow-execution-mcp --strict`
