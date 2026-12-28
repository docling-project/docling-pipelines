# Spec Delta

## ADDED Requirements

### Requirement: Azure Blob Storage ingest provider credentials
`IngestSourceOperator` SHALL support `provider: "azure_blob"` configured with a required `container` and exactly one credential mode in `provider_config`: `connection_string`, or `account_url` with `account_key`, or `account_url` with `sas_token`. Invalid configuration SHALL be rejected before any Azure request.

#### Scenario: Connection string mode is accepted
- **WHEN** `provider_config` has `container` and `connection_string` only
- **THEN** operator validation succeeds and no Azure request is made

#### Scenario: Account URL with SAS token is accepted
- **WHEN** `provider_config` has `container`, `account_url` and `sas_token`
- **THEN** operator validation succeeds

#### Scenario: Missing credentials are rejected
- **WHEN** `provider_config` has `container` but neither `connection_string` nor `account_url` with a key or SAS token
- **THEN** operator validation reports a configuration error naming the accepted credential modes

#### Scenario: Mixed credential modes are rejected
- **WHEN** `provider_config` has both `connection_string` and `account_key`
- **THEN** operator validation reports that exactly one credential mode is allowed

#### Scenario: Ambient identity is never used
- **WHEN** `provider_config` has `container` and `account_url` but no key or SAS token
- **THEN** validation fails and no managed identity or default credential chain is attempted

#### Scenario: Blank container is rejected
- **WHEN** `container` is empty or whitespace
- **THEN** operator validation fails before any Azure request

#### Scenario: Account URL is not an HTTP URL
- **WHEN** `account_url` does not start with `https://` or `http://`
- **THEN** operator validation fails before any Azure request

#### Scenario: SAS token inside the account URL is rejected
- **WHEN** `account_url` carries a query string (for example `https://acme.blob.core.windows.net/?sv=2024-01-01&sig=abc`) or user information
- **THEN** validation fails without echoing the query string, because a SAS token is accepted only through `sas_token`

### Requirement: Azure Blob Storage document discovery
The `azure_blob` provider SHALL list blobs in `container` under `prefix` and emit one metadata-only document per eligible blob, with `source_url` `azure_blob://<account_name>/<container>/<blob_name>`, `name` the final path segment, `modified_time` the blob last-modified time, `size`, MIME type guessed from the name, and `metadata` holding `container`, `blob_name`, `etag` and `access_tier` when present. When `recursive` is false it SHALL emit only blobs directly under `prefix`.

#### Scenario: Blobs under a prefix are listed
- **WHEN** the container holds `docs/a.pdf`, `docs/sub/b.docx` and `other/c.pdf` and `prefix` is `docs/`
- **THEN** documents for `docs/a.pdf` and `docs/sub/b.docx` are emitted and `other/c.pdf` is not

#### Scenario: Non-recursive listing excludes nested blobs
- **WHEN** `recursive` is false and `prefix` is `docs/`
- **THEN** `docs/a.pdf` is emitted and `docs/sub/b.docx` is not

#### Scenario: Folder marker blobs are skipped
- **WHEN** a blob name ends with `/` or its metadata marks it as a folder (`hdi_isfolder` is `true`)
- **THEN** no document is emitted for it

#### Scenario: Listing does not download content
- **WHEN** documents are emitted
- **THEN** each document has empty `content` and no blob data was downloaded

#### Scenario: Last-modified drives incremental processing
- **WHEN** a blob was processed in an earlier run and its last-modified time is unchanged
- **THEN** it is recorded in `skipped_docs` with reason `"Document already processed"` unless `force_ingest` is true

### Requirement: Google Cloud Storage ingest provider credentials
`IngestSourceOperator` SHALL support `provider: "gcs"` configured with a required `bucket` and exactly one credential mode in `provider_config`: `service_account_json` (inline JSON object or string) or `service_account_json_path`. An optional `project_id` SHALL be accepted. Configuration SHALL be rejected before any Google request when no mode or both modes are given, when `bucket` is blank, or when the service account value is not a JSON object.

