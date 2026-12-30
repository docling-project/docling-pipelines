# Design

## Context

`SlackSourceAdapter.bind_file_reference()` accepts only `slack://<channel>/thread/<ts>` and pins ingestion to that
thread; `_fetch_thread_documents()` calls `conversations.replies`, and later `fetch_binary_content()` calls it again
when rendering. `IngestSourceOperator` sets the document id to `md5(metadata["source"])`, and Slack's `source` is the
message permalink, so a message, its files, and its thread document all hash alike. Chunk primary keys in Milvus are
`sha3(file_id)_sha3(content)`, so edits yield new keys and `_cleanup_stale_pks` removes the old ones, but
redelivery of identical content re-inserts equal keys, and Milvus does not enforce primary-key uniqueness on
`insert`. `InputEventOperation` gains `delete` in `harden-event-ingest-worker`, and the dispatch path stays operation-agnostic.
See proposal.md for motivation.

## Goals / Non-Goals

**Goals:**
- Re-processing any event any number of times leaves the collection unchanged.
- An edit, a removed file, or a delete changes the collection to match Slack.
- A streaming event costs one message fetch.

**Non-Goals:**
- Exactly-once delivery; idempotence is the answer to at-least-once.
- Back-filling or migrating existing Slack collections.

## Decisions

### 1. Reference form and identity

Message reference: `slack://<channel>/message/<ts>`; a reply appends `?thread_ts=<parent>`. A reply is not returned by
`conversations.history`, so a lookup of one reply needs its parent; the hint carries it. File reference:
`slack://<channel>/file/<file_id>`, the form file documents already use. The grammar is settled:
`slack://<channel_id>/<kind>/<key>[?thread_ts=<parent_ts>]`, parsed by one shared parser owned by this change, which validates the channel identifier (`^[CG][A-Z0-9]+$`), the
kind, and the timestamp, and strips the query before anything else sees the reference. Identity therefore depends only
on channel and timestamp, which are unique and stable, and a hint can never leak into `source_id` or `message_ts`.
The adapter, the delete mode of the vector database node, and the answerer's validation all use that parser, so they cannot disagree.
Alternative: a path form such as `message/<parent>/<ts>`. Rejected because it makes one message addressable two ways.

### 2. Identity from `source_id` for Slack only

The ingest operator hashes `source_id` instead of the permalink when the provider declares source-based identity;
only Slack does. Other providers keep their ids, so nothing else re-ingests. Because chunk keys derive from the id,
message and file rows from one message no longer overwrite each other on any backend.

### 3. One document per message, files alongside

A message document holds the author, time, and text of one message. Each ingestible file in the message is a separate
document, as today. This keeps one embedding unit small and makes edits and deletes affect one message. Thread context
for answering comes from live Slack in the answerer, not from the index.

### 4. Identity fields for filtering and purge

Rows carry seven string columns: `source_id`, `message_ts`, `thread_ts`, `author_id`, `permalink`, `channel_id`, and
`team_id`. One name, `author_id`, is used everywhere (flow mappings, specs, tasks). The ingest operator's metadata
`features` map declares all seven as available for the vector database. Today `source_id` is declared but marked
unavailable for the vector database, and Milvus skips features marked that way when it builds a collection, so the
declaration must change for the field to be stored; the other six are new declarations. `source_id`, `message_ts`, and
`channel_id` are never null; `thread_ts` is the message's own timestamp for a top-level message; `author_id`,
`permalink`, and `team_id` may be null (a bot message with no user; a workspace identity that could not be read).
The columns are added only to Slack output, so other providers' schemas do not change, and an empty Slack result keeps
the columns so downstream schema checks do not fail on zero rows.
`(channel_id, message_ts)` is the message purge key: deleting a message removes its text row and the rows of files
shared in it, even though a deleted message cannot be fetched to learn its files. `message_ts` alone is unique only
within one channel, so the composite key is required in a single shared collection. Deleting a file removes by
`source_id`, which already contains the channel.
Alternative: store the list of file ids on the message row. Rejected because it needs a read-before-delete.

### 5. Replace semantics through the existing key scheme, made strict

