# Design

## Context

`examples/slack_rag_bot.py` holds a Socket Mode client whose `_on_request` acknowledges immediately, classifies with
`_classify_socket_message`, and queues ingest and ask jobs on one worker thread. Its answer path embeds the question,
retrieves from Milvus, synthesizes with the Bob or DAM command-line tool, and posts the reply. Per-channel collections
are patched into the compiled flow in memory. See proposal.md for motivation; the topic, key, identity, and schema
contracts are defined by `add-slack-kafka-event-contracts` and the ingest dead-letter behavior by
`harden-event-ingest-worker`; neither is restated here.

## Goals / Non-Goals

**Goals:**
- Every Slack event is durable before Slack is told it was received.
- Ingest and answering fail, scale, and deploy independently.
- A question is answered at most once and only from its own channel.

**Non-Goals:**
- Exactly-once delivery across Kafka and Slack. Answering uses a lease and a reply check, which is idempotence.
- Reproducing the in-process bot's other modes (polling, `!sync`).
- Multi-workspace isolation: the `channel_id` filter omits `team_id`, so Enterprise Grid or Slack Connect setups where
  channel ids could collide across workspaces are out of scope for v1.

## Decisions

### 1. Single-purpose services in one standalone project

`services/slack/` holds `bridge/`, `router/`, `answerer/`, `replay/`, and `common/` (Kafka consumer and producer
builders, settings, logging, health), next to the `contracts/` package from `add-slack-kafka-event-contracts`. The
directory is a standalone uv project with its own `pyproject.toml`, `uv.lock`, lint, type-check, and coverage
configuration. It is not a member of the root workspace, so the root manifest, lockfile, and image are untouched and
core carries no Slack dependency. The bridge, router, and replay consumer import only Kafka and Slack client libraries,
while the answerer adds the `docpipe` library through an optional dependency group, so those images stay small. The
answerer has its own small dead-letter publisher instead of importing docpipe internals, and `common/` follows the same
Kafka-security environment names as the ingest worker. Any manifest change inside `services/slack/` is followed by
`uv lock` there, with manifest and lockfile committed together.
Alternative: a separate repository. Rejected because the answerer must track docpipe's ports and the contracts change
with the ingest worker.

### 2. Bridge: produce, then acknowledge

The Socket Mode listener hands each envelope to a producer and registers the acknowledgement inside the delivery
callback. A delivery timeout of about two seconds leaves room inside Slack's three second window for the failure to
surface without an ack, so Slack redelivers. The bridge never inspects content beyond computing the key and headers
required by the contract.
Shadow caveat: Slack spreads events across all open connections of one app, so a bridge sharing an app with the live
bot would take roughly half the events from it. Shadow mode therefore needs its own Slack app or a test workspace.
This is a deployment procedure rather than service behavior, so it lives in the rollout runbook (task 6.1) and not in a
bridge requirement.

### 3. Router: stateless per record, commit after produce

For each raw record the router classifies, produces zero to two events, waits for delivery, and commits. With no
debounce there is no in-memory work to lose, so rebalances need no special handling beyond the normal commit. The
router needs the bot's user and bot ids, obtained once at startup with `auth.test`.
Classification is a port of `_classify_socket_message` plus three changes: a `message_deleted` becomes a `delete`
event, direct messages are dropped, and an edit counts as a change when its text or its set of attached file ids
differs. An edit that counts as a change is emitted as two events, a `delete` with routing key `slack.delete` and then
an `update` with routing key `slack.ingest`, both keyed `<team_id>:<channel_id>:<message_ts>`, produced in that order
before the raw offset is committed. The key keeps them on one partition, so the ingest worker runs the delete first and
the update writes what the edited message still contains; this is how a removed file or an emptied message loses its
rows while the ingest flow stays pure ingest. A new message uses `slack.ingest` and a deleted message `slack.delete`.
The existing function returns for `message_changed` before it checks for a bot mention, so an edited
`@bot ...` message would be ingested as content. The port moves the mention check ahead of the edit rule, and allows
`thread_broadcast` in mention extraction. `app_mention` payloads carry no channel type, so the router fills it from the
channel id prefix or a lookup, as the contract requires. The bot's reply footer is one canonical string shared by the
answerer (which appends it), the router (which drops messages carrying it), and the sample flow's exclude patterns, so
the three cannot drift.
Mentions are questions and are not ingested, as in the current bot.

### 4. Question identity and dedup

A message and an `app_mention` for one timestamp both arrive. The router keeps a bounded recent-keys set to suppress
the common duplicate, but correctness does not rely on it: the question record's identity is derived from team,
channel, and message timestamp, and the answerer's lease is the backstop.
Alternative: a durable dedup store in the router. Rejected because ingest events are idempotent and question
duplicates are caught downstream.

### 5. Answerer: fail closed on channel, filter in the query

