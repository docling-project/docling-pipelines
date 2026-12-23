# backend/vectordb-chroma Specification

## Purpose
Defines how the `vectordb` operator writes to Chroma when `provider` is `chroma`: configuration, connection, collection lifecycle, record mapping, batching, stale-chunk cleanup, error handling and flow enrichment for a Chroma server and for Chroma Cloud.

## ADDED Requirements

### Requirement: Chroma provider registration
The operator SHALL accept `provider: "chroma"` and load the adapter on first use. Operator metadata, including the Chroma `provider_config` schema and its secret fields, SHALL be available when the Chroma client package is not installed.

#### Scenario: Metadata without the client package
- **WHEN** operator metadata is requested in an environment without the Chroma client package
- **THEN** `chroma` is listed as a provider and its field schema is returned, with `api_key` marked sensitive and `api_key` and `host` accepted as secret references

#### Scenario: Run without the client package
- **WHEN** a flow with `provider: "chroma"` runs in an environment without the Chroma client package
- **THEN** the operator fails to initialize with an error that names the missing dependency

### Requirement: Chroma connection settings
`provider_config` SHALL accept `connection_type` with the value `server` (default), `cloud`, or a mode defined by another Chroma capability, and SHALL reject any other value. A `server` connection SHALL use `host` (default `localhost`, a host name or IP address only), `port` (default 8000) and `secure` (default false, for HTTPS). A `cloud` connection SHALL always use HTTPS and require `api_key`.

#### Scenario: Unsupported connection type
- **WHEN** `connection_type` is a value that the installed release does not support
- **THEN** validation fails with an error that lists the supported values

#### Scenario: Host given as a URL
- **WHEN** `host` is `https://chroma.example.com`, `chroma:8000`, `user@chroma` or contains whitespace
- **THEN** validation fails with an error that asks for a host name

#### Scenario: Cloud without a key
- **WHEN** `connection_type` is `cloud` and `api_key` is absent
- **THEN** validation fails with an error that names `api_key`

### Requirement: Tenant and database
`tenant` and `database` SHALL be optional, hold only characters from `[a-zA-Z0-9._-]`, and not consist of dots only. When they are not set, `server` SHALL use Chroma's defaults, and `cloud` SHALL infer them from the key.

#### Scenario: Tenant with a path separator
- **WHEN** `tenant` is `../other`
- **THEN** validation fails with an error that names `tenant`

#### Scenario: Tenant in the environment
- **WHEN** `connection_type` is `cloud`, `tenant` is not set, and `CHROMA_TENANT` is set
- **THEN** the tenant is taken from the key

### Requirement: Token authentication
A `server` connection SHALL accept `auth_type` with the value `none` (default) or `token`. With `token`, `api_key` SHALL be required and sent in the header chosen by `auth_header`: `authorization` (default, as `Bearer <key>`) or `x-chroma-token`. With `none`, a configured `api_key` or `auth_header` SHALL NOT be sent, and validation SHALL add a warning that names each ignored setting.

#### Scenario: Token in the default header
- **WHEN** `auth_type` is `token` and `auth_header` is not set
- **THEN** requests carry `Authorization: Bearer <key>`

#### Scenario: Token in the Chroma header
- **WHEN** `auth_header` is `x-chroma-token`
- **THEN** requests carry `x-chroma-token: <key>` and no `Authorization` header

#### Scenario: Token without a key
- **WHEN** `auth_type` is `token` and `api_key` is absent
- **THEN** validation fails with an error that names `api_key`

#### Scenario: Key without token authentication
- **WHEN** `connection_type` is `server`, `api_key` is set and `auth_type` is `none`
- **THEN** validation adds a warning that `api_key` is ignored, and requests carry no credentials

### Requirement: Chroma collection settings
`collection_name` SHALL be required and hold 3 to 512 characters from `[a-zA-Z0-9._-]`, starting and ending with a letter or digit, without `..`, and not be an IP address. Chroma Cloud names SHALL hold at most 128 characters. `distance_metric` SHALL be `cosine` (default), `l2` or `ip`. `index_parameters` SHALL accept positive integers for `ef_construction`, `max_neighbors`, `ef_search`, `batch_size` and `sync_threshold`.

#### Scenario: Invalid collection name
- **WHEN** `collection_name` is `ab`, `my..docs` or `10.0.0.1`
- **THEN** validation fails with an error that states the naming rule

