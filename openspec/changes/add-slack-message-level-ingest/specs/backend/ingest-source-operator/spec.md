# Spec Delta

## MODIFIED Requirements

### Requirement: Slack message grouping modes and single-thread streaming references
The Slack source adapter SHALL support `grouping_mode` values `thread` (one Markdown document per thread; standalone messages grouped by UTC day), `channel_day`, and `message`, and SHALL support direct single-thread ingestion via `thread_ref` formatted as `slack://<channel_id>/thread/<thread_ts>`. Streaming references to a single message or file are specified separately by "Slack message and file references".

#### Scenario: Thread grouping produces one document per thread
- **WHEN** `grouping_mode` is `"thread"` and `include_threads` is true
- **THEN** each parent message and its replies are combined into a single Markdown document with its Slack permalink in metadata

#### Scenario: Single-thread streaming reference bypasses channel listing
- **WHEN** `thread_ref` is set to `slack://<channel_id>/thread/<thread_ts>`
- **THEN** the adapter fetches only that thread via `conversations.replies` without listing all workspace channels

## ADDED Requirements

### Requirement: Slack message and file references
The Slack provider SHALL accept the streaming references `slack://<channel_id>/message/<ts>` and `slack://<channel_id>/file/<file_id>`, parsed by one shared parser that also validates the channel identifier and kind. A reply reference MAY add `?thread_ts=<parent_ts>` as a fetch hint only; the query SHALL be removed before any identifier is formed. A malformed reference or timestamp SHALL fail the attempt before any Slack request is made.

#### Scenario: Top-level message reference
- **WHEN** an event references `slack://C0123/message/1700000000.000100`
- **THEN** the provider fetches that message and its `source_id` is `slack://C0123/message/1700000000.000100`

#### Scenario: Reply reference
- **WHEN** an event references `slack://C0123/message/1700000000.000200?thread_ts=1700000000.000100`
- **THEN** the provider fetches that reply from its parent thread and its `source_id` is `slack://C0123/message/1700000000.000200`

#### Scenario: Malformed timestamp
- **WHEN** the timestamp segment is not a Slack timestamp
- **THEN** the attempt fails before any Slack request is made

#### Scenario: Unknown kind or bad channel
- **WHEN** the kind is not `thread`, `message`, or `file`, or the channel identifier is not in Slack's format
- **THEN** the attempt fails before any Slack request is made

### Requirement: One message per document in streaming
For a streaming message event the provider SHALL produce one document containing only that message (author, timestamp, resolved text), plus one document for each ingestible file shared in that message. It SHALL NOT include other messages of the thread, and SHALL ignore the configured `grouping_mode`.

#### Scenario: Reply event
- **WHEN** an event references a reply in a thread of ten messages
- **THEN** exactly one message document is produced and it contains only that reply's text

#### Scenario: Message with two files
- **WHEN** the referenced message shares two ingestible files
- **THEN** three documents are produced: the message and one per file

#### Scenario: Message no longer exists
- **WHEN** Slack returns no message for the reference
- **THEN** the attempt succeeds, no document is produced, and a warning is logged

#### Scenario: Message excluded by ingestion rules
- **WHEN** the message is a bot message and bot messages are excluded, or matches an exclude pattern
- **THEN** the attempt succeeds and no document is produced

### Requirement: Slack document identity derives from source_id
Slack documents SHALL be identified by a hash of `source_id`, not of the message permalink, so a message, its files, and any thread document never share an identifier. The same `source_id` SHALL yield the same identifier in streaming and in batch runs using message grouping.

#### Scenario: Message with a file
- **WHEN** a message shares one file
- **THEN** the message document and the file document have different identifiers

#### Scenario: Same message ingested by two paths
- **WHEN** one message is ingested by a streaming event and by a batch run with message grouping
- **THEN** both produce the same document identifier

### Requirement: Message grouping covers replies in batch runs
A batch run with `grouping_mode` `message` and `include_threads` enabled SHALL produce one document for each top-level message and one for each reply, so a batch catch-up produces the same documents as streaming.

#### Scenario: Thread with replies
- **WHEN** a batch message-grouping run reads a thread with one parent and three replies
- **THEN** four documents are produced, one per message

### Requirement: Slack identity columns on every row
Every Slack row SHALL carry these string columns, each declared by the ingest operator as available for vector database mappings: `source_id`, `message_ts`, and `channel_id` (never null), and `thread_ts`, `author_id`, `permalink`, and `team_id` (nullable). A top-level message's `thread_ts` SHALL equal its own `message_ts`. The columns SHALL be present even with zero rows, and non-Slack ingest output SHALL NOT change.