#### Scenario: Inline service account is accepted
- **WHEN** `provider_config` has `bucket` and `service_account_json` as a JSON object
- **THEN** operator validation succeeds and no Google request is made

#### Scenario: Service account file path is accepted
- **WHEN** `provider_config` has `bucket` and `service_account_json_path`
- **THEN** operator validation succeeds

#### Scenario: Application Default Credentials are not used
- **WHEN** `provider_config` has `bucket` and no service account value
- **THEN** validation fails with a message naming the accepted credential modes and no default credential lookup is attempted

#### Scenario: Both credential modes are rejected
- **WHEN** `provider_config` has both `service_account_json` and `service_account_json_path`
- **THEN** operator validation reports that exactly one credential mode is allowed

### Requirement: Google Cloud Storage document discovery
The `gcs` provider SHALL list objects in `bucket` under `prefix` and emit one metadata-only document per eligible object, with `source_url` `gs://<bucket>/<object_name>`, `name` the final path segment, `modified_time` the object update time, `size`, `mimetype` from the object content type (guessed from the name when absent), and `metadata` holding `bucket`, `object_name`, `generation`, `etag` and `storage_class`. When `recursive` is false it SHALL emit only objects directly under `prefix`.

#### Scenario: Objects under a prefix are listed
- **WHEN** the bucket holds `docs/a.pdf`, `docs/sub/b.docx` and `other/c.pdf` and `prefix` is `docs/`
- **THEN** documents for `docs/a.pdf` and `docs/sub/b.docx` are emitted and `other/c.pdf` is not

#### Scenario: Non-recursive listing excludes nested objects
- **WHEN** `recursive` is false and `prefix` is `docs/`
- **THEN** `docs/a.pdf` is emitted and `docs/sub/b.docx` is not

#### Scenario: Folder placeholder objects are skipped
- **WHEN** an object name ends with `/`
- **THEN** no document is emitted for it

#### Scenario: Listing does not download content
- **WHEN** documents are emitted
- **THEN** each document has empty `content` and no object data was downloaded

### Requirement: Object store listing filters
The `azure_blob` and `gcs` providers SHALL apply, in the same way as the S3 provider, the operator `include_filter` extensions, `exclude_patterns` (glob matched against the file name and the full path), `skip_hidden_files` (default true; any path segment starting with `.`), `skip_empty_files` (default true), `max_file_size_mb`, and the operator `max_files` limit.

#### Scenario: Extension filter
- **WHEN** `include_filter` is `pdf` and the listing has `a.pdf` and `b.csv`
- **THEN** only `a.pdf` is emitted as a document

#### Scenario: Exclude pattern
- **WHEN** `exclude_patterns` is `["*.tmp", "archive/*"]` and the listing has `x.tmp` and `archive/y.pdf`
- **THEN** neither is emitted

#### Scenario: Hidden and empty files
- **WHEN** the listing has `.hidden/a.pdf` and a zero-byte `b.pdf`
- **THEN** neither is emitted while `skip_hidden_files` and `skip_empty_files` are true, and both are emitted when they are false

#### Scenario: Oversized file
- **WHEN** `max_file_size_mb` is 1 and a blob or object is 5 MB
- **THEN** it is not emitted

#### Scenario: File count limit
- **WHEN** `max_files` is 2 and the store holds 10 eligible files
- **THEN** exactly 2 documents are ingested

### Requirement: Lazy binary retrieval for object store documents
For `azure_blob` and `gcs` documents, binary content SHALL be fetched on demand from the document's `source_id` (its `source_url`), using the node's own resolved `provider_config`. A missing blob or object, an authorization failure or a malformed `source_id` SHALL return no content and log a message without credentials, and SHALL NOT raise.

#### Scenario: Content is fetched on demand
- **WHEN** a downstream operator requests the binary content of `gs://bucket/docs/a.pdf`
- **THEN** the provider returns the bytes of object `docs/a.pdf` in `bucket`

