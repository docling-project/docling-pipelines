# backend/vectordb-singlestore Specification

## Purpose

The SingleStore provider of the `vectordb` operator. It defines how `provider: "singlestore"` is configured, authenticated, and connected to, how tables and vector indexes are created and validated, how re-ingest stays idempotent, and how failures and flow-enrichment metadata are reported. The provider-agnostic table, metadata, and provider-selection contract lives in `backend/vectordb-operator`.

## ADDED Requirements

### Requirement: SingleStore provider registration
The operator SHALL accept `provider: "singlestore"` and route all writes to the SingleStore database described by `provider_config`. Operator metadata SHALL list `singlestore` among the `provider` valid values and SHALL publish a `provider_config` field schema for it. Selecting another provider MUST NOT change its behavior.

#### Scenario: SingleStore listed in operator metadata
- **WHEN** a client requests the `vectordb` operator metadata
- **THEN** the `provider` attribute's valid values include `singlestore` alongside `opensearch`, `milvus`, and `weaviate`, and `provider_config.providers.singlestore` describes the SingleStore configuration fields with their types, defaults, and descriptions

#### Scenario: Credential fields masked in metadata
- **WHEN** a client requests the `vectordb` operator metadata
- **THEN** the `password` field of `provider_config.providers.singlestore` is marked sensitive

### Requirement: SingleStore connection configuration validation
The SingleStore `provider_config` SHALL require `database` and `table_name`, supporting configurable connection and security parameters. Validation SHALL reject, before any write, each missing or invalid field, with an actionable error message naming the offending field.

#### Scenario: Table name missing
- **WHEN** a `singlestore` node's `provider_config` omits `table_name`
- **THEN** validation rejects the configuration with a message stating that `table_name` is not provided

#### Scenario: Database name missing
- **WHEN** a `singlestore` node's `provider_config` omits `database`
- **THEN** validation rejects the configuration with a message stating that `database` is not provided

#### Scenario: Table naming rule
- **WHEN** `table_name` contains invalid characters such as hyphens or spaces
- **THEN** validation rejects the configuration with a message stating that the table name must start with a letter or underscore and contain only alphanumeric characters and underscores

#### Scenario: Supported connection parameters
- **WHEN** `provider_config` specifies connection settings
- **THEN** `host` defaults to `localhost`, `port` defaults to `3306`, `user` defaults to `root`, `ssl_mode` supports `disable`, `require`, `verify_ca`, and `verify_identity`, and `ssl_ca` accepts an optional custom CA bundle path

### Requirement: SingleStore authentication and secret hygiene
The SingleStore provider SHALL support authentication via username and password. Credentials SHALL be literal strings, `$VAR` / `${VAR}` references, or `vault://` references resolved by the executor. Credentials SHALL NOT be transmitted over plaintext connections (`ssl_mode: "disable"` with credentials configured). Credentials MUST NOT appear in log output, error messages, or failed-item reasons.

#### Scenario: Password provided via environment variable
- **WHEN** the password is configured as `$SINGLESTORE_PASSWORD` or `${SINGLESTORE_PASSWORD}` and that variable is set
- **THEN** the connection authenticates with the variable's value and the value is not logged or exposed

#### Scenario: Password provided via Vault reference
- **WHEN** the password is configured as a `vault://` reference and the secret provider is registered
- **THEN** the adapter receives the resolved plain value from the executor, and the plain secret value is not logged or surfaced

#### Scenario: Vault placeholder during flow validation
- **WHEN** flow validation runs with a `vault://` password placeholder
- **THEN** configuration validation succeeds without attempting a live connection with the placeholder credential

#### Scenario: Unencrypted connection with credentials rejected
- **WHEN** `password` is provided and `ssl_mode` is set to `disable`
- **THEN** validation rejects the configuration with an error stating that credentials must not be sent over an unencrypted connection

