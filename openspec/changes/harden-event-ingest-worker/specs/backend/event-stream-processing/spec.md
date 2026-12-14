# Spec Delta

## MODIFIED Requirements

### Requirement: Invalid events are reported and skipped

Messages that fail deserialization or `InputEvent` schema validation SHALL be logged with Kafka context and published
to the dead-letter topic without invoking flow execution. A deserialization failure SHALL be dead-lettered with the
raw message bytes and original key, because no decoded payload exists. The listener SHALL commit the offset only
after the dead-letter publication succeeds and then continue processing subsequent messages. Kafka consumer error
records SHALL be logged and skipped without committing.

#### Scenario: Invalid event precedes a valid event
- **WHEN** a malformed event is followed by a valid event
- **THEN** the malformed event is logged with Kafka context, dead-lettered, and committed before the valid event executes

#### Scenario: Broker error message is received
- **WHEN** Kafka polling yields a message with a consumer error
- **THEN** the error is logged and no flow execution, dead-letter publication, or offset commit is attempted for that record

### Requirement: Commit terminal dispatch outcomes

Automatic commits (`enable.auto.commit`) and automatic offset storage (`enable.auto.offset.store`) SHALL remain
disabled. The listener SHALL attempt a synchronous message-specific offset commit after a dispatch completes, and after
a failed dispatch only once its retries are exhausted and its dead-letter publication has succeeded. If the
dead-letter publication fails, the listener SHALL NOT commit that record.

#### Scenario: Dispatch completes or fails before commit
- **WHEN** `EventDispatchService.dispatch()` finishes without error, or still fails after the configured retries and its dead-letter publication succeeds
- **THEN** the listener logs the outcome and commits that message synchronously afterward

#### Scenario: Dead-letter publication fails
- **WHEN** dispatch has failed, retries are exhausted, and the dead-letter publication fails
- **THEN** the listener does not commit the record, logs the failure, and the record is redelivered after a backoff

### Requirement: Cooperative stop and non-blocking shutdown

`KafkaEventListener` SHALL check for a stop request before polling, after polling, and after validation before
dispatching, leaving unstarted records uncommitted. `stop()` SHALL be awaitable, request the stop, and wait off the
event loop until the active event has finished, including its retries, dead-letter publication, and commit attempt,
or until the optional timeout `DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS` has elapsed. When the timeout elapses first, `stop()`
SHALL leave the active record uncommitted, close the consumer, and log the abandoned record. The setting SHALL be a
positive number when set and is unset by default, which means no timeout. The REST API application SHALL use a default of
sixty seconds when the setting is unset, so a hung flow cannot block API shutdown; the standalone worker SHALL leave it
unset and rely on the orchestrator's termination grace period. A stop request SHALL interrupt any retry backoff wait, leaving the record uncommitted for redelivery, and SHALL NOT
wait for a dead-letter publication that cannot complete. The consumer SHALL always be closed when the consume loop
exits.

#### Scenario: Stop arrives before execution starts
- **WHEN** a stop is requested before polling or after poll and before dispatch
- **THEN** the listener skips execution, does not commit the unstarted record, closes the consumer, and exits

#### Scenario: Stop awaits thread join without blocking event loop
- **WHEN** `stop()` is awaited on a started listener while an event is executing
- **THEN** the stop is requested, the event finishes its retries, dead-letter publication if needed, and commit, and the thread join runs off the event loop and, when no timeout is configured, without a fixed limit

#### Scenario: Stop timeout elapses during a hung event
- **WHEN** `DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS` is set, `stop()` is awaited, and the active event does not finish within that time
- **THEN** `stop()` returns, the record stays uncommitted for redelivery, the consumer is closed, and the abandoned record is logged

#### Scenario: API default timeout
- **WHEN** the REST API application starts the listener and the setting is unset
- **THEN** the stop timeout is sixty seconds

#### Scenario: Invalid stop timeout
- **WHEN** the setting is zero, negative, or not a number
- **THEN** startup fails with a message naming the setting

#### Scenario: Process is killed before the active event commits
- **WHEN** the process is terminated before the active event's offset is committed
- **THEN** the event remains uncommitted and is redelivered to the group

#### Scenario: Stop arrives during a retry backoff
- **WHEN** a stop is requested while the listener waits between retry attempts
- **THEN** the wait ends at once, the record is left uncommitted, the consumer closes, and the worker exits without waiting for the full backoff

