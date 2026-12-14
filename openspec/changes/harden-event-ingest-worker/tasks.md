# Tasks

## 1. Configuration and connection security

- [ ] 1.1 [backend] Add the new environment setting names to `constants.py` and a shared connection-settings builder, and verify unit tests cover plaintext, TLS, SASL/TLS, and registry-credential combinations
- [ ] 1.2 [backend] Add startup validation for incomplete or unsupported combinations and verify tests show the error names the setting and never contains a secret value
- [ ] 1.3 [backend] Apply the shared settings to the consumer and the registry client and verify a test with a mocked consumer receives the expected configuration keys

- [ ] 1.4 [backend] Add `DOCPIPE_EVENT_FORBIDDEN_VALUE_PREFIXES` and the startup scan of the worker's own settings and verify tests that a listed prefix exits naming the setting without the value and that an empty list rejects nothing

## 2. Retry and dead-letter

- [ ] 2.1 [backend] Implement bounded retry with exponential backoff in the poll loop, waiting on the stop signal, and verify tests for success on retry, exhaustion, invalid retry settings, and a stop during backoff that leaves the record uncommitted
- [ ] 2.2 [backend] Implement a dead-letter publisher (idempotent, `acks=all`) built on a public record builder and error sanitizer in docpipe, and verify tests show payload and key preservation, the seven `x-` headers, that paths, URIs, and stack traces are removed, and that the builder can be imported without starting a listener
- [ ] 2.3 [backend] Gate the offset commit on a successful dead-letter delivery, seek back on failure, and verify tests for the success, publish-failure, and invalid-event paths
- [ ] 2.4 [backend] Dead-letter a deserialization failure with the raw `message.value()` bytes and the original key and verify a test replays those bytes unchanged
- [ ] 2.5 [backend] Guard the seek-back against a Kafka error after a rebalance and verify a test where the seek raises and the loop keeps polling
- [ ] 2.6 [backend] Add the maximum poll interval setting and the eighty percent warning and verify a test asserts the warning for a slow event
- [ ] 2.7 [backend] Make backoff pause the assigned partitions and poll in short slices, resuming before the next attempt, and verify a test shows polls during the wait, no records delivered, and partitions resumed
- [ ] 2.8 [backend] Stop retrying and dead-letter once elapsed time reaches seventy percent of the maximum poll interval and verify a test with a fake clock shows no attempt starts after the budget
- [ ] 2.9 [backend] Register partition-revoked and partition-lost handlers that end retry for the in-flight record without a dead-letter or commit, and tolerate a rejected commit, and verify tests for a revoke during backoff and a commit rejected after a long flow
- [ ] 2.10 [backend] Build the dead-letter producer with no value serializer and verify a test where a Schema Registry-framed undecodable value is published byte-identical and the registry client is never called
- [ ] 2.11 [backend] Register an `on_assign` handler that pauses partitions assigned while a backoff wait is in progress and verify a test with a fake consumer where a rebalance adds a partition during backoff, no record from it is handled, and all partitions resume before the next attempt

## 3. Shutdown, liveness, and worker

- [ ] 3.1 [backend] Change `stop()` to wait for the active event including retries, dead-letter, and commit, bounded by the optional `DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS` (API default sixty seconds, worker unset, invalid values fail startup), make a stop interrupt dead-letter publication attempts, and verify tests for stop during an event, before execution, during a dead-letter outage, and a timeout that leaves the record uncommitted and closes the consumer
- [ ] 3.2 [backend] Make `/health` return 503 when the listener thread is dead and verify tests for the dead-thread and event-streaming-disabled cases
- [ ] 3.3 [backend] Add the standalone worker entrypoint that initializes logging, secret providers, the audit logger, and custom-operator setup through the helpers the API uses, and verify a test where a flow with a secret reference resolves in the worker
- [ ] 3.4 [backend] Declare the `docling-pipelines-ingest-worker` console script in both `pyproject.toml` and `slim/pyproject.toml`, add a `python -m` module entrypoint, run `uv lock`, and verify the module form starts the worker in the slim image
- [ ] 3.5 [backend] Install SIGTERM and SIGINT handlers and a listener-death watcher in the worker and verify SIGTERM drains the active event and exits zero and a dead listener exits nonzero

## 4. Shared mapping storage

- [ ] 4.1 [backend] Add a Postgres key-value adapter under `storage/postgres/` and register it in the storage factory, and verify it passes the same behavior tests as the DuckDB adapter
- [ ] 4.2 [backend] Replace the factory's direct configuration-file parsing with `DocpipeConfigLoader.get_storage()`, pass Postgres settings through, and verify a test where two mapping services against one Postgres return the same mapping

## 5. Documentation and validation

- [ ] 5.1 [backend] Update `docs/guides/EVENT_STREAMING_GUIDE.md` for commit timing, retry, dead-letter, security settings, the standalone worker, and the stop timeout, add the replay rule (compare `x-source-offset` with later records of the same key and drop superseded ones), and verify every documented command runs as written and the replay steps work on a dead-lettered edit that has a later record
- [ ] 5.2 [backend] Run `openspec validate harden-event-ingest-worker --strict` and verify it passes
- [ ] 5.3 [backend] Run the unit tests under `tests/unit/core/event_streaming/` and `pre-commit run --from-ref origin/main --to-ref HEAD` and verify both pass
