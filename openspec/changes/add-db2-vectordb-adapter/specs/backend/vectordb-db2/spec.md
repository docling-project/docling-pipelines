# backend/vectordb-db2 Specification

## Purpose
The Db2 provider of the `vectordb` operator. This capability allows docpipe pipelines to chunk, embed, and index document vectors and metadata into IBM Db2 (Linux, UNIX, and Windows) tables that use the native `VECTOR` data type, through `VectorStorePort`.

## ADDED Requirements

### Requirement: Db2 provider registration and metadata exposure
The operator SHALL accept `provider: "db2"` and route all writes and table operations to the Db2 table described in `provider_config`. Operator metadata SHALL list `db2` among the `provider` valid values and SHALL publish the `provider_config` JSON schema for it without requiring `ibm_db` to be installed at metadata inspection time.

#### Scenario: Db2 listed in operator metadata
- **WHEN** a client queries `VectorDBOperator.get_metadata()`
- **THEN** the `provider` attribute's valid values include `db2` alongside the other registered providers
- **AND** `provider_config.providers.db2` describes every `Db2Config` field: `host`, `port`, `database`, `username`, `password`, `table_name`, `schema_name`, `ssl`, `ssl_certificate_path`, `distance_metric`, `create_vector_index`, `batch_size`, `connect_timeout`

#### Scenario: Credential fields marked sensitive
- **WHEN** operator metadata is generated
- **THEN** `password` under `provider_config.providers.db2` is marked as sensitive

#### Scenario: Metadata without the driver installed
- **WHEN** `ibm_db` is not installed and operator metadata or the provider schema is requested
- **THEN** the request succeeds without importing `ibm_db`

#### Scenario: Missing driver at connection time
- **WHEN** a Db2 node connects to a server and `ibm_db` is not installed
- **THEN** the adapter raises a `DocpipeException` (`status_code=400`, `error_code=OPERATOR_CONFIGURATION_INVALID`) whose message tells the user to install the `db2` extra

### Requirement: Db2 configuration validation and credential hygiene
The `provider_config` SHALL require `host`, `database`, `username`, `password`, and `table_name`. Validation SHALL reject missing or invalid parameters before connecting to Db2, with error messages naming the offending field without leaking secret values or environment variables. Offline flow validation SHALL defer connecting when credentials contain Vault placeholder sentinels.

#### Scenario: Missing required fields
- **WHEN** `provider_config` omits `host`, `database`, `username`, `password`, or `table_name`
- **THEN** operator validation appends descriptive error messages naming each missing field without establishing network connections

#### Scenario: SQL identifier allow-list
- **WHEN** `table_name` or `schema_name` contains characters outside letters, digits, and underscores, does not start with a letter, or is longer than 128 characters
- **THEN** validation fails with an error naming the field before any network connection is made

#### Scenario: Mapped column names validated
- **WHEN** a mapped column name violates the identifier allow-list, equals the primary key column name, or duplicates another mapped column after upper-casing
- **THEN** operator validation reports an error naming the column before any DDL or write is issued

#### Scenario: Connection string values constrained
- **WHEN** `host` or `database` contains characters outside the allowed set (such as `;` or `=`)
- **THEN** validation fails with an error naming the field, so a configuration value cannot add or override connection attributes

#### Scenario: Password with special characters
- **WHEN** `password` contains `;` or `=`
- **THEN** it is accepted and passed to the driver without being concatenated into the connection string

#### Scenario: TLS enabled by default
- **WHEN** `ssl` is not set
- **THEN** the connection is made with TLS enabled

#### Scenario: Unencrypted remote connection rejected
- **WHEN** `ssl` is `false` and `host` is not a loopback address
- **THEN** validation fails with an error naming `ssl` and stating that an encrypted connection is required for remote hosts

#### Scenario: Certificate path validated
- **WHEN** `ssl_certificate_path` is set, with `ssl` true or false, to a file that does not exist or cannot be read
- **THEN** validation fails with an error naming `ssl_certificate_path`

#### Scenario: Secret reference resolution
- **WHEN** `username` or `password` is configured with an environment variable reference (`$DB2_PASSWORD` or `${DB2_PASSWORD}`)
- **THEN** the reference is resolved at connection time and never logged or exposed in error messages

