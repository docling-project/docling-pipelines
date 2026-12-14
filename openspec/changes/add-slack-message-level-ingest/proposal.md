# Proposal

## Why

Kafka delivers events at least once, and the Slack ingest path is only conditionally safe to repeat. A thread event
re-indexes the whole thread on every reply, a message and the files shared in it hash to the same document
identifier, and Milvus writes with `insert`. The decision is one row per Slack message, with each event referencing
one message, so ingest becomes cheap per event, repeatable, and able to remove content. The core event contract
(`delete` operation, fail-fast dead-lettering) comes from `harden-event-ingest-worker`; this change owns what a
Slack `update` or `delete` means for stored rows. Ingest stays a pure ingest flow, and removal runs as a separate
one-node vector database flow.

## What Changes

- Slack streaming events reference a single message or file and produce message-level documents, replacing the
  thread-level document for the Kafka path. One shared Slack reference parser validates and parses the reference forms.
- Slack documents get identifiers derived from `source_id`, so messages, files, and threads never collide.
- Each Slack row carries seven string columns, `source_id`, `message_ts`, `thread_ts`, `author_id`, `permalink`,
  `channel_id`, and `team_id`, declared by the ingest operator as usable in vector database mappings (`source_id` is
  flipped to available). All channels share one collection; `channel_id` and `team_id` columns carry the boundary.
- The ingest flow stays pure ingest: it fetches, extracts, chunks, embeds, and writes. The ingest operator records no
  purge metadata, and the vector database operator in the ingest flow has no purge-before-write option.
- Deletes and purges run in a dedicated one-node vector database flow, `sample_flows/use_cases/slack_delete_milvus.json`,
  mapped to the routing key `slack.delete`. The vector database operator gains a delete mode that derives purge
  predicates from the event's message or file reference and removes the matching rows. The router sends a `delete` for a
  deleted message, and a `delete` followed by an `update` or `create` for an edit, so removed files and emptied
  messages leave nothing behind (`add-slack-kafka-services`).
- The streaming flow validator gets one narrow exception: a flow of exactly one vector database node configured in
  delete mode may be the root. Every other flow still needs an ingest root.
- The vector database operator replaces a source's rows exactly in streaming execution, fails when stale rows cannot be
  removed, and can purge by stored selector fields, safely: absent collection means zero rows, connection errors
  propagate, the collection is loaded first, and filter values are validated and escaped.
- Collection creation is race-safe between workers, and a new Milvus collection is loaded before first use.
- Per-event Slack cost drops: one fetch per event (shared across adapter instances), workspace metadata caches are
  process-wide, thread-safe, and expire, and every request honors `Retry-After`.
- Batch message grouping includes replies, so a batch catch-up matches streaming.
- Add the streaming sample flows `sample_flows/use_cases/slack_rag_kafka_milvus.json` (ingest, one static collection)
  and `sample_flows/use_cases/slack_delete_milvus.json` (one-node delete flow, same collection).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `backend/ingest-source-operator`: Adds Slack message and file references, the shared reference parser,
  message-level documents, source-based identity, identity fields, a no-fetch result for `delete` events,
  single fetch per event, and bounded caches.
- `backend/vectordb-operator`: Adds idempotent replacement in streaming, purge by stored selector, a delete mode driven
  by the event reference, and race-safe creation.
- `backend/streaming-orchestrator`: Allows a one-node vector database delete flow as the only non-ingest root.

## Non-goals

- No router, bridge, or answerer behavior; those are in `add-slack-kafka-services`.
- No change to `EventDispatchService` or the listener: they stay operation-agnostic, and no dispatch-level purge
  routing or flow-node inspection is added. Which flow runs for a delete is decided by the routing key mapping alone.
- No purge metadata, no `run_on_empty_input` attribute, and no `replace_by_fields` option.
- No collection per channel and no event-derived flow configuration. Per-channel access control is a `channel_id`
  filter applied by the answerer.
- No debounce of ingest events; each message is its own event.
- No chunker tokenizer cache, which waits for `add-docling-chunker-upgrades`, and no vector database client reuse.
- No skipping of unchanged file downloads; per-message events already avoid most repeats.
- No purge implementation for OpenSearch or Weaviate; Milvus is the v1 provider and others fail with an explicit
  error until implemented.
- No support for mixing thread-level and message-level documents in one collection.
- No direct message handling.

## Impact

**Layer: backend-only.** Affected code is the Slack source adapter and config, `IngestSourceOperator` document
identity and metadata features, `StreamFlowValidator`, the vector database operator and its Milvus batch processor and
port, the two dedicated streaming sample flows, and docs. `AbstractOperator` is unchanged. Depends on
`harden-event-ingest-worker` for the `delete` operation. **BREAKING for existing Slack collections:** document
identifiers change, so collections ingested before this change need a one-time re-ingest. The in-process bot's thread
references keep working but must not share a collection with message-level rows. No REST routes or Redux slices
change.
