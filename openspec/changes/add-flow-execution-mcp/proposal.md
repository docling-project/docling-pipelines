# Proposal: Flow Authoring & Execution MCP Server

## Why

AI coding assistants and autonomous agents need a programmatic, safe interface to discover Docling Pipelines schemas, author and validate DAG flows, run saved or trial pipelines, monitor progress, and cancel runs without resorting to brittle shell invocations or raw REST calls. Mounting a minimal, orthogonal set of Model Context Protocol (MCP) primitives directly on the FastAPI application ensures shared access to asset repositories, job statistics, authentication, and RBAC enforcement.

## What Changes

- **Layers Affected: Backend-only** (no React/frontend UI, `/ui` routing, BFF proxy, or Redux state changes).
- **SDK & `docs_mcp` Alignment**:
  - Upgrade `mcp>=2.0,<3.0` and add `fastmcp>=4.2.10,<5.0` in `pyproject.toml` and `slim/pyproject.toml` (with `uv.lock` and `slim/uv.lock` updated per project rules).
  - Align the existing documentation MCP server (`docs_mcp/server.py`) with the `mcp>=2.0` `MCPServer` API and `run_stdio_async()` while preserving all 5 documentation tools (`search_docs`, `get_operator`, `list_operators`, `get_guide`, `list_guides`).
- **New Flow MCP Package (`src/docpipe/mcp/`)**:
  - Place the Flow MCP package inside `src/docpipe/mcp/` as a Docpipe interface layer alongside `src/docpipe/api/`, `src/docpipe/cli/`, and `src/docpipe/lib/` (avoiding new root-level runtime packages such as `flow_mcp/`), with tests mirrored under `tests/unit/mcp/` and `tests/integration/mcp/`.
  - Keep `docs_mcp/` standalone at the repository root because it indexes the documentation corpus with zero `docpipe` runtime imports.
  - Expose a FastMCP Streamable HTTP server mounted at `/mcp` inside `src/docpipe/api/main.py` (with lifespan management via `AsyncExitStack`), plus a `docling-pipelines-mcp` entrypoint for standalone dev/inspection.
  - Authenticate callers via FastMCP `RemoteAuthProvider` + `JWTVerifier` governed by `DOCPIPE_AUTH_ENABLED` and OIDC settings (`DOCPIPE_MCP_OAUTH_*`, inheriting `OIDC_ISSUER`/`OAUTH2_JWKS_URI` when UI OIDC is enabled), mapping verified OIDC/JWT claims to canonical `oidc:<provider>:<subject>` `ActorContext` identities for RBAC (`Role.VIEWER` vs `Role.EDITOR`), resource ownership checks, and `@audited` logging.
  - Expose **7 non-destructive tools** with strict Pydantic `BaseModel` structured outputs, `ToolAnnotations`, and payload caps: `discover`, `read`, `verify`, `save`, `run`, `observe`, and `cancel`.
  - Expose companion MCP **Resources** (`docpipe://schema/authoring-flow`, `docpipe://schema/global-config`, `docpipe://templates/{rag-basic,quality-branching}`) and **Prompts** (`author-flow`, `debug-failed-run`, `benchmark-configs`, `audit-flows`).
  - Isolate server/library logging (`docpipe.*`, `data_processing`, `docling`, `prefect`, `httpx`) from MCP responses and push only curated SSE `ctx.report_progress(...)` milestones.
- **Core Service Prerequisites**:
  - `JobManagementService`: Add `create_ephemeral_job_run()` to run ad-hoc trial flows without saving a flow asset first.
  - `JobTrackerService`: Add a structured, deduplicated failure-reason summary helper and query `get_job(include_node_stats=True, include_batch_stats=True)`.
  - `ValidationService`: Forward `dag_flow.get("global_config", {})` in `validate_flow()`, return propagated features keyed by `node_name`, and ensure alerts carry `node_name`.
  - `OperatorMetadataService` / `OperatorMetadata`: Make metadata refresh thread-safe and add a `short_name`-keyed feature-to-operator lookup.
  - Secret scrubbing helper: Scrub `secret_fields` on `read` / snapshots and preserve existing stored secrets when unchanged `"***REDACTED***"` values are passed to `save`.

## Non-goals

- Destructive MCP tools (no flow, project, library, or job-run deletion over MCP).
- Output document or vector-store content preview (`inspect_output`) in v1.
- Building a standalone OAuth Authorization Server inside Docpipe (relies on external OIDC/JWKS issuer).
- Frontend React UI, BFF proxy, or Redux slice changes.
- Modifying `docs_mcp` tool behavior or merging `docs_mcp` into `src/docpipe/mcp/`.

## Capabilities

### New Capabilities
- `backend/flow-execution-mcp`: Streamable HTTP MCP server mounted at `/mcp` providing OIDC-authenticated, RBAC-enforced operator discovery, flow authoring/validation/persistence, async execution with SSE progress streaming, run observation, and cancellation.

## Impact

- **Dependencies**: `pyproject.toml`, `uv.lock`, `slim/pyproject.toml`, `slim/uv.lock` (`mcp>=2.0,<3.0`, `fastmcp>=4.2.10,<5.0`), `[project.scripts]` (`docling-pipelines-mcp`).
- **API & App Lifecycle**: `src/docpipe/api/main.py` mounts `/mcp` and manages the FastMCP ASGI lifespan; existing `/api/v1/*`, `/api/{path:path}`, and `/ui/*` routes are unchanged.
- **Existing MCP Server**: `docs_mcp/server.py` and `docs_mcp/tests/` updated for `mcp>=2.0` `MCPServer` API compatibility.
- **Core Application Services**: Targeted additions in `ValidationService`, `OperatorMetadataService`, `JobManagementService`, and `JobTrackerService`.
- **Storage**: Reuses existing `FlowService`, `ProjectService`, `DocumentLibraryService`, and `JobStatsStore` (DuckDB/Postgres); no new database tables or schema migrations required.
