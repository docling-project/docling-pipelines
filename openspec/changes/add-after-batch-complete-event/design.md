# Design: `after_batch_complete` event

## Where a batch runs

Every batch runs through `PrefectEngine.__flow_impl`:

- Thread-pool strategy: `batch_outer_flow_impl` → `batch_subflow_task` → inner Prefect flow wrapping `__flow_impl`.
- Work-pool strategy: `batch_subflow` (worker process) → `execute_operator_flow` → `__flow_impl`.
- Micro-batching off: `BatchManager.prepare_batches` still returns one `BatchInfo`, which takes the thread-pool path above.

`StreamingOrchestrator` has no batches and no flow execution event handler, so it is not changed.
`_reset_non_recoverable_docs_for_batch` and `_merge_non_recoverable_docs` have no callers outside `__flow_impl`.

## Decisions

- **Wrapper, not re-indentation.** `__flow_impl` keeps its name and signature (Prefect wraps it and
  tests call it) and becomes a `try/finally` wrapper around the unchanged body, now `__run_batch`.
  The `finally` covers every exit: the success return, the fail-fast raise, any unexpected exception,
  and the ingest-only early return (reported as `success=True`).
- **Called from the engine.** The engine already reaches into the orchestrator for batch bookkeeping;
  the orchestrator has no per-batch hook, and adding one is out of scope. So the engine calls
  `self.orchestrator.flow_execution_event_handler.after_batch_complete(...)` directly.
- **Ordering.** The event fires last: after `save_metadata_for_incremental_update` and
  `_reset_non_recoverable_docs_for_batch` on success, and after the reset (but before the exception
  leaves the batch) on failure. The handler sees a batch whose work and bookkeeping are complete,
  and the reset never depends on the handler.
- **Success without micro-batching.** With micro-batching off and `continue_on_batch_failure` true, a
  node failure sets `job_status = FAILING` but the batch returns instead of raising, and the run then
  ends FAILED. There is only one batch in that mode, so the engine reports `success=False` when
  `job_status` is `FAILING` after the batch returns. With micro-batching on, a failed batch already
  raises, and `job_status` can be changed by another batch, so it is not read there.
- **Cancellation reports success.** A cancelled batch skips its remaining nodes and returns without
  raising, and the engine reports `success=True`. Cancellation is a user action, not a platform
  failure, so it is not reported as one. Handlers that need to tell a cancelled batch apart can
  check the job status.
- **Handler errors.** Caught as `Exception` around the handler call only and logged with
  `exc_info=True`. Because the call sits in `finally`, the batch's own exception is re-raised after it.
