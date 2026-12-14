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
The adapter, the purge-predicate hook, and the answerer's validation all use that parser, so they cannot disagree.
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

### 5a. An edit reconciles by message, inside the vector database operator

Strict replace only sees sources present in the incoming table. An edit that removes a file leaves the old file row
behind, because its `source_id` is absent from the new table, and an edit that leaves no ingestible content produces
zero rows, so the engine would skip the vector database node and nothing would be replaced at all. The core dispatch
path must stay operation-agnostic, so this lives in operators:

- When the incoming table has rows and the vector database node is configured with `replace_by_fields`
  (`["channel_id", "message_ts"]` in the sample flow), the operator first purges every stored row whose values for those
  fields match any incoming row, then writes. An edit that drops a file therefore removes the old file row, because
  the surviving message row names the same message.
- When the incoming table has zero rows, the operator reads purge predicates from the table's schema metadata under the
  key `docpipe.purge_predicates` (a JSON list of field-to-value objects). The ingest operator writes them for a
  `delete` event, and for an `update` event whose message no longer has ingestible content.

The same code path serves both; the vector database operator never sees the event operation. The window between purge
and write is inside one operator call, so a failure there fails the attempt and the listener dead-letters the event;
replaying it re-adds the content, so the outcome is fully indexed or fully absent, never partially duplicated.
Alternative: diff old and new source sets and purge only the missing ones. Rejected because it needs a read before the
write and still has to special-case zero rows.

### 5b. Zero-row runs reach the vector database node, and creation is race-safe

The streaming engine skips every node that receives an empty table. `AbstractOperator` gains a class attribute
`run_on_empty_input` (default false), true for the vector database operator. The engine runs a flagged operator on an
empty table and still skips extract, chunker, and embeddings, which pass the same table through, so the schema metadata
reaches the vector database node. With no predicates and no rows, the operator still returns early as it does today.
A single flow handles `create`, `update`, and `delete`, because a second routing key with a delete-only flow would be
skipped by the same rule.
Two workers can create the same absent collection at once. Creation tolerates the conflict: on a creation failure the
operator re-checks existence, validates the schema, and continues. The Milvus collection is loaded at the end of
creation, and a worker that lost the race waits a bounded time for a loaded collection. A worker that did not create
the collection never drops it.

### 6. Delete is an ingest result, not a dispatch path

A `delete` event reaches the ingest operator like any other. The ingest operator asks the source provider for purge
predicates for the reference and operation, emits zero rows with the predicates in schema metadata, and makes no Slack
request (the message is gone). Slack maps a message reference to `{channel_id, message_ts}` and a file reference to
`{source_id}`. Running the whole flow needs no tombstone row through extraction, chunking, and embedding, because those
nodes are skipped on zero rows. A flow with no vector database node therefore removes nothing for a delete; the sample
flow includes one, and the guide says so.

### 7. Purge port is optional per provider

The vector store port gains a purge method that takes a list of predicates. Milvus implements it with a filter delete.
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
- [A flow without a vector database node ignores deletes] -> Core does not inspect flow nodes; the sample flow and the
  guide state the requirement, and a delete that fails is dead-lettered and alerted by the replay consumer.
- [A dead-lettered delete leaves content searchable until replay] -> The replay consumer alerts on dead-lettered
  deletes (`add-slack-kafka-services`).
- [`channel_id` is the access boundary in a shared collection] -> The answerer applies a validated `channel_id` filter and
  checks returned rows (`add-slack-kafka-services`).

## Migration Plan

1. Deploy `harden-event-ingest-worker` first, so the `delete` operation and dead-letter topic exist.
2. Deploy the new version. Existing Slack collections keep old rows; re-ingest into a fresh collection or drop them.
3. Roll back by restoring the previous version; message-level rows remain and are ignored by thread-level flows.

## Open Questions

None. A message that becomes non-ingestible on edit has its rows purged by the zero-row path in decision 5a.
