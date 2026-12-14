# Tasks

## 1. Service scaffolding

- [ ] 1.1 [backend] Create `services/slack/` as a uv workspace member with `pyproject.toml`, `common`, `bridge`, `router`, and `answerer` packages, console scripts, and an optional dependency group for the answerer; depend on the `slack_kafka_contracts` member; run `uv lock`; and verify the bridge and router install without `docpipe`
- [ ] 1.2 [backend] Extend the root lint, type-check, and coverage configuration to `services/slack/` and verify a deliberate lint error in a service file is reported and the services' tests count toward coverage
- [ ] 1.3 [backend] Add shared settings, structured logging without secrets, Kafka producer and consumer builders (reusing the docpipe dead-letter builder, available to the answerer through its docpipe dependency, and the security-settings convention), and a health endpoint, and verify unit tests for settings validation and secret redaction
- [ ] 1.4 [backend] Call the contracts `xapp-` guard at startup in the router and answerer and verify tests that each exits with an error that does not echo the token

## 2. Bridge

- [ ] 2.1 [backend] Implement the Socket Mode listener that produces each envelope with the contract key and headers (including the header defaults) and acknowledges from the delivery callback, and verify tests with a fake producer for success, error, and timeout
- [ ] 2.2 [backend] Configure the producer with `acks=all`, idempotence, and a delivery timeout inside the acknowledgement window, and verify a test asserts the configuration and a slow-broker case sends no acknowledgement
- [ ] 2.3 [backend] Add graceful shutdown with flush and a liveness signal for lost connection or failed delivery, and verify tests for termination with pending deliveries and a stale connection
- [ ] 2.4 [backend] Verify an outage test: Kafka unreachable then restored leaves the process running and produces redelivered envelopes after recovery

## 3. Router

- [ ] 3.1 [backend] Port the ingest and question classification from `_classify_socket_message` with the mention check ahead of the edit rule, `thread_broadcast` allowed for mentions, direct-message dropping, and text-or-file-id change detection, and verify parity tests including edits without change, an edited `@bot` message that is not ingested, a mention broadcast from a thread, a file removed by an edit, bot footers, and `!sync`
- [ ] 3.2 [backend] Build ingest and question events with deterministic identity, derived topic keys, the message reference with parent hint, and `channel_type` (envelope value, then the contract prefix rule, then a cached lookup for `G` and unknown prefixes), and verify tests for create, update, delete, replies, a message plus app mention yielding one question, and a failed lookup that emits no question
- [ ] 3.3 [backend] Implement produce-then-commit with no in-memory timers and verify tests for delivery failure, restart replay, and rebalance with no unflushed work
- [ ] 3.4 [backend] Implement `--ingest-only` replay and verify zero question events over records containing mentions
- [ ] 3.5 [backend] Implement the gap-fill job reading channel history for a window and verify a simulated outage emits events for every message and leaves indexed content unduplicated when run twice
- [ ] 3.6 [backend] Add pacing and `Retry-After` handling to gap fill and verify a test with a fake clock that the configured request rate is not exceeded and a 429 is waited out
- [ ] 3.7 [backend] Count and commit unparseable records without logging content and verify a corrupt record does not stall later records

## 4. Answerer