#### Scenario: Collection name too long for Chroma Cloud
- **WHEN** `connection_type` is `cloud` and `collection_name` holds 129 characters
- **THEN** validation fails with an error that states the limit

#### Scenario: Unknown index parameter
- **WHEN** `index_parameters` contains a key that is not in the list above
- **THEN** validation fails with an error that names the key

#### Scenario: Index parameters on Chroma Cloud
- **WHEN** `connection_type` is `cloud` and `index_parameters` is not empty
- **THEN** validation adds a warning that Chroma Cloud ignores them, and they are not sent

### Requirement: Chroma write settings
`batch_size` SHALL be between 1 and 1000 (default 500), and `timeout` SHALL be between 1 and 300 seconds (default 60).

#### Scenario: Batch size out of range
- **WHEN** `batch_size` is 0 or 1001
- **THEN** validation fails with an error that names `batch_size`

#### Scenario: Timeout out of range
- **WHEN** `timeout` is 0 or 301
- **THEN** validation fails with an error that names `timeout`

### Requirement: Configuration error reporting
Invalid configuration SHALL be reported with status 400 before any connection is opened, and flow validation SHALL report all field problems together. Error messages SHALL name the field and MUST NOT contain its value. References in `provider_config` SHALL be checked by their resolved value.

#### Scenario: Several invalid fields
- **WHEN** `port` is 0 and `batch_size` is 1001
- **THEN** validation reports both fields

#### Scenario: Unset reference
- **WHEN** a field refers to an environment variable that is not set
- **THEN** validation fails with an error that names the field and not the variable

### Requirement: Configuration isolation
Connection and authentication settings SHALL come only from `provider_config`; neither a `.env` file nor the Chroma client's own environment variables may change them. TLS certificates SHALL always be verified.

#### Scenario: Unrelated .env file
- **WHEN** the working directory has a `.env` file that names another Chroma host
- **THEN** the adapter connects to the host in `provider_config`

#### Scenario: Chroma client environment variables
- **WHEN** `CHROMA_CLIENT_AUTH_PROVIDER` and `CHROMA_CLIENT_AUTH_CREDENTIALS` are set and `auth_type` is `none`
- **THEN** no request carries those credentials

#### Scenario: Environment variables that weaken the connection
- **WHEN** `CHROMA_SERVER_SSL_VERIFY` is `false`, or `CHROMA_SERVER_HEADERS` holds an `Authorization` header
- **THEN** certificates are still verified, and the header is not sent

### Requirement: Credential protection
The adapter SHALL refuse to send credentials over an unencrypted connection, except to a loopback host. `api_key` and `host` SHALL accept environment and secret-store references, and a literal `host` next to a secret-store reference SHALL be subject to `secrets.vault.allowed_destinations`. The key MUST NOT appear in logs, errors, error causes, metadata, lineage or enrichment results. Errors SHALL mask a host that comes from a secret store.

#### Scenario: Token over plain HTTP to a remote host
- **WHEN** `auth_type` is `token`, `secure` is false and `host` is not a loopback address
- **THEN** validation fails and no connection is opened

#### Scenario: Token over plain HTTP to localhost
- **WHEN** `auth_type` is `token`, `secure` is false and `host` is `localhost`, `127.0.0.1` or `::1`
- **THEN** the configuration is accepted

#### Scenario: Server error echoes the key
- **WHEN** the server returns an error whose text contains the key
- **THEN** the resulting error and log messages show a mask in its place

#### Scenario: Secret placeholder during flow validation
- **WHEN** a flow is validated and `api_key` is a placeholder for a secret-store reference
- **THEN** field, mapping and unsupported-input errors are still reported, and no connection is opened

#### Scenario: Secret sent to a host that is not allowed
- **WHEN** `api_key` is a secret-store reference and the literal `host` does not match `allowed_destinations`
- **THEN** the run is refused and the key is not sent

### Requirement: Bounded connection and requests
Every request SHALL be bounded by `timeout`, including the ones the client sends while it connects, and connecting SHALL fail within about twice `timeout`. A failed connection MUST NOT leave threads or open connections behind. An unreachable or unresponsive server SHALL produce an error with status 503 that names the host and port. Product telemetry SHALL be turned off.

#### Scenario: Server accepts the connection but does not answer
- **WHEN** the server does not respond while the client connects
- **THEN** the operator fails with status 503 after about `timeout` seconds