Content-hashed keys plus stale-key removal already give replace-on-edit. Two gaps remain: equal keys are inserted
twice, and a cleanup failure is logged and ignored. In streaming execution the operator removes existing keys equal to
the incoming keys as well as stale keys, or uses the provider's native replace, and a failure fails the attempt.
Batch behavior keeps its tolerant cleanup, so existing batch flows are unchanged.
The Milvus stale-key query needs the collection loaded. Validating an existing collection loads it, but creating one
does not, so the first write to a brand-new collection would make strict cleanup fail. The create path therefore loads
the collection as its last step, and creation is race-safe (decision 5b).
Alternative: switch Milvus to `upsert`. Rejected as the only mechanism because older servers lack it; the adapter may
use it where available.

### 5a. An edit reconciles by message, through a separate delete flow

Strict replace only sees sources present in the incoming table. An edit that removes a file leaves the old file row
behind, because its `source_id` is absent from the new table, and an edit that leaves no ingestible content produces
zero rows, so nothing would be replaced at all. Rather than teach the ingest flow to purge, the ingest flow stays pure
ingest and the removal is a separate event handled by a separate flow (decision 6). The router emits, for an edit that
changes text or files, a `delete` event (routing key `slack.delete`) followed by an `update` event (routing key
`slack.ingest`) for the same message, on the same partition key, so the delete runs first and removes every stored row
of the message, text and files. The `update` then writes whatever the edited message still contains, so an emptied
message ends with no rows.
If the `delete` is dead-lettered and the `update` succeeds, text rows are still replaced by the strict replace in
decision 5, and only rows for files removed by the edit can linger until the next edit, delete, or re-ingest.
Alternative: a `replace_by_fields` option on the vector database node plus purge predicates carried in the ingest
table's schema metadata, and a `run_on_empty_input` flag so the engine runs the node on zero rows. Rejected after
maintainer review: it spreads one concern across three operators and the engine, and the ingest flow stops being pure.
Alternative: diff old and new source sets and purge only the missing ones. Rejected because it needs a read before the
write.

### 5b. Creation is race-safe

Two workers can create the same absent collection at once. Creation tolerates the conflict: on a creation failure the
operator re-checks existence, validates the schema, and continues. The Milvus collection is loaded at the end of
creation, and a worker that lost the race waits a bounded time for a loaded collection. A worker that did not create
the collection never drops it.

### 6. Delete is a dedicated one-node vector database flow

Deletes and purges are handled by a dedicated flow of a single `vectordb` node, `slack_delete_milvus.json`, mapped to
the routing key `slack.delete`; the ingest flow `slack_rag_kafka_milvus.json` is mapped to `slack.ingest`. The dispatch
path stays operation-agnostic: the routing key alone selects the flow. The vector database node is configured with
`operation: "delete"` and `reference_scheme: "slack"`, and the same `provider_config` collection as the ingest flow. In
that mode the operator reads the event's `file_reference` from the runtime `input_event`, parses it with the shared
Slack reference parser (decision 1), and builds the predicates: a message reference maps to `{channel_id, message_ts}`
and a file reference to `{source_id}`. A thread reference or a malformed reference fails the attempt. It then purges
(decision 7) and writes nothing. No Slack request is made, because the message is gone, and the node needs no embeddings
or feature mappings.
The ingest operator does no purge work. A `delete` event that reaches it anyway yields zero rows and makes no Slack
request.

### 6a. A delete-mode vector database node may be the root of a one-node streaming flow

`StreamFlowValidator._validate_root` requires an `ingest_source` root. The delete flow has no ingest node, so the
validator gains one narrow exception: a flow that has exactly one node, whose operator is `vectordb` and whose effective
configuration sets `operation` to `delete`, passes. Everything else keeps the existing rule: a `vectordb` root in write
mode, a delete-mode `vectordb` node in a flow with other nodes, and any other non-ingest root are still rejected. The
streaming engine binds the event to the root node as it does for `ingest_source`, passing `input_event` as a runtime
parameter, and starts the root with an empty table. Nothing else in the engine changes, and no operator attribute or
metadata convention is added.
Alternative: put a no-op ingest root in front of the node. Rejected because the delete flow would then be a two-node flow
whose ingest node must be taught to do nothing.

### 7. Purge port is optional per provider

