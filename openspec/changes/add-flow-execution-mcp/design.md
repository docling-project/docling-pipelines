# Design: Flow Authoring & Execution MCP Server

## Architecture

The Flow MCP server is implemented under `src/docpipe/mcp/` using FastMCP (`fastmcp>=4.2.10,<5.0`) on top of the `mcp>=2.0` Python SDK and is mounted at `/mcp` on the existing FastAPI application (`src/docpipe/api/main.py`) using Streamable HTTP transport (`json_response=False` for SSE streaming). Mounting inside the FastAPI host shares `FlowService`, `JobManagementService`, `JobStatsStore`, and single-process DuckDB ownership with the REST API while remaining compatible with multi-replica PostgreSQL deployments.

```mermaid
flowchart TB
    Client["MCP Client (Authorization: Bearer <OIDC JWT>)"]

    subgraph FastAPI["FastAPI Host (src/docpipe/api/main.py)"]
        Rest["/api/v1/* REST Routes & /ui/*"]

        subgraph MCP["Mounted FastMCP Server (/mcp — Streamable HTTP + SSE)"]
            Auth["RemoteAuthProvider (JWTVerifier) -> ActorContext + RBAC"]
            Tools["7 Tools: discover, read, verify, save, run, observe, cancel"]
            Curator["Pydantic Curators + Secret Scrubber + WatchLoop"]
        end
    end

    subgraph Core["Docpipe Application Services"]
        Meta["OperatorMetadataService + GlobalConfigMetadata + ProviderModelsService + DocumentClassUtils"]
        Assets["FlowService + ProjectService + DocumentLibraryService"]
        Val["ValidationService + AuthoringCompiler"]
        Jobs["JobManagementService (+ ephemeral runs) + JobTrackerService"]
    end

    subgraph Storage["Persistence & Execution"]
        Repo["Asset Repositories (FS / DuckDB / Postgres)"]
        Stats["JobStatsStore (InMemory / FS / DuckDB / Postgres)"]
        Exec["Orchestrator (Python ThreadPool / Prefect)"]
    end

    Client --> Auth
    Auth --> Tools
    Tools --> Curator
    Curator --> Meta & Assets & Val & Jobs
    Assets --> Repo
    Jobs --> Exec & Stats
```

### Package & Test Organization

- **Runtime MCPs live under `src/docpipe/mcp/`**: Because Flow MCP depends on `docpipe.core` services, `ActorContext`, and mounts on FastAPI, it belongs inside `src/docpipe/` as a peer interface layer to `src/docpipe/api/`, `src/docpipe/cli/`, and `src/docpipe/lib/` — never as a separate top-level root directory (such as `flow_mcp/`). This keeps wheel packaging (`packages = ["src/docpipe", "docs_mcp"]`) and imports uniform. (If future runtime MCP servers are introduced alongside Flow MCP, they can be grouped under `src/docpipe/mcps/<name>/` with shared auth/sanitization helpers.)
- **Standalone zero-dependency MCPs (`docs_mcp/`)**: `docs_mcp/` stays at the repository root because it has zero imports from `src/docpipe/` and bundles the Markdown corpus independently. `src/docpipe/mcp/` and `docs_mcp/` MUST remain decoupled with no cross-imports.
- **Proposed `src/docpipe/mcp/` module layout & mirrored tests**:
  - `src/docpipe/mcp/`: `__init__.py`, `__main__.py`, `server.py`, `auth.py`, `schemas.py`, `curators.py`, `secrets.py`, `watch_loop.py`, `resources.py`, `prompts.py`, and `tools/` (`discover.py`, `read.py`, `verify.py`, `save.py`, `run.py`, `observe.py`, `cancel.py`).
  - Tests mirror `src/docpipe/` under `tests/unit/mcp/` and `tests/integration/mcp/`.

### DDD Layer Boundaries

