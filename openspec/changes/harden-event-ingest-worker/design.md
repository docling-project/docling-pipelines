# Design

## Context

`KafkaEventListener` builds a consumer with only `bootstrap.servers` and `group.id`, and a Schema Registry client with
only a URL. Its poll loop catches every dispatch exception, logs it, and commits the record. `stop()` joins a daemon
thread for five seconds. The listener is created only inside the FastAPI lifespan, `/health` returns a static
healthy response, and event mappings use the key-value storage port whose implementations are file system and DuckDB.
It registers no rebalance callbacks and does not set a partition assignment strategy. `EventDispatchService` only
resolves the mapped flow and passes `input_event` to `StreamingOrchestrator`; neither inspects the operation. Flows
already have a Postgres asset repository. See proposal.md for motivation.

## Goals / Non-Goals

**Goals:**
- No silent event loss: a record advances the offset only after success or a confirmed dead-letter publication.
- The listener runs as its own deployment against a secured cluster and shares control-plane data with replicas.
- Shutdown and liveness are observable and truthful.
- Core stays free of application logic: no retry policy, no Slack knowledge, no purge routing.

**Non-Goals:**
- Exactly-once processing. Delivery stays at least once.
- Per-event concurrency or a work queue.
- Retry or replay of dead-lettered events.

## Decisions

### 1. Fail fast: dead-letter, then commit

The consumer thread dispatches the event once. On any failure it publishes the event to the dead-letter topic and
commits only after delivery is confirmed. Retrying inside a Kafka consumer blocks the partition behind one event and
needs fragile rebalance state (paused partitions, an assignment callback, a retry budget against the poll interval), so
none of it is in core. An application that wants delayed retry or replay reads the dead-letter topic itself.
Alternative: bounded in-consumer retry with backoff. Rejected for head-of-line blocking and rebalance complexity.

### 2. Dead-letter publish gates the commit

A failed event is produced to the dead-letter topic with a confluent producer (`acks=all`, idempotence enabled), and
the listener commits only after the delivery callback reports success. If publication fails, the listener seeks back to
the failed offset and waits a short fixed delay before polling again. The seek can be rejected with a Kafka error when
a rebalance has already revoked the partition, so it is guarded: the error is logged and polling continues, and the
record reaches its new owner by normal redelivery. This keeps the record uncommitted, so no event is lost even when
the dead-letter topic is unavailable, at the cost of blocking that partition until it recovers.
Alternative: commit and log on dead-letter failure. Rejected because it reintroduces silent loss.

### 3. Dead-letter topic uses the input schema

The dead-letter topic defaults to `<input topic>.dlq`, is configurable through `DOCPIPE_EVENT_DLQ_TOPIC`, and is
always used; a deployment that wants the old behavior has no switch, because the old behavior is the defect. This is the
**BREAKING** change called out in the proposal. Its records use the same `InputEvent` JSON Schema as the input topic,
so consumers of either topic share one contract. `kafka-init` creates the topic (the Compose broker disables automatic
topic creation) and `register-schema` registers the schema for the `-value` subject of both topics.
The record keeps the original key. Headers carry `x-source-topic`, `x-source-partition`, `x-source-offset`,
`x-failed-at`, `x-error-class`, and `x-error-message`, with the error fields sanitized. The builder and sanitizer are
internal to docpipe. A service outside docpipe that needs a dead-letter topic (for example a question-answering service) publishes its own,
instead of importing core internals.

### 4. Undecodable messages become placeholder events

A message that fails deserialization or schema validation has no valid `InputEvent`. The listener logs the error with
its Kafka context and publishes a placeholder `InputEvent` built from whatever fields can be recovered when the bytes
parse as JSON, with the usual source-coordinate and sanitized-error headers. Fields that cannot be recovered take
neutral values (a fresh `event_id`, the failure time as `event_timestamp`). The placeholder `routing_key` is the
reserved value `__dlq_unparseable__`, which `EventMappingService` never resolves, so a placeholder cannot be dispatched
to a flow by accident, and `x-dlq-placeholder=true` lets replay code skip it. A recovered routing key goes in
`x-original-routing-key`. Up to 16 KiB of the raw bytes go in `x-raw-value`, with `x-raw-value-size` and
`x-raw-value-truncated`, so the original is available for diagnosis while a record can never exceed the broker's
message size limit and wedge a partition. The deserializer is never applied to the placeholder's source bytes, so a
corrupt record cannot fail its own dead-lettering.
Alternative: omit `x-raw-value` and rely on topic retention through `x-source-offset`. Left as an open question.

### 5. Per-event timeout instead of the poll-interval warning

`KAFKA_MAX_POLL_INTERVAL_MS` becomes a startup setting. A per-event execution timeout,
`DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS`, must be positive and strictly below it, and defaults to eighty percent of it.
Python cannot kill a running operator, a subprocess per event would reload models and wipe process-wide caches, and an
abandoned thread would break "one active event". So the listener runs `dispatch()` on one dedicated worker thread, and
the streaming graph engine checks a cooperative cancel flag before it starts each node. On timeout the listener sets the
flag, publishes the event to the dead-letter topic with the error class `EventTimeout`, commits on the consumer thread,
then waits a short grace window with its partitions paused, still polling, for the worker to leave its current operator.
If the worker is still running after the grace window, the listener stops its loop and marks itself failed, so
`/health` returns 503 or the standalone worker exits nonzero and is restarted. The listener never starts a second flow
while the first one runs.
Alternative: run each event in a subprocess. Rejected for model reload cost and lost caches. Alternative: leave the
timed-out flow running in an abandoned thread. Rejected because it allows two flows at once and out-of-order sink writes.

