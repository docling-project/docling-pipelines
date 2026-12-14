# Tasks

## 1. Slack references and message documents

- [ ] 1.1 [backend] Add one shared Slack reference parser (channel identifier pattern `^[CG][A-Z0-9]+$`, kinds `thread`, `message`, `file`, optional `thread_ts` hint stripped before identifiers are formed, malformed timestamps rejected before any request) used by the adapter and the purge-predicate hook, and verify unit tests for top-level, reply, file, thread, hint-never-in-`source_id`, unknown-kind, bad-channel, and malformed references whose errors contain no credentials
- [ ] 1.2 [backend] Add single-message binding for message references (one request, parent-based for replies) producing one message document plus file documents, leave thread-reference binding unchanged for the in-process bot, and verify tests count Slack requests, assert reply-only content, and show a thread reference still works
- [ ] 1.3 [backend] Make `fetch_binary_content` render only the referenced message from the short-lived message cache without refetching, and verify a test with a separately built adapter instance shows no second `conversations.replies` call
- [ ] 1.4 [backend] Handle a missing or excluded message by succeeding with no documents and a warning, and verify tests for deleted-before-processing, bot message, and exclude-pattern cases
- [ ] 1.5 [backend] Make batch `message` grouping emit replies as documents and verify a test with one parent and three replies yields four documents with the same `source_id` values streaming would produce

## 2. Identity and fields

- [ ] 2.1 [backend] Add a provider declaration for source-based identity and hash `source_id` for Slack in `IngestSourceOperator`, and verify tests that message, file, and thread documents differ and other providers keep their ids
- [ ] 2.2 [backend] Declare `source_id` (flip it to available for the vector database), `message_ts`, `thread_ts`, `author_id`, `permalink`, `channel_id`, and `team_id` as string features in `IngestSourceOperator.get_metadata()`, and verify a test that all seven are available for vector database mappings and that a Milvus collection built from them stores all seven
- [ ] 2.3 [backend] Carry the seven columns through the Slack output table (non-null `source_id`, `message_ts`, and `channel_id`, nullable others, `thread_ts` equal to `message_ts` for top-level messages, file rows inheriting the message's values, columns present on empty Slack output, non-Slack schema unchanged), and verify they survive extraction and chunking into the vector database input
- [ ] 2.4 [backend] Create the dedicated streaming sample flow `sample_flows/use_cases/slack_rag_kafka_milvus.json` (Slack ingest source, extract, chunker, embeddings, a Milvus vector database node with one static collection, the seven identity fields, and `replace_by_fields` of `channel_id` and `message_ts`; the batch sample is not changed) and verify the flow validates, a Milvus collection created from it has the fields, and the streaming path accepts it

## 3. Replacement and purge in the vector database

- [ ] 3.1 [backend] In streaming execution remove existing equal keys and stale keys before insert, and fail the attempt when removal fails, and verify tests for double processing, an edit, a cleanup failure with a mocked adapter, and a first write to a collection created in the same attempt
- [ ] 3.2 [backend] Add the optional purge method taking a list of predicates to the vector store port and the operator, and verify tests for missing field, unsupported provider, and zero matches
- [ ] 3.3 [backend] Implement the Milvus purge (`has_collection` check returning zero when absent, schema check of every predicate field, `load_collection`, identifier patterns for `channel_id` and `message_ts`, escaping for other values) and verify tests against a Milvus Lite collection that remove only matching rows, treat a missing collection as zero, keep another channel's row with the same `message_ts`, and handle a value containing quotes
- [ ] 3.4 [backend] Make connection and authorization errors propagate from the purge instead of reading as "absent" (including narrowing the existence helper used by it) and verify a test where the client raises a connection error and the purge fails
- [ ] 3.5 [backend] Make collection creation conflict-tolerant (re-check existence, validate the schema, continue), load the Milvus collection at the end of creation, make a losing worker wait a bounded time for a loaded collection, and never drop a collection it did not create, and verify tests with a mocked client for the lost race, an unloaded collection that becomes loaded and one that never does, an incompatible schema, and an unrelated creation failure

## 4. Delete and update behavior

- [ ] 4.1 [backend] Add the `run_on_empty_input` class attribute (default false) to `AbstractOperator`, set it true on `VectorDBOperator`, and make `GraphExecutionEngine._execute_simple_node` run flagged operators on an empty table, and verify tests that a flagged operator runs on zero rows, an unflagged one is skipped, and schema metadata reaches the flagged node through skipped extract, chunker, and embeddings nodes
- [ ] 4.2 [backend] Add the source-provider hook that maps a reference and operation to purge predicates, implement it for Slack (message to `channel_id` and `message_ts`, file to `source_id`), and have `IngestSourceOperator` emit zero rows with `docpipe.purge_predicates` schema metadata and no Slack request for `delete`, and for an `update` whose message has no ingestible content, and verify tests for message, file, create-event-without-predicates, and empty-update cases
- [ ] 4.3 [backend] Add `replace_by_fields` to the vector database node configuration and purge matching rows before writing a non-empty table in streaming execution, purge the schema-metadata predicates on a zero-row table, and return without purging when there are neither, and verify tests for an edit that drops a file, an edit with zero rows, a never-indexed message, and a purge failure that writes nothing

## 5. Per-event cost and rate limits

- [ ] 5.1 [backend] Move the user, channel, and team caches to a thread-safe class-level store with a configurable time to live, keyed by token digest, and verify tests with a fake clock for expiry, reuse across separately built adapter instances, concurrent access, and that no key contains the token
- [ ] 5.2 [backend] Add the short-lived fetched-message cache keyed by token digest and `source_id` and resolve channel names from the channel cache before `conversations.info`, and verify tests that count requests
- [ ] 5.3 [backend] Apply `Retry-After` handling to every Slack request path with a bounded retry count and a rate-limit error on exhaustion, and verify tests for a single 429, repeated 429s, and the waited interval

## 6. Documentation and validation

- [ ] 6.1 [backend] Document the reference forms, message-level rows, the catch-up mode, the `delete` and `update` behavior, the seven identity columns, `replace_by_fields`, the need for a vector database node in the flow, and the re-ingest note in the Slack source docs under `docs/`, and verify every command runs as written
- [ ] 6.2 [backend] Run `openspec validate add-slack-message-level-ingest --strict` and verify it passes
- [ ] 6.3 [backend] Run the unit tests for the Slack adapter, ingest operator, vector database operator, and streaming orchestration, and `pre-commit run --from-ref origin/main --to-ref HEAD`, and verify both pass