#### Scenario: Dead-letter topic is unavailable at shutdown
- **WHEN** a stop is requested while the dead-letter publication keeps failing
- **THEN** the listener stops retrying the publication, leaves the record uncommitted, and exits within a bounded time

## ADDED Requirements

### Requirement: Bounded retry with backoff
The listener SHALL retry a failed dispatch up to a configured number of retries, waiting an exponentially increasing delay between attempts, without committing between attempts. Retry count and base delay SHALL be nonnegative integers read from the environment, and invalid values SHALL fail startup with a clear message.

#### Scenario: Transient failure succeeds on retry
- **WHEN** an attempt fails and a later attempt within the retry limit succeeds
- **THEN** the event is committed once after the successful attempt and is not dead-lettered

#### Scenario: Retries exhausted
- **WHEN** every attempt up to the retry limit fails
- **THEN** the event proceeds to dead-letter publication

#### Scenario: Invalid retry setting
- **WHEN** the retry count is negative or not an integer
- **THEN** startup fails with a message naming the setting

### Requirement: Dead-letter publication
The listener SHALL publish an event that cannot be processed to a configured dead-letter topic, defaulting to the input topic name with the suffix `.dlq`. The record SHALL carry the original payload unchanged under the original key and the headers `x-source-topic`, `x-source-partition`, `x-source-offset`, `x-attempt-count`, `x-failed-at`, `x-error-class`, and `x-error-message`. The error class and message SHALL be sanitized, so the headers contain no stack traces, file paths, URIs, or credentials.

#### Scenario: Dead-letter record content
- **WHEN** an event is dead-lettered
- **THEN** the record preserves the original payload and carries the source coordinates, attempt count, and a sanitized error

#### Scenario: Default dead-letter topic
- **WHEN** no dead-letter topic is configured
- **THEN** the listener uses the input topic name followed by `.dlq`

#### Scenario: Error text contains sensitive detail
- **WHEN** the underlying error message includes a path or URI
- **THEN** the dead-letter headers contain only the sanitized class and message

### Requirement: Reusable dead-letter helpers
The dead-letter record builder and the error sanitizer SHALL be public helpers in docpipe, so any other service that depends on docpipe builds the same shape without a second copy.

#### Scenario: Another service reuses the builder
- **WHEN** a service that depends on docpipe dead-letters a record with the public builder
- **THEN** the record has the same headers and sanitization as one published by the ingest worker

### Requirement: Retries stay within the poll interval
While waiting between retry attempts the listener SHALL pause its assigned partitions and keep calling the consumer's poll so it stays in the group. It SHALL NOT start another attempt, and SHALL proceed to dead-letter publication instead, once the time spent on the event reaches seventy percent of the configured maximum poll interval.

#### Scenario: Backoff keeps the consumer in the group
- **WHEN** the listener waits several seconds between two attempts
- **THEN** it keeps polling with its partitions paused during the wait and receives no new records, and the partitions are resumed before the next attempt

#### Scenario: Retry budget reached
- **WHEN** the elapsed time for one event reaches seventy percent of the maximum poll interval before the retry limit is reached
- **THEN** no further attempt starts and the event proceeds to dead-letter publication with the attempts made so far

### Requirement: Partitions assigned during backoff stay paused
When a rebalance assigns partitions while the listener waits between retry attempts, the listener SHALL pause the newly assigned partitions as well and SHALL NOT process a record from them until the wait ends.

#### Scenario: Partition assigned during backoff
- **WHEN** a rebalance assigns an additional partition while the listener waits between attempts
- **THEN** the new partition is paused at once, no record from it is handled during the wait, and it is resumed with the others before the next attempt

### Requirement: Partition loss ends in-flight handling
The listener SHALL register partition-revoked and partition-lost handlers. When the partition of the event being handled is revoked or lost, the listener SHALL end its retry and backoff loop for that event without a further attempt, SHALL NOT publish a dead-letter record or commit for it, and SHALL continue with the partitions it still owns. A commit rejected because the member no longer owns the partition SHALL be logged and not treated as a failure of the event.

#### Scenario: Partition revoked during backoff
- **WHEN** a rebalance revokes the partition while the listener waits between retries
- **THEN** no further attempt starts, nothing is dead-lettered or committed for that record, and the new owner receives it

#### Scenario: Member evicted during a long flow
- **WHEN** a flow runs longer than the poll interval, the group reassigns the partition, and the flow then finishes
- **THEN** the commit is rejected, the rejection is logged, the listener keeps polling, and any duplicate processing by the new owner relies on idempotent ingest