The vector store port gains a purge method that takes a list of predicates; the delete mode in decision 6 calls it.
Milvus implements it with a filter delete.
Other adapters raise an unsupported error that names the provider, which keeps them unblocked for reads and writes.
The Milvus purge is stricter than a bare delete: it returns zero removed when the collection does not exist (checked
with `has_collection`, not the existing existence helper, which swallows every exception and would turn an outage into
"absent"), checks each predicate field against the collection schema, loads the collection first because a fresh worker
has not loaded it, and validates and escapes every filter value instead of formatting it into the expression.
Identifier-shaped values are validated by pattern (`channel_id` `^[CG][A-Z0-9]+$`, `message_ts` a Slack timestamp) and
other values are escaped. A connection or authorization error propagates, the attempt fails, and the listener
dead-letters the event.

### 8. Caches get a lifetime, tokens stay hashed

The Slack adapter's caches today are per instance, but a fresh ingest operator is built for every event and a second
adapter instance serves the binary-content step, so instance caches give no reuse in streaming. The caches (workspace
identity, users, channels) move to class-level storage guarded for concurrent use, expire after a configurable
lifetime (default ten minutes) against a monotonic clock, and are keyed by a token digest; a test pins that no key
contains the token. A third cache holds the fetched message for a short time, keyed by token digest and `source_id`, so
the render step on a different adapter instance does not fetch the message a second time. Channel names are looked up
from the channel cache before falling back to a per-channel info call. Lifetime, not scope, is the control, because
streaming runs have no job run to scope caches.

### 8a. Rate limits

Every Slack request honors `429` with the `Retry-After` interval, up to a bounded number of retries, then fails the
attempt, which the listener dead-letters for later replay. A bulk gap-fill from the router emits one event per message, so the ingest worker is
the natural throttle: it processes one event at a time, and a gap-fill that outruns Slack's limits slows down rather
than failing. The router paces gap-fill production itself (see `add-slack-kafka-services`).

### 9. Batch catch-up uses message grouping

The supported catch-up mode is `grouping_mode: message` with threads, which now yields replies as documents with the
same identities as streaming. Thread and day grouping stay available for batch use but must not share a collection with
message rows; docs say so.

## Risks / Trade-offs

- [A file shared in two messages is one document, so deleting one message removes its rows] -> A later update or
  re-share restores it; the case is rare in chat and is documented.
- [Per-message rows lose thread context at retrieval] -> The answerer reads live thread context from Slack.
- [A reply cannot be fetched if the hint is wrong or the parent was deleted] -> The attempt reports no message, and the
  event succeeds with nothing written; retention of the raw event allows replay.
- [Existing collections hold old identifiers] -> One-time re-ingest, noted as BREAKING.
- [Delete of a missed message never purges] -> Gap-fill in the router (`add-slack-kafka-services`) covers missed
  events; there is no tombstone store.
- [No `slack.delete` mapping means deletes match no flow] -> Core does not inspect mappings; the sample flows and the
  guide state that both routing keys must be mapped, and `add-slack-kafka-services` registers both mappings.
- [The root exception in `StreamFlowValidator` is broader than intended] -> It requires one node, the `vectordb`
  operator, and `operation` `delete`; tests cover each rejected neighbor. The full `FlowValidator` is unchanged and
  still expects an ingest root, so the delete flow is a streaming flow and is not run through batch execution.
- [Delete and update are two events, so one can fail without the other] -> Both share a partition key and run in order;
  the failure modes are listed in decision 5a.
- [A dead-lettered delete leaves content searchable until replay] -> The replay consumer alerts on dead-lettered
  deletes (`add-slack-kafka-services`).
- [`channel_id` is the access boundary in a shared collection] -> The answerer applies a validated `channel_id` filter and
  checks returned rows (`add-slack-kafka-services`).

## Migration Plan

1. Deploy `harden-event-ingest-worker` first, so the `delete` operation and dead-letter topic exist.
2. Deploy the new version. Existing Slack collections keep old rows; re-ingest into a fresh collection or drop them.
3. Roll back by restoring the previous version; message-level rows remain and are ignored by thread-level flows.

## Open Questions

None. A message that becomes non-ingestible on edit has its rows purged by the `slack.delete` event that precedes its
`update` (decision 5a).
