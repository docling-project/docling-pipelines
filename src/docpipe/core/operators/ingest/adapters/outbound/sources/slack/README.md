# Slack Source Adapter

## Overview

The Slack source adapter ingests channel message history, threaded conversations, and files shared in messages from a Slack workspace through the [Slack Web API](https://api.slack.com/web). Conversations are rendered as Markdown documents; shared files (PDF, Office, images, ...) become separate documents that Docling extracts downstream. Listing is metadata-only: Markdown and file bytes are fetched on demand by downstream operators through `fetch_binary_content()`.

The adapter registers with `SourceAdapterFactory` under the provider name `slack`. The `slack-sdk` package is part of the default installation; the adapter itself calls the Web API over `requests`.

## Features

- Bot (`xoxb-...`) or user (`xoxp-...`) OAuth token authentication
- Channel selection by ID or name, or every channel the token's user has joined when neither is set
- Public channels by default; private channels with `include_private_channels`
- Three grouping modes: one document per thread, per channel per UTC day, or per top-level message
- Threaded replies via `conversations.replies`
- Bot-message filtering and case-insensitive regex exclusion patterns
- Shared-file ingestion, filtered by the operator's `include_filter` extensions and `max_file_size_mb`
- Single-thread ingestion through `thread_ref` (used by event streaming)
- Cursor pagination and automatic retry on HTTP 429 using `Retry-After`
- `${VAR}` environment variable resolution and `vault://` references for `api_token`

## Configuration

### Credentials

| Parameter | Type | Description |
|-----------|------|-------------|
| `api_token` | string | **Required.** Slack Bot or User OAuth token. Secret-capable: accepts `${VAR}` or a `vault://` reference |

### Connection Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `channel_ids` | list[string] | `[]` | Explicit channel IDs (e.g. `["C0123456789"]`) |
| `channel_names` | list[string] | `[]` | Channel names, with or without a leading `#` |
| `include_private_channels` | boolean | `false` | Also list private channels (needs `groups:read` and `groups:history`) |
| `include_threads` | boolean | `true` | Fetch threaded replies |
| `include_bot_messages` | boolean | `false` | Keep bot-authored messages |
| `exclude_text_patterns` | list[string] | `[]` | Case-insensitive regexes; matching messages are skipped |
| `grouping_mode` | string | `"thread"` | `thread`, `channel_day`, or `message` (see below) |
| `oldest` | string | `None` | Only messages after this Slack/Unix timestamp |
| `latest` | string | `None` | Only messages before this Slack/Unix timestamp |
| `include_files` | boolean | `true` | Ingest files shared in messages as separate documents (needs `files:read`) |
| `max_file_size_mb` | integer | `100` | Skip shared files larger than this |
| `max_messages_per_channel` | integer | `None` | Cap on top-level messages fetched per channel |
| `timeout` | integer | `30` | HTTP timeout in seconds (1-300) |
| `metadata_cache_ttl_seconds` | float | `600.0` | TTL in seconds for shared user, channel, and workspace metadata caches |
| `message_cache_ttl_seconds` | float | `60.0` | TTL in seconds for the short-lived fetched-message cache |
| `thread_ref` | string | `None` | Ingest only `slack://<channel_id>/thread/<thread_ts>`; set by event streaming |
| `message_ref` | string | `None` | Ingest only `slack://<channel_id>/message/<ts>[?thread_ts=<parent_ts>]`; set by event streaming |
| `file_ref` | string | `None` | Ingest only `slack://<channel_id>/file/<file_id>`; set by event streaming |

When both `channel_ids` and `channel_names` are empty, the adapter ingests every non-archived channel the token's user is a member of. Shared-file extensions come from the operator-level `include_filter`, and the document limit from the operator-level `max_files`.

### Grouping Modes

| Mode | One document per | `source_id` |
|------|------------------|-------------|
| `thread` | Thread; standalone messages are grouped per channel per UTC day | `slack://<channel_id>/thread/<thread_ts>` or `slack://<channel_id>/day/<YYYY-MM-DD>` |
| `channel_day` | Channel per UTC day | `slack://<channel_id>/day/<YYYY-MM-DD>` |
| `message` | Message (top-level messages and replies emitted individually) | `slack://<channel_id>/message/<ts>` |

Shared files always use `slack://<channel_id>/file/<file_id>`.

### Reference Forms and Event Streaming

The Slack adapter and event streaming system use normalized URI references:

- **Message reference**: `slack://<channel_id>/message/<message_ts>` (with optional `?thread_ts=<thread_ts>` hint). In streaming ingestion, binds to a single message, fetching only that message and any files attached to it.
- **File reference**: `slack://<channel_id>/file/<file_id>`. In streaming ingestion, binds to and extracts the single shared file.
- **Thread reference**: `slack://<channel_id>/thread/<thread_ts>`. Ingests the entire thread conversation history and its shared files.

#### Event Routing and Lifecycle

- `slack.ingest`: Dispatched on message/file creation or update. Runs the streaming ingest flow ([`slack_rag_kafka_milvus.json`](../../../../../../../../sample_flows/use_cases/slack_rag_kafka_milvus.json)).
- `slack.delete`: Dispatched on message/file deletion. Runs the dedicated 1-node delete flow ([`slack_delete_milvus.json`](../../../../../../../../sample_flows/use_cases/slack_delete_milvus.json)). Without `feature_mappings`, delete mode expects the collection to store the default identity field names (`channel_id`, `message_ts`, `source_id`).
- **Multi-process Milvus note**: The sample streaming flows use Milvus Lite (`./data/milvus/slack_rag.db`) for single-process local testing. Milvus Lite acquires an exclusive file lock, so multi-process Kafka workers running ingest and delete concurrently must point both flows at a standalone Milvus server.
- **Edits (Delete-then-Update)**: When an existing message is edited, an ingestion system publishes a `slack.delete` event to purge stale chunks followed by a `slack.ingest` event to index the updated message content.
- **Catch-up Mode**: Batch runs with `grouping_mode: "message"` scan channels to backfill message-level history using cursor pagination, while streaming execution processes targeted single-message events.
- **Re-ingest Note (Breaking Change)**: Document IDs are derived from hashing `source_id` instead of permalinks to prevent ID collisions across messages, files, and threads. Pre-existing Slack collections created before this change must be re-ingested. Do not mix thread-level and message-level rows in the same Milvus collection.

## Authentication Setup

### 1. Create a Slack App

1. Go to [api.slack.com/apps](https://api.slack.com/apps) and create an app for your workspace.
2. Under **OAuth & Permissions**, add these **Bot Token Scopes**:
   - `channels:read`, `channels:history` — list and read public channels
   - `groups:read`, `groups:history` — only with `include_private_channels`
   - `users:read` — resolve author names and mentions
   - `files:read` — only with `include_files`
3. Install the app to the workspace and copy the **Bot User OAuth Token** (`xoxb-...`).
4. Invite the bot to each channel to ingest (`/invite @your-app`).

If you change scopes later, reinstall the app and use the new token.

### 2. Export the Token

```bash
export SLACK_TOKEN="xoxb-..."  # pragma: allowlist secret
```

Reference it from the flow as `${SLACK_TOKEN}`; never inline a token in a flow file.

## Usage in Flow

### Channels by name, one document per thread

```json
{
  "type": "ingest_source",
  "name": "ingest_slack",
  "config": {
    "provider": "slack",
    "provider_config": {
      "api_token": "${SLACK_TOKEN}",
      "channel_names": ["engineering", "#support"],
      "grouping_mode": "thread",
      "exclude_text_patterns": ["^!ask\\b"]
    },
    "include_filter": "pdf,docx,md",
    "max_files": 500
  }
}
```

### Private channels, daily digests, no files

```json
{
  "type": "ingest_source",
  "name": "ingest_slack",
  "config": {
    "provider": "slack",
    "provider_config": {
      "api_token": "${SLACK_TOKEN}",
      "channel_ids": ["C0123456789", "G0123456789"],
      "include_private_channels": true,
      "grouping_mode": "channel_day",
      "include_files": false,
      "oldest": "1735689600"
    }
  }
}
```

Complete flows: [`slack_rag_milvus_lite.json`](../../../../../../../../sample_flows/use_cases/slack_rag_milvus_lite.json) and [`slack_rag_milvus_standalone.json`](../../../../../../../../sample_flows/use_cases/slack_rag_milvus_standalone.json).

## Document Metadata and Identity Columns

The Slack ingest operator outputs seven top-level identity columns available for downstream feature mappings and vector database storage:

| Column | Type | Description |
|--------|------|-------------|
| `source_id` | string | Normalized reference URI (`slack://<channel_id>/message/<ts>`, etc.) |
| `message_ts` | string | Slack message timestamp (e.g. `1700000000.000100`) |
| `thread_ts` | string | Thread timestamp (equal to `message_ts` for top-level messages) |
| `author_id` | string | Slack user ID of message author |
| `permalink` | string | Canonical Slack permalink to the message or file |
| `channel_id` | string | Slack channel ID (e.g. `C0123456789`) |
| `team_id` | string | Slack workspace/team ID |

Document metadata dictionary:

| Field | Description |
|-------|-------------|
| `id` | MD5 hash of `source_id` |
| `name` | Conversation title, or the shared file name |
| `source_url` | Slack permalink of the first message (or of the message that shared the file) |
| `created_time` / `modified_time` | First / latest message timestamp; file creation time for files |
| `metadata.channel_id`, `metadata.channel_name` | Channel the document came from |
| `metadata.team_id` | Workspace ID |
| `metadata.permalink` | Slack permalink |
| `metadata.grouping_mode`, `metadata.message_count` | Conversation documents only |
| `metadata.thread_ts` | Thread timestamp, when the document belongs to a thread |
| `metadata.file_id`, `metadata.file_permalink` | Shared-file documents only |

Conversation documents are Markdown (`.md`) with a header (channel, date, permalink, participants, message count) followed by one `### Author (timestamp)` section per message. User mentions are replaced with display names.

## Troubleshooting

### `missing_scope (needed=...)`

Add the named scope under **OAuth & Permissions**, reinstall the app, and update `SLACK_TOKEN`.

### `Slack channel '#name' was not found or is not accessible`

- The name is wrong, or the channel is archived.
- The channel is private and `include_private_channels` is `false`, or the bot has not been invited.

### No documents ingested

- With no `channel_ids` / `channel_names`, only channels the bot has joined are read; invite it first.
- Bot messages are skipped unless `include_bot_messages` is `true`.
- `exclude_text_patterns`, `oldest`, and `latest` may be filtering everything out.

### `Slack returned an HTML page instead of file ...`

The token lacks `files:read`; add it and reinstall the app, or set `include_files: false`.

## See Also

- [Slack Web API methods](https://api.slack.com/methods)
- [Slack RAG demo guide](../../../../../../../../docs/guides/SLACK_RAG_DEMO.md)
- [IngestSource operator documentation](../../../../../../../../docs/operators/ingest/ingest_source_readme.md)
