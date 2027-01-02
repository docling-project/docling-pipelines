# Spec Delta

## Purpose

Provides an authenticated, non-destructive Model Context Protocol (MCP) server mounted at `/mcp` over Streamable HTTP for progressive schema discovery, flow inspection, validation, persistence, async pipeline execution with live progress streaming, run observation, and cancellation.

## ADDED Requirements

### Requirement: Streamable HTTP MCP Endpoint and SDK Compatibility
The FastAPI application SHALL mount the Flow MCP server at `/mcp` using Streamable HTTP (`json_response=False` for SSE support) and initialize its session manager within the FastAPI application lifespan. The `mcp>=2.0` SDK upgrade SHALL keep the existing `docs_mcp` server functional with its existing documentation tools.

#### Scenario: MCP endpoint responds over Streamable HTTP
- **WHEN** an authenticated client initializes an MCP session against `/mcp`
- **THEN** the server SHALL negotiate MCP protocol capabilities and list the 7 non-destructive tools (`discover`, `read`, `verify`, `save`, `run`, `observe`, `cancel`), resources, and prompts

#### Scenario: Existing docs_mcp server remains functional after mcp>=2.0 upgrade
- **WHEN** the `docs_mcp` server is instantiated and invoked via `list_tools` and `call_tool`
- **THEN** all 5 documentation tools (`search_docs`, `get_operator`, `list_operators`, `get_guide`, `list_guides`) SHALL execute without error

### Requirement: OIDC Bearer Authentication, RBAC, and Audit Enforcement
When `DOCPIPE_AUTH_ENABLED=true` (default) and OIDC is configured, `/mcp` SHALL require a valid OIDC Bearer JWT verified via FastMCP `RemoteAuthProvider` and `JWTVerifier`, map claims to canonical `oidc:<provider>:<subject>` `ActorContext` identities, enforce `Role.VIEWER` vs `Role.EDITOR` plus ownership, and record audit events. When `DOCPIPE_AUTH_ENABLED=true` and OIDC is unconfigured or mismatches `OIDC_ISSUER`, FastAPI SHALL log a warning and skip mounting `/mcp`.

#### Scenario: Missing or invalid Bearer token is rejected
- **WHEN** a client sends a request to `/mcp` without an `Authorization: Bearer <token>` header or with an expired/invalid JWT while `DOCPIPE_AUTH_ENABLED=true` and OIDC is configured
- **THEN** the server SHALL reject the request with HTTP `401` and a `WWW-Authenticate: Bearer` header

#### Scenario: FastAPI skips mounting MCP when auth is enabled without valid OIDC config
- **WHEN** `DOCPIPE_AUTH_ENABLED=true` and MCP OIDC settings are absent, incomplete, or configured with a different issuer than `OIDC_ISSUER`
- **THEN** the FastAPI application SHALL start normally, log a warning/error, and leave `/mcp` unmounted

#### Scenario: Viewer role restricted to non-mutating tools
- **WHEN** a caller authenticated with `Role.VIEWER` invokes `discover`, `read`, `verify`, or `observe`
- **THEN** the tool SHALL execute normally, and **WHEN** that caller invokes `save`, `run`, or `cancel`, the server SHALL return a `FORBIDDEN` error

#### Scenario: Ownership enforced on update and cancellation
- **WHEN** a non-admin `Role.EDITOR` attempts to `save` an update to or `cancel` a run of a flow owned by another user
- **THEN** the server SHALL reject the request with `FORBIDDEN`

### Requirement: Progressive Schema and Environment Discovery (`discover`)
The server SHALL provide a read-only `discover` tool supporting scopes `operators`, `operator_detail`, `feature_producers`, `global_config`, `models`, `document_classes`, `projects`, and `document_libraries` with curated, bounded outputs excluding internal features and UI layout metadata.

#### Scenario: Scoped operator discovery stays compact
- **WHEN** an authenticated caller invokes `discover(scope="operators")`
- **THEN** the tool SHALL return a compact catalog (short name, category, summary) within the `≤3 KB` payload budget without UI layout metadata or internal-only features

#### Scenario: Provider-filtered operator detail
- **WHEN** an authenticated caller invokes `discover(scope="operator_detail", operator_name="ingest_source", provider="filesystem")`
- **THEN** the tool SHALL return configuration schema, defaults, required input features, and output features scoped to the `filesystem` provider within the `≤6 KB` payload budget

#### Scenario: Feature producers keyed by operator short_name
- **WHEN** an authenticated caller invokes `discover(scope="feature_producers", feature_name="content")`
- **THEN** the tool SHALL return operator `short_name` identifiers (such as `extract_operator`) rather than display labels

### Requirement: Scrubbed Saved-Flow Inspection (`read`)
The server SHALL provide a read-only `read` tool to list saved flows with filters/pagination and fetch a single flow by `flow_id` in Authoring JSON with literal secret fields masked.

#### Scenario: Literal secrets masked while references preserved
- **WHEN** a saved flow contains a literal credential in a declared `secret_fields` key and a `vault://` or `${ENV_VAR}` reference in another secret field
- **THEN** `read(flow_id=...)` SHALL return `"***REDACTED***"` for the literal credential and preserve the `vault://` and `${ENV_VAR}` strings verbatim

### Requirement: Side-Effect-Free Flow Verification (`verify`)
The server SHALL provide a read-only `verify` tool that compiles and validates an inline `flow_definition` using `AuthoringCompiler` and `ValidationService`, returning `node_name`-anchored errors/warnings and propagated per-node features without persisting any flow or job records.