#### Scenario: References in other fields are rejected
- **WHEN** `host`, `database`, `table_name`, or `schema_name` is configured with an environment variable reference such as `${DB2_HOST}`
- **THEN** validation fails with an error naming that field, because references are accepted only in `username` and `password`

#### Scenario: Secret redaction in errors
- **WHEN** a driver call fails with an exception whose text contains the resolved password
- **THEN** logs and the raised `DocpipeException` message contain the redacted form, produced by a `redact_secrets` helper defined in the Db2 adapter package

#### Scenario: Flow validation credential placeholder deferral
- **WHEN** flow validation runs with a Vault credential placeholder (`__vault_placeholder__`) or validation secret sentinel
- **THEN** the adapter defers the connection and skips network connection attempts

#### Scenario: Unreachable server mapped to a service error
- **WHEN** the Db2 server cannot be reached at run time
- **THEN** the adapter raises a `DocpipeException` with `status_code=503` and `error_code=OPERATOR_EXECUTION_FAILED` and a redacted message

#### Scenario: Non-applicable feature warnings
- **WHEN** `allowed_users` or `schema_template_path` is configured
- **THEN** the `allowed_users` mapping is dropped and a warning notification is emitted indicating that ACL and schema templates are not supported on Db2

### Requirement: Unsupported upstream vector modes are rejected
The adapter writes exactly one dense `FLOAT32` vector per chunk. It SHALL reject binary vectors, sparse vector mode, and more than one dense vector column with a `DocpipeException` (`status_code=400`, `error_code=OPERATOR_CONFIGURATION_INVALID`) whose message names the unsupported setting, at flow validation time where the information is available and again before any write for runs that skip validation.

#### Scenario: Binary vector feature rejected at flow validation
- **WHEN** a flow is validated and an upstream feature has type `vector_binary`
- **THEN** `validate_vector_feature_types()` raises an invalid-configuration error stating that binary vector features are not supported by Db2, before any table is created

#### Scenario: Sparse vector mode rejected
- **WHEN** `add_sparse_vector` is `true` for a Db2 node
- **THEN** operator validation reports an error stating that sparse vectors are not supported by Db2, and table creation or schema validation raises the same invalid-configuration error if validation was skipped

#### Scenario: Multiple dense vector columns rejected
- **WHEN** more than one available feature has `type="vector"` and is available for the vector database
- **THEN** operator validation reports a configuration error listing the dense vector columns found and stating that exactly one is supported, and table creation or schema validation raises the same error if validation was skipped

### Requirement: Db2 server version policy
The adapter SHALL detect the Db2 server version when it first needs it and apply a version policy: servers older than 12.1.2 are rejected, 12.1.2 and later support the `VECTOR` type and exact search, and 12.1.5 and later may additionally build a vector index.

#### Scenario: Server older than 12.1.2
- **WHEN** the detected server version is lower than 12.1.2
- **THEN** table creation raises a `DocpipeException` (`status_code=400`, `error_code=OPERATOR_CONFIGURATION_INVALID`) naming the detected version and the minimum supported version, before any DDL is issued

#### Scenario: Server between 12.1.2 and 12.1.4
- **WHEN** the detected server version is at least 12.1.2 and lower than 12.1.5
- **THEN** the table is created and written, no vector index is attempted, and a warning states that similarity queries will use exact search

#### Scenario: Version cannot be determined
- **WHEN** the version string cannot be read or parsed
- **THEN** the adapter logs a warning and proceeds, relying on the server's SQL errors to report unsupported features

### Requirement: Db2 table lifecycle and schema validation
The operator SHALL verify table existence, create the table when absent, and validate an existing table's vector column against the runtime pipeline configuration before writing. The table has one `PK` primary key column, one `VECTOR(<dimension>, FLOAT32)` column declared `NOT NULL`, and one column per other mapped scalar feature.

#### Scenario: Table created when absent
- **WHEN** the target table does not exist
- **THEN** the adapter creates it with the primary key, a `NOT NULL` `VECTOR(<dimension>, FLOAT32)` column using the detected dimension, and one typed column per mapped scalar feature, with every identifier validated and quoted

