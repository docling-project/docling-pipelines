# Proposal

## Why

The ingest worker (`KafkaEventListener`) cannot run against a separate secured Kafka cluster or as a dedicated
deployment. A failing event is logged and then committed, so it is silently lost. Shutdown abandons an in-flight flow
after five seconds, a long flow can exceed the consumer's poll interval, `/health` reports healthy after the listener
thread dies, and event mappings cannot be shared across replicas because their key-value storage supports only a local
file system or DuckDB. The Slack-to-Kafka event pipeline needs all of this fixed before a separate ingest
deployment is safe.

## What Changes

- **BREAKING** for event-streaming consumers: a failed event is no longer committed and dropped. After bounded
  retries it is published to a dead-letter topic, and the offset advances only once that publication succeeds.
- Add bounded retry with backoff, configured by environment settings.
- Add Kafka connection security (TLS and SASL) and Schema Registry authentication through environment settings.
- Make the consumer's maximum poll interval configurable, keep the consumer polling during retry backoff, cap retries at
  seventy percent of that interval, and warn when processing approaches it.
- Handle partition revocation and loss during retries, and dead-letter the original bytes without a serializer.
- Make shutdown wait for the active event (retries, dead-letter publication, and commit) instead of timing out after
  five seconds, with an optional `DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS` bound that the API application defaults to sixty
  seconds and the standalone worker leaves unset.
- Report listener liveness through `/health` and exit the standalone worker when the listener dies.
- Add a standalone ingest-worker entrypoint (console script and `python -m` module) that runs the listener without the
  REST API and performs the same logging, secret-provider, audit, and custom-operator initialization as the API.
- Allow event mappings to be stored in Postgres so replicas share them, reading storage settings through the shared
  configuration loader.
- Define the dead-letter record shape, builder, and error sanitizer as public docpipe helpers that other services can
  reuse.
- Add a generic startup guard, `DOCPIPE_EVENT_FORBIDDEN_VALUE_PREFIXES`, so a deployment can make the worker refuse
  credentials it must never hold (the Slack profile sets `xapp-`).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `backend/event-stream-processing`: Changes terminal-outcome commit semantics, invalid-event handling, and shutdown
  behavior, and adds retry, dead-letter publication, connection security, poll-interval safety, liveness, a standalone
  worker, and shared mapping storage.

## Non-goals

- No change to the five-field `InputEvent` shape or to JSON Schema validation (the `delete` operation is added in
  `add-slack-message-level-ingest`).
- No concurrent event processing, worker pools, or partition-level parallelism inside one listener.
- No transactional guarantee between sink writes and offset commits; redelivery after a failed commit can repeat sink
  writes, so ingest idempotency is handled in `add-slack-message-level-ingest`.
- No circuit breaker or consumption pause for shared-dependency outages.
- No Postgres changes to flow storage; flows already support a Postgres asset repository.

## Impact

**Layer: backend-only.** Affected code is `src/docpipe/core/event_streaming/` (`kafka_listener.py`, `factory.py`,
`mapping_service.py`), `src/docpipe/storage/` (a Postgres key-value adapter and factory registration),
`src/docpipe/core/constants/constants.py` (new environment settings), the `/health` route in
`src/docpipe/api/main.py`, and `pyproject.toml` plus `slim/pyproject.toml` (a new console script). No other REST routes, operators, or Redux
slices change. No new dependency is expected because `confluent_kafka` already supports SASL and TLS; if one is added,
`uv lock` must be run and `pyproject.toml` and `uv.lock` committed together. `docs/guides/EVENT_STREAMING_GUIDE.md`
is updated.