#### Scenario: Server stalls halfway through connecting
- **WHEN** the server answers the first request of a connection and then stops answering
- **THEN** the operator fails with status 503, and no thread or open connection remains

#### Scenario: Server refuses the connection
- **WHEN** nothing listens at the configured host and port
- **THEN** the operator fails with status 503 and a message that names the host and port

#### Scenario: Server stalls during a write
- **WHEN** the server stops answering after the client has connected
- **THEN** each attempt ends after about `timeout` seconds, and the write stops after the last one

### Requirement: Shared connection pool
Adapters in one process SHALL share a Chroma client when their host, port, TLS, tenant, database, authentication, credentials and timeout are equal, and MUST NOT share one otherwise. Simultaneous first uses of the same settings SHALL create one client.

#### Scenario: Concurrent micro-batches
- **WHEN** 10 micro-batches with equal settings connect at the same time
- **THEN** one client is created and all 10 use it

#### Scenario: Different credentials
- **WHEN** two flows use the same server with different keys
- **THEN** they use different clients, and no request of one carries the key of the other

### Requirement: Shared client lifetime
Closing an adapter MUST NOT interrupt others that share its client. A client that no adapter uses SHALL be closed after about 60 seconds, and every client SHALL be closed when the process exits normally. Closing a client SHALL close its network connections. A failed connection SHALL be reported to every adapter that waits for it and MUST NOT be kept. A child process MUST NOT use its parent's clients.

#### Scenario: One adapter closes first
- **WHEN** one of two adapters that share a client closes
- **THEN** the other can still write

#### Scenario: Reuse before the idle limit
- **WHEN** a new adapter with equal settings connects 10 seconds after the last one closed
- **THEN** it uses the existing client

#### Scenario: Idle client
- **WHEN** no adapter has used a client for more than about 60 seconds
- **THEN** its connections are closed

#### Scenario: Failed connection
- **WHEN** connecting fails and a later micro-batch connects with the same settings
- **THEN** the later micro-batch makes a new attempt

#### Scenario: Rejected credentials
- **WHEN** a request on a shared client fails with 401 or 403
- **THEN** later adapters do not receive that client

#### Scenario: Rejected by a proxy
- **WHEN** a proxy in front of Chroma answers 401 with a body that is not JSON
- **THEN** later adapters do not receive that client

#### Scenario: Adapter arrives at the idle limit
- **WHEN** an adapter connects at the moment the idle limit expires
- **THEN** it gets a client that stays open while it uses it

#### Scenario: Forked process
- **WHEN** a process with open clients forks and the child uses Chroma
- **THEN** the child creates its own client, and the parent's clients keep working

### Requirement: Limit on concurrent requests
One process SHALL have at most `DOCPIPE_CHROMA_MAX_CONNECTIONS` (default 10) requests in progress for one server and credential, counting reads, writes and deletes of all flows together. Waiting for a free slot SHALL NOT count towards `timeout` or as a failed attempt, and a slot MUST NOT be held while waiting to retry. A value that is not an integer from 1 to 100 SHALL fail with status 400 and a message that names the variable.

#### Scenario: Two flows on one server
- **WHEN** two flows with the same server and key run 10 micro-batches each
- **THEN** the server never sees more than 10 requests in progress from the process

#### Scenario: Waiting longer than the timeout
- **WHEN** a request waits for a slot longer than `timeout` and then succeeds
- **THEN** the write succeeds and no retry is made

#### Scenario: Waiting to retry
- **WHEN** the limit is 1 and one request waits before its next attempt
- **THEN** another request can run in the meantime

#### Scenario: One stalled request
- **WHEN** one of several requests on a shared client stalls
- **THEN** the others complete, and each attempt of the stalled one ends after about `timeout` seconds

#### Scenario: Invalid limit
- **WHEN** `DOCPIPE_CHROMA_MAX_CONNECTIONS` is `0`, `101` or `many`
- **THEN** connecting fails with status 400 and a message that names the variable

### Requirement: Collection lifecycle
The adapter SHALL create a missing collection with the configured distance metric and index parameters and without a Chroma embedding function. Creation SHALL be safe when several micro-batches create the same collection at once. An existing collection SHALL be accepted only when the server reports its distance metric, the metric matches and its vector dimension, when known, equals the dimension of the run.

#### Scenario: Concurrent creation
- **WHEN** several micro-batches find that the collection is missing and create it at the same time
- **THEN** all of them continue with the same collection