#### Scenario: Reply row
- **WHEN** a reply is ingested
- **THEN** its row has `message_ts` equal to the reply's timestamp, `thread_ts` equal to the parent's, and `author_id` equal to the reply author

#### Scenario: File row
- **WHEN** a file shared in a message is ingested
- **THEN** its row's `message_ts` and `channel_id` equal that message's values

#### Scenario: Mapping the columns to the vector database
- **WHEN** a flow maps the seven identity columns as vector database fields
- **THEN** the flow validates and the created collection stores all seven fields

#### Scenario: Empty Slack result
- **WHEN** a Slack message event produces no documents
- **THEN** the output table is empty and still has the seven identity columns

### Requirement: Purge predicates for delete
For a `delete` event, the Slack provider SHALL produce zero rows and SHALL NOT call Slack, and the ingest operator SHALL record purge predicates in the output table's schema metadata under `docpipe.purge_predicates` as a JSON list of field-to-value objects. A message reference SHALL yield one predicate with `channel_id` and `message_ts`, and a file reference one predicate with `source_id`.

#### Scenario: Delete of a message
- **WHEN** a `delete` event references `slack://C0123/message/1700000000.000100`
- **THEN** the output has zero rows, no Slack request is made, and the predicates are `[{"channel_id": "C0123", "message_ts": "1700000000.000100"}]`

#### Scenario: Delete of a file
- **WHEN** a `delete` event references `slack://C0123/file/F0456`
- **THEN** the output has zero rows and the predicates are `[{"source_id": "slack://C0123/file/F0456"}]`

### Requirement: Purge predicates for emptied updates
An `update` event whose message no longer has ingestible content SHALL yield zero rows and the same message predicate as a delete. Events that do not remove content SHALL record no predicates.

#### Scenario: Update that leaves no content
- **WHEN** an `update` event references a message that now has no ingestible text or files
- **THEN** the output has zero rows and the message predicate is recorded

#### Scenario: Create event
- **WHEN** a `create` event is processed
- **THEN** no purge predicates are recorded

### Requirement: One Slack fetch per streaming event
A streaming event SHALL cost at most one Slack message-fetch request plus one request per file download, and SHALL NOT repeat that fetch when its content is rendered, including when the rendering step runs on a different provider instance than the fetch.

#### Scenario: Message with no files
- **WHEN** a message event is processed
- **THEN** the provider makes a single message-fetch request for it

#### Scenario: Rendering on a separate provider instance
- **WHEN** the binary-content step builds its own provider instance for the same event
- **THEN** it reuses the message fetched moments earlier from a short-lived cache keyed by token digest and `source_id`, and makes no second fetch

### Requirement: Bounded lifetime for workspace metadata caches
The Slack provider's caches of workspace identity, user names, channel lists, and fetched messages SHALL be shared across provider instances in one process, safe for concurrent use, and SHALL expire after a configurable time to live, defaulting to ten minutes (the fetched-message cache using a much shorter lifetime). Cache keys SHALL NOT contain the token. Channel names SHALL be resolved from the channel cache before any per-channel info request is made.

#### Scenario: New user after expiry
- **WHEN** a user joins the workspace and the cache lifetime elapses
- **THEN** a later event resolves the user's name from a refreshed map

#### Scenario: Within lifetime
- **WHEN** two events arrive within the lifetime, including on separately built provider instances
- **THEN** the second reuses the cached map without another listing call

#### Scenario: Channel name from cache
- **WHEN** the channel list is cached and an event needs a channel's name
- **THEN** the name comes from the cache and no per-channel info request is made

### Requirement: Slack rate-limit handling
Every Slack API request the provider makes SHALL honor an HTTP 429 response by waiting the `Retry-After` interval before retrying, up to a bounded number of retries, and SHALL fail the attempt with a rate-limit error when retries are exhausted so the listener dead-letters the event.

#### Scenario: Rate-limited request
- **WHEN** Slack answers a request with 429 and `Retry-After` of three seconds
- **THEN** the provider waits at least three seconds before the next attempt

#### Scenario: Retries exhausted
- **WHEN** the request is still rate limited after the maximum number of retries
- **THEN** the attempt fails with an error identifying rate limiting and no document is produced
