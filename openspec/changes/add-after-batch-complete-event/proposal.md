# Proposal: Add an `after_batch_complete` flow execution event

## Why

Code that embeds docpipe (for example, usage metering in a host service) needs to run when a batch
finishes. The flow execution event handler has no batch-end event today. The only batch-end hooks
are two private orchestrator methods, `_reset_non_recoverable_docs_for_batch` and
`_merge_non_recoverable_docs`. The first runs on both the success and failure paths; the second runs
on the success path only. Neither is public, and neither runs when an exception escapes the batch
before the failure branch. Callers should not have to override
private methods to observe a batch ending.

The event only reports that a batch ended. How it ended is left to the handler: the job status and
`global_config` are available to an override, and each consumer decides for itself what counts as a
success (for example, whether a user-cancelled batch is billed).

## What Changes

- `AbstractFlowExecutionEventHandler` gains a non-abstract `after_batch_complete(*, global_config)`
  method. Its default does nothing, so existing handler subclasses and test doubles keep working.
  `FlowExecutionEventHandler` declares the same no-op next to `after_batches_prepared`.
- `PrefectEngine.__flow_impl`, which runs one batch, calls the orchestrator's handler exactly once
  per batch from a `finally` block, whether the batch succeeded, failed, raised, or was cancelled. The
  batch's own `global_config` is passed unchanged, so it carries `BATCH_ID` and `BATCH_NUM` when
  micro-batching is on.
- An exception from a handler override is logged as a warning with its traceback and does not
  change the batch result. The batch's own exception, if any, still propagates.

## Layers Affected

Backend only: the flow execution event handler and the Prefect engine. No REST route, DTO, flow JSON
field, operator, or frontend change.

## Non-goals

- No metering, usage, or ledger logic.
- No `success` flag or other outcome from the engine; the override decides.
- No new `AbstractOrchestrator` method; the existing private methods are unchanged.
- No way to inject a custom handler into Prefect work-pool workers. Those workers build their own
  orchestrator with the default handler, so an override set in the parent process does not run there.
