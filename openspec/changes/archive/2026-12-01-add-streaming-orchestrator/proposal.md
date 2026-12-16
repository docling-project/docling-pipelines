# Proposal

## Table of Contents

- [Why](#why)
- [What Changes](#what-changes)
- [Scope](#scope)
- [Capabilities](#capabilities)
- [Non-goals](#non-goals)
- [Impact](#impact)

## Why

File events previously submitted asynchronous HTTP job runs and committed Kafka offsets before document processing
completed. Direct, synchronous execution removes per-event job tracking and makes acknowledgement follow the
pipeline's terminal outcome.

## What Changes

- Replace event-to-HTTP job submission with direct, synchronous execution of saved flows through `StreamingOrchestrator`
  and `GraphExecutionEngine`. The complete deliverable list and limits are defined in [Scope](#scope).
- **BREAKING** for event-streaming consumers: `dispatch()` signals completed processing (`None`) instead of returning a
  job-run response; event processing produces no job-run history, report, snapshot, or cancellation handle. Kafka
  commits happen synchronously after dispatch completes or fails instead of after HTTP acceptance. Existing REST job-run
  request/response contracts are retained.

## Scope

This section is the authoritative scope boundary for `add-streaming-orchestrator`. Only S01-S08 below are included.
The spec deltas define acceptance within this boundary; design decisions, task edits, reference material, and
backlog entries cannot independently expand it.

### In scope

- **S01 - Saved-flow preparation:** Load and compile existing authoring/Elyra definitions per event. Validate the
  executable DAG structure (`StreamFlowValidator`: nonempty DAG, valid node IDs/operator names, unique IDs, valid edge
  endpoints, acyclicity via topological sort, one ingest root, branch/merge link integrity) and propagate per-node
  feature metadata via `FlowValidator.propagate_features_per_node()` without running full operator validation.
- **S02 - Event input and configuration:** Pass the validated create/update `InputEvent` to `ingest_source` with
  `force_ingest=true`, preserving configuration precedence (`global_config` < `node.config` < `global_config` override <
  runtime `params`) and resolving Vault references in stored configuration without resolving literal runtime event
  values.
- **S03 - Existing operator execution:** Run the DAG sequentially with Arrow tables in memory. Preserve configured
  output feature drops/renames (including empty-branch schema renames), branch selection by `branch_id` and
  `metadata["branches"][route]["result_index"]`, merge inputs keyed by `input_links` `link_name`, and empty-input
  skip/merge pass-through behavior. Propagate raised exceptions and operator-reported failures (`NODE_STATUS` failed or
  `COMPLETED_WITH_ERRORS`, `FAILED_DOCS_COUNT > 0`, or non-empty `FAILED_DOCS`) wrapped in
  `FlowExecutionFailedException` with node context, stopping remaining execution in that attempt.
- **S04 - Attempt lifecycle:** Construct fresh operator instances per attempt, clear the in-memory `OutputBuffer` and
  invoke `operator.cleanup()` in `finally` (logging cleanup failures without masking the processing outcome), and retain
  configured sink writes without creating tracked job runs or batch finalization artifacts.
- **S05 - Direct integration:** Wire `KafkaEventListener`, `EventDispatchService`, `EventMappingService`, `FlowService`,
  and `StreamingOrchestrator` in `EventStreamingFactory`. Remove `DOCPIPE_API_BASE_URL` and HTTP job-run submission.
- **S06 - Event handling policy:** Process one event at a time synchronously on the listener thread, log completion and
  failure with event and Kafka record context, commit message offsets synchronously after dispatch finishes or an
  invalid event is rejected, and skip Kafka consumer error records without committing.
- **S07 - Cooperative stop:** Check `_stop_event` before polling, after polling, and after validation before dispatch;
  leave unstarted post-poll records uncommitted; close the consumer in `finally`; and join the listener thread via
  `asyncio.to_thread(self._thread.join, 5.0)` during `stop()` without blocking the asyncio event loop.
- **S08 - Verification and documentation:** Unit test the streaming graph/orchestrator, validator, output buffer,
  dispatch service, factory, Kafka listener, and API startup opt-in; update `docs/guides/EVENT_STREAMING_GUIDE.md` for
  synchronous in-process execution; run `openspec validate add-streaming-orchestrator --strict`. Follow-up enhancements
  and deferred safeguards are tracked in [the deferred backlog](design.md#deferred-backlog) and GitHub issue `#793`.

### Scope control

- Every implementation or validation task maps to S01-S08. Unimplemented enhancements and safeguards are recorded in
  [the deferred backlog](design.md#deferred-backlog) and tracked in GitHub issue `#793` (with outbound notifications in
  `#553`).
- Completion means delivering S01-S08 as scoped above and syncing `backend/streaming-orchestrator` and
  `backend/event-stream-processing` to `openspec/specs/`.

## Capabilities

### New Capabilities

- `backend/streaming-orchestrator`: Saved-flow preparation and document-bound in-memory DAG execution with existing
  operators, isolated attempt state, resource cleanup, and completion/failure signalling without job tracking.
- `backend/event-stream-processing`: Direct event routing, sequential listener execution, diagnostics, offset
  acknowledgement, and cooperative stop behavior.

### Modified Capabilities

None. `backend/flow-execution-engine` continues to govern `FlowExecutor` and the batch entrypoints;
`backend/flows-api`, `backend/job-runs-api`, `backend/ededup-operator`, and `backend/package-operator-loading` retain
their existing contracts.

## Non-goals

- Deferred enhancements and safeguards in [the deferred backlog](design.md#deferred-backlog) (tracked in `#553` and
  `#793`), including bounded retries (`DOCPIPE_EVENT_MAX_RETRIES`), unbounded shutdown drain, orchestrator-free
  `FlowValidator` propagation mode, `memmap_threshold=0` enforcement, `SessionInfo` scoping, multi-table
  concatenation for non-branching nodes, empty-content row filtering, and end-to-end dispatch-to-sink integration tests.
- Durable streaming run records, job reporting, cancellation APIs, micro-batching, and batch finalization.
- New source-provider reference semantics, event operations, mapping CRUD routes, or sink persistence contracts.

## Impact

**Layer: backend-only.** Primary changes are under `core/orchestration/streaming/`, `core/event_streaming/`,
`core/operators/abstract_operator.py`, `core/orchestration/python/python_operator_executor.py`,
`core/constants/constants.py`, `core/constants/operator_constants.py`, `deployments/docker/event-streaming/`,
`docs/guides/EVENT_STREAMING_GUIDE.md`, and unit tests.

There are no changes to `/ui` routing, BFF routes, Redux slices, Carbon components, or SCSS modules.