- **MCP Presentation / Transport Layer (`src/docpipe/mcp/`)**: FastMCP `create_server()` factory, Streamable HTTP ASGI mount, OIDC `RemoteAuthProvider` configuration, JWT-to-`ActorContext` dependency/middleware, strict Pydantic input/output DTOs, output payload caps, `WatchLoop`, and error/secret sanitization. Contains no business logic or direct repository/DB queries.
- **Application Services (`src/docpipe/core/**/application/services/`)**: Orchestrate domain rules and enforce RBAC/ownership via `ActorContext` (`FlowService`, `JobManagementService`, `ValidationService`, `OperatorMetadataService`, `ProjectService`, `DocumentLibraryService`).
- **Domain & Ports (`src/docpipe/core/**/domain/`)**: Domain models (`Flow`, `AuthoringFlow`, `JobStats`, `NodeStats`, `ExecutionStatus`) and port interfaces (`AssetRepository`, `JobStatsStore`, `JobStatsService`) remain unchanged in their contracts.
- **Adapters (`src/docpipe/core/**/adapters/`)**: Existing repository and job stats store adapters (Filesystem, DuckDB, PostgreSQL) are reused transparently.

---

## Decisions

### D1: Streamable HTTP Mount & Lifespan Integration
Mounted Starlette/FastMCP sub-apps do not automatically execute their own ASGI lifespans when mounted onto a parent FastAPI app.
- `src/docpipe/api/main.py` mounts the FastMCP HTTP ASGI app (Streamable HTTP with `json_response=False` so SSE progress notifications stream live) inside FastAPI's `lifespan()`, enters its lifespan context inside `AsyncExitStack`, and unmounts the added routes on shutdown.
- The MCP app is mounted at `/mcp` (leaving `/api/v1/*`, `/api/{path:path}`, and `/ui/*` unaffected). When `DOCPIPE_AUTH_ENABLED=true` and OIDC is not configured (or its issuer mismatches UI `OIDC_ISSUER`), FastAPI logs a warning/error and skips mounting `/mcp` so existing REST/UI/LDAP/bootstrap deployments continue working unchanged.
- DNS-rebinding protection (`transport_security` / allowed hosts & origins) is configured for non-localhost deployments.
- **Multi-replica note:** `observe` and `cancel` read/write shared PostgreSQL `JobStatsStore` across replicas; stateful MCP sessions require sticky routing (or `stateless_http=True` when legacy stateful sessions are not required).

### D2: FastMCP OIDC Authentication, `ActorContext` Mapping & RBAC
Authentication is governed by the single API-wide toggle `DOCPIPE_AUTH_ENABLED` (default `true`) and uses FastMCP's `RemoteAuthProvider` paired with `JWTVerifier` (`MCPOAuthConfig` via `DOCPIPE_MCP_OAUTH_*` environment variables: `issuer_url`, `resource_server_url`, `jwks_uri`, `audience`, `algorithm`, `required_scopes`). When Web UI OIDC (`OAUTH2_ENABLED=true`) is configured, `issuer_url` and `jwks_uri` default to `OIDC_ISSUER` and `OAUTH2_JWKS_URI`; if both UI and MCP issuers are explicitly configured and do not match, FastAPI logs an error and skips mounting `/mcp`.
1. **Verified Token Claims → `ActorContext`:** On each `/mcp` request, verified JWT claims (`sub`/`preferred_username`/verified `email`, rejecting tokens with no subject claim) are formatted identically to REST OIDC as `oidc:<provider>:<subject>` (preserving seamless Web UI ↔ MCP asset ownership), and configured group claims are resolved through `docpipe.api.auth.role_mapping.resolve_role()` into a request-scoped `ActorContext(username=..., roles=frozenset({role.value}), is_system=False)`.
2. **Tool-Level RBAC:**
   - `Role.VIEWER`+ → `discover`, `read`, `verify`, `observe`
   - `Role.EDITOR`+ → `save`, `run`, `cancel` (with `ensure_can_modify()` ownership enforcement and `@audited` action logging)
3. **Unauthenticated Dev Mode & Addon Behavior:** When `DOCPIPE_AUTH_ENABLED=false`, `/mcp` mounts without OAuth middleware and requests fall back to `SYSTEM_ACTOR`. When `DOCPIPE_AUTH_ENABLED=true` and OIDC is configured, missing or invalid Bearer tokens are rejected with `401 Unauthorized` and `WWW-Authenticate: Bearer`. When `DOCPIPE_AUTH_ENABLED=true` and OIDC is not configured, FastAPI skips mounting `/mcp` with a warning while standalone `docling-pipelines-mcp` fails fast at startup.
4. **Tradeoff:** Relying on external OIDC/JWKS avoids storing or rotating separate MCP credentials in Docpipe, at the cost of requiring an OIDC issuer when `DOCPIPE_AUTH_ENABLED=true` on `/mcp`.