- [ ] 4.1 [backend] Implement channel-scoped retrieval behind a read port with a Milvus implementation, the shared collection-name rule, and not-ready collection handling, and verify tests for fail-closed input, a missing collection, an unindexed collection, `group` accepted, `im` and `mpim` refused, another channel holding the answer, and a test that the name rule equals the flow template
- [ ] 4.2 [backend] Build the query embedder from the flow mapped to routing key `slack`, cached by flow id and embeddings-configuration digest with a bounded metadata refresh interval, reject binary and sparse-only embeddings at startup, and verify tests for a changed configuration being picked up, a single read between refreshes, and a missing flow failing startup
- [ ] 4.3 [backend] Verify the streaming sample flow `sample_flows/use_cases/slack_rag_kafka_milvus.json` (created in `add-event-derived-flow-config`, extended in `add-slack-message-level-ingest`) maps the Slack identity fields, add the canonical footer exclusion, and verify it saves and validates with placeholders allowed and is rejected by batch execution
- [ ] 4.4 [backend] Fetch live thread context as the parent plus the replies inside the configured window (default thirty minutes) up to the message and page limits, mark truncation in the prompt, apply the token budget, and verify tests for a question before ingest, a window with more replies than the limit, replies older than the window not fetched, and oversized excerpts dropped lowest-ranked first
- [ ] 4.5 [backend] Synthesize through `LLMInferencePort` with the reply format, citations, the canonical footer shared with the router and exclusion patterns, and abstention rules, and verify tests that no subprocess starts, weak retrieval makes no model call, and the router drops a message carrying the footer
- [ ] 4.6 [backend] Implement the lease port with a Postgres adapter and an in-memory double, the table migration with its own version table, and the lease taken before retrieval (`in_progress` with expiry, reclaimable; `completed` permanent), and verify the migration creates the table and is repeatable, plus tests for redelivery, two replicas where only the holder does work, and a reclaimed expired lease
- [ ] 4.7 [backend] Post replies and apologies with Slack message metadata naming the question's `message_ts`, check correlated replies on reclaim with metadata included, and verify tests for crash after posting, a follow-up question in the same thread that is still answered, and an apology that is never duplicated
- [ ] 4.8 [backend] Add the immediate acknowledgement reaction after lease acquisition and verify it appears before retrieval and that a reaction failure does not fail the question
- [ ] 4.9 [backend] Implement the concurrency cap with per-partition completed-offset tracking, commit only through the highest contiguous completed offset, flush on revoke, and keep polling while paused, and verify tests for out-of-order completion, a pause longer than the poll interval, and a revoke with unfinished records
- [ ] 4.10 [backend] Implement bounded retry, `slack.questions.dlq` publication through the docpipe dead-letter builder, sanitized apology with correlation id, and commit-after-dead-letter, and verify tests that replies contain no paths, URIs, or exception text
- [ ] 4.11 [backend] Implement the pruning job for completed leases older than the question retention plus a margin, in bounded batches, and verify tests that old completed rows are deleted in batches and newer rows and unexpired `in_progress` rows stay
- [ ] 4.12 [backend] Confirm in a test workspace which Slack scopes are needed to read thread replies with message metadata and to post replies with metadata, record the exact scope list in the runbook, and verify a bot with only that list can do both

## 5. Platform, observability, and end-to-end

- [ ] 5.1 [backend] Add container build targets and Compose services for the three services and a networked Milvus and Postgres, and verify the stack starts from documented steps
- [ ] 5.2 [backend] Export metrics for consumer lag per group, bridge reconnects and produce latency, dead-letter depth, Slack 429 rate, and per-stage duration, and verify each metric appears on a local run
- [ ] 5.3 [backend] Document suggested alert thresholds for dead-letter depth, produce error rate, and consumer lag in the runbook (no alert definitions are shipped), include the dead-letter replay rule (drop a record whose key has a later record), and verify each named metric exists
- [ ] 5.4 [backend] Build the end-to-end harness skeleton with Kafka, Schema Registry, Milvus, and a fake Slack, runnable from one documented command, and verify a single message flows from bridge to indexed row
- [ ] 5.5 [backend] Add end-to-end cases for Slack redelivery and Kafka redelivery with no duplicate rows or replies, and verify they pass
- [ ] 5.6 [backend] Add end-to-end cases for ingest-only replay and a consumer rebalance, and verify they pass
- [ ] 5.7 [backend] Add end-to-end cases for dead-letter routing and a delete event purging a row, and verify they pass
- [ ] 5.8 [backend] Run the benchmark for Slack calls per minute against limits and record the numbers in the design
- [ ] 5.9 [backend] Run the benchmark for per-message ingest cost and collection count, record the results in the design, and verify partition and replica settings reflect all benchmark numbers

## 6. Rollout, retirement, and documentation

- [ ] 6.1 [backend] Write the staged rollout runbook (shadow bridge on its own Slack app or test workspace, ingest-only router comparison, answerer cutover order, reversal) and verify a dry run in a test workspace shows matching content and no double replies
- [ ] 6.2 [backend] Retire or deprecate `--socket-mode` in `examples/slack_rag_bot.py`, update `scripts/slack_bot.sh`, and fix stale docstring text, state in `docs/guides/SLACK_RAG_DEMO.md` that the bot and the Kafka services use separate collections, and verify the script and docs reference the new path
- [ ] 6.3 [backend] Move the architecture decisions into `docs/guides/` and link the services from the event streaming guide, and verify links resolve and documented commands run

## 7. Validation

- [ ] 7.1 [backend] Run `openspec validate add-slack-kafka-services --strict` and verify it passes
- [ ] 7.2 [backend] Run the unit tests for `services/slack/` and `pre-commit run --from-ref origin/main --to-ref HEAD` and verify both pass
