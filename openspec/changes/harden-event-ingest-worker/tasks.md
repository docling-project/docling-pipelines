# Tasks

## 1. Configuration and connection security

- [x] 1.1 [backend] Add the new environment setting names to `constants.py` and a shared connection-settings builder, and verify unit tests cover plaintext, TLS, SASL/TLS, and registry-credential combinations
- [x] 1.2 [backend] Add startup validation for incomplete or unsupported combinations and verify tests show the error names the setting and never contains a secret value
- [x] 1.3 [backend] Apply the shared settings to the consumer, the dead-letter producer, and the registry client and verify a test with a mocked consumer receives the expected configuration keys

## 2. Event operation and schema

- [x] 2.1 [backend] Add `delete` to `InputEventOperation` in `models.py` and to the `operation` enum in `deployments/docker/event-streaming/schemas/event_schema.json` and verify tests accept `create`, `update`, and `delete` and reject any other value
- [x] 2.2 [backend] Reject the reserved routing key `__dlq_unparseable__` in `EventMappingService` and verify a test that no flow mapping can be created or resolved for it

## 3. Fail-fast dead-letter

- [x] 3.1 [backend] Remove retry from the poll loop so a dispatch failure goes straight to the dead-letter path, and verify a test that a failing dispatch is attempted once
- [x] 3.2 [backend] Implement an internal dead-letter publisher (idempotent, `acks=all`) with an internal record builder and error sanitizer, always enabled with the default topic `<input topic>.dlq` and `DOCPIPE_EVENT_DLQ_TOPIC` override, and verify tests show payload and key preservation, the six `x-` headers, and that paths, URIs, and stack traces are removed
- [x] 3.3 [backend] Validate dead-letter records against the same `InputEvent` JSON Schema as the input topic and verify a test that the producer serializes with the registered schema
- [x] 3.4 [backend] Gate the offset commit on a successful dead-letter delivery, seek back on failure, and verify tests for the success, publish-failure, and invalid-event paths
- [x] 3.5 [backend] Guard the seek-back against a Kafka error after a rebalance and verify a test where the seek raises and the loop keeps polling
- [x] 3.6 [backend] Build a placeholder `InputEvent` for an undecodable message with the reserved routing key, a fresh `event_id`, the failure time, `x-dlq-placeholder`, and `x-original-routing-key` when recoverable, and verify tests for non-JSON bytes, JSON that fails the schema, and a recoverable routing key
- [x] 3.7 [backend] Never apply the deserializer to the source bytes and attach no raw-byte header, so the placeholder identifies the original only through `x-source-topic`, `x-source-partition`, and `x-source-offset`, and verify tests for non-JSON bytes, an oversized value, and a Schema Registry-framed value that each produce a publishable placeholder without raw-byte headers

## 4. Per-event timeout, shutdown, and rebalance

- [x] 4.1 [backend] Add `KAFKA_MAX_POLL_INTERVAL_MS` and `DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS` (positive, below the poll interval, default eighty percent of it), fail startup on invalid values, and verify tests for each ordering rule
- [x] 4.2 [backend] Add a cooperative cancel signal to `GraphExecutionEngine.execute()` checked before each node and verify tests that a cancel set during a node stops the run before the next node and that a run without a signal is unchanged
- [x] 4.3 [backend] Run `dispatch()` on one dedicated worker thread in the listener, and on timeout set the cancel signal, dead-letter with error class `EventTimeout`, commit on the consumer thread, and verify a test with a slow flow
- [x] 4.4 [backend] After a timeout, wait a grace window with partitions paused while polling, and if the worker is still running stop the listener loop and mark it failed, and verify tests for a worker that exits in the window and one that does not
- [x] 4.5 [backend] Make `DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS` mandatory and finite (default per-event timeout plus thirty seconds, must exceed the per-event timeout), make `stop()` wait for the active event cycle, close the consumer on the consume thread, and verify tests for stop during an event, before execution, during a dead-letter outage, and a timeout that leaves the record uncommitted
- [x] 4.6 [backend] Set `partition.assignment.strategy=cooperative-sticky` and register partition-revoked and partition-lost handlers that log the partitions and tolerate a rejected commit, and verify tests for a revoke, a lost partition, and a commit rejected after a long flow

## 5. Liveness and worker

- [x] 5.1 [backend] Make `/health` return 503 when the listener thread is dead and verify tests for the dead-thread and event-streaming-disabled cases
- [x] 5.2 [backend] Add the standalone worker entrypoint that initializes logging, secret providers, the audit logger, and custom-operator setup through the helpers the API uses, and verify a test where a flow with a secret reference resolves in the worker
- [ ] 5.3 [backend] Declare the `docling-pipelines-ingest-worker` console script in both `pyproject.toml` and `slim/pyproject.toml`, add a `python -m` module entrypoint, run `uv lock`, and verify the module form starts the worker in the slim image
- [x] 5.4 [backend] Install SIGTERM and SIGINT handlers and a listener-death watcher in the worker and verify SIGTERM drains the active event and exits zero and a dead listener exits nonzero

## 6. Shared mapping storage

- [x] 6.1 [backend] Add a Postgres key-value adapter under `storage/postgres/` and register it in the storage factory, and verify it passes the same behavior tests as the DuckDB adapter
- [x] 6.2 [backend] Replace the factory's direct configuration-file parsing with `DocpipeConfigLoader.get_storage()`, pass Postgres settings through, and verify a test where two mapping services against one Postgres return the same mapping

## 7. Deployment provisioning

- [x] 7.1 [backend] Create the dead-letter topic with fourteen-day retention in `kafka-init` in `deployments/docker/event-streaming/docker-compose.yml` and verify the topic exists after the stack starts, including with a custom `DOCPIPE_EVENT_DLQ_TOPIC`
- [x] 7.2 [backend] Extend the schema-registration helper to accept more than one topic and register the schema for the input and dead-letter `-value` subjects in `register-schema`, and verify both subjects exist and list `create`, `update`, and `delete`

## 8. Documentation and validation

- [x] 8.1 [backend] Update `docs/guides/EVENT_STREAMING_GUIDE.md` for commit timing, the dead-letter topic and placeholders, the per-event and stop timeouts, `cooperative-sticky` rollout, security settings, and the standalone worker, keep it free of application-specific content, add the generic replay rule (compare `x-source-offset` with later records of the same key and drop superseded ones), and verify every documented command runs as written
- [x] 8.2 [backend] Run `openspec validate harden-event-ingest-worker --strict` and verify it passes
- [x] 8.3 [backend] Run the unit tests under `tests/unit/core/event_streaming/` and `pre-commit run --from-ref origin/main --to-ref HEAD` and verify both pass
