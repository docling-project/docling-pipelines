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
  and the ingest-only early return.
- **Called from the engine.** The engine already reaches into the orchestrator for batch bookkeeping;
  the orchestrator has no per-batch hook, and adding one is out of scope. So the engine calls
  `self.orchestrator.flow_execution_event_handler.after_batch_complete(...)` directly.
- **Ordering.** The event fires last: after `save_metadata_for_incremental_update` and
  `_reset_non_recoverable_docs_for_batch` on success, and after the reset (but before the exception
  leaves the batch) on failure. The handler sees a batch whose work and bookkeeping are complete,
  and the reset never depends on the handler.
- **No outcome from the engine.** The hook takes only `global_config`. Reviewers preferred to keep
  the hook generic and let each override decide what a batch's end means. The override reads the
  in-memory job status from the orchestrator (`get_session_info().orchestrator.job_status`, or the
  reference passed to `before_flow_execution_start`). With micro-batching on and
  `continue_on_batch_failure` true, a failed batch leaves the job status unchanged; the override can
  check `orchestrator.has_batch_failed(batch_num=...)` for that case. The handler docstring says this.
- **Concurrency.** With micro-batching on, batches run on parallel threads and call the hook on the
  same handler instance, so overrides must be thread-safe. The handler docstring says this.
- **Handler errors.** Caught as `Exception` around the handler call only and logged with
  `exc_info=True`. Because the call sits in `finally`, the batch's own exception is re-raised after it.
  The warning names the batch by `BATCH_NUM`, or `single` when micro-batching is off and there is no
  batch number.
