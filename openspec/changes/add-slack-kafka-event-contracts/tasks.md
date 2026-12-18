# Tasks

## 1. Shared helper package

- [x] 1.1 [backend] Create the standalone uv project `services/slack/` (own `pyproject.toml` and `uv.lock`, not a root workspace member) with the dependency-free package `slack_kafka_contracts` at `services/slack/contracts/`, run `uv lock` inside it, and verify `import slack_kafka_contracts` succeeds without `docpipe` installed, the root `pyproject.toml` and `uv.lock` are unchanged, and the new project's `pyproject.toml` and `uv.lock` are committed together
- [x] 1.2 [backend] Add the question-event JSON schema (eight required fields, `additionalProperties` false, `schema_version`) and verify it validates a sample valid record and rejects a record missing `channel_id`, a record with an extra field, and a `channel_type` outside the four allowed values
- [x] 1.3 [backend] Add the raw-record key helper for every envelope shape, including the `unknown:system` fallback, and verify unit tests cover message, `file_share`, `thread_broadcast`, `message_changed`, `message_deleted`, non-message, and non-message without a team
- [x] 1.4 [backend] Add the raw-header defaults helper (`team_id` fallback chain, `retry_num` `0`, empty `retry_reason`) and verify tests cover each fallback
- [x] 1.5 [backend] Add the derived-key helper `<team_id>:<channel_id>:<message_ts>` and verify a test shows ingest event and question keys match for one message, and that the `delete` and `update` keys derived for one edit are equal
- [x] 1.6 [backend] Add the UUIDv5 event-identity helper with the pinned namespace and name template and verify tests reproduce the reference vector `ab143469-af75-559c-a896-741ca877c519`, show duplicates yield one id, show a changed edit timestamp yields a different id, and show the `delete` and `update` of one edit yield different ids
- [x] 1.7 [backend] Add the routing-key constants `slack.ingest` and `slack.delete` and an operation-to-routing-key helper (`create` and `update` to `slack.ingest`, `delete` to `slack.delete`), and verify tests for each operation and that no other value is produced
- [x] 1.8 [backend] Add the channel-type derivation helper (envelope value first, `D` to `im` and `C` to `channel` without a lookup, lookup callback for `G` and unknown prefixes, with the cache owned by the caller) and verify tests for each prefix, a cache hit that makes no second call, a lookup mapping to `mpim` and `group`, and a failing lookup that raises instead of returning a value

## 2. Token guard

- [x] 2.1 [backend] Add the `xapp-` configuration guard to the contracts package for the router and answerer and verify a test shows it raises without echoing the token and passes on a configuration without the prefix
- [x] 2.2 [backend] Add a pre-exec script under `services/slack/` that exits when any environment value starts with `xapp-` without printing it, use it as the ingest worker's entrypoint wrapper in the Slack Compose file with an explicit environment list, and verify a test shows the worker container refuses an environment containing `xapp-` and starts without it

## 3. Slack Compose profile and access control

- [x] 3.1 [backend] Add `services/slack/.env.slack.example` setting `KAFKA_INPUT_TOPIC=docpipe.input`, leave `deployments/docker/event-streaming/.env.example` unchanged, and verify the layered stack registers the subject `docpipe.input-value` while the core stack alone still uses `docpipe-input`
- [x] 3.2 [backend] Add a Compose override in `services/slack/` that creates `slack.raw`, `slack.questions`, and `slack.questions.dlq` with default retention (alongside the core `kafka-init`, without editing core files) and verify `kafka-topics --describe` shows the expected `retention.ms` values
- [x] 3.3 [backend] Register the question schema from the same override and verify the subject exists before any Slack service starts
- [x] 3.4 [backend] Verify that starting the core stack without the Slack override creates only the input topic, its dead-letter topic, and their schema, and no `slack.*` topic
- [x] 3.5 [backend] Add a Kafka ACL definition file under `services/slack/` for the five service principals (bridge, router, ingest worker, answerer, replay consumer, with read on `${KAFKA_INPUT_TOPIC}.dlq` and the input topic for the replay consumer) and verify its entries match the access table in the spec, with a note that it is not enforced on the local broker
- [x] 3.6 [backend] Document topic names, keys, retention settings, the layered Compose command, and how to apply the ACL file in a guide under `services/slack/`, not in `docs/guides/EVENT_STREAMING_GUIDE.md`, and verify every documented command runs as written

## 4. Validation

- [x] 4.1 [backend] Run `openspec validate add-slack-kafka-event-contracts --strict` and verify it passes
- [x] 4.2 [backend] Run the unit tests for the new helpers and `pre-commit run --from-ref origin/main --to-ref HEAD` and verify both pass
