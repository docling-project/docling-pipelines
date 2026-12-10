# Tasks: Add an `after_batch_complete` flow execution event

## 1. Implementation

- [x] 1.1 [backend] Add the non-abstract no-op `after_batch_complete` to `AbstractFlowExecutionEventHandler`
- [x] 1.2 [backend] Add the same no-op to `FlowExecutionEventHandler` next to `after_batches_prepared`
- [x] 1.3 [backend] Wrap `PrefectEngine.__flow_impl` in `try/finally` and call the handler once per batch, logging handler errors
- [x] 1.4 [backend] Confirm no other engine or caller of the non-recoverable-docs methods runs a batch
- [x] 1.5 [backend] Drop the `success` parameter after review; overrides decide the outcome from the job status
- [x] 1.6 [backend] Document in the handler docstring where an override reads the job status, the `has_batch_failed` case, and that the hook can run concurrently
- [x] 1.7 [backend] Log `single` instead of `None` when a handler fails and there is no `BATCH_NUM`

## 2. Tests

- [x] 2.1 [backend] Unit tests on `__flow_impl`: success, failure branch, escaped exception, batch ids passed through, handler error on a successful and a failed batch (traceback logged), handler without override
- [x] 2.1a [backend] Unit test: a cancelled batch still fires the hook once
- [x] 2.2 [backend] Integration test through `DocpipeFlowManager` on the thread-pool path: once per micro-batch, once without micro-batching

## 3. Validation

- [x] 3.1 [backend] `openspec validate add-after-batch-complete-event --strict`
