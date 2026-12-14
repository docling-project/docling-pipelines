# Spec Delta

## MODIFIED Requirements

### Requirement: Existing event contract and direct routing

The listener SHALL retain the existing five-field `InputEvent` contract, whose `operation` is `create`, `update`, or
`delete`, and its JSON Schema validation. `EventDispatchService` SHALL resolve routing keys case-insensitively through
`EventMappingService`, load and compile the mapped saved flow from `FlowService`, and invoke
`StreamingOrchestrator.execute()` in process with the event, without inspecting the operation or the flow's nodes.
Event execution SHALL NOT require `DOCPIPE_API_BASE_URL`, submit an HTTP job run, or interpret a job-run response.

#### Scenario: Mapping dispatches directly in process
- **WHEN** a valid event maps to a saved authoring or Elyra flow
- **THEN** its mapped saved flow executes synchronously in process without an HTTP job-run submission

#### Scenario: API URL is absent
- **WHEN** event streaming runs without `DOCPIPE_API_BASE_URL`
- **THEN** file events execute directly in process without an API URL dependency

#### Scenario: Delete event is dispatched like any other
- **WHEN** a valid event with operation `delete` maps to a saved flow
- **THEN** the dispatch service passes the event to the flow exactly as it does a `create` event, and the flow's operators decide what to do with it

### Requirement: One active event per listener

Each listener SHALL poll one record, validate it, execute its mapped flow synchronously on a single dedicated worker
thread while the consumer thread waits, log the outcome, and attempt its offset commit on the consumer thread before
polling for the next record. The application SHALL NOT accumulate an event work queue or run two events at once.

#### Scenario: Several messages are available
- **WHEN** multiple events are queued in Kafka
- **THEN** the listener processes and commits each record sequentially before polling the next record

#### Scenario: Worker still running after a timeout
- **WHEN** a timed-out event's worker has not finished
- **THEN** the listener does not start another event while that worker runs

### Requirement: Invalid events are reported and skipped

Messages that fail deserialization or `InputEvent` schema validation SHALL be logged with Kafka context and published
to the dead-letter topic as placeholder events without invoking flow execution. The listener SHALL commit the offset
only after the dead-letter publication succeeds and then continue processing subsequent messages. Kafka consumer error
records SHALL be logged and skipped without committing.

#### Scenario: Invalid event precedes a valid event
- **WHEN** a malformed event is followed by a valid event
- **THEN** the malformed event is logged with Kafka context, dead-lettered as a placeholder, and committed before the valid event executes

#### Scenario: Broker error message is received
- **WHEN** Kafka polling yields a message with a consumer error
- **THEN** the error is logged and no flow execution, dead-letter publication, or offset commit is attempted for that record

### Requirement: Commit terminal dispatch outcomes

Automatic commits (`enable.auto.commit`) and automatic offset storage (`enable.auto.offset.store`) SHALL remain
disabled. The listener SHALL attempt a synchronous message-specific offset commit after a dispatch completes, and after
a failed dispatch only once its dead-letter publication has succeeded. It SHALL NOT retry a failed dispatch. If the
dead-letter publication fails, the listener SHALL NOT commit that record.

#### Scenario: Dispatch completes or fails before commit
- **WHEN** `EventDispatchService.dispatch()` finishes without error, or fails and its dead-letter publication succeeds
- **THEN** the listener logs the outcome and commits that message synchronously afterward

#### Scenario: Dispatch fails once
- **WHEN** a dispatch raises an error
- **THEN** the event is dead-lettered without a second attempt

#### Scenario: Dead-letter publication fails
- **WHEN** dispatch has failed and the dead-letter publication fails
- **THEN** the listener does not commit the record, logs the failure, and the record is redelivered

### Requirement: Cooperative stop and non-blocking shutdown

`KafkaEventListener` SHALL check for a stop request before polling, after polling, and after validation before
dispatching, leaving unstarted records uncommitted. `stop()` SHALL be awaitable, stop polling at once, and wait off the
event loop for the one active event cycle: the event finishes and commits, or it reaches the per-event timeout, is
dead-lettered, and commits. The wait SHALL be bounded by `DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS`, which SHALL be a finite
positive number greater than the per-event execution timeout and defaults to that timeout plus 30 seconds. When the
bound elapses first, `stop()` SHALL leave the active record uncommitted, close the consumer, and log the abandoned
record. The consumer SHALL be closed on the consume thread whenever the consume loop exits.

#### Scenario: Stop arrives before execution starts
- **WHEN** a stop is requested before polling or after poll and before dispatch
- **THEN** the listener skips execution, does not commit the unstarted record, closes the consumer, and exits

