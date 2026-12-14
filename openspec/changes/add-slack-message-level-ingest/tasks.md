# Tasks

## 1. Slack references and message documents

- [ ] 1.1 [backend] Extend the shared Slack reference parser (introduced in `add-event-derived-flow-config`) to `message` and `file` kinds with the optional `thread_ts` hint, strip the query before identifiers are formed, reject malformed timestamps before any request, and verify unit tests for top-level, reply, file, hint-never-in-`source_id`, and malformed references
- [ ] 1.2 [backend] Add single-message binding for message references (one request, parent-based for replies) producing one message document plus file documents, leave thread-reference binding unchanged for the in-process bot, and verify tests count Slack requests, assert reply-only content, and show a thread reference still works
- [ ] 1.3 [backend] Make `fetch_binary_content` render only the referenced message from the short-lived message cache without refetching, and verify a test with a separately built adapter instance shows no second `conversations.replies` call
- [ ] 1.4 [backend] Handle a missing or excluded message by succeeding with no documents and a warning, and verify tests for deleted-before-processing, bot message, and exclude-pattern cases
- [ ] 1.5 [backend] Make batch `message` grouping emit replies as documents and verify a test with one parent and three replies yields four documents with the same `source_id` values streaming would produce

## 2. Identity and fields

- [ ] 2.1 [backend] Add a provider declaration for source-based identity and hash `source_id` for Slack in `IngestSourceOperator`, and verify tests that message, file, and thread documents differ and other providers keep their ids
- [ ] 2.2 [backend] Declare `source_id` (flip it to available for the vector database), `message_ts`, `thread_ts`, `author_id`, and `permalink` as string features in `IngestSourceOperator.get_metadata()`, and verify a test that all five are available for vector database mappings and that a Milvus collection built from them stores all five
- [ ] 2.3 [backend] Carry the five columns through the Slack output table (non-null `source_id` and `message_ts`, nullable others, `thread_ts` equal to `message_ts` for top-level messages, file rows inheriting the message's values, columns present on empty Slack output, non-Slack schema unchanged), and verify they survive extraction and chunking into the vector database input
- [ ] 2.4 [backend] Extend the dedicated streaming sample flow `sample_flows/use_cases/slack_rag_kafka_milvus.json` created in `add-event-derived-flow-config` with the five fields (the batch sample is not changed) and verify the flow validates and a Milvus collection created from it has the fields

## 3. Replacement and purge in the vector database

- [ ] 3.1 [backend] In streaming execution remove existing equal keys and stale keys before insert, and fail the attempt when removal fails, and verify tests for double processing, an edit, a cleanup failure with a mocked adapter, and a first write to a collection created in the same attempt
- [ ] 3.2 [backend] Add the optional purge method to the vector store port and the operator, and verify tests for missing field, unsupported provider, and zero matches
- [ ] 3.3 [backend] Implement the Milvus purge (`has_collection` check returning zero when absent, schema check of the selector field, `load_collection`, validated and escaped filter value) and verify tests against a Milvus Lite collection that remove only matching rows, treat a missing collection as zero, and handle a value containing quotes
- [ ] 3.4 [backend] Make connection and authorization errors propagate from the purge instead of reading as "absent" (including narrowing the existence helper used by it) and verify a test where the client raises a connection error and the purge fails

## 4. Delete and update operations

- [ ] 4.1 [backend] Add `delete` to `InputEventOperation` and the registered event schema and verify unit tests accept it and still reject unknown operations
- [ ] 4.2 [backend] Add the provider hook that maps a reference to a purge selector and implement it for Slack, and verify message references select `message_ts` and file references select `source_id`
- [ ] 4.3 [backend] Route `delete` in `EventDispatchService` to purge the flow's vector database nodes with event-resolved configuration, and verify tests for indexed, absent, unsupported-provider, and no-vector-node cases and that no ingest operator runs
- [ ] 4.4 [backend] For an `update` event on a message reference, purge by `message_ts` before running the flow, and verify tests for a removed file, an edit that leaves no content (zero-row flow), a never-indexed message, and a flow failure after the purge followed by a successful retry

## 5. Per-event cost and rate limits

- [ ] 5.1 [backend] Move the user, channel, and team caches to a thread-safe class-level store with a configurable time to live, keyed by token digest, and verify tests with a fake clock for expiry, reuse across separately built adapter instances, concurrent access, and that no key contains the token
- [ ] 5.2 [backend] Add the short-lived fetched-message cache keyed by token digest and `source_id` and resolve channel names from the channel cache before `conversations.info`, and verify tests that count requests
- [ ] 5.3 [backend] Apply `Retry-After` handling to every Slack request path with a bounded retry count and a rate-limit error on exhaustion, and verify tests for a single 429, repeated 429s, and the waited interval

## 6. Documentation and validation

- [ ] 6.1 [backend] Document the reference forms, message-level rows, the catch-up mode, the `delete` and `update` behavior, the five identity columns, and the re-ingest note in `docs/guides/EVENT_STREAMING_GUIDE.md` and the Slack source docs, and verify every command runs as written
- [ ] 6.2 [backend] Run `openspec validate add-slack-message-level-ingest --strict` and verify it passes
- [ ] 6.3 [backend] Run the unit tests for the Slack adapter, ingest operator, vector database operator, and event streaming, and `pre-commit run --from-ref origin/main --to-ref HEAD`, and verify both pass
