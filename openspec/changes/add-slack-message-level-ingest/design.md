# Design

## Context

`SlackSourceAdapter.bind_file_reference()` accepts only `slack://<channel>/thread/<ts>` and pins ingestion to that
thread; `_fetch_thread_documents()` calls `conversations.replies`, and later `fetch_binary_content()` calls it again
when rendering. `IngestSourceOperator` sets the document id to `md5(metadata["source"])`, and Slack's `source` is the
message permalink, so a message, its files, and its thread document all hash alike. Chunk primary keys in Milvus are
`sha3(file_id)_sha3(content)`, so edits yield new keys and `_cleanup_stale_pks` removes the old ones, but
redelivery of identical content re-inserts equal keys, and Milvus does not enforce primary-key uniqueness on
`insert`. `InputEventOperation` is `create` or `update`. See proposal.md for motivation.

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
`slack://<channel_id>/<kind>/<key>[?thread_ts=<parent_ts>]`, parsed by the one shared parser introduced in
`add-event-derived-flow-config`, which validates the channel identifier and kind and strips the query before anything
else sees the reference. Identity therefore depends only on channel and timestamp, which are unique and stable, and a
hint can never leak into `source_id` or `message_ts`. Both the provider hook and the adapter use that parser, so the
two cannot disagree.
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

Rows carry five string columns: `source_id`, `message_ts`, `thread_ts`, `author_id`, and `permalink`. One name,
`author_id`, is used everywhere (flow mappings, specs, tasks). The ingest operator's metadata `features` map declares
all five as available for the vector database. Today `source_id` is declared but marked unavailable for the vector
database, and Milvus skips features marked that way when it builds a collection, so the declaration must change for the
field to be stored; the other four are new declarations. `source_id`, `message_ts` are never null; `thread_ts` is the
message's own timestamp for a top-level message, `author_id` and `permalink` may be null (a bot message with no user).
The columns are added only to Slack output, so other providers' schemas do not change, and an empty Slack result keeps
the columns so downstream schema checks do not fail on zero rows.
`message_ts` is the purge selector: deleting a message removes its text row and the rows of files shared in it, even
though a deleted message cannot be fetched to learn its files. Deleting a file removes by `source_id`.
Alternative: store the list of file ids on the message row. Rejected because it needs a read-before-delete.

### 5. Replace semantics through the existing key scheme, made strict

Content-hashed keys plus stale-key removal already give replace-on-edit. Two gaps remain: equal keys are inserted
twice, and a cleanup failure is logged and ignored. In streaming execution the operator removes existing keys equal to
the incoming keys as well as stale keys, or uses the provider's native replace, and a failure fails the attempt.
Batch behavior keeps its tolerant cleanup, so existing batch flows are unchanged.
The Milvus stale-key query needs the collection loaded. Validating an existing collection loads it, but creating one
does not, so the first write to a brand-new collection would make strict cleanup fail. The create path therefore loads
the collection as its last step (see `add-event-derived-flow-config`).
Alternative: switch Milvus to `upsert`. Rejected as the only mechanism because older servers lack it; the adapter may
use it where available.

### 5a. An edit reconciles by message, because replace works per source

Strict replace only sees sources present in the incoming table. An edit that removes a file leaves the old file row
behind, because its `source_id` is absent from the new table, and an edit that leaves no ingestible content produces
zero rows, so the engine skips the vector database node entirely and nothing is replaced at all. So an `update` event
for a message first purges every row with that `message_ts` (the same short path as delete), then runs the flow. If the
flow then fails, the attempt retries; purge is idempotent and a retry re-adds the content, so the outcome is fully
indexed or fully absent. The brief window with no rows for that message is acceptable at-least-once behavior.
Alternative: diff old and new source sets and purge only the missing ones. Rejected because it needs a read before the
write and still has to special-case zero rows.

### 6. Delete is a short path, not a flow run

`delete` events skip ingestion. The dispatch service finds vector database nodes in the flow, resolves their
configuration with the same event placeholders (so the channel's collection is chosen), and asks the operator to
purge by the selector the source provider names for the reference. Running the whole flow would need a tombstone row
carried through extraction, chunking, and embedding, which none of those operators expect.
The provider hook mirrors the variables hook from `add-event-derived-flow-config`: Slack maps a message reference to
(`message_ts`, ts) and a file reference to (`source_id`, reference).

### 7. Purge port is optional per provider

The vector store port gains a purge method. Milvus implements it with a filter delete. Other adapters raise an
unsupported error that names the provider, which keeps them unblocked for reads and writes.
The Milvus purge is stricter than a bare delete: it returns zero removed when the collection does not exist (checked
with `has_collection`, not the existing existence helper, which swallows every exception and would turn an outage into
"absent"), checks the selector field against the collection schema, loads the collection first because a fresh worker
has not loaded it, and validates and escapes the filter value instead of formatting it into the expression. A
connection or authorization error propagates so the event retries.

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
attempt for the normal retry path. A bulk gap-fill from the router emits one event per message, so the ingest worker is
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
  create succeeds with nothing written; retention of the raw event allows replay.
- [Existing collections hold old identifiers] -> One-time re-ingest, noted as BREAKING.
- [Delete of a missed message never purges] -> Gap-fill in the router (`add-slack-kafka-services`) covers missed
  events; there is no tombstone store.

## Migration Plan

1. Deploy the new version. Existing Slack collections keep old rows; re-ingest into fresh collections or drop them.
2. Register the event schema revision that adds `delete` before producers emit it.
3. Roll back by restoring the previous version; message-level rows remain and are ignored by thread-level flows.

## Open Questions

None. A message that becomes non-ingestible on edit has its rows purged by the update reconciliation in decision 5a.