#### Scenario: Different distance metric
- **WHEN** the collection exists with metric `l2` and the flow sets `cosine`
- **THEN** the run fails with an error that names both metrics, and nothing is written

#### Scenario: Unknown distance metric
- **WHEN** the collection exists and the server does not report its metric
- **THEN** the run fails with an error that says so, and nothing is written

#### Scenario: Different dimension
- **WHEN** the collection holds 384-dimension vectors and the run produces 768
- **THEN** the run fails with an error that names both dimensions, and nothing is written

#### Scenario: Empty existing collection
- **WHEN** the collection exists and holds no records, so its dimension is unknown
- **THEN** it is accepted when the distance metric matches

### Requirement: Stored embedding functions are never run
The adapter MUST NOT build or run an embedding function that is stored with a collection. It SHALL reject a collection whose stored settings name an embedding function, with status 400 and before any write. It SHALL detect this from the raw settings, without building the function.

#### Scenario: Collection with a stored embedding function
- **WHEN** the collection was created by another tool with an embedding function
- **THEN** the run fails with an error that names the function, nothing is written, and no function is built

#### Scenario: Collection created without an embedding function
- **WHEN** the collection was created without an embedding function
- **THEN** it is accepted

#### Scenario: Enrichment
- **WHEN** enrichment reads a collection with a stored embedding function
- **THEN** `is_docpipe_supported_resource` is false with a reason, and no function is built

### Requirement: Record identity
Each chunk SHALL become one Chroma record with the ID `{sha256(document identity)}_chunk_{index}`, and a row without chunks SHALL use its document ID. A generated chunk ID MUST NOT exceed 128 bytes. Every record SHALL carry the metadata key `docpipe_file_key` with the value `sha256(document identity)`.

#### Scenario: Chunk ID fits Chroma Cloud
- **WHEN** an ID is generated for chunk 99999 of any document
- **THEN** it is at most 128 bytes long

#### Scenario: Primary feature mapped to pk
- **WHEN** the primary feature is mapped to `pk`
- **THEN** the record ID serves as the key and no `pk` metadata is written

### Requirement: Chunk text storage
The adapter SHALL store the chunk text as the Chroma document whether or not `content` is mapped, unless `content` is marked `available_for_vector_db: false`. The text MUST NOT be repeated in the metadata. A record without text to store SHALL be written with an empty document, so that text from an earlier run is cleared.

#### Scenario: Content is not mapped
- **WHEN** the feature mappings do not include `content`
- **THEN** each record still carries its chunk text as the Chroma document

#### Scenario: Content is excluded
- **WHEN** `content` is marked `available_for_vector_db: false`
- **THEN** no record carries the chunk text

#### Scenario: Content is excluded after an earlier run stored it
- **WHEN** a record was stored with text and is written again with `content` excluded
- **THEN** the stored document is empty

### Requirement: Metadata mapping
Every other mapped feature SHALL be stored under its mapped column name. A mapped feature with a missing value, NaN, infinity or an empty list SHALL be sent as null, so that a re-ingest clears the previous value.

#### Scenario: Value removed on re-ingest
- **WHEN** a mapped feature had a value in the previous run and has none now
- **THEN** the stored record no longer has a value for its metadata key

#### Scenario: Invalid mapped column names
- **WHEN** a mapped column starts with `#` or `$`, is `chroma:document` or `docpipe_file_key`, or is used by two features
- **THEN** validation reports an error that names the column

#### Scenario: Non-primary feature mapped to pk
- **WHEN** a run starts with a feature mapped to `pk` that is not the primary feature
- **THEN** it fails with an error that names the feature, and nothing is written or deleted

#### Scenario: Mapping to pk during flow validation
- **WHEN** a flow is validated, so that the primary feature is not known, and one feature is mapped to `pk`
- **THEN** the mapping is accepted

#### Scenario: Chroma Cloud metadata limits
- **WHEN** `connection_type` is `cloud` and a mapped column name is longer than 36 bytes, or more than 31 columns are mapped
- **THEN** validation adds a warning that names the limit

### Requirement: Metadata value types
Strings, booleans, finite numbers, and non-empty lists that hold one of these types SHALL be stored unchanged. Dictionaries and all other lists SHALL be stored as JSON text. Integers outside the signed 64-bit range SHALL be stored as text.