#### Scenario: Stop awaits thread join without blocking event loop
- **WHEN** `stop()` is awaited on a started listener while an event is executing
- **THEN** no further record is polled, the event finishes and commits, and the thread join runs off the event loop

#### Scenario: Event times out during shutdown
- **WHEN** `stop()` is awaited and the active event reaches the per-event timeout
- **THEN** the event is dead-lettered and committed, no further record is polled, and the listener exits

#### Scenario: Stop timeout elapses first
- **WHEN** the stop timeout elapses while the dead-letter publication or commit is still not complete
- **THEN** `stop()` returns, the record stays uncommitted for redelivery, the consumer is closed, and the abandoned record is logged

#### Scenario: Default stop timeout
- **WHEN** the stop timeout is not set
- **THEN** it is the per-event execution timeout plus 30 seconds

#### Scenario: Invalid stop timeout
- **WHEN** the setting is zero, negative, not a number, or not greater than the per-event execution timeout
- **THEN** startup fails with a message naming the setting

#### Scenario: Process is killed before the active event commits
- **WHEN** the process is terminated before the active event's offset is committed
- **THEN** the event remains uncommitted and is redelivered to the group

## ADDED Requirements

### Requirement: Dead-letter publication
The listener SHALL publish an event that cannot be processed to a configured dead-letter topic, `DOCPIPE_EVENT_DLQ_TOPIC`, defaulting to the input topic name plus `.dlq`. The record SHALL be a valid `InputEvent` under the input topic's JSON Schema, keep the original key, and carry the headers `x-source-topic`, `x-source-partition`, `x-source-offset`, `x-failed-at`, `x-error-class`, and `x-error-message`, with the error class and message sanitized.

#### Scenario: Dead-letter record content
- **WHEN** an event is dead-lettered
- **THEN** the record is a schema-valid `InputEvent` under the original key and carries the source coordinates and a sanitized error

#### Scenario: Default dead-letter topic
- **WHEN** no dead-letter topic is configured
- **THEN** the listener uses the input topic name followed by `.dlq`

#### Scenario: Error text contains sensitive detail
- **WHEN** the underlying error message includes a path, URI, credential, or stack trace
- **THEN** the dead-letter headers contain only the sanitized class and message, without any of them

### Requirement: Placeholder events for undecodable messages
When a message cannot be deserialized or fails schema validation, the listener SHALL log the error with its Kafka context and publish a schema-valid placeholder `InputEvent` to the dead-letter topic, built from the fields that could be recovered. The placeholder SHALL use the reserved routing key `__dlq_unparseable__`, which `EventMappingService` SHALL NOT resolve, and carry `x-dlq-placeholder` set to `true`, the source coordinates, and a sanitized error.

#### Scenario: Message is not valid JSON
- **WHEN** a record's bytes cannot be parsed
- **THEN** a placeholder is dead-lettered with the reserved routing key, the source coordinates, and a sanitized error, and the offset is committed after delivery

#### Scenario: JSON with a schema violation
- **WHEN** a record parses as JSON but fails schema validation
- **THEN** the placeholder keeps the valid fields it can recover and records any recovered routing key in `x-original-routing-key`

#### Scenario: Placeholder is never dispatched
- **WHEN** a placeholder is read back from the dead-letter topic and routed
- **THEN** its routing key matches no mapping and no flow runs

### Requirement: Placeholder carries bounded raw bytes
A placeholder SHALL include up to 16 KiB of the original value in the header `x-raw-value`, with `x-raw-value-size` giving the original size and `x-raw-value-truncated` stating whether bytes were cut, so the record cannot exceed the broker's message size limit.

#### Scenario: Oversized malformed record
- **WHEN** an undecodable record is larger than 16 KiB
- **THEN** the placeholder holds the first 16 KiB, reports the original size, marks it truncated, and is published without a size error

### Requirement: Per-event execution timeout
The consumer's maximum poll interval SHALL be configurable through `KAFKA_MAX_POLL_INTERVAL_MS`. The listener SHALL enforce `DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS` per event, a positive value strictly below that interval that defaults to eighty percent of it, and SHALL reject any other value at startup. When the timeout elapses, the listener SHALL signal cancellation, dead-letter the event, and commit it.

#### Scenario: Slow event
- **WHEN** an event runs past the per-event timeout
- **THEN** the listener signals cancellation, publishes the event to the dead-letter topic, commits it, and stays in the consumer group

#### Scenario: Timeout not below the poll interval
- **WHEN** the per-event timeout is not strictly below the maximum poll interval
- **THEN** startup fails with a message naming the setting

#### Scenario: Worker does not leave its operator
- **WHEN** the worker is still running after a short grace window with partitions paused and polling continuing
- **THEN** the listener stops its loop and reports itself failed instead of starting another event

