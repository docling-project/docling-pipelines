# Design

## Table of Contents

- [Context](#context)
- [Goals / Non-Goals](#goals--non-goals)
- [Decisions](#decisions)
- [Risks / Trade-offs](#risks--trade-offs)
- [Migration Plan](#migration-plan)
- [Deferred backlog](#deferred-backlog)

## Context

See [proposal.md](proposal.md) for motivation and scope.
The proposal's [Scope](proposal.md#scope) is authoritative. This design implements that boundary; the
[deferred backlog](#deferred-backlog) records future work and creates no implementation or acceptance obligations.

## Goals / Non-Goals

**Goals:**

- Reuse flow formats (`AuthoringCompiler`, `ElyraConverter`), operator discovery (`OperatorFactoryProvider`), feature
  propagation (`FlowValidator.propagate_features_per_node()`), and stateless operator utilities (`OperatorUtils`) without
  importing the batch job-management lifecycle into streaming execution.
- Execute mapped flows synchronously in process from `KafkaEventListener` through `EventDispatchService` and
  `StreamingOrchestrator`.
- Keep intermediate tables and constructed operators scoped to one execution attempt, with unconditional `cleanup()`.

**Non-Goals:**

- Turn `StreamingOrchestrator` into an `AbstractOrchestrator` implementation or register it in `OrchestratorFactory`.
- Invent job/run identifiers or emit batch job-run statistics.
- Add frontend components or SCSS modules.
- Implement the deferred enhancements and safeguards recorded in [the deferred backlog](#deferred-backlog).

## Decisions

### 1. Separate synchronous runtime and direct dispatch

Add `core/orchestration/streaming/` containing `StreamingOrchestrator`, `FlowBuilder`, `StreamFlowValidator`,
`FlowGraph`/`Node`/`Edge`, `OutputBuffer`/`OperatorOutput`, and `GraphExecutionEngine`.
`StreamingOrchestrator.execute(*, flow, params) -> None` builds the graph, sorts nodes topologically, and executes
them sequentially on the caller thread, raising `FlowExecutionFailedException` with node context on failure.

`EventDispatchService` receives `EventMappingService`, `FlowService`, and `StreamingOrchestrator`.
`dispatch(*, event) -> None` resolves the routing key mapping, loads and compiles the saved flow (`AuthoringFlow` /
`AuthoringCompiler` or `ElyraConverter`), passes `params={"input_event": event.model_dump(mode="json")}`, calls
`StreamingOrchestrator.execute()`, and logs completion with `event_id`, `flow_id`, `routing_key`, and `operation`.

### 2. Use existing application services and storage ports

`EventStreamingFactory` wires `FlowService` using `AssetRepositoryFactory.create_repository(asset_type=Flow)` and
constructs `EventMappingService` and `StreamingOrchestrator` without constructing job-management or statistics services.
Remove `DOCPIPE_API_BASE_URL` from `EnvironmentVariables` and the Docker Compose sample.

### 3. Prepare an isolated executable flow per attempt

`FlowBuilder.build_graph()` runs `StreamFlowValidator.validate_json()`, builds `FlowGraph`, runs
`StreamFlowValidator.validate_graph()` and `FlowBuilder.sort_graph()` (using `graphlib.TopologicalSorter`), and enriches
node configurations in `FlowBuilder._flow_enrich()`.

`FlowBuilder._flow_enrich()` deep-copies the runtime flow, computes each node's configuration with precedence
`global_config < operator.config < global_config[name | id | operator]`, resolves Vault references in stored config via
`resolve_value(stored_config)` before merging literal runtime `params`, sets `node_id`, `node_name`, and
`force_ingest=True`, and populates `available_features` on each node using
`FlowValidator(orchestrator=PythonOrchestrator()).propagate_features_per_node(...)`.

*(Note: Replacing `PythonOrchestrator()` with an orchestrator-free `FlowValidator` propagation mode is deferred under
`STR-011` / `#793`.)*

### 4. Execute Arrow tables sequentially without batch data-access wrappers

`GraphExecutionEngine` maintains an in-memory `OutputBuffer` keyed by node `UUID` and executes nodes in topological
order using `OperatorFactoryProvider.get_operator_factory(orchestrator=OrchestratorType.PYTHON)`:

- Ordinary nodes receive the single output table from their upstream parent (asserting `len(output.tables) == 1` when
  the parent is non-branching). If `input_table.num_rows == 0`, the node is skipped and emits an empty table with
  `COMPLETED` base metadata.
- Branching nodes resolve downstream inputs by `metadata["branches"][branch_id]["result_index"]`, validating both branch
  key presence and integer index bounds. When skipped for an empty input (`num_rows == 0`), the branching node emits an
  empty table with `branches` entries pointing to `result_index: 0` so downstream branches/merges resolve cleanly.
- Merge nodes construct `MergeOperator`, pass `tables={link_name: table}` built from `input_links`, and run
  `operator.transform(table=pa.table({}), tables=input_tables)`.
- `GraphExecutionEngine._prepare_output()` applies `OperatorUtils.drop_features_from_table` and
  `OperatorUtils.rename_features_and_save_original` (or schema-only `table.rename_columns` when `table.num_rows == 0`).
- `GraphExecutionEngine._raise_if_node_failed()` raises `FlowExecutionFailedException` if `NODE_STATUS` is `FAILED` or
  `COMPLETED_WITH_ERRORS`, `FAILED_DOCS_COUNT > 0`, or `FAILED_DOCS` is non-empty.

### 5. Attempt-scoped resources and unconditional cleanup

`GraphExecutionEngine.execute()` records every constructed operator in `self._operators`. In its `finally` block it
clears `self.output_buffer` and calls `operator.cleanup()` on each constructed operator, logging cleanup failures with
`logger.warning(..., exc_info=True)` without masking processing failures or skipping remaining operators.

### 6. Single-attempt listener loop, diagnostics, and cooperative stop

`KafkaEventListener._consume()` polls one record at a time with `enable.auto.commit=False` and
`enable.auto.offset.store=False`, checks `self._stop_event` before polling and again after deserialization/validation
before calling `dispatch()`, logs completion (`event_id`, `topic`, `partition`, `offset`) or failure exception, and
calls `_commit(consumer=consumer, message=message, event_id=event_id)` synchronously for valid and invalid records while
skipping Kafka consumer error records without committing.

`KafkaEventListener.stop()` sets `self._stop_event`, awaits `asyncio.to_thread(self._thread.join, 5.0)`, and logs a
warning if the thread remains alive after 5 seconds. The `finally` block in `_consume()` closes the consumer.

*(Bounded retries, unbounded shutdown drain, and the additional safeguards/enhancements below are deferred.)*

## Risks / Trade-offs

- **No automatic retries yet:** Transient operator or sink failures commit and skip the record (`STR-009` / `#793`).
- **5-second shutdown join timeout:** Long-running operators/sinks can outlive the 5s join in `stop()` (`STR-010` /
  `#793`).
- **Per-event `PythonOrchestrator` metadata construction and disk spill override:** `FlowBuilder._flow_enrich()`
  instantiates `PythonOrchestrator()` for feature propagation and does not force `memmap_threshold=0` or isolate
  `SessionInfo` (`STR-011`, `STR-012` / `#793`).

## Migration Plan

1. Merge the core runtime, factory wiring, and listener integration (`#523`, `#525`, `#530` — already landed on `main`).
2. Update `docs/guides/EVENT_STREAMING_GUIDE.md` to reflect synchronous in-process execution (with
   `deployments/docker/event-streaming/README.md` updated in PR `#780`).
3. Implement follow-up items in `#793` and `#553` as separate changes.

## Deferred backlog

All entries below are **deferred and unprioritized**. They are outside the current change's requirements, tasks,
acceptance criteria, and release gates. Promotion follows a separate OpenSpec change.

### STR-001 - Processing exceeds the Kafka poll interval

**Type:** Corner case and safeguard. **Status:** Deferred.

Synchronous processing can outlast `max.poll.interval.ms`, causing ownership loss and failed offset commits.

### STR-002 - Shared dependency outage consumes valid backlog

**Type:** Corner case and safeguard. **Status:** Deferred.

A shared source, model, or sink outage can fail successive valid events and commit past them.

### STR-003 - Compiled-flow caching

**Type:** Enhancement. **Status:** Deferred.

Cache prepared flows with invalidation when saved definitions, mappings, or operator availability change.

### STR-004 - Dead-letter routing and published completion events

**Type:** Enhancement. **Status:** Deferred (tracked in `#553`).

Add a Kafka producer for outbound event-state notifications and dead-letter routing.

### STR-005 - Selective model and resource warming

**Type:** Enhancement. **Status:** Deferred.

Reuse heavyweight model resources with event-state isolation, lazy initialization, and idle eviction.

### STR-006 - Concurrent processing and polling separation

**Type:** Enhancement. **Status:** Deferred.

Decouple polling from bounded worker execution while preserving partition ordering and offset progression.

### STR-007 - Retry or redelivery after partial sink writes

**Type:** Corner case and delivery guarantees. **Status:** Deferred.

Address idempotency and reconciliation when sink writes succeed before an offset commit fails.

### STR-008 - Forced termination during active processing

**Type:** Corner case and recovery. **Status:** Deferred.

Define bounded termination and crash-recovery semantics beyond cooperative stop.

### STR-009 - Configurable bounded retries and rich terminal diagnostics

**Type:** Enhancement. **Status:** Deferred (tracked in `#793`).

Add validated `DOCPIPE_EVENT_MAX_RETRIES`, immediate bounded retries around `EventDispatchService.dispatch()`, and
terminal retry/stage/flow/operator diagnostics with Kafka context.

### STR-010 - Cooperative unbounded draining shutdown

**Type:** Enhancement. **Status:** Deferred (tracked in `#793`).

Replace the 5-second `thread.join(5.0)` timeout in `KafkaEventListener.stop()` with an awaitable drain until the active
event, cleanup, and commit attempt complete and the listener thread exits.

### STR-011 - Orchestrator-free `FlowValidator` propagation mode

**Type:** Enhancement. **Status:** Deferred (tracked in `#793`).

Add propagation-only construction and full-validation entrypoint guards to `FlowValidator` so `FlowBuilder` no longer
instantiates `PythonOrchestrator()`.

### STR-012 - Streaming `memmap_threshold=0` enforcement and `SessionInfo` isolation

**Type:** Enhancement. **Status:** Deferred (tracked in `#793`).

Force `memmap_threshold=0` after node/global overrides and scope/restore `SessionInfo` (`flow_id`, `transaction_id`,
unset `job_id`/`job_run_id`) around streaming execution.

### STR-013 - Multi-table, empty-content, and source-filter skip parity

**Type:** Enhancement. **Status:** Deferred (tracked in `#793`).

Support schema-compatible multi-table concatenation for non-branching nodes, empty-content/zero-byte row filtering, and
correlated source-filter skip logging.

### STR-014 - End-to-end dispatch-to-sink integration tests

**Type:** Verification. **Status:** Deferred (tracked in `#793`).

Add integration tests covering saved authoring/Elyra flows + event mappings through `EventDispatchService`,
`StreamingOrchestrator`, branch/merge flows, and sink persistence.
