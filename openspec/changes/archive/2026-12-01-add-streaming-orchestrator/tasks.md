# Tasks

All work below reflects the reconciled S01-S08 scope delivered on `main` (PRs `#523`, `#525`, `#530`, plus documentation
alignment). Items deferred to follow-up implementation are tracked in [the deferred backlog](design.md#deferred-backlog)
and GitHub issue `#793`.

| Task group | Scope coverage |
| --- | --- |
| 1. Saved-flow preparation and metadata | S01 |
| 2. Attempt configuration and operator invocation | S02-S04 |
| 3. Sequential DAG execution and route behavior | S03 |
| 4. Direct dispatch and composition | S05 |
| 5. Listener event handling and acknowledgement | S06 |
| 6. Listener stop and startup opt-in | S07 |
| 7. Verification and documentation | S08 |

## 1. Saved-flow preparation and metadata

- [x] 1.1 [backend] Add `core/orchestration/streaming/` package structure (`StreamingOrchestrator`, `FlowBuilder`,
  `StreamFlowValidator`, `FlowGraph`, `OutputBuffer`, `GraphExecutionEngine`).
- [x] 1.2 [backend] Load isolated flow definitions through `FlowService` and reuse `AuthoringFlow`/`AuthoringCompiler`
  and `ElyraConverter`, rejecting missing or unknown formats (`#525`).
- [x] 1.3 [backend] Implement `StreamFlowValidator` structural/graph checks and topological ordering via
  `FlowBuilder.sort_graph()` (nonempty DAG, valid UUIDs/names, unique IDs, valid edges, acyclicity, single ingest
  root, branch/merge link consistency) regardless of `disable_validation` (`#523`, `#525`).
- [x] 1.4 [backend] Resolve operator classes through `OperatorFactoryProvider.get_operator_factory(PYTHON)` (`#523`).
- [x] 1.5 [backend] Deep-copy flow definitions and populate per-node `available_features` in `FlowBuilder._flow_enrich()`
  via `FlowValidator.propagate_features_per_node()` (`#525`, `#530`). *(Orchestrator-free propagation mode deferred to
  `STR-011` / `#793`.)*

## 2. Attempt configuration and operator invocation

- [x] 2.1 [backend] Preserve `global_config < node.config < global_config override < runtime params` precedence and
  resolve Vault references in stored config before merging literal runtime parameters (`#525`).
- [x] 2.2 [backend] Inject `input_event` and `force_ingest=True` for ingest single-file binding (`#525`). *(Forced
  `memmap_threshold=0` and `SessionInfo` scoping deferred to `STR-012` / `#793`.)*
- [x] 2.3 [backend] Invoke operators directly on in-memory PyArrow tables and apply `OperatorUtils` feature drops and
  renames (including empty-branch schema renames) in `GraphExecutionEngine._prepare_output()` (`#523`, `#530`).
- [x] 2.4 [backend] Convert raised operator exceptions and operator-reported failures (`FAILED`, `COMPLETED_WITH_ERRORS`,
  `FAILED_DOCS_COUNT > 0`, `FAILED_DOCS`) into contextual `FlowExecutionFailedException` (`#523`, `#525`).
- [x] 2.5 [backend] Clear `OutputBuffer` and call `operator.cleanup()` for all constructed operators in `finally`,
  logging cleanup errors without replacing the execution outcome (`#530`).

## 3. Sequential DAG execution and route behavior

- [x] 3.1 [backend] Execute linear flows in topological dependency order and signal completion by returning `None` (`#523`).
- [x] 3.2 [backend] Resolve branching outputs by `branch_id` and validated `metadata["branches"][branch_id]["result_index"]`
  (`#523`, `#530`).
- [x] 3.3 [backend] Supply multi-input merge tables keyed by compiled `input_links` `link_name` (`#523`).
- [x] 3.4 [backend] Handle empty inputs (`num_rows == 0`) on linear and branching nodes by skipping execution and emitting
  empty route metadata so sibling branches and merges resolve cleanly (`#523`, `#530`).
- [x] 3.5 [backend] Stop all remaining nodes after an attempt failure while still running cleanup (`#523`, `#530`).

## 4. Direct dispatch and composition

- [x] 4.1 [backend] Inject `StreamingOrchestrator` and `FlowService` into `EventDispatchService`, replacing HTTP job-run
  submission (`#525`).
- [x] 4.2 [backend] Wire `EventMappingService`, `FlowService`, and `StreamingOrchestrator` in `EventStreamingFactory`
  without job-management/statistics construction (`#525`).
- [x] 4.3 [backend] Remove `DOCPIPE_API_BASE_URL` from `EnvironmentVariables` and `deployments/docker/event-streaming/` (`#525`).
- [x] 4.4 [backend] Update `docs/guides/EVENT_STREAMING_GUIDE.md` to reflect synchronous in-process execution,
  log/sink verification, and post-dispatch offset commits.

## 5. Listener event handling and acknowledgement

- [x] 5.1 [backend] Retain `InputEvent` schema validation, case-insensitive mapping resolution, one-at-a-time sequential
  execution, and separate handling of invalid events vs. Kafka consumer errors (`#525`). *(Bounded retries via
  `DOCPIPE_EVENT_MAX_RETRIES` deferred to `STR-009` / `#793`.)*
- [x] 5.2 [backend] Retain manual synchronous record commits (`enable.auto.commit=False`, `enable.auto.offset.store=False`)
  after dispatch completion/failure and invalid events, logging commit exceptions and partition errors separately (`#525`).

## 6. Listener stop and startup opt-in

- [x] 6.1 [backend] Check `_stop_event` before polling and after poll/validation before dispatch, leave unstarted records
  uncommitted, close consumer in `finally`, and await `asyncio.to_thread(self._thread.join, 5.0)` in `stop()` (`#525`).
  *(Unbounded drain until thread exit deferred to `STR-010` / `#793`.)*
- [x] 6.2 [backend] Preserve `DOCPIPE_EVENT_STREAMING_ENABLED` opt-in startup and API lifespan shutdown (`#525`).

## 7. Verification and documentation

- [x] 7.1 [backend] Add unit test suites for `StreamingOrchestrator`, `StreamFlowValidator`, `OutputBuffer`,
  `EventDispatchService`, `EventStreamingFactory`, `KafkaEventListener`, and API startup (`#523`, `#525`, `#530`).
- [x] 7.2 [backend] Run `openspec validate add-streaming-orchestrator --strict`, verify alignment with `main`, and sync
  and archive the change.