### Requirement: Rebalance handling
The listener SHALL use the `cooperative-sticky` partition assignment strategy and SHALL register separate handlers for revoked and lost partitions that log the affected partitions. A commit rejected because the member no longer owns the partition SHALL be logged and not treated as a failure of the event. A seek rejected for the same reason SHALL be logged without ending the loop.

#### Scenario: Partition revoked
- **WHEN** a rebalance revokes a partition
- **THEN** the listener logs it and continues with the partitions it still owns

#### Scenario: Partition lost
- **WHEN** partitions are lost without a clean revoke
- **THEN** the lost handler logs them and no commit is attempted for them

#### Scenario: Member evicted during a long flow
- **WHEN** a flow runs longer than the poll interval, the group reassigns the partition, and the flow then finishes
- **THEN** the commit is rejected, the rejection is logged, the listener keeps polling, and any duplicate processing by the new owner relies on idempotent ingest

### Requirement: Safe offset repositioning after a failed publication
When the listener seeks back to a record after a failed dead-letter publication, it SHALL tolerate a seek rejected because partitions were reassigned in the meantime, log the condition, and continue polling. It SHALL NOT crash the consume loop.

#### Scenario: Rebalance after a failed dead-letter publication
- **WHEN** a rebalance revokes the partition after the dead-letter publication failed
- **THEN** the seek failure is logged, the listener keeps polling, and the record is redelivered to its new owner

### Requirement: Kafka and Schema Registry connection security
The listener SHALL read TLS, SASL, and Schema Registry authentication settings from the environment through one shared builder and apply them to its consumer, producer, and registry client. It SHALL fail startup with a clear message for an unsupported or incomplete combination and SHALL NOT log credential values.

#### Scenario: Secured cluster
- **WHEN** SASL and TLS settings and registry credentials are provided
- **THEN** the listener connects to the secured cluster and registry

#### Scenario: Incomplete credentials
- **WHEN** a SASL mechanism is configured without a username or password
- **THEN** startup fails with a message that names the missing setting and does not print any secret

### Requirement: Listener liveness reporting
When event streaming is enabled, the `/health` endpoint SHALL report an unhealthy status with HTTP 503 whenever the listener thread is not alive or the listener has reported itself failed. When event streaming is disabled, `/health` SHALL behave as before.

#### Scenario: Listener thread dies
- **WHEN** the listener thread terminates unexpectedly
- **THEN** `/health` returns HTTP 503 with an unhealthy status

#### Scenario: Event streaming disabled
- **WHEN** event streaming is not enabled
- **THEN** `/health` returns the same healthy response as before

### Requirement: Standalone ingest worker
The package SHALL provide an entrypoint that runs the listener without the REST API, available both as a console script and as a runnable module, because the Docker image installs no console scripts. The worker SHALL initialize logging, secret providers, the audit logger, and custom-operator setup as the API process does, SHALL drain the active event and exit with status zero on SIGTERM or SIGINT, and SHALL exit nonzero if the listener stops unexpectedly.

#### Scenario: Graceful termination
- **WHEN** the worker receives SIGTERM during an event
- **THEN** it finishes that event and its commit, or dead-letters it at the timeout, closes the consumer, and exits with status zero

#### Scenario: Listener dies
- **WHEN** the listener thread stops without a stop request
- **THEN** the worker exits with a nonzero status

#### Scenario: Secrets resolve in the standalone worker
- **WHEN** the worker starts with a flow whose configuration references a secret provider
- **THEN** the provider is initialized before the first event so the flow's secrets resolve as they do under the API

#### Scenario: Started from the slim image
- **WHEN** the worker is started with the module entrypoint in an image without installed console scripts
- **THEN** it runs identically to the console script

### Requirement: Shared event mapping storage
When global storage is configured for Postgres, event mappings SHALL be persisted in Postgres so that multiple listeners resolve the same mappings without a shared local disk. The storage settings SHALL be read through the shared configuration loader, not by parsing the configuration file separately, and the Postgres settings SHALL be honored.

#### Scenario: Two replicas share mappings
- **WHEN** a mapping is created through the API and two listeners are running against the same Postgres
- **THEN** both listeners resolve the same flow for that routing key

### Requirement: Dead-letter documentation stays generic
The event streaming guide SHALL document the dead-letter topic, its headers, the placeholder marker, and the rule that a dead-lettered record can be overtaken by a later record of the same key, so a replay compares `x-source-offset` with later records. It SHALL leave application-specific retry and replay procedures to the owning application's own documentation.

#### Scenario: Reader looks up the dead-letter format
- **WHEN** an operator reads the guide
- **THEN** it lists the headers, explains the placeholder marker, and warns about out-of-order replay without naming any application