#### Scenario: Nested metadata value
- **WHEN** a mapped feature holds a dictionary or a list of dictionaries
- **THEN** it is stored as JSON text and the write succeeds

#### Scenario: List with NaN
- **WHEN** a mapped feature holds `[1.0, NaN]`
- **THEN** it is stored as the JSON text `[1.0, null]` and the write succeeds

#### Scenario: Very large integer
- **WHEN** a mapped feature holds `2^70`
- **THEN** it is stored as text and the write succeeds

### Requirement: Unsupported inputs
The adapter SHALL reject binary vector features, `add_sparse_vector: true`, and more than one dense vector column with status 400. Validation SHALL report these, and a run that skips validation SHALL fail before anything is written or deleted. An `allowed_users` mapping and `schema_template_path` SHALL be ignored with a warning.

#### Scenario: Binary vectors
- **WHEN** an upstream operator emits a `vector_binary` feature
- **THEN** validation fails with an error that names the feature

#### Scenario: Sparse mode
- **WHEN** `add_sparse_vector` is true
- **THEN** validation fails with an error that says Chroma supports dense vectors only

#### Scenario: Access control mapping
- **WHEN** `allowed_users` is mapped
- **THEN** a warning says that Chroma does not enforce access control, and the mapping is dropped

### Requirement: Bounded batches
The adapter SHALL write in batches limited by the smallest of `batch_size`, the maximum the server reports, and 300 records for `cloud`. A batch SHALL also stay within an estimated 8 MB, except when a single record is larger. Records SHALL be prepared one batch at a time.

#### Scenario: Server limit below the configured size
- **WHEN** `batch_size` is 1000 and the server reports a maximum of 166
- **THEN** no request holds more than 166 records

#### Scenario: Server reports no limit
- **WHEN** the server does not report a maximum
- **THEN** `batch_size` applies, and 300 records for `cloud`

#### Scenario: Large records
- **WHEN** the next record would take the batch over 8 MB
- **THEN** the current batch is sent first

#### Scenario: Duplicate IDs
- **WHEN** two chunks in one write have the same ID
- **THEN** the last one is written, and both count as indexed

### Requirement: Record checks before sending
A record whose vector is missing, contains a non-finite value or has the wrong dimension SHALL be reported as failed without being sent.

#### Scenario: Non-finite vector
- **WHEN** one of three chunks has a vector that contains NaN
- **THEN** two records are written, and the third is reported as failed with a reason

#### Scenario: Wrong dimension
- **WHEN** a chunk has a vector of a different length from the collection's
- **THEN** it is reported as failed with both dimensions, and the other chunks are written

### Requirement: Isolation of rejected records
A rejected record MUST NOT fail its neighbours. When the server or client rejects the content of a batch, the adapter SHALL split the batch in half and send each half, until the rejected records are isolated. If 100 records in a row are rejected with none accepted, the adapter SHALL stop sending and report the remaining records as failed.

#### Scenario: One rejected record
- **WHEN** a batch of 200 holds one record that the server rejects
- **THEN** 199 records are written and one is reported as failed with the server's reason

#### Scenario: Every record is rejected
- **WHEN** the server rejects every record of a 5,000-chunk write
- **THEN** all are reported as failed and most of them are never sent

### Requirement: Retry of temporary failures
A connection failure, timeout, rate limit, or HTTP 502, 503 or 504 SHALL be attempted up to 3 times in total, with increasing delays of at most 2.25 seconds in total, without splitting the batch. A request to a server that does not answer SHALL therefore fail after about three times `timeout`, not counting time spent waiting for a free slot.

#### Scenario: Temporary failure
- **WHEN** a write fails with a rate-limit error and the next attempt succeeds
- **THEN** all records are written and none is reported as failed

### Requirement: Stop on persistent failures
When retries are used up, or the server reports an authentication, authorization or missing-collection error, the adapter SHALL stop sending and report every remaining record as failed.

#### Scenario: Server goes away during a run
- **WHEN** the server stops responding after the first of ten batches
- **THEN** the first batch counts as indexed, and every remaining record is reported as failed without further batches being sent

#### Scenario: Collection deleted during a run
- **WHEN** a write fails because the collection no longer exists
- **THEN** no further batch is sent, and every remaining record is reported as failed

#### Scenario: Key revoked during a run
- **WHEN** a write fails with 401 or 403
- **THEN** it is not retried, and every remaining record is reported as failed

