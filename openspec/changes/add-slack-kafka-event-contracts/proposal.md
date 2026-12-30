# Proposal

## Why

Moving Slack handling onto Kafka splits it into a bridge, a router, an ingest worker, and an answerer
that communicate only through Kafka topics. Without one agreed contract for topic names, record keys, headers,
schemas, retention, dead-letter records, and per-service access, each service would invent its own and the pieces
could not be built or tested independently.

## What Changes

- Define the five Slack-related Kafka topics (`slack.raw`, the ingest input topic named by `KAFKA_INPUT_TOPIC`, set to
  `docpipe.input` in the Slack profile, its `.dlq` topic, `slack.questions`, `slack.questions.dlq`), who writes and reads each, and
  their default retention. The input topic and its dead-letter topic are provisioned by core
  (`harden-event-ingest-worker`); the three `slack.*` topics are provisioned by the Slack profile.
- Define the raw-envelope record: value, headers with defaults, and the partition-key rules for every Slack envelope
  shape, so a thread's events stay ordered on one partition. Define the keys of the derived topics.
- Define the two ingest routing keys, `slack.ingest` (create and update, ingest flow) and `slack.delete` (delete, the
  one-node vector database delete flow), and state that the `delete` and the `update` emitted for one message edit
  share the key `<team_id>:<channel_id>:<message_ts>` (and the thread-anchor key on `slack.raw`), so Kafka keeps them
  ordered on one partition.
- Define deterministic event identity (pinned UUIDv5 namespace and name template), the question-event schema
  (exact field list, versioned and registered in Schema Registry), and the channel-type rule. The ingest dead-letter
  record is defined by `harden-event-ingest-worker`; `slack.questions.dlq` is published by the answerer's own code.
- Define least-privilege Kafka access per service principal for authorization-enabled clusters, including read access
  to the ingest dead-letter topic and input topic for the replay consumer, and which service alone may hold the Slack
  app-level token, enforced by a startup check in the router and answerer and by environment isolation plus a pre-exec check for the
  ingest worker in the Slack Compose file.
- Provide the Slack Compose profile under `services/slack/`, layered over the core event-streaming stack: it creates the
  Slack topics, registers the question schema, and ships the Slack env file and ACL definitions. Core files under
  `deployments/docker/event-streaming/` stay free of Slack content.

This change adds no services. It adds one small shared helper package, `slack_kafka_contracts` (key derivation,
event-identity derivation, channel-type derivation, question schema, `xapp-` guard), located at
`services/slack/contracts/`. It has no dependency on `docpipe`, and `docpipe` does not import it. `services/slack/` is a
standalone uv project with its own `pyproject.toml` and `uv.lock`; it is not a member of the root workspace, and the
root `pyproject.toml` and `uv.lock` do not change. The services that honor the contract are specified in
`add-slack-kafka-services`, and engine behavior in the sibling changes.

## Capabilities

### New Capabilities

- `backend/slack-event-contracts`: Topic inventory and ownership, raw-envelope keys and headers, ingest routing keys
  and edit ordering, deterministic ingest event identity, question-event schema, question dead-letter usage, retention
  defaults, per-service access rules, and the Slack Compose profile.

### Modified Capabilities

None.

## Non-goals

- No service implementation (bridge, router, answerer) and no change to the docpipe listener (dead-letter behavior is in
  `harden-event-ingest-worker`).
- No change to the existing five-field `InputEvent` shape; its `delete` operation is added in
  `harden-event-ingest-worker`.
- No Slack content in core files: `deployments/docker/event-streaming/`, `docs/guides/EVENT_STREAMING_GUIDE.md`, and docpipe
  settings stay application-neutral.
- No production Kafka cluster provisioning, Terraform, or managed-service configuration; only the local Compose stack.
- No choice of partition counts beyond "configurable"; sizing follows the benchmark in the design.

## Impact

**Layer: backend-only.** No REST routes, operators, Redux slices, storage adapters, or root dependency files change.
Affected systems are Kafka topics, Schema Registry subjects, and the new `services/slack/` project: the contracts
package, a Compose override that creates the Slack topics and registers the question schema, a Slack env file, and a
Kafka ACL definition file. The contract is the dependency for `add-slack-kafka-services`.
