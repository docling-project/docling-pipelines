# Proposal: Add an `after_batch_complete` flow execution event

## Why

Code that embeds docpipe (for example, usage metering in a host service) needs to run when a batch
finishes. The flow execution event handler has no batch-end event today. The only batch-end hooks
are two private orchestrator methods, `_reset_non_recoverable_docs_for_batch` and
`_merge_non_recoverable_docs`. The first runs on both the success and failure paths and cannot
tell them apart; the second runs on the success path only. Callers should not have to override
private methods to observe a batch ending.

## What Changes

- `AbstractFlowExecutionEventHandler` gains a non-abstract `after_batch_complete(*, global_config, success)`
  method. Its default does nothing, so existing handler subclasses and test doubles keep working.
  `FlowExecutionEventHandler` declares the same no-op next to `after_batches_prepared`.
- `PrefectEngine.__flow_impl`, which runs one batch, calls the orchestrator's handler exactly once
  per batch from a `finally` block: `success=False` when anything raised, or when micro-batching is off
  and a node failed (that batch returns without raising in continue mode, but the run ends FAILED).
  `success=True` otherwise. The batch's own `global_config` is passed unchanged, so it carries `BATCH_ID`
  and `BATCH_NUM` when micro-batching is on.
- An exception from a handler override is logged as a warning with its traceback and does not
  change the batch result. The batch's own exception, if any, still propagates.

## Layers Affected

Backend only: the flow execution event handler and the Prefect engine. No REST route, DTO, flow JSON
field, operator, or frontend change.

## Non-goals

- No metering, usage, or ledger logic.
- No new `AbstractOrchestrator` method; the existing private methods are unchanged.
- No way to inject a custom handler into Prefect work-pool workers. Those workers build their own
  orchestrator with the default handler, so an override set in the parent process does not run there.
