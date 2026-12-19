# Tasks

## 1. Service scaffolding

- [x] 1.1 [backend] Extend the standalone uv project `services/slack/` (own `pyproject.toml` and `uv.lock`, created in `add-slack-kafka-event-contracts`) with `common`, `bridge`, `router`, `replay`, and `answerer` packages, console scripts, and an optional dependency group for the answerer; depend on `slack_kafka_contracts`; run `uv lock` inside it; and verify the bridge, router, and replay consumer install without `docpipe` and the root `pyproject.toml` and `uv.lock` are unchanged
- [x] 1.2 [backend] Configure lint, type-check, and coverage in `services/slack/pyproject.toml`, make the root pre-commit run them for files under `services/slack/`, and verify a deliberate lint error in a service file is reported and the services' tests count toward coverage
- [x] 1.3 [backend] Add shared settings, structured logging without secrets, Kafka producer and consumer builders (following the ingest worker's security-settings names, with no docpipe dead-letter import), and a health endpoint, and verify unit tests for settings validation and secret redaction
- [x] 1.4 [backend] Call the contracts `xapp-` guard at startup in the router and answerer and verify tests that each exits with an error that does not echo the token

## 2. Bridge

- [x] 2.1 [backend] Implement the Socket Mode listener that produces each envelope with the contract key and headers (including the header defaults) and acknowledges from the delivery callback, and verify tests with a fake producer for success, error, and timeout
- [x] 2.2 [backend] Configure the producer with `acks=all`, idempotence, and a delivery timeout inside the acknowledgement window, and verify a test asserts the configuration and a slow-broker case sends no acknowledgement
- [x] 2.3 [backend] Add graceful shutdown with flush and a liveness signal for lost connection or failed delivery, and verify tests for termination with pending deliveries and a stale connection
- [x] 2.4 [backend] Verify an outage test: Kafka unreachable then restored leaves the process running and produces redelivered envelopes after recovery

## 3. Router

- [x] 3.1 [backend] Port the ingest and question classification from `_classify_socket_message` with the mention check ahead of the edit rule, `thread_broadcast` allowed for mentions, direct-message dropping, and text-or-file-id change detection, and verify parity tests including edits without change, an edited `@bot` message that is not ingested, a mention broadcast from a thread, a file removed by an edit, bot footers, and `!sync`
- [x] 3.2 [backend] Build ingest and question events with deterministic identity, derived topic keys, the message reference with parent hint, the routing key (`slack.ingest` for `create` and `update`, `slack.delete` for `delete`), and `channel_type` (envelope value, then the contract prefix rule, then a cached lookup for `G` and unknown prefixes), and verify tests for create, update, delete, replies, a message plus app mention yielding one question, and a failed lookup that emits no question
- [x] 3.3 [backend] Implement produce-then-commit with no in-memory timers and verify tests for delivery failure, restart replay, and rebalance with no unflushed work
- [x] 3.4 [backend] Implement `--ingest-only` replay and verify zero question events over records containing mentions
- [x] 3.5 [backend] Implement the gap-fill job reading channel history for a window and verify a simulated outage emits events for every message and leaves indexed content unduplicated when run twice
- [x] 3.6 [backend] Add pacing and `Retry-After` handling to gap fill and verify a test with a fake clock that the configured request rate is not exceeded and a 429 is waited out
- [x] 3.7 [backend] Count and commit unparseable records without logging content and verify a corrupt record does not stall later records
- [x] 3.8 [backend] Emit a `delete` (routing key `slack.delete`) followed by an `update` (routing key `slack.ingest`) for an edit whose text or attached file ids change, with the same key `<team_id>:<channel_id>:<message_ts>`, the delete produced first, and the raw offset committed only after both deliveries, and verify tests for a text edit, a file removal, an edit that leaves no content (update still emitted), an edit with no change (nothing emitted), same key and partition for the pair, delete before update by offset, and a failure delivering the second event that leaves the offset uncommitted

## 4. Answerer

- [x] 4.1 [backend] Implement channel-scoped retrieval behind a read port that requires a `channel_id` argument (no unfiltered search) with a Milvus implementation over the shared collection, a `channel_id` regex check before filter construction, a per-row `channel_id` post-check that drops and counts mismatches, and not-ready collection handling, and verify tests for fail-closed input, a malformed `channel_id`, a missing collection, an unindexed collection (a Milvus outage is retried and dead-lettered, not answered as empty), `group` accepted, `im` and `mpim` refused, another channel's row never reaching synthesis, a mismatching row returned by the backend being dropped, and the filter present on every search
- [x] 4.2 [backend] Build the query embedder from the flow mapped to routing key `slack.ingest`, cached by flow id and embeddings-configuration digest with a bounded metadata refresh interval, reject binary and sparse-only embeddings at startup, and verify tests for a changed configuration being picked up, a single read between refreshes, and a missing flow failing startup (the flow is read through the docpipe REST API)
- [x] 4.3 [backend] Verify the streaming sample flow `sample_flows/use_cases/slack_rag_kafka_milvus.json` (created in `add-slack-message-level-ingest`) maps the Slack identity fields including `channel_id`, add the canonical footer exclusion, and verify it saves and validates and the footer exclusion matches the footer the answerer appends; verify the delete flow `sample_flows/use_cases/slack_delete_milvus.json` targets the same collection
- [x] 4.4 [backend] Fetch live thread context as the parent plus the replies inside the configured window (default thirty minutes) up to the message and page limits, mark truncation in the prompt, apply the token budget, and verify tests for a question before ingest, a window with more replies than the limit, replies older than the window not fetched, and oversized excerpts dropped lowest-ranked first
- [x] 4.5 [backend] Synthesize through `LLMInferencePort` with the reply format, citations, the canonical footer shared with the router and exclusion patterns, and abstention rules, and verify tests that no subprocess starts, weak retrieval makes no model call, and the router drops a message carrying the footer
- [x] 4.6 [backend] Implement the lease port with a Postgres adapter and an in-memory double, the table migration with its own version table, and the lease taken before retrieval (`in_progress` with expiry, reclaimable; `completed` permanent), and verify the migration creates the table and is repeatable, plus tests for redelivery, two replicas where only the holder does work, and a reclaimed expired lease
- [x] 4.7 [backend] Post replies and apologies with Slack message metadata naming the question's `message_ts`, check correlated replies on reclaim with metadata included, and verify tests for crash after posting, a follow-up question in the same thread that is still answered, and an apology that is never duplicated
- [x] 4.8 [backend] Add the immediate acknowledgement reaction after lease acquisition and verify it appears before retrieval and that a reaction failure does not fail the question
- [x] 4.9 [backend] Implement the concurrency cap with per-partition completed-offset tracking, commit only through the highest contiguous completed offset, flush on revoke, and keep polling while paused, re-pause a partition assigned while at the cap, and verify tests for out-of-order completion (the poll thread commits `watermark + 1`), a failed dead-letter leaving the offset uncommitted, a revoke committing completed offsets, a pause longer than the poll interval, a partition assigned while paused, and a revoke with unfinished records
- [x] 4.10 [backend] Implement bounded retry, `slack.questions.dlq` publication through the answerer's own publisher (original bytes and key, six `x-` headers, no value serializer, no docpipe helpers), sanitized apology with correlation id, and commit-after-confirmed-dead-letter (a flush timeout is a failure), and verify tests that replies contain no paths, URIs, or exception text
- [x] 4.11 [backend] Implement the pruning job for completed leases older than the question retention plus a margin, in bounded batches, and verify tests that old completed rows are deleted in batches and newer rows and unexpired `in_progress` rows stay
- [ ] 4.12 [backend] Confirm in a test workspace which Slack scopes are needed to read thread replies with message metadata and to post replies with metadata, record the exact scope list in the runbook, and verify a bot with only that list can do both

## 5. Replay consumer

- [x] 5.1 [backend] Implement the replay consumer package that reads `${KAFKA_INPUT_TOPIC}.dlq` with its own consumer group, produces eligible values unchanged under the original key to the input topic, and commits only after confirmed delivery (a failed delivery rewinds and re-reads the record), and verify tests with fake clients for success, delivery failure, and a flush timeout
- [x] 5.2 [backend] Skip placeholder records (`x-dlq-placeholder`) with a count and a coordinates-only log, and verify a test that nothing is produced and no raw bytes are logged
- [x] 5.3 [backend] Drop a record when the source partition holds a later record with the same key past `x-source-offset`, and verify tests for a create overtaken by a delete, an update overtaken by a later update, and a record with no later record
- [x] 5.4 [backend] Add `x-replay-count` with a configured maximum and a configured production rate, and verify tests with a fake clock that a record stops replaying at the maximum and the rate is not exceeded
- [x] 5.5 [backend] Expose a metric and log line for dead-lettered `delete` events not yet replayed, and verify a test that the metric rises on a dead-lettered delete and falls after its replay

## 6. Platform, observability, and end-to-end

- [ ] 6.1 [backend] Add container build targets and a Compose file under `services/slack/` for the services and a networked Milvus and Postgres, layered over the core event-streaming stack, and verify the stack starts from documented steps
- [x] 6.2 [backend] Export metrics for consumer lag per group, bridge reconnects and produce latency, dead-letter depth, Slack 429 rate, and per-stage duration, and verify each metric appears on a local run
- [x] 6.3 [backend] Document suggested alert thresholds for dead-letter depth, produce error rate, and consumer lag in the runbook (no alert definitions are shipped), and verify each named metric exists
- [x] 6.4 [backend] Build the end-to-end harness skeleton with Kafka, Schema Registry, Milvus, and a fake Slack, runnable from one documented command, and verify a single message flows from bridge to indexed row
- [x] 6.5 [backend] Add end-to-end cases for Slack redelivery and Kafka redelivery with no duplicate rows or replies, and verify they pass
- [x] 6.6 [backend] Add end-to-end cases for ingest-only replay and a consumer rebalance, and verify they pass
- [x] 6.7 [backend] Add end-to-end cases for dead-letter routing, replay of a dead-lettered event, a delete event purging a row through the `slack.delete` flow, and an edit that removes a file leaving only the edited rows, and verify they pass
- [ ] 6.8 [backend] Run the benchmark for Slack calls per minute against limits and record the numbers in the design
- [ ] 6.9 [backend] Run the benchmark for per-message ingest cost and collection count, record the results in the design, and verify partition and replica settings reflect all benchmark numbers
- [x] 6.10 [backend] Add a repeatable one-shot step to the Slack Compose profile that imports `slack_rag_kafka_milvus.json` and `slack_delete_milvus.json` as saved flows and registers the event mappings `slack.ingest` and `slack.delete` through the existing flow and event-mapping APIs before the router starts, and verify a fresh stack resolves both keys, a second run creates no duplicates, and a `slack.delete` event runs the delete flow while a `slack.ingest` event runs the ingest flow

## 7. Rollout, retirement, and documentation

- [ ] 7.1 [backend] Write the staged rollout runbook (shadow bridge on its own Slack app or test workspace, ingest-only router comparison, answerer cutover order, reversal) and verify a dry run in a test workspace shows matching content and no double replies
- [x] 7.2 [backend] Retire or deprecate `--socket-mode` in `examples/slack_rag_bot.py`, update `scripts/slack_bot.sh`, and fix stale docstring text, state in `docs/guides/SLACK_RAG_DEMO.md` (an existing demo guide) that the bot and the Kafka services use separate collections, and verify the script and docs reference the new path
- [x] 7.3 [backend] Move the architecture decisions into a Slack guide under `services/slack/` (the core event streaming guide stays application-neutral and does not link to it), and verify links resolve and documented commands run

## 8. Validation

- [x] 8.1 [backend] Run `openspec validate add-slack-kafka-services --strict` and verify it passes
- [x] 8.2 [backend] Run the unit tests for `services/slack/` and `pre-commit run --from-ref origin/main --to-ref HEAD` and verify both pass