All channels share one collection, so the boundary is a row filter, and it has three layers. The answerer builds the
filter only from a `channel_id` that matches `^[CG][A-Z0-9]+$`, because the value is interpolated into a Milvus filter
expression. The read port requires a channel argument and has no unfiltered search. After the search, every returned
row is checked against the question's `channel_id`, and a mismatching row is dropped and counted, so a backend or filter
bug cannot leak another channel's text. The answerer reads the channel only from the event; there is no default
channel setting. Only `channel_type` values `channel` and `group` are answered; `im`, `mpim`, empty, or unknown
values yield a fixed "cannot answer here" reply and no retrieval; an event with no usable `channel_id`, or one that does
not match the pattern, is dead-lettered before a lease, reaction, or embedding.
Alternative: one collection per channel. Rejected because event-derived collection names need placeholder
substitution in the flow engine, race-safe creation per channel, and a growing collection count.
Alternative: also verify the asker belongs to the channel. Dropped by design, since the answer is scoped to
the channel the question was asked in.

### 6. Same embeddings as the flow

The answerer loads the flow mapped to routing key `slack.ingest` and builds its embedding client from that flow's embeddings
node. One source of truth prevents query and stored vectors from drifting apart when the model changes. Building a
client per question would be wasteful, so the client is cached by flow id and a digest of the embeddings
configuration, and the flow metadata is re-read at most once per configurable interval; a changed configuration
produces a new digest and so a new client. A flow whose embeddings node yields binary or sparse-only vectors cannot be
searched with a dense query vector, so startup rejects it. The streaming flow is a dedicated sample,
`sample_flows/use_cases/slack_rag_kafka_milvus.json`, created in `add-slack-message-level-ingest` with one static
collection and the Slack identity fields; this change adds the footer exclusion. The existing batch sample stays as it is.
The answerer reads that flow through the docpipe REST API (`GET /event_mappings/slack.ingest`, then `GET /flows/{id}`,
configured by `DOCPIPE_API_URL`), so a re-saved flow is picked up at the next refresh. A failed refresh keeps the cached
client, but a flow that cannot be read at startup stops the answerer. Startup also stops when the configured LLM
provider (`SLACK_LLM_PROVIDER`, `SLACK_LLM_MODEL_ID`) cannot be created, or when `SLACK_VECTOR_DB_PROVIDER` names
anything but `milvus`; there is no placeholder answer or stub flow.
Alternative: duplicate embedding settings in the answerer's environment. Rejected for drift risk.

### 6a. Event mappings for both routing keys

The ingest worker resolves a flow from the routing key through `EventMappingService`, so the Slack deployment registers
two mappings: `slack.ingest` to the saved flow created from `slack_rag_kafka_milvus.json`, and `slack.delete` to the saved
flow created from `slack_delete_milvus.json`, the one-node delete flow (`add-slack-message-level-ingest`). Registration
is a one-shot, repeatable step in the Slack Compose profile that uses the existing flow and event-mapping APIs, so a
fresh stack has both mappings before the router produces its first event. Both flows target the same collection, which
the answerer reads.

### 7. Retrieval behind a read port

A small read port (`search(collection, channel_id, vector, top_k, min_score)`, with `channel_id` required) with a Milvus implementation keeps vendor calls out
of answering logic. The existing write-oriented vector store port is left unchanged. Other databases add an
implementation later.

### 8. Lease in Postgres, taken first

