# backend/event-stream-processing Specification

## Purpose

Route validated Kafka file events to synchronous in-process flow execution, with sequential processing, diagnostics,
explicit offset commits, and cooperative stop behavior.

## Requirements

### Requirement: Existing event contract and direct routing

The listener SHALL retain the existing five-field create/update `InputEvent` contract and JSON Schema validation.
`EventDispatchService` SHALL resolve routing keys case-insensitively through `EventMappingService`, load and compile
the mapped saved flow from `FlowService`, and invoke `StreamingOrchestrator.execute()` in process. Event execution
SHALL NOT require `DOCPIPE_API_BASE_URL`, submit an HTTP job run, or interpret a job-run response.

#### Scenario: Mapping dispatches directly in process
- **WHEN** a valid event maps to a saved authoring or Elyra flow
- **THEN** its mapped saved flow executes synchronously in process without an HTTP job-run submission

#### Scenario: API URL is absent
- **WHEN** event streaming runs without `DOCPIPE_API_BASE_URL`
- **THEN** file events execute directly in process without an API URL dependency

### Requirement: One active event per listener

Each listener SHALL poll one record, validate it, execute its mapped flow synchronously on the listener's consumer
thread, log the outcome, and attempt its offset commit before polling for the next record. The application SHALL NOT
accumulate an event work queue or spawn concurrent event workers.

#### Scenario: Several messages are available
- **WHEN** multiple events are queued in Kafka
- **THEN** the listener processes and commits each record sequentially before polling the next record

### Requirement: Invalid events are reported and skipped

Messages that fail deserialization or `InputEvent` schema validation SHALL be logged with Kafka context and skipped
without invoking flow execution. The listener SHALL attempt their offset commits and continue processing subsequent
messages. Kafka consumer error records SHALL be logged and skipped without committing.

#### Scenario: Invalid event precedes a valid event
- **WHEN** a malformed event is followed by a valid event
- **THEN** the malformed event is logged with Kafka context and committed before the valid event executes

#### Scenario: Broker error message is received
- **WHEN** Kafka polling yields a message with a consumer error
- **THEN** the error is logged and no flow execution or offset commit is attempted for that record

### Requirement: Commit terminal dispatch outcomes

Automatic commits (`enable.auto.commit`) and automatic offset storage (`enable.auto.offset.store`) SHALL remain
disabled. The listener SHALL attempt a synchronous message-specific offset commit after each dispatch completes or
fails, and after invalid-event rejection.

#### Scenario: Dispatch completes or fails before commit
- **WHEN** `EventDispatchService.dispatch()` finishes or raises an error
- **THEN** the listener logs the outcome and commits that message synchronously afterward

### Requirement: Commit failures remain visible and separate from processing

Commit exceptions and partition-level commit errors SHALL be logged with `event_id` and Kafka record context (`topic`,
`partition`, `offset`). A commit failure SHALL NOT trigger an immediate pipeline rerun for that record; the listener
SHALL continue consuming.

#### Scenario: Commit fails after dispatch
- **WHEN** synchronous offset commit raises an exception or returns a partition error
- **THEN** the commit error is logged with event and record context and the listener continues consuming without
  rerunning the pipeline immediately

### Requirement: Completion and failure diagnostics

`EventDispatchService` SHALL log completion with `event_id`, `flow_id`, `routing_key`, and `operation`.
`KafkaEventListener` SHALL log completion (`event_id`, `topic`, `partition`, `offset`) or failure exception with Kafka
context.

#### Scenario: Dispatch succeeds
- **WHEN** an event completes execution
- **THEN** completion logs include `event_id`, `flow_id`, `routing_key`, `operation`, and Kafka topic/partition/offset

#### Scenario: Routing or execution fails
- **WHEN** mapping lookup, flow loading, or streaming execution raises
- **THEN** the listener logs the exception with `event_id` and Kafka topic/partition/offset before committing

### Requirement: Cooperative stop and non-blocking shutdown

`KafkaEventListener` SHALL check `_stop_event` before polling, after polling, and after validation before
dispatching, leaving unstarted records uncommitted. `stop()` SHALL be awaitable, set `_stop_event`, join the listener
thread off the event loop with a 5-second timeout, and warn if the thread stays alive. Consumer closure SHALL run in
`_consume()`'s `finally` block.

#### Scenario: Stop arrives before execution starts
- **WHEN** `_stop_event` is set before polling or after poll and before `dispatch()`
- **THEN** the listener skips execution, does not commit the unstarted record, closes the consumer, and exits

#### Scenario: Stop awaits thread join without blocking event loop
- **WHEN** `stop()` is awaited on a started listener
- **THEN** `_stop_event` is set and `asyncio.to_thread(self._thread.join, 5.0)` runs off the event loop, logging a
  warning if the thread is still alive after the join timeout

### Requirement: Existing application and batch execution compatibility

Event streaming SHALL remain opt-in through `DOCPIPE_EVENT_STREAMING_ENABLED=true` and the optional `event-streaming`
dependency extra. Flow and mapping APIs SHALL retain their contracts, and explicit REST, CLI, and library runs SHALL
retain their existing job-tracking, validation, orchestrator-selection, and micro-batching behavior.

#### Scenario: Event streaming is disabled
- **WHEN** the application starts without `DOCPIPE_EVENT_STREAMING_ENABLED=true`
- **THEN** no Kafka consumer starts and Kafka settings and dependencies are not required