### 6. Shutdown waits for the one active event, with a mandatory bound

On `stop()` the listener stops polling at once and waits for the active event cycle: the event finishes and commits,
or it hits the per-event timeout, is dead-lettered, and commits, with no further polls. `DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS`
is mandatory and finite. It must exceed the per-event timeout and defaults to the per-event timeout plus 30 seconds,
so the ordering is `per-event timeout < stop timeout` and `per-event timeout < max.poll.interval.ms`. Requiring the stop
timeout to exceed `max.poll.interval.ms` is not needed, because no poll happens after `stop()`, and it would make
shutdown last five minutes or more with the default interval, longer than a typical orchestrator grace period. If the
stop timeout elapses first, the record is left uncommitted and logged, and the consumer is closed. `consumer.close()`
always runs on the consume thread.

### 7. Rebalance safety

The listener registers revoke and lost handlers and sets `partition.assignment.strategy=cooperative-sticky`. Commits
are synchronous per message, so a revoke handler has nothing to commit; it logs the revoked partitions. A lost
handler is registered separately because lost partitions cannot be committed. While an event is running, no callback
runs (the listener is single threaded and callbacks run inside poll), so the hazard is a member evicted for exceeding the
poll interval, which the per-event timeout now prevents. A commit rejected because the member no longer owns the
partition is logged and ignored. The new owner may process the same event again, so ingest must be idempotent.
Rollout: librdkafka rejects a group that mixes eager and cooperative strategies, so a deployment changes strategy by
stopping the whole group or by using a new `group.id`. A rolling restart is not supported.

### 8. Operation-agnostic dispatch and the `delete` operation

`delete` is added to `InputEventOperation` and to `event_schema.json`, which is registered for both the input and
dead-letter subjects, so the enum and schema ship with the core change. `EventDispatchService` and
`StreamingOrchestrator` stay operation-agnostic: they pass `input_event` to the flow and do not inspect its nodes or
route by operation. What a `delete` or `update` means for stored data is operator behavior, owned by the operators
that store data.

### 9. Security settings through the environment

New settings (names proposed): `KAFKA_SECURITY_PROTOCOL`, `KAFKA_SASL_MECHANISM`, `KAFKA_SASL_USERNAME`,
`KAFKA_SASL_PASSWORD`, `KAFKA_SSL_CA_LOCATION`, `SCHEMA_REGISTRY_BASIC_AUTH_USER_INFO`, `KAFKA_MAX_POLL_INTERVAL_MS`,
`DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS`, `DOCPIPE_EVENT_DLQ_TOPIC`, `DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS`. They are
declared in `constants.py`. Secret values resolve through the existing secret provider, and one shared builder applies
the same connection settings to the consumer, the dead-letter producer, and the registry client. Validation errors name
the setting and never echo values. Applications that connect to the same cluster reuse these names.

### 10. Liveness from the thread, not the process

`/health` reports unhealthy (503) when event streaming is enabled and the listener thread is not alive. The standalone
worker polls the same signal and exits nonzero, so an orchestrator restarts it. Today a dead thread leaves the API
reporting healthy while consuming nothing.

### 11. Standalone worker is a thin entrypoint

The entrypoint builds the existing dispatch service and listener from the factory, starts the listener, installs
SIGTERM and SIGINT handlers that call the cooperative stop, and waits. It contains no business logic, so the API and
the worker run identical processing code.

The API process does more at startup than build a listener: it initializes logging, secret providers (for example
Vault), the audit logger, and custom-operator setup. A flow with a `vault://` reference would fail in a bare worker, so
the entrypoint calls the same initialization helpers rather than reimplementing them. It is exposed as a console script
declared in both `pyproject.toml` and `slim/pyproject.toml`, and also as a runnable module, because the Docker image
installs the package without console scripts.

### 12. Postgres key-value storage for mappings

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
  the operators that store data.
- [Transient failures land in the dead-letter topic immediately] -> Applications that need retry read the topic and
  re-produce; core does not block a partition to wait.
- [A dead-lettered offset N can be overtaken by N+1 for the same key] -> Replay code compares `x-source-offset` with
  later records of the same key; the generic guide documents this and the application owns the replay.
- [A wedged operator cannot be interrupted] -> The listener exits after the grace window so the process restarts; no
  second flow runs meanwhile.
- [Cancellation only happens between nodes] -> A single long-running node can run to its natural end; the grace window
  and the restart cover it.

## Migration Plan

1. Create the dead-letter topic and register its schema (or use the updated `kafka-init` and `register-schema`) before
   deploying the new version.
2. Stop the old listener group and deploy the new one. Do not run old and new versions in one group, and do not mix
   assignment strategies; use a new `group.id` or stop the group first.
3. Roll back by restoring the previous version. Offsets already committed are not rewound; events dead-lettered
   during the new version can be replayed by producing their payloads back to the input topic.

## Open Questions

Pending confirmation from the maintainer review of the proposal:

- Per-event timeout enforcement: one dedicated worker thread with a cooperative cancel flag (decision 5).
- Stop-timeout ordering: `per-event timeout < max.poll.interval.ms` and `per-event timeout < stop timeout`, instead of
  `stop timeout > max.poll.interval.ms` (decision 6).
- Whether placeholder events carry up to 16 KiB of raw bytes in `x-raw-value` or rely on topic retention (decision 4).