#### Scenario: Unset environment variable reference
- **WHEN** the password is configured as `${SINGLESTORE_PASSWORD}` and that variable is not set
- **THEN** validation rejects the configuration with a message stating that `password` references an environment variable that is not set

#### Scenario: Secret redaction on connection failure
- **WHEN** a database connection error or query error echoes credentials or connection strings
- **THEN** the message raised by the adapter and logged by Docling Pipelines redacts the secret values

### Requirement: SingleStore table creation and schema validation
The SingleStore provider SHALL create columnstore tables with `pk VARCHAR(255) PRIMARY KEY`, document identity columns, mapped feature columns, and `VECTOR(dimension, F32)` columns when the table does not exist, and SHALL validate existing table schemas against runtime vector dimensions and index distance metrics.

#### Scenario: Create new table with vector index
- **WHEN** `table_name` does not exist in the configured database and runtime vectors have dimension 384
- **THEN** the adapter creates a columnstore table with `pk VARCHAR(255) PRIMARY KEY`, `document_id VARCHAR(255)`, `vector_embeddings VECTOR(384, F32)`, `KEY (document_id)`, and a vector index configured for the chosen index type and distance metric

#### Scenario: Sparse full-text index creation
- **WHEN** `add_sparse_vector` is true and a new table is created
- **THEN** the adapter creates a full-text search index on the content text column using `FULLTEXT USING VERSION 2`

#### Scenario: Validate existing table schema
- **WHEN** `table_name` already exists
- **THEN** the adapter verifies that required columns exist, that the vector column is a `VECTOR` type matching the runtime vector dimension, and that the existing vector index distance metric matches the configured `distance_metric`

#### Scenario: Dimension mismatch on existing table
- **WHEN** an existing table has `vector_embeddings` with dimension 768, but upstream embeddings provide dimension 384
- **THEN** validation fails with an error stating the dimension mismatch before any documents are written

#### Scenario: Metric mismatch on existing vector index
- **WHEN** an existing table has a vector index configured with `EUCLIDEAN_DISTANCE`, but the node configuration specifies `distance_metric: "DOT_PRODUCT"`
- **THEN** validation fails with an error stating that the existing index distance metric does not match the configured metric

### Requirement: Idempotent upsert and stale-chunk lifecycle
The SingleStore provider SHALL write document chunks idempotently using deterministic primary keys generated via positional chunk hashing (`generate_positional_pk`). Re-ingestion of modified documents SHALL update existing chunks via `INSERT INTO ... ON DUPLICATE KEY UPDATE` and delete any stale chunk primary keys that belonged to earlier versions of the document using chunked queries.

#### Scenario: Re-ingest modified document with fewer chunks
- **WHEN** a document previously indexed with 5 chunks is re-ingested with 3 chunks
- **THEN** the 3 chunks are upserted, and the 2 stale chunk primary keys are deleted from the SingleStore table

#### Scenario: Chunked lookup and deletion for large documents
- **WHEN** stale chunk queries or deletions exceed 500 identifiers
- **THEN** the operations are batched into chunks of 500 keys to avoid SQL statement size limits

#### Scenario: Query document chunk primary keys
- **WHEN** `get_chunk_ids_for_documents` is invoked with a list of document IDs
- **THEN** the adapter queries SingleStore for `pk` values where `document_id` matches the input document IDs and returns them mapped by document ID

### Requirement: SingleStore flow enrichment
When flow enrichment is performed on a `singlestore` node (`VectorDBMetadataFetcher`), the adapter SHALL inspect the target database and return `available_resources` (list of tables in the database), `selected_resource_schema` (column names, SQL types, vector dimensions), `feature_mappings` default proposals, and `is_docpipe_supported_resource`.

#### Scenario: Inspect database tables
- **WHEN** flow enrichment runs with reachable SingleStore connection parameters
- **THEN** `available_resources` lists all user tables in the configured database, and selecting a table populates its column schema and vector metadata
