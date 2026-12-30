# Proposal

## Why

The ingest worker (`KafkaEventListener`) cannot run against a separate secured Kafka cluster or as a dedicated
deployment. A failing event is logged and then committed, so it is silently lost. Shutdown abandons an in-flight flow
after five seconds, a long flow can exceed the consumer's poll interval and evict it from the group, rebalances are not
handled, `/health` reports healthy after the listener thread dies, and event mappings cannot be shared across replicas
because their key-value storage supports only a local file system or DuckDB. A separate ingest deployment is not safe
until all of this is fixed.

## What Changes

- **BREAKING** for event-streaming consumers: a failed event is no longer committed and dropped. The listener fails
  fast, with no retry inside the consumer: it publishes the event to a dead-letter topic and commits the offset only
  once that publication succeeds. Retrying and replaying dead-lettered events belong to the application that owns the
  data.
- The dead-letter topic (`DOCPIPE_EVENT_DLQ_TOPIC`, defaulting from `KAFKA_INPUT_TOPIC`) uses the same `InputEvent`
  JSON Schema as the input topic. `kafka-init` creates the topic and `register-schema` registers the schema for its
  `-value` subject. An undecodable or schema-invalid message becomes a placeholder `InputEvent` that carries the
  recoverable fields plus source-coordinate and sanitized-error headers.
- Add Kafka connection security (TLS and SASL) and Schema Registry authentication through environment settings.
- Make the consumer's maximum poll interval configurable and enforce a per-event execution timeout strictly below it.
  A timed-out event is dead-lettered and committed, which replaces the eighty percent warning.
- Make shutdown stop polling and wait for the one active event cycle (finish, or hit the per-event timeout, then
  dead-letter and commit), bounded by a mandatory finite `DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS`.
- Handle partition revocation and loss, tolerate rejected commits, guard the seek after a failed dead-letter
  publication, and use the `cooperative-sticky` assignment strategy.
- Add the `delete` operation to the `InputEvent` contract and its registered schema. The listener and dispatch service
  stay operation-agnostic: they pass the event to the flow, and purging is operator behavior.
- Report listener liveness through `/health` and exit the standalone worker when the listener dies.
- Add a standalone ingest-worker entrypoint (console script and `python -m` module) that runs the listener without the
  REST API and performs the same logging, secret-provider, audit, and custom-operator initialization as the API.
- Allow event mappings to be stored in Postgres so replicas share them, reading storage settings through the shared
  configuration loader.
- Keep the dead-letter builder and error sanitizer internal to docpipe. Services outside docpipe publish their own
  dead-letter records.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `backend/event-stream-processing`: Changes terminal-outcome commit semantics, invalid-event handling, and shutdown
  behavior, and adds the schema-matched dead-letter topic, per-event timeout, rebalance handling, connection security,
  liveness, a standalone worker, shared mapping storage, and the `delete` operation.
- `backend/streaming-orchestrator`: Adds a cooperative cancel check between nodes.
- `backend/event-streaming-deployment`: Provisions the dead-letter topic and registers its schema.

## Non-goals

- No change to the five-field shape of `InputEvent` or to JSON Schema validation, apart from adding `delete` to the
  `operation` values.
- No retry, backoff, or retry topic in core. Applications that need delayed retry or replay read the dead-letter topic
  themselves.
- No concurrent event processing, worker pools, or partition-level parallelism inside one listener.
- No transactional guarantee between sink writes and offset commits; redelivery after a failed commit can repeat sink
  writes, so ingest idempotency belongs to the operators that store data.
- No circuit breaker or consumption pause for shared-dependency outages.
- No preemption of a running operator. A timeout can only stop a flow between nodes.
- No Postgres changes to flow storage; flows already support a Postgres asset repository.

## Impact

**Layer: backend-only.** Affected code is `src/docpipe/core/event_streaming/` (`kafka_listener.py`, `factory.py`,
`mapping_service.py`, `models.py`), the streaming graph engine under `src/docpipe/core/orchestration/streaming/`,
`src/docpipe/storage/` (a Postgres key-value adapter and factory registration), `src/docpipe/core/constants/constants.py`
(new environment settings), the `/health` route in `src/docpipe/api/main.py`, `deployments/docker/event-streaming/` (`kafka-init`,
`register-schema`, the event schema, `.env.example`), and `pyproject.toml` plus `slim/pyproject.toml` (a new console
script). No other REST routes, operators, or Redux slices change. No new dependency is expected because
`confluent_kafka` already supports SASL and TLS; if one is added, `uv lock` must be run and `pyproject.toml` and
`uv.lock` committed together. `docs/guides/EVENT_STREAMING_GUIDE.md` is updated and stays generic.
