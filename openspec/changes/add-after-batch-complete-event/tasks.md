# Tasks: Add an `after_batch_complete` flow execution event

## 1. Implementation

- [x] 1.1 [backend] Add the non-abstract no-op `after_batch_complete` to `AbstractFlowExecutionEventHandler`
- [x] 1.2 [backend] Add the same no-op to `FlowExecutionEventHandler` next to `after_batches_prepared`
- [x] 1.3 [backend] Wrap `PrefectEngine.__flow_impl` in `try/finally` and call the handler once per batch, logging handler errors
- [x] 1.4 [backend] Confirm no other engine or caller of the non-recoverable-docs methods runs a batch

## 2. Tests

- [x] 2.1 [backend] Unit tests on `__flow_impl`: success, failure branch, escaped exception, batch ids passed through, handler error, handler without override
- [x] 2.1a [backend] Unit test: node failure without micro-batching in continue mode reports `success=False`
- [x] 2.1b [backend] Unit test: a cancelled batch reports `success=True`
- [x] 2.2 [backend] Integration test through `DocpipeFlowManager` on the thread-pool path: once per micro-batch, once without micro-batching

## 3. Validation

- [x] 3.1 [backend] `openspec validate add-after-batch-complete-event --strict`
