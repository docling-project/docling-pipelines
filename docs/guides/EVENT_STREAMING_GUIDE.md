# Event streaming guide

Event mapping is part of event streaming. It connects an event's routing key to a saved processing flow.

## Table of Contents

- [Event mapping](#event-mapping)
    - [What it does](#what-it-does)
    - [Setup](#setup)
    - [Create a mapping](#create-a-mapping)
    - [Get a mapping](#get-a-mapping)
    - [List mappings](#list-mappings)
    - [Update a mapping](#update-a-mapping)
    - [Delete a mapping](#delete-a-mapping)
- [Kafka event processing](#kafka-event-processing)
    - [Example: an invoice is created](#example-an-invoice-is-created)
    - [What the event triggers](#what-the-event-triggers)
    - [Update events](#update-events)
    - [Delete events](#delete-events)
    - [Processing failures and dead-letter queue](#processing-failures-and-dead-letter-queue)
    - [Timeouts and shutdown](#timeouts-and-shutdown)
    - [Rebalance and partition assignment](#rebalance-and-partition-assignment)
    - [Security settings](#security-settings)
    - [Standalone ingest worker](#standalone-ingest-worker)

## Event mapping

### What it does

An event mapping stores two fields:

| Field | Purpose |
| --- | --- |
| `key` | Routing key used to identify the target flow. |
| `flow_id` | UUID of an existing, saved flow. |

The event payload uses `routing_key`; the mapping API uses `key` for the same value. A mapping with `key: "invoices"`
associates events whose `routing_key` is `"invoices"` with the saved flow identified by `flow_id`.

Keys contain ASCII letters, digits, hyphens, underscores, and dots (e.g. `invoices` or `invoices.eu.tax`). Lookups are case-insensitive, and responses preserve the
key's original letter casing. The key `__dlq_unparseable__` is reserved for dead-letter placeholders and cannot be registered.

### Setup

1. Follow the [Docker Compose setup](../deployment/DOCKER_COMPOSE.md) to start the application.
   The API runs at `http://localhost:8080`.
2. Create and save a flow through `POST /api/v1/flows`. Copy the `flow_id` from the response.

### Create a mapping

`POST /api/v1/event_mappings` registers a routing key with a saved flow.
Replace the example `flow_id` with the UUID returned when you saved your flow.

#### Command

```bash
curl --include --fail-with-body --request POST http://localhost:8080/api/v1/event_mappings \
  --header 'Content-Type: application/json' \
  --data '{"key":"invoices","flow_id":"550e8400-e29b-41d4-a716-446655440000"}'
```

#### Success

HTTP 201 with the created mapping:

```json
{
  "key": "invoices",
  "flow_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

#### Failure

| HTTP status | Cause |
| --- | --- |
| 400 | Malformed JSON, missing `key` or `flow_id`, invalid key or flow UUID, or unexpected request fields. |
| 404 | The UUID in `flow_id` does not identify a saved flow. |
| 409 | The key is already registered, including a different case variant such as `INVOICES`. |
| 413 | The request body exceeds 5 MiB. |
| 500 | An internal error occurs while checking the flow or storing the mapping. |

### Get a mapping

`GET /api/v1/event_mappings/{key}` returns the flow associated with one routing key.

#### Command

```bash
curl --include --fail-with-body http://localhost:8080/api/v1/event_mappings/invoices
```

#### Success

HTTP 200 with the registered mapping:

```json
{
  "key": "invoices",
  "flow_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

#### Failure

| HTTP status | Cause |
| --- | --- |
| 400 | The `key` in the URL contains unsupported characters, such as `invoices..pdf` or spaces. |
| 404 | No mapping exists for the key. |
| 500 | An internal error occurs while reading the mapping. |

### List mappings

`GET /api/v1/event_mappings` returns all registered mappings.

#### Command

```bash
curl --include --fail-with-body http://localhost:8080/api/v1/event_mappings
```

#### Success

HTTP 200 with an array of mappings:

```json
[
  {
    "key": "invoices",
    "flow_id": "550e8400-e29b-41d4-a716-446655440000"
  }
]
```

When no mappings exist, the API returns HTTP 200 with `[]`.

#### Failure

| HTTP status | Cause |
| --- | --- |
| 500 | An internal error occurs while loading the mappings. |

### Update a mapping

`PUT /api/v1/event_mappings/{key}` assigns a different saved flow to an existing routing key.
Replace the example UUID with the new flow's `flow_id`. The request body contains only `flow_id`; the key is in the URL.

#### Command

```bash
curl --include --fail-with-body --request PUT http://localhost:8080/api/v1/event_mappings/invoices \
  --header 'Content-Type: application/json' \
  --data '{"flow_id":"550e8400-e29b-41d4-a716-446655440001"}'
```

#### Success

HTTP 200 with the updated mapping:

```json
{
  "key": "invoices",
  "flow_id": "550e8400-e29b-41d4-a716-446655440001"
}
```

#### Failure

| HTTP status | Cause |
| --- | --- |
| 400 | Malformed JSON, invalid URL key, missing or invalid flow UUID, or unexpected request fields. |
| 404 | No mapping exists for the key. |
| 404 | The new `flow_id` does not identify a saved flow. |
| 413 | The request body exceeds 5 MiB. |
| 500 | An internal error occurs while checking the flow or updating the mapping. |

### Delete a mapping

`DELETE /api/v1/event_mappings/{key}` removes the mapping for a routing key.

#### Command

```bash
curl --include --fail-with-body --request DELETE http://localhost:8080/api/v1/event_mappings/invoices
```

#### Success

HTTP 204 with no response body. The mapping is removed; the saved flow is retained.

#### Failure

| HTTP status | Cause |
| --- | --- |
| 400 | The `key` in the URL contains unsupported characters, such as `invoices..pdf` or spaces. |
| 404 | No mapping exists for the key, including when it has already been deleted. |
| 500 | An internal error occurs while reading or deleting the mapping. |

## Kafka event processing

The Kafka listener connects incoming file events to the saved flows registered through event mappings. Each event
identifies a file and a routing key; the mapping determines which flow processes that file.

The [event streaming README](../../deployments/docker/event-streaming/README.md) contains the complete setup and commands for
running the sample flow, publishing events, and verifying the results.

### Example: an invoice is created

Assume the `invoices` mapping above points to a saved copy of the
[`docker-full-flow` sample flow](../../sample_flows/quickstart/docker_full_flow.json), with the example
`flow_id` of `550e8400-e29b-41d4-a716-446655440000`.

When a new invoice becomes available, an upstream producer publishes this event to Kafka:

```json
{
  "event_id": "550e8400-e29b-41d4-a716-446655440002",
  "event_timestamp": "2026-10-12T12:00:00Z",
  "routing_key": "invoices",
  "operation": "create",
  "file_reference": "/documents/TR-INV_001_3_2.1.pdf"
}
```

| Field | Meaning in this example |
| --- | --- |
| `event_id` | UUID identifying this invoice event. |
| `event_timestamp` | RFC 3339 timestamp indicating when the event occurred. |
| `routing_key` | `invoices` selects the registered flow; lookup is case-insensitive. |
| `operation` | `create` indicates that the invoice is newly available. |
| `file_reference` | Path to the invoice PDF accessible to the flow's filesystem ingest operator. |

All five fields are required, and additional fields are rejected. The listener validates the event against the
[event schema](../../deployments/docker/event-streaming/schemas/event_schema.json).

### What the event triggers

The listener resolves `invoices` to `550e8400-e29b-41d4-a716-446655440000`, loads and compiles the saved flow, and
executes it synchronously in process through `StreamingOrchestrator` without creating a job run or `job_run_id`. Each
attempt runs the `docker-full-flow` operators sequentially with in-memory intermediate Arrow tables:

| Operator | Result |
| --- | --- |
| `ingest_source` | Reads `/documents/TR-INV_001_3_2.1.pdf`, binding `file_reference` with forced reprocessing (`force_ingest=true`). |
| `extract_operator` | Extracts the invoice text using Docling. |
| `chunker` | Splits the extracted text into chunks. |
| `embeddings` | Generates embeddings for the chunks using Ollama's `nomic-embed-text` model. |
| `vectordb` | Stores the chunks and their embeddings in the OpenSearch `docker-full-flow` index. |

The event's routing key determines the flow. A different key mapped to another saved flow runs that flow's operators.
The `operation` value records the type of file event; it does not select a separate flow.

Completion logs record `event_id`, `flow_id`, `routing_key`, `operation`, and Kafka record coordinates (`topic`,
`partition`, `offset`). Because streaming events execute directly without tracked job runs, verify results through the
application logs and your configured sink.

### Update events

An event with `operation: "update"` and the same `routing_key` runs the same saved flow against the current contents
of `file_reference`. Event ingestion forces reprocessing even when the file has previously been ingested.
The flow's include and exclude filters still apply, and downstream storage behavior follows the saved flow's
configuration.

File events currently support the filesystem, `box_driver`, `dropbox`, `sharepoint`, `onedrive`, `google_drive` and `slack`
providers. For the filesystem provider, the referenced path must be a readable regular file in the environment where
the flow runs; for the Docker sample, `/documents` is the mounted invoice directory. For `box_driver`,
`file_reference` is the Box file ID (for example `"702199884861"`). For `dropbox`, `file_reference` is a Dropbox path
(for example `/Reports/q1.pdf`) or file id (for example `id:abc123`). For `sharepoint`, `file_reference` is a
Microsoft Graph drive item id in the document library already configured on the flow (for example
`"01ABC000000000000000"`), or a SharePoint file URL with an `id` or `sourcedoc` query parameter (for example
`"https://contoso.sharepoint.com/?id=/sites/team/Shared%20Documents/Reports/q1.pdf"`). For `onedrive`,
`file_reference` is a Microsoft Graph drive item id in the drive already configured on the flow, or a OneDrive or
SharePoint file URL with an `id` or `sourcedoc` query parameter, in the same formats as for `sharepoint`. For both,
a URL without one of those parameters is rejected, as is any other URI. The reference is stored as `file_path`, so
ingest fetches that item and does not scan the library or drive. For `slack`, `file_reference` can be a single message
URI (`slack://<channel_id>/message/<message_ts>?thread_ts=<thread_ts>`), a file URI (`slack://<channel_id>/file/<file_id>`),
or a thread URI (`slack://<channel_id>/thread/<thread_ts>`), which bind to `message_ref`, `file_ref`, or `thread_ref` respectively, so ingest fetches only the
referenced message, file, or thread and its attachments. In every case the flow's own `provider_config` supplies the
credentials and connection details, which are never read from the event.

### Delete events

An event with `operation: "delete"` and a matching `routing_key` (such as `slack.delete`) dispatches to the mapped saved
flow just like `create` and `update` events. The listener and dispatch service are operation-agnostic; handling the
deletion is governed by the operators within the flow. For Slack deletion, a dedicated 1-node flow containing a
`VectorDBOperator` root with `operation: "delete"` and `reference_scheme: "slack"` receives the delete `input_event` on
an empty input table and purges matching rows by selector predicates (`channel_id` + `message_ts` or `source_id`).

### Processing failures and dead-letter queue

The listener processes one event at a time on a single dedicated worker thread while the consumer thread waits. When an event fails (due to schema validation errors,
missing routing mappings, flow compilation failures, or operator exceptions), the listener fails fast with no in-loop
retries and publishes the record to a configured dead-letter topic (`DOCPIPE_EVENT_DLQ_TOPIC`, defaulting to `<input_topic>.dlq`).

The offset is committed synchronously **only after** the dead-letter publication succeeds. If dead-letter publication fails,
the offset is not committed, the listener seeks back to the failed offset, and the message is redelivered.

Dead-letter records adhere to the same `InputEvent` JSON schema as the input topic and preserve the original record's key.
Every dead-letter record includes standard metadata headers:

- `x-source-topic`: Input topic of the original message.
- `x-source-partition`: Partition number of the original message.
- `x-source-offset`: Offset of the original message.
- `x-failed-at`: RFC 3339 timestamp when the failure occurred.
- `x-error-class`: Sanitized name of the error class.
- `x-error-message`: Sanitized error description (capped at 512 bytes, with sensitive paths, credentials, and URIs redacted).

#### Placeholders for unparseable messages

When a message cannot be parsed as JSON or violates the `InputEvent` schema, the listener creates a placeholder `InputEvent`
with a fresh `event_id`, failure timestamp, and the reserved routing key `__dlq_unparseable__`. The placeholder carries:

- `x-dlq-placeholder`: Set to `"true"`.
- `x-original-routing-key`: The original routing key if it could be extracted from JSON bytes.

Placeholders do not carry raw payload bytes to avoid exceeding message size limits.

#### Generic replay rule

When replaying records from the dead-letter topic, compare `x-source-offset` with later records for the same key and
drop any superseded records before re-producing payloads to the input topic.

### Timeouts and shutdown

- **Maximum poll interval (`KAFKA_MAX_POLL_INTERVAL_MS`)**: Configures the consumer's maximum poll interval (default: `300000` ms).
- **Per-event execution timeout (`DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS`)**: Enforces a strict execution deadline for each event (default: 80% of poll interval). If an event exceeds this timeout, the listener signals cooperative cancellation, publishes the event to the dead-letter topic with error class `EventTimeout`, commits the offset, and pauses consumption for a brief grace window to allow the worker thread to exit.
- **Stop timeout (`DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS`)**: Defines the maximum time `stop()` will wait for the active event cycle to complete (default: execution timeout + 30 seconds).

### Rebalance and partition assignment

The consumer uses the `cooperative-sticky` partition assignment strategy (`partition.assignment.strategy=cooperative-sticky`).
Because librdkafka rejects consumer groups with mixed assignment strategies, upgrading from eager assignment requires
stopping the consumer group or changing the `group.id`.

### Security settings

To connect to secured Kafka clusters and Schema Registry instances, configure:

- `KAFKA_SECURITY_PROTOCOL`: `PLAINTEXT` (default), `SSL`, `SASL_PLAINTEXT`, or `SASL_SSL`.
- `KAFKA_SASL_MECHANISM`: `PLAIN` (default for SASL), `SCRAM-SHA-256`, `SCRAM-SHA-512`, `GSSAPI`, or `OAUTHBEARER`.
- `KAFKA_SASL_USERNAME`: Username for SASL authentication (required for `PLAIN`, `SCRAM-SHA-256`, and `SCRAM-SHA-512`).
- `KAFKA_SASL_PASSWORD`: Password for SASL authentication (required for `PLAIN`, `SCRAM-SHA-256`, and `SCRAM-SHA-512`; supports `vault://` secret references).
- `KAFKA_SSL_CA_LOCATION`: Path to SSL CA certificate bundle.
- `SCHEMA_REGISTRY_BASIC_AUTH_USER_INFO`: Basic auth credentials (`username:password`) for Schema Registry (supports `vault://` secret references).

### Standalone ingest worker

A dedicated ingest worker can be run independently of the REST API:

```bash
docling-pipelines-ingest-worker
```

Or as a Python module (recommended in slim container images without installed console scripts):

```bash
python -m docpipe.core.event_streaming
```

You can also invoke the CLI module directly:

```bash
python -m docpipe.cli.ingest_worker
```

The worker initializes logging, secret providers (such as Vault), audit logging, and custom operators identical to the API
lifespan. It handles `SIGTERM` and `SIGINT` gracefully by draining any active event before shutting down.

When running as part of the REST API, the `/health` endpoint checks listener health and returns HTTP 503 if the listener thread terminates unexpectedly.