### D3: Seven Orthogonal, Non-Destructive Tool Primitives
Rather than mirroring every REST endpoint 1:1 or exposing destructive deletes, the server provides 7 orthogonal primitives with explicit `ToolAnnotations`:

| Tool | Annotations (`RO / Destr / Idemp`) | Role | Backing Services | Target Output Cap |
|---|---|---|---|---|
| `discover` | `T / F / T` | `VIEWER` | `OperatorMetadataService`, `GlobalConfigMetadata`, `ProviderModelsService`, `DocumentClassUtils`, `ProjectService`, `DocumentLibraryService` | `operators` ≤ 3 KB; `operator_detail` (1 provider) ≤ 6 KB |
| `read` | `T / F / T` | `VIEWER` | `FlowService` + secret scrubber | list ≤ 3 KB; single flow ≤ 8 KB |
| `verify` | `T / F / T` | `VIEWER` | `AuthoringCompiler`, `ValidationService` | ≤ 4 KB |
| `save` | `F / F / F` | `EDITOR` | `ValidationService`, `FlowService` | ≤ 1 KB |
| `run` | `F / F / F` | `EDITOR` | `JobManagementService` + `WatchLoop` | ≤ 2–4 KB |
| `observe` | `T / F / T` | `VIEWER` | `JobTrackerService`, `JobManagementService` + `WatchLoop` | ≤ 4–6 KB |
| `cancel` | `F / F / T` | `EDITOR` | `JobManagementService.cancel_job_run()` | ≤ 0.5 KB |

- **Companion Resources & Prompts:**
  - Resources: `docpipe://schema/authoring-flow`, `docpipe://schema/global-config`, `docpipe://templates/rag-basic`, `docpipe://templates/quality-branching`.
  - Prompts: `author-flow`, `debug-failed-run`, `benchmark-configs`, `audit-flows`.

### D4: Logging Isolation, Payload Hygiene & Error Contract
1. **No Log Forwarding:** Python `logging` (`docpipe.*`, `data_processing`, `docling`, `prefect`, `httpx`) is never bridged to MCP `notifications/message` or tool responses. Server logs remain on server stdout/files.
2. **Curated Progress Only:** Only structured, human-readable `ctx.report_progress(...)` milestones are pushed to clients during `run` / `observe(wait=True)`.
3. **Structured Error Envelope:** All tool errors are caught, passed through `sanitize_exception()` and `scrub_value()`, and returned as `{ "code": str, "message": str, "hint": str | None }` using canonical codes (`UNAUTHORIZED`, `FORBIDDEN`, `NOT_FOUND`, `VALIDATION_FAILED`, `CONFLICT`, `SECRET_REJECTED`, `RATE_LIMITED`, `INTERNAL_ERROR`). Raw Python tracebacks and internal host paths are never returned.

### D5: Secret Scrubbing & Round-Trip Preservation
- **Declared Secret Detection:** Uses `docpipe/core/operators/secret_fields.py` (`effective_secret_fields()`, `SECRET_FIELDS`, `SECRET_FIELD_ALIASES`, `sensitive` schema tags) with `is_credential_looking()` key-name fallback.
- **On `read` & `observe(include_flow_snapshot=True)`:** Literal values in secret fields are masked as `"***REDACTED***"`, while `vault://...` URIs and `${ENV_VAR}` placeholders are returned intact.
- **On `save`:**
  - Creating a flow with a literal secret in a declared secret field is rejected with `SECRET_REJECTED` (must use `vault://` or `${ENV_VAR}`).
  - Updating an existing flow (`flow_id` provided) rejects new literal secrets, while any field whose submitted value equals `"***REDACTED***"` preserves the existing stored secret value from the saved flow before persisting.

