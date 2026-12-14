# Proposal

## Why

Kafka delivers events at least once, and the Slack ingest path is only conditionally safe to repeat. A thread event
re-indexes the whole thread on every reply, a message and the files shared in it hash to the same document
identifier, Milvus writes with `insert`, and the event model has no way to say a message was deleted. The
decision is one row per Slack message, with each event referencing one message, so ingest becomes cheap per event,
repeatable, and able to remove content.

## What Changes

- Slack streaming events reference a single message or file and produce message-level documents, replacing the
  thread-level document for the Kafka path.
- Slack documents get identifiers derived from `source_id`, so messages, files, and threads never collide.
- Each Slack row carries five string columns, `source_id`, `message_ts`, `thread_ts`, `author_id`, and `permalink`,
  declared by the ingest operator as usable in vector database mappings (`source_id` is flipped to available).
- Streaming runs replace a source's rows exactly and fail when stale rows cannot be removed. An `update` event purges
  the message's rows by `message_ts` first, so removed files and emptied messages leave nothing behind.
- The event `operation` gains `delete`, which purges stored rows without running ingestion.
- The vector database operator can purge rows by a stored selector field, safely: absent collection means zero rows,
  connection errors propagate, the collection is loaded first, and the filter value is validated and escaped.
- Per-event Slack cost drops: one fetch per event (shared across adapter instances), workspace metadata caches are
  process-wide, thread-safe, and expire, and every request honors `Retry-After`.
- Batch message grouping includes replies, so a batch catch-up matches streaming.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `backend/ingest-source-operator`: Adds Slack message and file references, message-level documents, source-based
  identity, identity fields, single fetch per event, and bounded caches.
- `backend/vectordb-operator`: Adds idempotent replacement in streaming and purge by source selector.
- `backend/event-stream-processing`: Adds the `delete` operation and its purge behavior.

## Non-goals

- No router, bridge, or answerer behavior; those are in `add-slack-kafka-services`.
- No team or channel filter fields for access control. A channel's collection is its boundary, per the design.
- No debounce of ingest events; each message is its own event.
- No chunker tokenizer cache, which waits for `add-docling-chunker-upgrades`, and no vector database client reuse.
- No skipping of unchanged file downloads; per-message events already avoid most repeats.
- No purge implementation for OpenSearch or Weaviate; Milvus is the v1 provider and others fail with an explicit
  error until implemented.
- No support for mixing thread-level and message-level documents in one collection.
- No direct message handling.

## Impact

**Layer: backend-only.** Affected code is the Slack source adapter and config, `IngestSourceOperator` document
identity and metadata features, the vector database operator and its Milvus batch processor and port, the event model
and dispatch service, the event JSON schema registered for the input topic, the dedicated streaming sample flow
(`sample_flows/use_cases/slack_rag_kafka_milvus.json`, created in `add-event-derived-flow-config`), and docs. **BREAKING for existing
Slack collections:** document identifiers change, so collections ingested before this change need a one-time re-ingest.
The in-process bot's thread references keep working but must not share a collection with message-level rows. No REST
routes or Redux slices change.