#### Scenario: Invalid flow returns node_name-anchored diagnostics without DB writes
- **WHEN** a caller invokes `verify` with an invalid flow (such as missing upstream features, cycles, or unavailable operators)
- **THEN** the tool SHALL return `status="FAILED"` with errors anchored by `node_name` and SHALL NOT write rows to `flows` or `job_stats`

#### Scenario: Valid flow returns propagated features
- **WHEN** a caller invokes `verify` with a valid flow and `include_propagated_features=true`
- **THEN** the tool SHALL return `status="SUCCEEDED"` (or `"SUCCEEDED_WITH_WARNINGS"`) and compact per-node `inputs`, `outputs`, `filterable`, and `vectordb` column lists keyed by `node_name`

### Requirement: Validated Flow Persistence with Secret Preservation (`save`)
The server SHALL provide a `save` tool for `Role.EDITOR`+ callers that pre-validates flows, rejects new plaintext secrets, preserves existing stored secrets for unchanged `"***REDACTED***"` fields on update, and persists via `FlowService`.

#### Scenario: Reject plaintext secret on save
- **WHEN** a caller invokes `save` with a raw literal credential in a declared secret field
- **THEN** the tool SHALL reject the save with `SECRET_REJECTED` and SHALL NOT persist the flow

#### Scenario: Preserve existing secret when updating with redacted placeholder
- **WHEN** a caller updates an existing flow via `save(flow_id=...)` and passes `"***REDACTED***"` in a secret field that already has a stored value
- **THEN** `save` SHALL preserve the existing stored secret value in the persisted flow

### Requirement: Async Pipeline Execution with Guardrails and SSE Progress (`run`)
The server SHALL provide a `run` tool for `Role.EDITOR`+ callers supporting both saved (`flow_id`) and ephemeral (`flow_definition` with default `dry_run_limit=10`) runs, per-user concurrency caps, path allowlist checks, pre-execution failure handling, and adaptive SSE progress streaming.

#### Scenario: Ephemeral trial run injects dry_run_limit and streams progress
- **WHEN** a caller invokes `run(flow_definition=..., wait=true)` without `dry_run_limit`
- **THEN** the server SHALL inject `dry_run_limit=10` into `ingest_source`, launch execution asynchronously, emit monotonic `ctx.report_progress(...)` events for node transitions and adaptive `30s`/`60s` heartbeats, and return a curated `RunSummary` on completion

#### Scenario: Watch window timeout returns non-terminal status cleanly
- **WHEN** `run(..., wait=true, wait_seconds=5)` exceeds `wait_seconds` before the pipeline finishes
- **THEN** the tool SHALL return a non-terminal status (`Queued`, `Starting`, or `Running`) with live node metrics and a follow-up `observe` hint without treating the timeout as an error or canceling the run

#### Scenario: Concurrency cap enforced per user
- **WHEN** a caller attempts to `run` while already at `DOCPIPE_MCP_MAX_CONCURRENT_RUNS_PER_USER` active MCP runs
- **THEN** the tool SHALL reject the submission with `RATE_LIMITED`

#### Scenario: Pre-orchestration failure updates run status to Failed
- **WHEN** an async worker fails during pre-execution validation or setup before orchestrator hooks run
- **THEN** the worker SHALL transition the job run record to `ExecutionStatus.FAILED` with a sanitized error message rather than leaving it in `Queued` or `Starting`

### Requirement: Run Observation and Grouped Failure Diagnostics (`observe`)
The server SHALL provide an `observe` tool to list recent job runs, inspect ordered per-node statistics and deduplicated failure reasons for a `job_run_id`, optionally attach to a live SSE watch loop (`wait=true`), and scrub any returned flow snapshots.

#### Scenario: Grouped failure diagnostics without raw logs
- **WHEN** a caller calls `observe(job_run_id=...)` on a run with multiple failed documents
- **THEN** the response SHALL preserve exact `ExecutionStatus` values, group identical errors into `{reason, count, sample_docs[:3]}`, respect payload caps, and include zero raw server or library log lines

#### Scenario: Disconnecting SSE watch does not cancel pipeline
- **WHEN** a client disconnects mid-stream during `run(wait=true)` or `observe(wait=true)`
- **THEN** the watch loop SHALL exit cleanly while the pipeline continues executing in the background

### Requirement: Idempotent Run Cancellation (`cancel`)
The server SHALL provide a `cancel` tool for `Role.EDITOR`+ callers that delegates to `JobManagementService.cancel_job_run()` and can be retried safely.

#### Scenario: Repeated cancel calls remain idempotent
- **WHEN** an authorized caller invokes `cancel(job_run_id=...)` twice on an active or already-canceling run
- **THEN** both calls SHALL succeed without error and return the previous and current `ExecutionStatus`

### Requirement: Companion Authoring Resources and Prompts
The server SHALL expose schema/template MCP resources (`docpipe://schema/authoring-flow`, `docpipe://schema/global-config`, `docpipe://templates/{rag-basic,quality-branching}`) and reusable workflow prompts (`author-flow`, `debug-failed-run`, `benchmark-configs`, `audit-flows`).

#### Scenario: Schema and template resources are readable
- **WHEN** an authenticated client reads `docpipe://schema/authoring-flow` or `docpipe://templates/rag-basic`
- **THEN** the server SHALL return valid JSON schema or authoring template content

### Requirement: Server Log Isolation and Sanitized Error Contract
The server SHALL NOT forward Python application/library logging to MCP notifications or tool responses and SHALL return all tool errors as sanitized, secret-scrubbed `{code, message, hint}` payloads.

#### Scenario: Errors redact credentials and omit tracebacks
- **WHEN** a tool fails on a flow containing credentials or raises an internal exception
- **THEN** the error payload SHALL contain `{code, message, hint}` with credentials scrubbed and zero Python stack traces or raw host paths