The reply lease is a row keyed by team, channel, and message timestamp in the same Postgres the other components
already use. It is acquired before any retrieval or model call, otherwise two replicas would both do the expensive
work and race only at the end. States: `in_progress` with an `expires_at` (inserted with a conflict-ignoring statement;
an expired row can be reclaimed with a compare-and-set update) and `completed` (permanent, set only after the reply or
apology is posted). A replica that loses the race makes no retrieval or model call.
A crash between posting and marking `completed` leaves an expired `in_progress` row. To avoid answering twice, each
reply is posted with Slack message `metadata` (for example event type `docpipe_rag_reply` and a payload naming the
question's `message_ts`). On reclaiming an expired lease the answerer reads the thread with all metadata included and
treats only a bot reply whose metadata names this exact `message_ts` as proof of an earlier answer. Checking merely
"has the bot replied in this thread" would suppress a legitimate follow-up question in the same thread. Failure
apologies carry the same metadata and go through the same lease.
Storage: one table with the columns `team_id`, `channel_id`, `message_ts`, `state`, `holder`, `expires_at`,
`completed_at`, and `created_at`, keyed by `(team_id, channel_id, message_ts)`. The table is created by an Alembic
migration that the answerer owns, with its own version table so it cannot collide with the job-management migrations.
Completed rows are only needed while the question can still be redelivered, which is bounded by the seven-day
`slack.questions` retention, so a pruning job deletes completed rows older than that retention plus a margin, in bounded
batches. Unexpired `in_progress` rows are never pruned. The lease logic is a port with a Postgres adapter, and tests use
an in-memory double, which keeps the answerer's logic testable without a database.
Alternative: Redis. Rejected to avoid a new dependency; either satisfies the requirement.

### 9. Prompt through the inference port with a budget

The prompt is assembled in memory from excerpts and live thread messages, trimmed to a token budget by dropping the
lowest-ranked excerpts first and then the oldest thread messages, and sent through `LLMInferencePort`. No process
arguments, files, or tool access are involved, which removes the command-line and argument-length problems of the
current path. Live thread context fetches the parent message (one call, limit one) and then the replies inside a configurable window
before the question (default thirty minutes) with `oldest` set to the window start, in Slack's chronological order, up to
a message limit and a page limit. Slack returns replies oldest first and offers no newest-first option, so "the most
recent N" cannot be requested directly; a time window is the bounded way to reach the recent end of a long thread.
When the limits cut the window short, the prompt says so, so the model does not present partial context as complete.
Older replies reach the answer only through retrieval of the ingested content.
Concurrency is capped with a semaphore. Questions finish out of order, so a plain "commit after each" would commit past
an unfinished earlier record and lose it on a crash. Each partition tracks its completed offsets and commits only the
highest offset below which every record is complete, flushing on partition revoke. When the cap is full the consumer
pauses its partitions but keeps calling `poll`, because pausing without polling would exceed the maximum poll interval
and evict the consumer from the group. A simpler alternative, one in-flight record per assigned partition, avoids the
tracking at the cost of per-partition parallelism; the tracking approach is preferred so a few partitions can still use
all model slots.

### 10. Retries and sanitized failure

The answerer retries a bounded number of times, then publishes to `slack.questions.dlq` with its own publisher and
posts one generic apology containing a correlation id that is also logged. Reply text never includes exception text.
The offset is committed only after the dead-letter delivery is confirmed (a flush timeout is a failure), mirroring the
ingest worker; a failed publication leaves the offset uncommitted so the record is delivered again. Worker threads never
touch the consumer: they queue the contiguous watermark and the poll thread commits `watermark + 1`, and a partition
revoke commits what finished and leaves unfinished records uncommitted. Retry lives here, in an application that owns the
lease and the reply, and not in the docpipe listener.

### 11. Replay consumer for dead-lettered ingest events

The ingest worker dead-letters a failed event and moves on, so something must replay it. The replay consumer is a small
service that reads `${KAFKA_INPUT_TOPIC}.dlq`, skips placeholder records (`x-dlq-placeholder`), and for each other
record checks the input-topic partition named by `x-source-partition` for a record with the same key at a later offset
than `x-source-offset`. A later record means newer state exists, so the dead-lettered one is dropped; this stops a
dead-lettered `create` from resurrecting a message that a later `delete` removed. Otherwise the value is produced
unchanged to the input topic under the same key (the ingest operators are idempotent), with an incrementing
`x-replay-count` that stops replay at a maximum. Production is paced. A dead-lettered `delete` leaves content
searchable, so a metric and log line surface it. The consumer needs read access to the dead-letter and input topics
(`add-slack-kafka-event-contracts`). The scan reads from `x-source-offset + 1` to the partition end; replay is rare,
so the cost is acceptable.
Alternative: store a latest-offset-per-key index. Rejected as new state for a rare path.

### 12. Staged rollout, reversible at each step

1. Bridge in shadow on a separate Slack app or test workspace (a shared app would split events between the two
   connections); compare raw volume with the live bot.
2. Router with ingest-only replay into a scratch collection; compare content with the old bot's for the same threads.
3. Answerer in a test channel; then switch the live app's Socket Mode to the bridge, enable questions, and disable the
   in-process bot's replies. To avoid double replies, disable the old bot's answering first, then enable questions.
4. Retire the in-process Socket Mode path after a soak period.
Reversal: re-enable the old bot and stop the router's question output; ingested data stays valid.

## Risks / Trade-offs

- [Embedding parity depends on reading the mapped flow] -> Startup fails when the flow or its embeddings node is
  missing; covered by a test.
- [A Postgres outage blocks answering] -> Questions are retried, then dead-lettered; replies stay at-most-once.
- [Slack rate limits under message-level ingest] -> The benchmark task measures calls per minute against limits before
  cutover; the TTL caches from message-level ingest reduce lookups.
- [The row filter is the only channel boundary in a shared collection] -> Validated `channel_id`, a required read-port
  argument, and a per-row post-check; tests assert the filter on every search.
- [A dead-lettered delete leaves content searchable] -> The replay consumer alerts on it and replays it.
- [A dead-lettered `delete` from an edit pair is dropped as superseded, because the paired `update` is a later record
  with the same key] -> Text rows are still replaced by the update's strict replace; only rows of a file removed by that
  edit can remain until the message is next edited or deleted. The dead-letter metric and log line make it visible.
- [Live thread fetch adds Slack calls per threaded question] -> Two calls plus pages, bounded by the page limit.
- [Slack scopes for reading reply metadata] -> A rollout task confirms the exact scopes before cutover.

## Migration Plan

Follow the staged rollout in decision 12. Create the topics and register the schemas first (the contracts change),
then deploy the hardened ingest worker, then the services and the replay consumer. No data migration beyond the one-time re-ingest noted in
`add-slack-message-level-ingest`.

## Open Questions

- Benchmark numbers (Slack calls per minute, per-message ingest cost, collection count) that decide partition counts
  and replica sizes; the specs do not depend on them.
- The architecture decisions recorded in this design should be moved into a Slack guide under `services/slack/` when
  the services land (task 6.3).