#### Scenario: Filter columns are not LOBs
- **WHEN** a table is created with the `name`, `id`, and `doc_id_hash` features typed `string` or `text`
- **THEN** their columns are created as `VARCHAR(512)` and not `CLOB`, so that `query_by_doc_names` can use them in an `IN` predicate without SQLSTATE 42907

#### Scenario: Feature type mapping
- **WHEN** a table is created for features of types `text`, `keyword`, `integer`, `int32`, `long`, `int64`, `float`, `boolean`, `date`, and `json`
- **THEN** the columns are created as `CLOB`, `VARCHAR`, `INTEGER`, `INTEGER`, `BIGINT`, `BIGINT`, `DOUBLE`, `SMALLINT`, `VARCHAR` (ISO-8601 text), and `CLOB` (compact JSON) respectively, and an unknown type is created as `CLOB`

#### Scenario: 64-bit integer values
- **WHEN** a feature of type `int64` or `long` holds a value above 2147483647
- **THEN** the value is stored without an overflow error

#### Scenario: Schema qualifier
- **WHEN** `schema_name` is set
- **THEN** every statement addresses the table as `"<SCHEMA>"."<TABLE>"`
- **WHEN** `schema_name` is not set
- **THEN** statements use the connected user's current schema

#### Scenario: Existing table dimension mismatch
- **WHEN** the target table exists but its `VECTOR` column dimension differs from the runtime embeddings dimension
- **THEN** schema validation raises an error reporting the dimension mismatch and aborts execution before writing

#### Scenario: Existing table with incompatible vector column
- **WHEN** the target table exists but has no `VECTOR` column for the mapped vector feature, has more than one `VECTOR` column, or its coordinate type is not `FLOAT32`
- **THEN** schema validation raises an error naming the problem and aborts execution before writing

#### Scenario: Existing tables are never altered
- **WHEN** the target table already exists
- **THEN** the adapter issues no `ALTER TABLE`, `CREATE INDEX`, or `DROP` statement against it

### Requirement: Db2 table creation under concurrent micro-batches
Several micro-batches of one run SHALL be able to create the same table at once. An "already exists" failure from `CREATE TABLE` (SQLSTATE 42710) SHALL be treated as "the table exists", followed by schema validation, and SHALL NOT fail the batch.

#### Scenario: Concurrent first-run table creation
- **WHEN** several micro-batches of a first run find the table missing and issue `CREATE TABLE` at the same time, and all but one receive SQLSTATE 42710 (SQL0601N)
- **THEN** each batch that received SQLSTATE 42710 runs schema validation against the table created by the other batch and continues with its writes, and no document fails because of the race

#### Scenario: Concurrently created table does not match
- **WHEN** a batch receives SQLSTATE 42710 and the existing table's vector column does not match the runtime dimension or coordinate type
- **THEN** schema validation raises the same mismatch error as for any pre-existing table, and nothing is written by that batch

### Requirement: Db2 vector index with graceful degradation
When `create_vector_index` is `true`, the server supports it, this run created the table, and the run is not micro-batched, the adapter SHALL build one vector index on the vector column after the run's writes, using the configured distance metric. The adapter SHALL NOT build the index while other micro-batches of the same run can still write to the table, because the build holds a table-wide lock. A failure to build the index SHALL NOT fail the run.

#### Scenario: Vector index built after the writes
- **WHEN** the table was created by this run, the server is Db2 12.1.5 or later, `create_vector_index` is `true`, the run is not micro-batched, and the chunks were written successfully
- **THEN** `refresh_index()` issues `CREATE VECTOR INDEX` on the vector column with `WITH DISTANCE <distance_metric>` and no other tuning clauses
- **AND** the index name is derived from the table name and is at most 128 characters

#### Scenario: Index not built under micro-batching
- **WHEN** the table was created by this run, the server is Db2 12.1.5 or later, `create_vector_index` is `true`, and the run is micro-batched
- **THEN** `refresh_index()` issues no `CREATE VECTOR INDEX` statement and logs one info message that gives the reason
- **AND** no concurrent micro-batch waits on a table lock, no chunk fails because of the index, and the written data stays searchable with exact search