### D6: Authoring Format, Validation & Web UI Compatibility
- `verify` and `save` operate on Authoring JSON (`flow_name`, `flow`, `global_config`) via `AuthoringCompiler` and `ValidationService`:
  - `ValidationService.validate_flow()` forwards `dag_flow.get("global_config", {})` to `FlowValidator.validate_dag_with_features()`, ensures every alert carries `node_name`, and returns per-node propagated column lists (`inputs`, `outputs`, `filterable`, `vectordb`) keyed by `node_name` (dropping ephemeral compiled node UUIDs).
  - `save` runs `verify` before persisting (`allow_warnings=True` default; `allow_warnings=False` fails on warnings).
  - **UI & API Persistence:** `save` persists via `FlowService` (`create_flow` when `flow_id` is omitted, `update_flow` when `flow_id` is supplied) using the caller's `ActorContext`. When UI Canvas visibility is requested or required by the repository format, saved flows remain compatible with both REST Authoring APIs and UI Canvas listing rules without breaking existing flows.

### D7: Async Execution, Ephemeral Runs & SSE `WatchLoop`
Pipeline runs execute asynchronously off the request handler so multi-minute or multi-hour runs never block the HTTP server or lose work on client disconnect:
1. **Ephemeral Runs (`JobManagementService.create_ephemeral_job_run`):** Accepts a validated, compiled DAG without requiring a saved `flow_id` in `FlowService`. Tracks runs under synthetic `flow_id = "ephemeral:<uuid>"` with `metadata = {"source": "mcp", "ephemeral": True}` and injects `dry_run_limit` (default `10`, bounded by server ceiling) into `ingest_source.max_files` unless explicitly overridden.
2. **Guardrails:**
   - Per-user active MCP run concurrency cap (`DOCPIPE_MCP_MAX_CONCURRENT_RUNS_PER_USER`, default `3`); exceeding the cap returns `RATE_LIMITED`.
   - Filesystem ingest/output paths are validated against configured workspace/ingest allowlists (`DOCPIPE_INGEST_ALLOWED_PATHS` / `DOCPIPE_WORKSPACE_ROOT`), rejecting traversal (`..`) and symlink escapes.
   - Custom operators remain disabled unless explicitly enabled (`DOCPIPE_ENABLE_CUSTOM_OPERATORS`).
3. **Failure Handling Before Orchestration:** If execution fails before `AbstractOrchestrator.execute()` initializes `FlowExecutionEventHandler` (e.g., pre-execution validation or setup failure), the async worker explicitly marks the run `ExecutionStatus.FAILED` in `JobStatsStore` with the sanitized error message so the run never remains stuck in `Queued`/`Starting`.
4. **Adaptive SSE `WatchLoop`:**
   - With `wait=True` (`wait_seconds` default `60`, max `300`), polls `JobTrackerService.get_job(include_node_stats=True, include_batch_stats=True)` internally every `3s` (never pushed directly to clients).
   - Emits `ctx.report_progress(progress, total, message)` immediately on node state transitions, plus periodic heartbeats every `30s` for the first 2 minutes and `60s` thereafter (`heartbeat_seconds` configurable `15..120`).
   - Progress is monotonic (`total = num_nodes * 100`; completed nodes = `100`, active node = `floor(99 * processed / total_docs)`).
   - Reaching `wait_seconds` while still running returns a non-terminal status (`Queued`, `Starting`, or `Running`) with live node metrics and a follow-up `observe(job_run_id=..., wait=true)` hint — never an error.
   - Disconnecting the HTTP/SSE stream exits only the `WatchLoop`; the pipeline continues running unless `cancel(job_run_id)` is called.
5. **Curated `observe` Aggregation:** Maps `JobStats` and `NodeStats` (`docs_completed_count`, `failed_docs`, `skipped_docs`, `time_taken`, `node_status`, `error`) into ordered node summaries and deduplicated failure reasons `[{reason, count, sample_docs[:3]}]`, strictly preserving `ExecutionStatus` vocabulary (`CompletedWithErrors` and `CompletedWithWarnings` are never collapsed into `Completed`).

---

## Tool Specifications

### 1. `discover` (`RO=true, Destr=false, Idemp=true`)
- **Inputs:** `scope` (`operators` | `operator_detail` | `feature_producers` | `global_config` | `models` | `document_classes` | `projects` | `document_libraries`), `operator_name?`, `category?`, `feature_name?`, `provider?`.
- **Behavior:** Returns progressive, curated metadata from Docpipe services, excluding internal features and UI layout metadata. `operator_detail` filters configuration schema to the requested `provider` when supplied. `feature_producers` uses a `short_name`-keyed reverse map.