#### Scenario: Blob no longer exists
- **WHEN** the requested blob was deleted after discovery
- **THEN** no content is returned and the document is handled as a failed extraction by the caller

#### Scenario: Source identifier for another container
- **WHEN** the `source_id` names a different container or bucket than the configured one
- **THEN** no content is returned and nothing is downloaded

### Requirement: Object store connection test
The `azure_blob` and `gcs` providers SHALL test a connection with one read-only listing request limited to a single item, and SHALL return a failure with a human-readable reason for an unknown container or bucket, rejected credentials, or an unreachable endpoint, without downloading content.

#### Scenario: Reachable container
- **WHEN** the credentials are valid and the container or bucket exists
- **THEN** the test returns success with the container or bucket name in the message

#### Scenario: Unknown container or bucket
- **WHEN** the container or bucket does not exist
- **THEN** the test returns failure and the message states it was not found

#### Scenario: Rejected credentials
- **WHEN** the key, SAS token or service account is rejected
- **THEN** the test returns failure and the message does not contain the credential value

### Requirement: Object store credentials are protected as secrets
Operator secret metadata SHALL declare `connection_string`, `account_key`, `sas_token`, `account_url` and `container` as secret-capable for `azure_blob`, and `service_account_json`, `service_account_json_path` and `bucket` for `gcs`. `account_url` SHALL be a credential destination field. Credential values SHALL NOT appear in logs, error messages, repr output, document metadata or the published JSON schema example.

#### Scenario: Secret metadata lists the new providers
- **WHEN** operator metadata is requested
- **THEN** `secret_fields_by_provider` contains `provider_config.sas_token` for `azure_blob` and `provider_config.service_account_json` for `gcs`

#### Scenario: Credential is not logged
- **WHEN** a request fails with an account key, SAS token or service account in the configuration
- **THEN** the logged and recorded error text contains none of those values

#### Scenario: Account URL outside the allowed destinations
- **WHEN** a node resolves a secret reference for `account_key` and sets a literal `account_url` whose host is not in `secrets.vault.allowed_destinations`
- **THEN** secret resolution is refused for the node with `VAULT_DESTINATION_NOT_PERMITTED`

### Requirement: Provider discovery and lineage for object stores
`azure_blob` and `gcs` SHALL appear in the operator `provider` valid values and provider schemas, in the document set data card source location (`container` or `bucket` as name, `prefix` as path) and in OpenLineage dataset naming.

#### Scenario: Provider appears in operator metadata
- **WHEN** operator metadata is requested
- **THEN** `provider` valid values include `azure_blob` and `gcs`, and `provider_config` has a schema for each

#### Scenario: GCS lineage identity
- **WHEN** lineage resolves a `gcs` source with `bucket` `docs-bucket` and `prefix` `reports/`
- **THEN** the dataset namespace is `gs://docs-bucket` and the name is `reports`

#### Scenario: Azure lineage identity from account URL
- **WHEN** lineage resolves an `azure_blob` source with `account_url` `https://acme.blob.core.windows.net`, `container` `docs` and `prefix` `reports/`
- **THEN** the dataset namespace is `wasbs://docs@acme.blob.core.windows.net` and the name is `reports`

#### Scenario: Azure lineage identity from connection string
- **WHEN** lineage resolves an `azure_blob` source with a connection string whose `AccountName` is `acme`, `container` `docs` and no `account_url`
- **THEN** the dataset namespace is `wasbs://docs@acme.blob.core.windows.net` and no other part of the connection string is used

#### Scenario: Azure lineage identity unavailable
- **WHEN** the account host cannot be determined, for example because `connection_string` is a secret reference
- **THEN** the dataset namespace is `wasbs://docs@unknown`

#### Scenario: Data card source location
- **WHEN** the document set data card resolves an `azure_blob` source with `container` `docs` and `prefix` `reports/`, or a `gcs` source with `bucket` `docs-bucket`
- **THEN** the location name is the container or bucket and the path is the prefix
