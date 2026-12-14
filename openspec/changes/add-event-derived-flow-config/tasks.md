# Tasks

## 1. Placeholder resolution

- [ ] 1.1 [backend] Add a pure resolver (static methods) under `core/orchestration/streaming/` that finds and replaces `{{event.<name>}}` in nested string values, and verify unit tests for nested dicts and lists, repeated placeholders, non-matching brace text, and an unknown variable naming only the variable
- [ ] 1.2 [backend] In `FlowBuilder._flow_enrich()`, resolve each node's own secret and environment references with the constructor's helpers, substitute placeholders into the text values, wrap the result in `ResolvedNodeConfig`, and verify tests show the saved flow is unchanged and two events resolve independently
- [ ] 1.3 [backend] Verify that derived values starting with `vault://` or containing `${HOME}` and `$HOME` are never looked up or expanded, including after the operator constructor runs, and that a stored `vault://` field beside a placeholder field still resolves
- [ ] 1.4 [backend] Fail the attempt with a clear error when a placeholder appears in the ingest node's provider configuration or in an untrusted operator's node, never substitute into the flow definition handed to lazy fetchers, and verify tests for both cases
- [ ] 1.5 [backend] Validate every substituted value (one to 255 characters from letters, digits, `_`, `-`, `.`, `:`) and verify tests that a path, quote, space, newline, and empty value each fail the attempt naming only the variable, and that a Slack channel identifier passes

## 2. Provider reference variables

- [ ] 2.1 [backend] Define the optional provider hook that returns variables for a file reference and wire the resolver to the configured ingest provider, and verify a provider with no variables exposes only `routing_key`, `operation`, and `event_id`
- [ ] 2.2 [backend] Add one shared Slack reference parser (channel identifier pattern, kinds `thread`, `message`, `file`, optional `thread_ts` query stripped before identifiers are formed) used by the hook and the adapter, and verify tests for valid, hinted, unknown-kind, bad-channel, and malformed references whose errors contain no credentials

## 3. Vector database behavior

- [ ] 3.1 [backend] Add a Milvus collection-name validator and make the Milvus and Weaviate validators skip values containing an event placeholder at save time; validate the concrete name before connecting at runtime; verify tests for valid, invalid, and unresolved names, and leave OpenSearch unchanged
- [ ] 3.2 [backend] Make creation conflict-tolerant: on a creation failure re-check existence, validate the schema, and continue, and verify tests with a mocked client for the lost race, an incompatible schema, and an unrelated creation failure
- [ ] 3.3 [backend] Load the Milvus collection at the end of creation, make the losing path wait a bounded time for a loaded collection, and verify tests for a loser that finds the collection unloaded, becoming loaded, and never loaded
- [ ] 3.4 [backend] Confirm a worker that did not create a collection never drops it and verify with a test around the partial-collection cleanup path

## 4. Batch rejection

- [ ] 4.1 [backend] Add an `allow_event_placeholders` flag to `FlowValidator` (true from save-time validation, false from batch) and verify tests naming the node and placeholder, that save-time validation accepts placeholders, and that placeholder-free flows validate as before
- [ ] 4.2 [backend] Run the placeholder scan unconditionally in the batch entrypoints (REST job run, CLI, library) and verify a test where `disable_validation` is true still rejects the flow

## 5. Documentation and validation

- [ ] 5.1 [backend] Document the placeholder syntax, available variables, the unsupported nodes, and the streaming-only rule in `docs/guides/EVENT_STREAMING_GUIDE.md` and `docs/guides/FLOW_CONFIGURATION_GUIDE.md`, and add the streaming sample flow `sample_flows/use_cases/slack_rag_kafka_milvus.json` (Slack ingest source, collection `slack_{{event.channel_id}}`, a minimal field mapping, which later changes extend), and verify that flow saves, is accepted by the streaming path in an integration test that runs one event, and is rejected by `docling-pipelines --flow-file <path>`
- [ ] 5.2 [backend] Run `openspec validate add-event-derived-flow-config --strict` and verify it passes
- [ ] 5.3 [backend] Run the affected unit tests (streaming orchestration, Slack adapter, vector database operator, flow validator) and `pre-commit run --from-ref origin/main --to-ref HEAD` and verify both pass
