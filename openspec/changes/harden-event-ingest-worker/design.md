# Design

## Context

`KafkaEventListener` builds a consumer with only `bootstrap.servers` and `group.id`, and a Schema Registry client with
only a URL. Its poll loop catches every dispatch exception, logs it, and commits the record. `stop()` joins a daemon
thread for five seconds. The listener is created only inside the FastAPI lifespan, `/health` returns a static
healthy response, and event mappings use the key-value storage port whose implementations are file system and DuckDB.
Flows already have a Postgres asset repository. See proposal.md for motivation.

## Goals / Non-Goals

**Goals:**
- No silent event loss: a record advances the offset only after success or a confirmed dead-letter publication.
- The listener runs as its own deployment against a secured cluster and shares control-plane data with replicas.
- Shutdown and liveness are observable and truthful.

**Non-Goals:**
- Exactly-once processing. Delivery stays at least once.
- Per-event concurrency or a work queue.

## Decisions

### 1. Retry in the consumer thread, commit once

The consumer thread retries the dispatch with exponential backoff and commits only at the terminal outcome. No
application queue is introduced, which keeps the "one active event per listener" requirement intact.
Alternative: retry by re-publishing to a retry topic. Rejected for now because it adds topics and ordering questions
without a requirement that needs them.

### 2. Dead-letter publish gates the commit

A failed event is produced to the dead-letter topic with a confluent producer (`acks=all`, idempotence enabled), and the
listener commits only after the delivery callback reports success. If publication fails, the listener seeks back to
the failed offset and waits a backoff before polling again. The seek can be rejected with a Kafka error when a
rebalance has already revoked the partition, so it is guarded: the error is logged and polling continues, and the
record reaches its new owner by normal redelivery. This keeps the record uncommitted, so no event is lost even when
the dead-letter topic is unavailable, at the cost of blocking that partition until it recovers.
A message that fails deserialization has no decoded payload, so the dead-letter record is built from the raw bytes
and key of the Kafka message. Every dead-letter value is the original bytes, written by a producer with no value
serializer: a Schema Registry serializer would reject undecodable bytes, would fail the publication, and would then
seek-and-retry the same record forever. No schema is registered for the dead-letter subject.
Alternative: commit and log on dead-letter failure. Rejected because it reintroduces silent loss.

### 3. Dead-letter on by default

The dead-letter topic defaults to `<input topic>.dlq` and is always used. A deployment that wants the old behavior
has no switch, because the old behavior is the defect. This is the **BREAKING** change called out in the proposal;
operators must make sure the topic exists, because the Compose broker disables automatic topic creation
(`add-slack-kafka-event-contracts` makes `kafka-init` always create it). This change owns the record shape, header
names, builder, and sanitizer, as public helpers inside docpipe. Services outside docpipe that need the same shape (the
Slack answerer) import them from docpipe, so docpipe never imports from `services/` and the shape has one definition.
Alternative: keep the helpers in a separate `slack_kafka_contracts` package that docpipe imports. Rejected because it
makes the core package depend on a workspace member that holds Slack-specific code.

### 3a. Generic forbidden-prefix guard

The worker must refuse a Slack app-level token, but docpipe must stay free of Slack knowledge. The guard is therefore a
generic setting, `DOCPIPE_EVENT_FORBIDDEN_VALUE_PREFIXES`, empty by default. The Slack deployment profile sets it to
`xapp-`. The router and answerer, which are Slack services, use the Slack-specific guard from the contracts package.

### 4. Backoff counts against the poll interval

Time spent between retries is time without polling, and a single attempt cannot poll at all. Three rules keep the
consumer in the group:
- Backoff waits pause the assigned partitions and call poll in short slices, so the poll timer resets and no new record
  is delivered. The partitions are resumed before the next attempt. Poll can also run rebalance callbacks, which is
  how decision 4a reaches a waiting listener.
- A retry budget of seventy percent of the maximum poll interval is checked before each attempt. When it is reached
  the event goes to the dead-letter topic with the attempts made, instead of starting an attempt that may not finish.
  The eighty percent warning stays as a signal for a single slow attempt, which the budget cannot interrupt.
- The configurable interval must exceed the longest expected single attempt; this is documented, not enforced.
Backoff waits use the stop signal as their sleep, so a stop request ends a wait immediately and leaves the record
uncommitted; the same applies to repeated dead-letter publication attempts, which check the stop signal between
attempts so shutdown cannot hang on a dead-letter topic outage.

### 4a. Partition ownership during handling

