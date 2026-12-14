# Proposal

## Why

Moving Slack handling onto Kafka splits it into a bridge, a router, an ingest worker, and an answerer
that communicate only through Kafka topics. Without one agreed contract for topic names, record keys, headers,
schemas, retention, dead-letter records, and per-service access, each service would invent its own and the pieces
could not be built or tested independently.

## What Changes

- Define the five Slack-related Kafka topics (`slack.raw`, the ingest input topic named by `KAFKA_INPUT_TOPIC`, set to
  `docpipe.input` in the Slack profile, its `.dlq` topic, `slack.questions`, `slack.questions.dlq`), who writes and reads each, and
  their default retention.
- Define the raw-envelope record: value, headers with defaults, and the partition-key rules for every Slack envelope
  shape, so a thread's events stay ordered on one partition. Define the keys of the derived topics.
- Define deterministic event identity (pinned UUIDv5 namespace and name template), the question-event schema
  (exact field list, versioned and registered in Schema Registry), and the channel-type rule. The dead-letter record
  shape is defined by `harden-event-ingest-worker`; this change states that `slack.questions.dlq` uses it.
- Define least-privilege Kafka access per service principal for authorization-enabled clusters, and which service
  alone may hold the Slack app-level token, enforced by a startup check in the router and answerer and by a generic
  forbidden-prefix setting in the ingest worker.
- Extend the event-streaming Compose deployment to create the Slack topics, always create the ingest dead-letter
  topic, and register the question schema.

This change adds no services. It adds one small shared helper package, `slack_kafka_contracts` (key derivation,
event-identity derivation, channel-type derivation, question schema, `xapp-` guard), located at
`services/slack/contracts/`. It has no dependency on `docpipe`, and `docpipe` does not import it. It is a uv workspace
member that the Slack services import. Adding the workspace member requires `uv lock` and a venv sync, with
`pyproject.toml` and `uv.lock` committed together. The services that honor the contract are specified in
`add-slack-kafka-services`, and engine behavior in the sibling changes.

## Capabilities

### New Capabilities

- `backend/slack-event-contracts`: Topic inventory and ownership, raw-envelope keys and headers, deterministic ingest
  event identity, question-event schema, question dead-letter usage, retention defaults, and per-service access rules.

### Modified Capabilities

- `backend/event-streaming-deployment`: The Compose deployment provisions the Slack topics with their retention and
  registers the question-event schema.

## Non-goals

- No service implementation (bridge, router, answerer) and no change to the docpipe listener (retry and dead-letter
  behavior is in `harden-event-ingest-worker`).
- No change to the existing five-field `InputEvent` shape; its `delete` operation is added in
  `add-slack-message-level-ingest`.
- No production Kafka cluster provisioning, Terraform, or managed-service configuration; only the local Compose stack.
- No choice of partition counts beyond "configurable"; sizing follows the benchmark in the design.

## Impact

**Layer: backend-only.** No REST routes, operators, Redux slices, or storage adapters change. Affected systems are
Kafka topics, Schema Registry subjects, `docker/event-streaming/` (topic-init and schema-registration scripts, a
Slack-profile env file that sets the input topic and the forbidden-prefix setting, and a Kafka ACL definition file), the new `services/slack/contracts/` package, and
the root `pyproject.toml` and `uv.lock` for the workspace member. The contract is the dependency for
`add-slack-kafka-services`.
