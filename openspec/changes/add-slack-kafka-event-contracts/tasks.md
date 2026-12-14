# Tasks

## 1. Shared helper package

- [ ] 1.1 [backend] Create the dependency-free package `slack_kafka_contracts` at `services/slack/contracts/` as a uv workspace member, run `uv lock` and `uv pip install -e ".[dev]"`, and verify `import slack_kafka_contracts` succeeds from `docpipe` and `pyproject.toml` and `uv.lock` are committed together
- [ ] 1.2 [backend] Add the question-event JSON schema (eight required fields, `additionalProperties` false, `schema_version`) and verify it validates a sample valid record and rejects a record missing `channel_id`, a record with an extra field, and a `channel_type` outside the four allowed values
- [ ] 1.3 [backend] Add the raw-record key helper for every envelope shape, including the `unknown:system` fallback, and verify unit tests cover message, `file_share`, `thread_broadcast`, `message_changed`, `message_deleted`, non-message, and non-message without a team
- [ ] 1.4 [backend] Add the raw-header defaults helper (`team_id` fallback chain, `retry_num` `0`, empty `retry_reason`) and verify tests cover each fallback
- [ ] 1.5 [backend] Add the derived-key helper `<team_id>:<channel_id>:<message_ts>` and verify a test shows ingest event and question keys match for one message
- [ ] 1.6 [backend] Add the UUIDv5 event-identity helper with the pinned namespace and name template and verify tests reproduce the reference vector `ab143469-af75-559c-a896-741ca877c519`, show duplicates yield one id, and show a changed edit timestamp yields a different id
- [ ] 1.7 [backend] Add the channel-type derivation helper (prefix first, lookup callback for ambiguous prefixes) and verify tests map `C`, `G`, `D` prefixes and an unknown prefix

## 2. Dead-letter record and token guard

- [ ] 2.1 [backend] Add a dead-letter record builder that keeps the payload and key and sets the seven `x-` headers, and verify a test round-trips an original payload and key as byte-identical values, including Schema Registry-framed bytes
- [ ] 2.2 [backend] Add error sanitization for dead-letter headers and verify tests show paths, URIs, credentials, and stack traces are removed
- [ ] 2.3 [backend] Add the `xapp-` configuration guard and verify a test shows it raises without echoing the token and passes on a configuration without the prefix

## 3. Compose deployment and access control

- [ ] 3.1 [backend] Change the `.env.example` `KAFKA_INPUT_TOPIC` default to `docpipe.input` and verify the input schema subject registers as `docpipe.input-value`
- [ ] 3.2 [backend] Extend `kafka-init` to always create `${KAFKA_INPUT_TOPIC}.dlq` with fourteen-day retention and verify `kafka-topics --describe` shows it without the Slack profile
- [ ] 3.3 [backend] Extend `kafka-init` to create `slack.raw`, `slack.questions`, and `slack.questions.dlq` with default retention under a Slack profile and verify `kafka-topics --describe` shows the expected `retention.ms` values
- [ ] 3.4 [backend] Extend schema registration to register the question schema and verify the subject exists before any Slack service starts
- [ ] 3.5 [backend] Verify that starting the stack without the Slack profile creates only the existing topic, its schema, and the ingest dead-letter topic
- [ ] 3.6 [backend] Add a Kafka ACL definition file for the four service principals and verify its entries match the access table in the spec, with a note that it is not enforced on the local broker
- [ ] 3.7 [backend] Document topic names, keys, retention settings, and how to apply the ACL file in the event-streaming guide and verify every documented command runs as written

## 4. Validation

- [ ] 4.1 [backend] Run `openspec validate add-slack-kafka-event-contracts --strict` and verify it passes
- [ ] 4.2 [backend] Run the unit tests for the new helpers and `pre-commit run --from-ref origin/main --to-ref HEAD` and verify both pass