The listener is single threaded, so rebalance callbacks only run inside poll. While one attempt executes, no callback
runs; the hazard is a member evicted for exceeding the poll interval while its flow is still running, after which the
group gives the partition to another worker. The listener registers revoked and lost handlers, and during backoff
polling a revocation ends the retry loop for that record at once with no dead-letter publication or commit, because
the new owner will handle it. An attempt already running cannot be cancelled; when it finishes, the commit is rejected,
logged, and ignored. The new owner may process the same event, so ingest must be idempotent. It is, because identity
is deterministic and writes replace by `source_id` (`add-slack-message-level-ingest`). Blocking revocation until the
flow ends is rejected: it would hold up the whole group.
Pausing applies to the partitions assigned at the time. A rebalance during backoff can assign a new partition, which
would then deliver records while the listener is still handling the current one. An `on_assign` handler therefore
pauses any partition assigned while a wait is in progress, and the end-of-wait resume covers all assigned partitions.

### 5. Security settings through the environment

New settings (names proposed): `KAFKA_SECURITY_PROTOCOL`, `KAFKA_SASL_MECHANISM`, `KAFKA_SASL_USERNAME`,
`KAFKA_SASL_PASSWORD`, `KAFKA_SSL_CA_LOCATION`, `SCHEMA_REGISTRY_BASIC_AUTH_USER_INFO`, `KAFKA_MAX_POLL_INTERVAL_MS`,
`DOCPIPE_EVENT_MAX_RETRIES`, `DOCPIPE_EVENT_RETRY_BACKOFF_SECONDS`, `DOCPIPE_EVENT_DLQ_TOPIC`,
`DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS`. They are declared in
`constants.py`. Secret values resolve through the existing secret provider, and one shared builder applies the same
connection settings to the consumer, the dead-letter producer, and the registry client. Validation errors name the
setting and never echo values.

### 6. Liveness from the thread, not the process

`/health` reports unhealthy (503) when event streaming is enabled and the listener thread is not alive. The standalone
worker polls the same signal and exits nonzero, so an orchestrator restarts it. Today a dead thread leaves the API
reporting healthy while consuming nothing.

### 7. Standalone worker is a thin entrypoint

The entrypoint builds the existing dispatch service and listener from the factory, starts the listener, installs
SIGTERM and SIGINT handlers that call the cooperative stop, and waits. It contains no business logic, so the API and
the worker run identical processing code.

The API process does more at startup than build a listener: it initializes logging, secret providers (for example
Vault), the audit logger, and custom-operator setup. A flow with a `vault://` reference would fail in a bare worker, so
the entrypoint calls the same initialization helpers rather than reimplementing them. It is exposed as a console script
declared in both `pyproject.toml` and `slim/pyproject.toml`, and also as a runnable module, because the Docker image
installs the package without console scripts.

### 8. Postgres key-value storage for mappings

A Postgres implementation of the existing key-value port, registered in the storage factory, lets the mapping service
run against shared Postgres with no mapping-code change. Flows need nothing new: the Postgres asset repository exists.
The event-streaming factory currently parses the configuration file itself and falls back to an empty storage
configuration for anything but the file and DuckDB cases, which would discard Postgres settings. It is changed to read
storage through `DocpipeConfigLoader` (`get_storage()`), the project's single cached reader, and to pass the Postgres
settings through to the adapter.
DDD boundaries stay as they are: the port lives in `storage/interfaces/`, the adapter in `storage/postgres/`, and
wiring in the factory.

## Risks / Trade-offs

- [A failing dead-letter topic blocks a partition] -> It is the safe failure mode; alert on listener lag and
  dead-letter publish errors.
- [Redelivery repeats sink writes after a failed commit or killed process] -> Ingest idempotency is handled in
  `add-slack-message-level-ingest`.
- [Retries delay later events] -> Defaults are bounded and configurable.
- [Unbounded shutdown wait if an operator hangs] -> `DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS` bounds the wait. The API
  application defaults it to sixty seconds so a hung flow cannot block API shutdown. The standalone worker leaves it
  unset and relies on the orchestrator's termination grace period. Either way the uncommitted event is redelivered; no
  forced-cancel of a running attempt is introduced.
- [Replaying a dead-lettered edit after a newer one was processed would restore stale content] -> The guide's replay
  procedure compares `x-source-offset` with later records of the same key and drops superseded ones.

## Migration Plan

1. Create the dead-letter topic (or allow auto-creation) before deploying the new version.
2. Stop the old listener and deploy the new one with the same group and topic; do not run both versions in one group.
3. Roll back by restoring the previous version. Offsets already committed are not rewound; events dead-lettered
   during the new version can be replayed by producing their payloads back to the input topic.

## Open Questions

- Whether the default retry count of three suits all flows, or the default should be lower for very expensive flows.
  This does not change the specs because the count is configurable.
