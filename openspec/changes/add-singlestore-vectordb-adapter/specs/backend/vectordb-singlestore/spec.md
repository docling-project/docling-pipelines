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
- **THEN** `host` defaults to `localhost`, `port` defaults to `3306`, `user` defaults to `root`, and `ssl_mode` supports `disable`, `require`, `verify_ca`, and `verify_identity`

### Requirement: SingleStore authentication and secret hygiene
The SingleStore provider SHALL support authentication via username and password. Credentials SHALL be literal strings or `$VAR` / `${VAR}` references; `vault://` references SHALL be resolved by the executor before the adapter is built. Credentials MUST NOT appear in log output, error messages, or failed-item reasons.

#### Scenario: Password provided via environment variable
- **WHEN** the password is configured as `$SINGLESTORE_PASSWORD` or `${SINGLESTORE_PASSWORD}` and that variable is set
- **THEN** the connection authenticates with the variable's value and the value is not logged or exposed

#### Scenario: Unset environment variable reference
- **WHEN** the password is configured as `${SINGLESTORE_PASSWORD}` and that variable is not set
- **THEN** validation rejects the configuration with a message stating that `password` references an environment variable that is not set

#### Scenario: Secret redaction on connection failure
- **WHEN** a database connection error or query error echoes credentials or connection strings
- **THEN** the message raised by the adapter and logged by Docling Pipelines redacts the secret values

### Requirement: SingleStore table creation and schema validation
The SingleStore provider SHALL create the target table with `pk`, document identity columns, mapped feature columns, and `VECTOR(dimension, F32)` columns when the table does not exist, and SHALL validate existing table schemas against runtime vector dimensions.

#### Scenario: Create new table with vector index
- **WHEN** `table_name` does not exist in the configured database and runtime vectors have dimension 384
- **THEN** the adapter creates the table with `pk VARCHAR(255) PRIMARY KEY`, `document_id VARCHAR(255)`, `vector_embeddings VECTOR(384, F32)`, and a vector index configured for the chosen index type and distance metric

#### Scenario: Sparse full-text index creation
- **WHEN** `add_sparse_vector` is true and a new table is created
- **THEN** the adapter creates a `FULLTEXT` index on the content text column

#### Scenario: Validate existing table schema
- **WHEN** `table_name` already exists
- **THEN** the adapter verifies that required columns exist, that the vector column is a `VECTOR` type matching the runtime vector dimension, and that all mapped feature columns are present or addable

#### Scenario: Dimension mismatch on existing table
- **WHEN** an existing table has `vector_embeddings` with dimension 768, but upstream embeddings provide dimension 384
- **THEN** validation fails with an error stating the dimension mismatch before any documents are written

### Requirement: Idempotent upsert and stale-chunk lifecycle
The SingleStore provider SHALL write document chunks idempotently using deterministic primary keys generated via positional chunk hashing (`generate_positional_pk`). Re-ingestion of modified documents SHALL update existing chunks via `INSERT INTO ... ON DUPLICATE KEY UPDATE` and delete any stale chunk primary keys that belonged to earlier versions of the document.

#### Scenario: Re-ingest modified document with fewer chunks
- **WHEN** a document previously indexed with 5 chunks is re-ingested with 3 chunks
- **THEN** the 3 chunks are upserted, and the 2 stale chunk primary keys are deleted from the SingleStore table

#### Scenario: Query document chunk primary keys
- **WHEN** `get_chunk_ids_for_documents` is invoked with a list of document IDs
- **THEN** the adapter queries SingleStore for `pk` values where `document_id` matches the input document IDs and returns them mapped by document ID

### Requirement: SingleStore flow enrichment
When flow enrichment is performed on a `singlestore` node (`VectorDBMetadataFetcher`), the adapter SHALL inspect the target database and return `available_resources` (list of tables in the database), `selected_resource_schema` (column names, SQL types, vector dimensions), `feature_mappings` default proposals, and `is_docpipe_supported_resource`.

#### Scenario: Inspect database tables
- **WHEN** flow enrichment runs with reachable SingleStore connection parameters
- **THEN** `available_resources` lists all user tables in the configured database, and selecting a table populates its column schema and vector metadata