### Requirement: Dead-letter value is the original bytes
The dead-letter producer SHALL write the value of the failed Kafka record as the exact original bytes, including any Schema Registry framing, with no serializer applied and no schema registered for the dead-letter topic. This SHALL hold for events that failed deserialization, schema validation, or execution.

#### Scenario: Registry-framed record fails deserialization
- **WHEN** a record whose value cannot be deserialized is dead-lettered
- **THEN** the dead-letter record's value is byte-identical to the original value and the publication does not call Schema Registry

#### Scenario: Replay
- **WHEN** an operator produces a dead-lettered value back to the input topic
- **THEN** the worker deserializes it exactly as it would the original record

### Requirement: Dead-letter replay guidance
The event streaming guide SHALL describe replay of a dead-lettered record as an operator procedure. It SHALL tell the operator that, because later records with the same key may already have been processed, the `x-source-offset` of the dead-lettered record is to be compared with later records of that key on the source topic and a superseded record is not to be replayed.

#### Scenario: Superseded record
- **WHEN** a dead-lettered edit has a later record for the same key on the input topic
- **THEN** the guide's procedure says to drop the dead-lettered record rather than replay it

### Requirement: Kafka and Schema Registry connection security
The listener SHALL read TLS, SASL, and Schema Registry authentication settings from the environment and apply them to its consumer, producer, and registry client. It SHALL fail startup with a clear message for an unsupported or incomplete combination and SHALL NOT log credential values.

#### Scenario: Secured cluster
- **WHEN** SASL and TLS settings and registry credentials are provided
- **THEN** the listener connects to the secured cluster and registry

#### Scenario: Incomplete credentials
- **WHEN** a SASL mechanism is configured without a username or password
- **THEN** startup fails with a message that names the missing setting and does not print any secret

### Requirement: Safe offset repositioning after a failed publication
When the listener seeks back to a record after a failed dead-letter publication, it SHALL tolerate a seek rejected because partitions were reassigned in the meantime, log the condition, and continue polling. It SHALL NOT crash the consume loop.

#### Scenario: Rebalance during dead-letter backoff
- **WHEN** a rebalance revokes the partition while the listener is waiting to retry a failed dead-letter publication
- **THEN** the seek failure is logged, the listener keeps polling, and the record is redelivered to its new owner

### Requirement: Poll-interval configuration and warning
The maximum poll interval of the consumer SHALL be configurable through the environment. The listener SHALL log a warning when one event's processing time exceeds eighty percent of that interval.

#### Scenario: Long event
- **WHEN** one event's processing exceeds eighty percent of the configured poll interval
- **THEN** the listener logs a warning with the event and elapsed time

### Requirement: Listener liveness reporting
When event streaming is enabled, the `/health` endpoint SHALL report an unhealthy status with HTTP 503 whenever the listener thread is not alive. When event streaming is disabled, `/health` SHALL behave as before.

#### Scenario: Listener thread dies
- **WHEN** the listener thread terminates unexpectedly
- **THEN** `/health` returns HTTP 503 with an unhealthy status

#### Scenario: Event streaming disabled
- **WHEN** event streaming is not enabled
- **THEN** `/health` returns the same healthy response as before

### Requirement: Forbidden configuration value prefixes
The listener SHALL read an optional comma-separated list of value prefixes from `DOCPIPE_EVENT_FORBIDDEN_VALUE_PREFIXES`, empty by default. At startup it SHALL scan the values of its own event-streaming and secret settings, and SHALL exit with an error when any value starts with a listed prefix. The error SHALL name the setting that holds the value and SHALL NOT echo the value.

#### Scenario: Forbidden prefix found
- **WHEN** the list contains `xapp-` and a scanned setting value starts with `xapp-`
- **THEN** the worker exits at startup with an error naming that setting and not containing the value

#### Scenario: No prefixes configured
- **WHEN** the setting is empty or unset
- **THEN** startup proceeds and no value is rejected

### Requirement: Standalone ingest worker
The package SHALL provide an entrypoint that runs the listener without the REST API, available both as a console script and as a runnable module, because the Docker image installs no console scripts. The worker SHALL initialize logging, secret providers, the audit logger, and custom-operator setup as the API process does, SHALL drain the active event and exit with status zero on SIGTERM or SIGINT, and SHALL exit nonzero if the listener stops unexpectedly.

#### Scenario: Graceful termination
- **WHEN** the worker receives SIGTERM during an event
- **THEN** it finishes that event and its commit, closes the consumer, and exits with status zero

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
