# backend/ingest-source-operator Specification

## Purpose
The ingest-source-operator capability discovers, filters, and ingests documents from local filesystem, web, and cloud storage providers into a canonical PyArrow table (`id`, `name`, `document_format`, `metadata`, `source_id`, `path`, `modified_time`) with execution metadata (`total_docs_count`, `processed_docs_count`, `skipped_docs_count`, `skipped_docs`, `failed_docs_count`, `failed_docs`, `node_status`).

In this specification, **Tier 1** means pure-Python Docling formats that require no extra packages or external binaries, and **Tier 4** means audio/video formats that require ASR dependencies and `ffmpeg`.

## Requirements

### Requirement: Immutable supported file extension discovery across Tier 1 and Tier 4 formats
The supported file extension discovery helper SHALL return a comma-separated list of all Tier 1 base extensions plus audio extensions when ASR is available and supported video extensions independently of optional dependency imports, without mutating the underlying `BASE_EXTENSIONS` constant list across repeated invocations.

#### Scenario: Supported extensions list includes Tier 1 formats without ASR
- **WHEN** `get_supported_file_extensions()` is called when ASR dependencies are unavailable
- **THEN** the returned comma-separated string includes Tier 1 extensions (`csv`, `epub`, `eml`, `msg`, `tex`, `latex`, `adoc`, `asciidoc`, `asc`, `vtt`, `htm`, `xhtml`, `mhtml`, `mht`, `markdown`, `text`, `qmd`, `rmd`, `pptm`, `xlsm`, `xltx`, `xltm`) and excludes audio extensions; supported video extensions remain included

#### Scenario: Unsupported Office variants are excluded
- **WHEN** supported extensions are discovered or include filters are validated
- **THEN** `.dotx`, `.docm`, `.dotm`, `.potx`, `.ppsx`, `.potm`, and `.ppsm` are not offered or accepted because Docling's underlying readers reject their internal content types

#### Scenario: MKV and WebM are supported
- **WHEN** supported extensions are discovered or include filters are validated
- **THEN** `.mkv` and `.webm` are offered and accepted independently of optional dependency imports

#### Scenario: Video extensions are independent of optional dependency imports
- **WHEN** video dependencies are unavailable
- **THEN** supported video extensions remain in the supported list and audio eligibility depends only on ASR availability

#### Scenario: Repeated calls with ASR available do not mutate BASE_EXTENSIONS
- **WHEN** `get_supported_file_extensions()` is called with ASR available followed by a call with ASR unavailable
- **THEN** `OperatorConstants.FileExtensions.BASE_EXTENSIONS` remains unmutated and the second call does not contain audio extensions

### Requirement: Default include filter covers all supported extensions
When `include_filter` is not configured, `IngestSourceOperator` SHALL ingest every file whose extension is in the supported extension list, including all Tier 1 formats, supported video formats, and audio formats when ASR is available. An explicit `include_filter` SHALL restrict ingestion to the listed extensions only.

#### Scenario: Tier 1 file is ingested when no include_filter is set
- **WHEN** a filesystem path contains `data.csv` and `report.pdf` and `IngestSourceOperator` runs without `include_filter`
- **THEN** both files are emitted into the output `pa.Table` with `document_format` set to `.csv` and `.pdf`

#### Scenario: Explicit include_filter restricts ingestion
- **WHEN** a filesystem path contains `data.csv` and `report.pdf` and `IngestSourceOperator` runs with `include_filter="pdf"`
- **THEN** only `report.pdf` is emitted and `data.csv` is recorded in `metadata["skipped_docs"]`

### Requirement: Include and exclude filter validation for Tier 1 and Tier 4 extensions
`IngestSourceOperator` SHALL accept any Tier 1 extension or supported video extension in `include_filter` and `exclude_filter`. It SHALL also accept Tier 4 audio extensions when ASR is available, emitting matching documents into the output `pa.Table` and recording filtered-out files in `skipped_docs` transform metadata.

#### Scenario: Ingest source accepts Tier 1 extensions in include_filter
- **WHEN** `IngestSourceOperator` is initialized with `include_filter="csv,epub,eml,tex,adoc,vtt"`
- **THEN** initialization succeeds without raising a `ValueError` and only documents matching those extensions are emitted into the output `pa.Table`

#### Scenario: Excluded Tier 1 or Tier 4 extension is recorded in skipped_docs metadata
- **WHEN** `IngestSourceOperator` runs with `exclude_filter="csv,eml"` and encounters `data.csv`
- **THEN** `data.csv` is omitted from the output `pa.Table` and recorded in `metadata["skipped_docs"]` with reason `"File extension in exclusion list"`

#### Scenario: Unsupported extension in include_filter is rejected
- **WHEN** `IngestSourceOperator` is initialized with `include_filter="xyz"`
- **THEN** initialization raises `ValueError` listing the unsupported extension

### Requirement: Web source MIME-to-extension resolution for text-based new formats
The web ingest adapter SHALL map `text/csv` to `.csv` and `message/rfc822` to `.eml` when resolving the document extension from the HTTP `Content-Type` header, and SHALL continue to fall back to `.html` for unrecognised content types. Binary container formats such as `.epub` are not resolved by the web adapter because it ingests decoded page text.

#### Scenario: Web adapter resolves Content-Type header for CSV
- **WHEN** the web ingest adapter fetches a URL returning `Content-Type: text/csv`
- **THEN** the ingested document's `extension` is `.csv` and `metadata["content_type"]` is `text/csv`

#### Scenario: Web adapter resolves Content-Type header for email
- **WHEN** the web ingest adapter fetches a URL returning `Content-Type: message/rfc822; charset=utf-8`
- **THEN** the ingested document's `extension` is `.eml`

#### Scenario: Unrecognised Content-Type falls back to HTML
- **WHEN** the web ingest adapter fetches a URL returning `Content-Type: application/epub+zip`
- **THEN** the ingested document's `extension` is `.html`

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