### 2. `read` (`RO=true, Destr=false, Idemp=true`)
- **Inputs:** `flow_id?` OR (`name_filter?`, `tags?`, `container_id?`, `skip=0`, `limit=20`).
- **Behavior:** Lists compact flow summaries or retrieves a single flow in Authoring JSON with literal `secret_fields` masked as `"***REDACTED***"` and `vault://`/`${ENV_VAR}` preserved.

### 3. `verify` (`RO=true, Destr=false, Idemp=true`)
- **Inputs:** `flow_definition` (object), `include_propagated_features=True`.
- **Behavior:** Compiles and validates the flow in memory via `AuthoringCompiler` + `ValidationService` without writing to `flows` or `job_stats`. Returns `status` (`SUCCEEDED` | `SUCCEEDED_WITH_WARNINGS` | `FAILED`), `node_name`-anchored `errors`/`warnings`, and per-node propagated column summaries.

### 4. `save` (`RO=false, Destr=false, Idemp=false`)
- **Inputs:** `flow_definition` (object), `flow_id?`, `description?`, `tags?`, `container_id?`, `allow_warnings=True`.
- **Behavior:** Enforces `Role.EDITOR` + ownership (on update), validates via `verify` logic, enforces secret policy (rejects new plaintext secrets; preserves existing secrets on `"***REDACTED***"`), and creates or updates via `FlowService`. Returns `{flow_id, name, action, validation_status, warnings, modified_on}`.

### 5. `run` (`RO=false, Destr=false, Idemp=false`)
- **Inputs:** `flow_id` XOR `flow_definition`, `runtime_overrides?`, `dry_run_limit?` (default `10` when `flow_definition` is ephemeral), `wait=True`, `wait_seconds=60`, `heartbeat_seconds=30`.
- **Behavior:** Enforces `Role.EDITOR` + concurrency cap + path allowlists; launches async execution via `JobManagementService`; optionally runs SSE `WatchLoop` up to `wait_seconds`; returns `{job_run_id, flow_id, mode, status, effective_overrides, summary?}`.

### 6. `observe` (`RO=true, Destr=false, Idemp=true`)
- **Inputs:** `job_run_id?` OR (`flow_id?`, `status?`, `limit=20`), `node_name?`, `include_error_details=False`, `include_flow_snapshot=False`, `wait=False`, `wait_seconds=60`, `heartbeat_seconds=30`.
- **Behavior:** Lists recent runs or returns ordered per-node stats + deduplicated failure reasons for `job_run_id`. When `wait=True` on an active run, attaches the SSE `WatchLoop` up to `wait_seconds`. Flow snapshots returned via `include_flow_snapshot=True` are secret-scrubbed.

### 7. `cancel` (`RO=false, Destr=false, Idemp=true`)
- **Inputs:** `job_run_id`.
- **Behavior:** Enforces `Role.EDITOR` + ownership via `JobManagementService.cancel_job_run(job_run_id=..., actor=...)`. Safe to retry (idempotent on `Canceling` / terminal states). Returns `{job_run_id, previous_status, status, message}`.

---

## Risks & Mitigations

| Risk | Mitigation |
|---|---|
| `docs_mcp` breaks on `mcp>=2.0` upgrade | Migrate `docs_mcp/server.py` to `MCPServer` + `run_stdio_async()` in the same dependency bump and gate with `docs_mcp` smoke tests. |
| Large operator schemas or failure logs blow up agent context | Enforce per-tool Pydantic output structures and byte caps (`≤1–8 KB`); require `provider` scoping for detailed schemas; deduplicate failures with `sample_docs[:3]`. |
| Unauthenticated or over-privileged MCP access | Enable FastMCP `RemoteAuthProvider` (`JWTVerifier`) -> `ActorContext` RBAC (`VIEWER` vs `EDITOR`), ownership checks, no delete tools, and `dry_run_limit` + per-user concurrency caps. |
| Client HTTP disconnect kills or corrupts a running pipeline | Pipeline runs execute in background workers decoupled from HTTP request lifetime; SSE disconnect stops only the `WatchLoop`. |
| Mounted sub-app fails to initialize FastMCP session manager | Enter FastMCP's ASGI lifespan inside `src/docpipe/api/main.py` `AsyncExitStack` and verify `/mcp` startup in API integration tests. |