#### Scenario: Index not attempted on pre-existing tables
- **WHEN** the table existed before this run
- **THEN** `refresh_index()` issues no `CREATE VECTOR INDEX` statement

#### Scenario: Index disabled
- **WHEN** `create_vector_index` is `false`
- **THEN** no vector index is created and no warning is emitted

#### Scenario: Index creation failure does not fail the run
- **WHEN** `CREATE VECTOR INDEX` fails because the platform, environment, page size, privilege, or data does not support it
- **THEN** a warning containing the redacted reason is logged and the run completes with the written data intact

#### Scenario: Index skipped on an older server
- **WHEN** the server version is lower than 12.1.5
- **THEN** the index is not attempted and the warning from the version policy is emitted once

#### Scenario: Index already present
- **WHEN** a vector index with the derived name already exists
- **THEN** the adapter treats the statement result as success and does not recreate or alter it

#### Scenario: Unsupported metric rejected
- **WHEN** `distance_metric` is a value other than `COSINE`, `EUCLIDEAN`, or `EUCLIDEAN_SQUARED`
- **THEN** validation fails with an error naming `distance_metric` and listing the supported values

### Requirement: Db2 batch document write and parameterized statements
The adapter SHALL write document chunks in batches of at most `batch_size`, using parameter markers for every value and never building statements from data values. Each batch SHALL replace any existing rows with the same primary keys in one transaction, and one failing row SHALL NOT fail its siblings.

#### Scenario: Batch document indexing
- **WHEN** a table with chunked embeddings and document metadata is transformed
- **THEN** chunks are formatted into positional primary keys (`{sha3_512(file_id)}_chunk_{chunk_index}` generated via `generate_positional_pk`), a `FLOAT32` dense vector, and typed scalar columns, then written with parameterized statements in batches

#### Scenario: Re-ingestion replaces rows
- **WHEN** a chunk with an existing primary key is written again
- **THEN** the existing row is deleted and the new row is inserted in the same transaction, without a duplicate-key error

#### Scenario: Values never interpolated
- **WHEN** chunk text or metadata contains quotes, semicolons, or SQL keywords
- **THEN** the content is stored verbatim and does not alter the executed statement

#### Scenario: Non-primitive values serialized
- **WHEN** chunk metadata contains nested dictionaries, lists, dates, or booleans
- **THEN** they are stored as compact JSON text, ISO-8601 text, or `0`/`1` according to the column type, and `None` values are stored as `NULL` in nullable columns

#### Scenario: Batch failure isolates the failing row
- **WHEN** a batch fails
- **THEN** the batch is rolled back and its rows are retried individually, and only rows that still fail are recorded in `failed_items` as `{"index": {"_id": chunk_pk, "error": {"reason": ...}}}` with redacted reasons that contain no row values

#### Scenario: Error attribution on write failure
- **WHEN** chunks fail to write
- **THEN** failed chunks are mapped to their parent document IDs in the execution metadata and the failed documents count is updated

#### Scenario: Vector dimension mismatch at write time
- **WHEN** a chunk's embedding length differs from the table's vector dimension
- **THEN** that chunk is recorded in `failed_items` with a reason naming both dimensions, and its siblings are still written

### Requirement: Stale chunk cleanup and document deletion
The adapter SHALL support retrieving existing chunk IDs for the processed document identities, keyed by the identity that `VectorDBOperator` passes (the `id` value, or the document ID when `id` is absent or empty), and deleting stale chunks or explicitly deleted documents from the table.

#### Scenario: Stale chunk deletion
- **WHEN** a document with an existing file ID is re-indexed with new chunks
- **THEN** previously stored chunk IDs for that file ID that are absent from the new chunk set are deleted from the table

