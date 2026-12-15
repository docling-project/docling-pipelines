# Tasks

## 1. Slack references and message documents

- [x] 1.1 [backend] Add one shared Slack reference parser (channel identifier pattern `^[CG][A-Z0-9]+$`, kinds `thread`, `message`, `file`, optional `thread_ts` hint stripped before identifiers are formed, malformed timestamps rejected before any request) used by the adapter and the delete mode of the vector database node, and verify unit tests for top-level, reply, file, thread, hint-never-in-`source_id`, unknown-kind, bad-channel, and malformed references whose errors contain no credentials
- [x] 1.2 [backend] Add single-message binding for message references (one request, parent-based for replies) producing one message document plus file documents, leave thread-reference binding unchanged for the in-process bot, and verify tests count Slack requests, assert reply-only content, and show a thread reference still works
- [x] 1.3 [backend] Make `fetch_binary_content` render only the referenced message from the short-lived message cache without refetching, and verify a test with a separately built adapter instance shows no second `conversations.replies` call
- [x] 1.4 [backend] Handle a missing or excluded message by succeeding with no documents and a warning, and verify tests for deleted-before-processing, bot message, and exclude-pattern cases
- [x] 1.5 [backend] Make batch `message` grouping emit replies as documents and verify a test with one parent and three replies yields four documents with the same `source_id` values streaming would produce

## 2. Identity and fields

- [x] 2.1 [backend] Add a provider declaration for source-based identity and hash `source_id` for Slack in `IngestSourceOperator`, and verify tests that message, file, and thread documents differ and other providers keep their ids
- [x] 2.2 [backend] Declare `source_id` (flip it to available for the vector database), `message_ts`, `thread_ts`, `author_id`, `permalink`, `channel_id`, and `team_id` as string features in `IngestSourceOperator.get_metadata()`, and verify a test that all seven are available for vector database mappings and that a Milvus collection built from them stores all seven
- [x] 2.3 [backend] Carry the seven columns through the Slack output table (non-null `source_id`, `message_ts`, and `channel_id`, nullable others, `thread_ts` equal to `message_ts` for top-level messages, file rows inheriting the message's values, columns present on empty Slack output, non-Slack schema unchanged), and verify they survive extraction and chunking into the vector database input
- [x] 2.4 [backend] Create the dedicated streaming ingest sample flow `sample_flows/use_cases/slack_rag_kafka_milvus.json` (Slack ingest source, extract, chunker, embeddings, and a Milvus vector database node with one static collection and the seven identity fields, in write mode with no purge options; the batch sample is not changed) and verify the flow validates, a Milvus collection created from it has the fields, and the streaming path accepts it
- [x] 2.5 [backend] Create the one-node delete sample flow `sample_flows/use_cases/slack_delete_milvus.json` (a single `vectordb` node with `operation` `delete`, `reference_scheme` `slack`, and the same Milvus collection as the ingest flow, with no embeddings or feature mappings) and verify the streaming path accepts it and a message reference removes the message's rows from a Milvus Lite collection populated by the ingest flow

## 3. Replacement and purge in the vector database

- [x] 3.1 [backend] In streaming execution remove existing equal keys and stale keys before insert, and fail the attempt when removal fails, and verify tests for double processing, an edit, a cleanup failure with a mocked adapter, and a first write to a collection created in the same attempt
- [x] 3.2 [backend] Add the optional purge method taking a list of predicates to the vector store port and the operator, and verify tests for missing field, unsupported provider, and zero matches
- [x] 3.3 [backend] Implement the Milvus purge (`has_collection` check returning zero when absent, schema check of every predicate field, `load_collection`, identifier patterns for `channel_id` and `message_ts`, escaping for other values) and verify tests against a Milvus Lite collection that remove only matching rows, treat a missing collection as zero, keep another channel's row with the same `message_ts`, and handle a value containing quotes
- [x] 3.4 [backend] Make connection and authorization errors propagate from the purge instead of reading as "absent" (including narrowing the existence helper used by it) and verify a test where the client raises a connection error and the purge fails
- [x] 3.5 [backend] Make collection creation conflict-tolerant (re-check existence, validate the schema, continue), load the Milvus collection at the end of creation, make a losing worker wait a bounded time for a loaded collection, and never drop a collection it did not create, and verify tests with a mocked client for the lost race, an unloaded collection that becomes loaded and one that never does, an incompatible schema, and an unrelated creation failure

## 4. Delete flow

- [x] 4.1 [backend] Add the narrow root exception to `StreamFlowValidator._validate_root` (one node, operator `vectordb`, effective `operation` `delete`), pass the event to that node as the `input_event` runtime parameter on an empty input table, and verify tests that the delete flow prepares, a `vectordb` root in write mode is rejected, a delete-mode node in a larger flow is rejected, and any other non-ingest root is still rejected
- [x] 4.2 [backend] Keep the ingest operator pure: have `IngestSourceOperator` emit zero rows and make no Slack request for a `delete` event, record no purge predicates in any case, and leave `AbstractOperator` and the engine's empty-table skipping unchanged, and verify tests for a delete event, an update with no ingestible content, and a create event, each with no purge metadata
- [x] 4.3 [backend] Add the delete mode to the vector database node (`operation` `delete` with `reference_scheme` `slack`), deriving predicates from the `input_event` reference through the shared Slack reference parser (message to `channel_id` and `message_ts`, file to `source_id`, thread and malformed references rejected), purging through the port and writing nothing, and verify tests for a message with a file row, a file, a never-indexed message, a missing collection, a thread reference, a purge failure, and write mode leaving other rows of the message alone

## 5. Per-event cost and rate limits

- [x] 5.1 [backend] Move the user, channel, and team caches to a thread-safe class-level store with a configurable time to live, keyed by token digest, and verify tests with a fake clock for expiry, reuse across separately built adapter instances, concurrent access, and that no key contains the token
- [x] 5.2 [backend] Add the short-lived fetched-message cache keyed by token digest and `source_id` and resolve channel names from the channel cache before `conversations.info`, and verify tests that count requests
- [x] 5.3 [backend] Apply `Retry-After` handling to every Slack request path with a bounded retry count and a rate-limit error on exhaustion, and verify tests for a single 429, repeated 429s, and the waited interval

## 6. Documentation and validation

- [x] 6.1 [backend] Document the reference forms, message-level rows, the catch-up mode, the `slack.ingest` and `slack.delete` flows and their routing keys, the delete-then-update sequence for edits, the seven identity columns, the delete-mode vector database node, and the re-ingest note in the Slack source docs under `docs/`, and verify every command runs as written
- [x] 6.2 [backend] Run `openspec validate add-slack-message-level-ingest --strict` and verify it passes
- [x] 6.3 [backend] Run the unit tests for the Slack adapter, ingest operator, vector database operator, and streaming orchestration, and `pre-commit run --from-ref origin/main --to-ref HEAD`, and verify both pass
