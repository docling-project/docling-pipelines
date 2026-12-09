# Spec Delta

## Purpose

Batch completion event for the flow execution engine. It defines when the flow execution event
handler is told that a batch finished and what it receives.

## ADDED Requirements

### Requirement: Batch completion reported to the flow execution event handler
The engine SHALL call `flow_execution_event_handler.after_batch_complete(global_config=..., success=...)`
exactly once for every batch it runs, including the single batch of a run with micro-batching off.
`success` SHALL be `False` when the batch raised, or when micro-batching is off and a node failed.
It SHALL be `True` otherwise.
`global_config` SHALL be the batch's own configuration, passed unchanged. The default handler
implementation SHALL do nothing.

#### Scenario: Successful batch
- **WHEN** a batch finishes and its results and incremental metadata are saved
- **THEN** `after_batch_complete` is called once with `success=True`, after the metadata is saved

#### Scenario: Failed batch
- **WHEN** a batch ends in the fail-fast or failed-batch branch
- **THEN** `after_batch_complete` is called once with `success=False` and `FlowExecutionFailedException` is still raised from the batch

#### Scenario: Node failure without micro-batching in continue mode
- **WHEN** micro-batching is off, `continue_on_batch_failure` is true, and a node fails, so the batch returns without raising
- **THEN** `after_batch_complete` is called once with `success=False`

#### Scenario: Cancelled batch
- **WHEN** the user cancels the job while a batch runs, so the batch skips its remaining nodes and returns without raising
- **THEN** `after_batch_complete` is called once with `success=True`, because the cancellation came from the user and not from a failure

#### Scenario: Unexpected exception in a batch
- **WHEN** an exception escapes the batch before the success or failure branch, for example while waiting on tasks
- **THEN** `after_batch_complete` is called once with `success=False` and the original exception propagates

#### Scenario: Micro-batched run
- **WHEN** a flow runs with micro-batching enabled and N batches
- **THEN** `after_batch_complete` is called N times, each with the batch's `BATCH_ID` and `BATCH_NUM` in `global_config`

#### Scenario: Run without micro-batching
- **WHEN** a flow runs with micro-batching disabled
- **THEN** `after_batch_complete` is called once and `global_config` has no `BATCH_ID`

#### Scenario: Handler without an override
- **WHEN** a handler subclass does not define `after_batch_complete`
- **THEN** the inherited no-op runs and the batch behaves as before

### Requirement: Handler errors do not change the batch result
An exception raised by `after_batch_complete` SHALL be logged as a warning with its traceback and
SHALL NOT change the batch result or replace the batch's own exception.

#### Scenario: Handler override raises
- **WHEN** a handler override of `after_batch_complete` raises on an otherwise successful batch
- **THEN** a warning with the traceback is logged and the batch still succeeds