#### Scenario: Stale chunk lookup by key prefix
- **WHEN** `get_chunk_ids_for_documents` is called
- **THEN** chunk IDs are found with a parameterized prefix match on the primary key for `{sha3_512(file_id)}_chunk_`, with `\`, `_` and `%` in the pattern escaped (`\` first, then `_` and `%`), and returned as `dict[file_id, set[chunk_pk]]`
- **AND** file IDs with no stored chunks are omitted from the result

#### Scenario: Document without an id
- **WHEN** a document's `id` is null or empty, or the input has no `id` column, and the operator passes that document's document ID as its identity
- **THEN** its chunk keys and its stale chunk lookup use that document ID, so its stale chunks are found and deleted like those of any other document

#### Scenario: Lookup does not require an id column
- **WHEN** the `id` feature is not mapped to a stored column
- **THEN** stale chunk lookup still works, because it depends only on the primary key

#### Scenario: Chunk deletion in batches
- **WHEN** `delete_documents_by_ids` is called with more than 500 chunk IDs
- **THEN** deletions are issued in batches of at most 500 IDs and the returned tuple reports successful and failed counts

### Requirement: Db2 document queries and counts
The adapter SHALL implement document-name queries and document counts against the configured table.

#### Scenario: Query by document names
- **WHEN** `query_by_doc_names` is called with names and fields
- **THEN** the adapter selects the requested mapped columns where the column mapped from the `name` feature matches the names, using parameter markers and name groups, and returns the rows as dictionaries

#### Scenario: Query without a name mapping
- **WHEN** `query_by_doc_names` is called and no `name` feature is mapped
- **THEN** an empty result is returned and a warning is logged

#### Scenario: Document count
- **WHEN** `get_document_count` is called
- **THEN** the count equals the number of rows in the configured table, and `0` is returned for an empty table

### Requirement: Db2 flow enrichment and resource metadata
`Db2ResourceMetadata` SHALL provide read-only live table discovery and schema introspection for flow enrichment, using the same normalized result shape as the other adapters, and SHALL be routed by `VectorDBMetadataFetcher`.

#### Scenario: Live tables discovered during enrichment
- **WHEN** flow enrichment is requested for a Db2 node with valid connection configuration
- **THEN** the names of tables in the configured schema that contain a `VECTOR` column are returned in `available_resources`

#### Scenario: Selected table schema and normalized stored metadata
- **WHEN** an existing table is selected in `provider_config`
- **THEN** `selected_resource_schema` reports the vector dimension and column types
- **AND** `stored_resource_metadata` reports `vector_similarity` (the lower-cased metric of an existing vector index, or `null` when there is none), `dimension_size`, and `index_type` (`"vector"` when a vector index exists, otherwise `null`)
- **AND** `is_docpipe_supported_resource` reports `supported: True` with `collection_name` set to the table name when the table has exactly one `FLOAT32` `VECTOR` column, and `supported: False` with a reason otherwise

#### Scenario: Sparse features are not mappable
- **WHEN** `project_mappable_features` is called with upstream features that include a feature of type `vector_sparse`
- **THEN** the returned projection omits that feature, performs no I/O or credential resolution, and leaves the input `available_features` unmodified

#### Scenario: Unreachable Db2 during enrichment
- **WHEN** Db2 is unreachable or authentication fails during enrichment
- **THEN** an empty fallback metadata structure is returned without raising and without leaking the password

#### Scenario: Blank or unconfigured provider_config
- **WHEN** a Db2 node has an absent, empty-object, null, or blank-string `provider_config`, or one missing a required connection field
- **THEN** enrichment succeeds without opening a connection and omits live resource metadata, while mappable features remain projected and `input_features` retains the upstream feature set

### Requirement: Db2 integration tests are opt-in
The repository SHALL provide integration tests for the Db2 adapter under `tests/integration/db2/` that never run unless Db2 connection settings are supplied through environment variables, and that clean up everything they create.

#### Scenario: Skipped without configuration
- **WHEN** the `DOCPIPE_TEST_DB2_*` connection environment variables are not set
- **THEN** the Db2 integration tests are skipped with a reason naming the missing variables

#### Scenario: Isolated and cleaned up
- **WHEN** the integration tests run
- **THEN** each test creates tables with a unique random suffix in the schema named by `DOCPIPE_TEST_DB2_SCHEMA` and drops them in a `finally` block, so no other table or schema is modified
