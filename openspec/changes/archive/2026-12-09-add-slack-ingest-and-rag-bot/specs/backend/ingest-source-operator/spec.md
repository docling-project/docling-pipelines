## ADDED Requirements

### Requirement: Slack channel history ingest provider
`IngestSourceOperator` SHALL support `provider: "slack"` to discover and ingest Slack channel history, resolving `channel_names` and `channel_ids` (including private channels when `include_private_channels` is enabled), optionally filtering bot messages and regex exclusion patterns, and registering `api_token` as a sensitive secret field.

#### Scenario: Public and private channel resolution
- **WHEN** `provider: "slack"` is configured with `channel_names` or `channel_ids`
- **THEN** the adapter resolves target channels via Slack `conversations.list` (including private channels when `include_private_channels` is true) and emits canonical document rows into the output `pa.Table`

#### Scenario: Bot messages and exclusion patterns are filtered
- **WHEN** `include_bot_messages` is false or a message matches `exclude_text_patterns`
- **THEN** matching messages are skipped before document grouping

#### Scenario: Slack API token is protected as a secret
- **WHEN** operator secret metadata is inspected for the `slack` provider
- **THEN** `api_token` is declared in `SECRET_FIELDS` so it is masked or resolved through secret management

### Requirement: Slack message grouping modes and single-thread streaming references
The Slack source adapter SHALL support `grouping_mode` values `thread` (one Markdown document per thread; standalone messages grouped by UTC day), `channel_day`, and `message`, and SHALL support direct single-thread ingestion via `thread_ref` formatted as `slack://<channel_id>/thread/<thread_ts>`.

#### Scenario: Thread grouping produces one document per thread
- **WHEN** `grouping_mode` is `"thread"` and `include_threads` is true
- **THEN** each parent message and its replies are combined into a single Markdown document with its Slack permalink in metadata

#### Scenario: Single-thread streaming reference bypasses channel listing
- **WHEN** `thread_ref` is set to `slack://<channel_id>/thread/<thread_ts>`
- **THEN** the adapter fetches only that thread via `conversations.replies` without listing all workspace channels

### Requirement: Slack shared-file ingestion
When `include_files` is enabled, the Slack source adapter SHALL ingest files shared in channel messages or threads as separate documents subject to `file_extensions` and `max_file_size_mb` limits.

#### Scenario: Eligible shared PDF is emitted as a separate document
- **WHEN** a message includes a PDF file within `max_file_size_mb` and `.pdf` is allowed by `file_extensions`
- **THEN** the adapter emits a separate document entry for lazy extraction alongside the message thread document

#### Scenario: Oversized or excluded shared file is skipped
- **WHEN** a shared file exceeds `max_file_size_mb` or its extension is excluded
- **THEN** the file is skipped without failing ingestion of the parent thread

### Requirement: OpenLineage dataset naming for Slack sources
When OpenLineage dataset naming inspects a `slack` ingest source configuration, it SHALL return the Slack API namespace paired with the normalized configured channel names/IDs (or `/` when none are configured).

#### Scenario: Slack lineage dataset identity from configured channels
- **WHEN** `get_dataset_info` resolves a `slack` provider with `channel_names: ["#engineering-incidents"]`
- **THEN** it returns the Slack namespace and normalized channel identifier `"engineering-incidents"`