### Requirement: Stale chunk lookup and deletion
The adapter SHALL find the stored chunks of many documents with grouped requests on `docpipe_file_key`, and page through the results. The number of requests SHALL NOT grow with the number of documents when their chunks fit in one page. Results SHALL be grouped by document identity and SHALL include rows stored without chunks.

#### Scenario: Many documents in one lookup
- **WHEN** the lookup runs for 100 documents whose chunks fit in one page
- **THEN** one request is made

#### Scenario: More chunks than one page
- **WHEN** the documents have 2,500 stored chunks on a server
- **THEN** all 2,500 are returned, each once

#### Scenario: Row stored without chunks
- **WHEN** a document was stored as one record under its document ID
- **THEN** that ID is returned for the document

#### Scenario: Missing collection
- **WHEN** the collection does not exist
- **THEN** the lookup returns an empty result and does not raise

#### Scenario: Records from another tool
- **WHEN** the collection holds records without `docpipe_file_key`
- **THEN** cleanup does not return or delete them

#### Scenario: Document becomes shorter
- **WHEN** a document that had 10 chunks is re-ingested with 6
- **THEN** the 4 surplus records are deleted

#### Scenario: Lookup fails
- **WHEN** the lookup fails for a reason other than a missing collection
- **THEN** the adapter raises an error and does not report the documents as having no chunks

### Requirement: Deletion failures are raised
When some records cannot be deleted, the adapter SHALL attempt the remaining groups unless the failure is persistent, and SHALL then raise an error that states how many records were not deleted. It MUST NOT use the count that Chroma returns as proof of deletion.

#### Scenario: Soft-deleted document
- **WHEN** deleting the chunks of a soft-deleted document fails
- **THEN** the operator unmarks the soft-deleted records and the node fails

#### Scenario: Stale chunks
- **WHEN** 4 stale chunks of a re-ingested document cannot be deleted
- **THEN** a warning states that 4 were not deleted, and the new chunks are still written

#### Scenario: Persistent failure while deleting
- **WHEN** the first of several groups fails with 403
- **THEN** no further group is sent, and the error counts the records of all remaining groups

### Requirement: Query by document name
A query by document name SHALL return the records whose stored `name` value matches, using the column that `name` is mapped to, or `document_name` when it is not mapped.

#### Scenario: Custom column for name
- **WHEN** `name` is mapped to `title` and records are queried for `report.pdf`
- **THEN** the records whose `title` is `report.pdf` are returned

### Requirement: Chroma flow enrichment
Enrichment SHALL return the available collections, the schema of the selected collection, feature mappings, whether the collection can be used, and `stored_resource_metadata` with `vector_similarity`, `dimension_size` and `index_type: null`. It SHALL never raise. Projected features SHALL exclude `vector_sparse` and `vector_binary` features and `allowed_users`.

#### Scenario: Existing collection selected
- **WHEN** `collection_name` names an existing collection
- **THEN** its metric and dimension are returned in `stored_resource_metadata`

#### Scenario: Metric mismatch
- **WHEN** the collection's metric differs from `distance_metric`, or the server does not report it
- **THEN** `is_docpipe_supported_resource` is false with a reason

#### Scenario: Unreachable server
- **WHEN** the server cannot be reached
- **THEN** empty metadata is returned with a redacted reason, and flow enrichment succeeds

#### Scenario: Blank configuration
- **WHEN** `provider_config` is absent, null, empty or has no `collection_name` and no connection field
- **THEN** no connection is opened and empty metadata is returned

### Requirement: Chroma lineage naming
Lineage SHALL name a Chroma dataset `chroma://{host}:{port}` with the name `{tenant}.{database}.{collection}`, using `api.trychroma.com:443` for `cloud`, and default tenant and database names when unset. `host` and `port` SHALL be ignored for `cloud`. Credentials MUST NOT appear in it.

#### Scenario: Server dataset
- **WHEN** a flow writes to collection `docs` on `chroma.example.com:8000` without a tenant or database
- **THEN** the dataset namespace is `chroma://chroma.example.com:8000` and the name is `default_tenant.default_database.docs`

#### Scenario: Cloud dataset
- **WHEN** a flow writes to collection `docs` with `connection_type: "cloud"`, tenant `acme` and database `prod`
- **THEN** the dataset namespace is `chroma://api.trychroma.com:443`, the name is `acme.prod.docs`, and neither contains the key
