# Design: Db2 Vector Database Adapter

## Architecture Overview

The Db2 adapter integrates into `VectorDBOperator` via the hexagonal `VectorStorePort` interface, following the structure established by `OpenSearchAdapter`, `MilvusAdapter`, and `WeaviateAdapter`.

```mermaid
graph TD
    DAG[Flow Executor] --> Op[VectorDBOperator]
    Op --> Factory[VectorStoreFactory]
    Factory -. Lazy Load .-> Adapter[Db2Adapter]
    Adapter --> IndexMgr[Db2IndexManager]
    Adapter --> BatchProc[Db2BatchProcessor]
    Adapter --> Client[Db2Client]
    Client --> Driver[ibm_db driver]
    Driver --> Db2[(Db2 12.1.x)]
```

## Key Decisions & Implementation Details

### D1: Module Structure and Lazy Import Isolation
The adapter package `src/docpipe/core/operators/vectordb/adapters/outbound/db2/` is decomposed into:
1. `__init__.py`: Clean package initializer.
2. `config.py`: `Db2Config` Pydantic model for configuration validation and secret declarations. **Crucial:** `config.py` MUST NOT import `ibm_db` at module level, so `VectorDBOperator` can introspect metadata schemas and secret fields without the optional `db2` extra.
3. `constants.py`: Minimum server versions, distance metrics, identifier pattern and length, the coordinate type, default batch size and timeouts, SQL error codes that mean "vector index unavailable".
4. `client.py`: `Db2Client` managing the `ibm_db` connection (imported lazily inside the class), TLS settings, transactions, secret redaction, and closure.
5. `index_manager.py`: `Db2IndexManager` for server version detection, table existence, table creation, vector index creation, and schema validation.
6. `batch_processor.py`: `Db2BatchProcessor` for document preparation, parameterized writes, stale chunk lookup, deletes, counts, and name queries.
7. `resource_metadata.py`: `Db2ResourceMetadata` for read-only flow enrichment.
8. `adapter.py`: `Db2Adapter` implementing `VectorStorePort`, registered with `@register_vector_store`.

### D2: Configuration Schema (`Db2Config`)
These field names are the contract the UI team builds against. They are proposals until the issue discussion confirms them (see Open Questions).

```python
class Db2Config(BaseModel):
    SECRET_FIELDS: ClassVar[tuple[str, ...]] = ("password",)
    model_config = ConfigDict(extra="ignore")

    host: str = Field(description="Db2 server host name or IP address.")
    port: int = Field(default=50000, ge=1, le=65535, description="Db2 server port.")
    database: str = Field(description="Database name.")
    username: str = Field(description="Db2 user name.")
    password: str = Field(
        json_schema_extra={"sensitive": True},
        description="Db2 password.",
    )
    table_name: str = Field(description="Table that stores the chunks.")
    schema_name: str | None = Field(
        default=None,
        description="Schema that holds the table. Defaults to the connected user's current schema.",
    )
    ssl: bool = Field(default=True, description="Encrypt the connection with TLS.")
    ssl_certificate_path: str | None = Field(
        default=None,
        description="Path to the server's CA certificate (.arm/.pem) when it is not in the system trust store.",
    )
    distance_metric: Literal["COSINE", "EUCLIDEAN", "EUCLIDEAN_SQUARED"] = Field(
        default="COSINE",
        description="Distance metric of the vector index.",
    )
    create_vector_index: bool = Field(
        default=True,
        description="Build an approximate-search vector index on tables this run creates (Db2 12.1.5+ on Linux x86_64; not built when the run is micro-batched).",
    )
    batch_size: int = Field(default=100, ge=1, le=1000, description="Maximum number of chunks written per batch.")
    connect_timeout: int = Field(default=30, ge=1, description="Connection timeout in seconds.")
```

**Field-level and cross-field validation** (Pydantic `field_validator` / `model_validator(mode="after")`; errors name the offending field and never include secret values):
- `table_name`, `schema_name`, and every mapped column name MUST match the ordinary-identifier pattern `^[A-Za-z][A-Za-z0-9_]{0,127}$`. SQL identifiers cannot be bound as parameters, so this allow-list is what keeps identifiers out of the injection surface. Names are upper-cased and emitted double-quoted, which matches how Db2 folds unquoted names and keeps reserved words safe.
- `host` and `database` MUST match a conservative character allow-list (letters, digits, `.`, `-`, `_`, and `:` for IPv6 in `host`), because they are placed in the connection string. `username` and `password` are passed to the driver as separate arguments and never concatenated into the connection string, so passwords may contain `;` and `=`.
- `ssl=false` is accepted only when `host` is a loopback address (`localhost`, `127.0.0.1`, `::1`); any other host with TLS disabled is rejected so credentials never cross a network unencrypted.
- `ssl_certificate_path`, when set, MUST point to an existing readable file whatever `ssl` is; with `ssl=false` the path is validated but not used for the connection.

### D3: Secret Handling & Flow Validation Deferral
- **Sensitive marking**: `password` is declared in `SECRET_FIELDS` and marked `json_schema_extra={"sensitive": True}`.
- **Reference resolution**: `username` and `password` support `$VAR` and `${VAR}` syntax resolved via `resolve_env_var`. No other field accepts a reference: `host`, `database`, `table_name`, and `schema_name` are checked against the D2 allow-lists as written, so a value such as `${DB2_HOST}` is rejected as an invalid value for that field.
- **Validation placeholder deferral**: When `validating_flow=True` and the password equals `DocpipeConstants.VAULT_PLACEHOLDER` (`__vault_placeholder__`) or `DocpipeConstants.VALIDATION_SECRET_SENTINEL`, the adapter defers the connection and skips network calls during offline flow validation.
- **Redaction**: All logging and raised errors pass through `redact_secrets(*, text, secrets)`, defined in `db2/client.py` with the same signature and semantics as the existing adapter-local helpers. Db2 driver errors can echo the connection string, so redaction also masks the user name's paired password.
- **Error mapping**: invalid configuration raises `DocpipeException(status_code=400, error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID)`; an unreachable server raises `status_code=503, error_code=ErrorCode.OPERATOR_EXECUTION_FAILED`; authentication and privilege failures raise 400 with a generic message. Raw driver text reaches clients only after redaction.

### D4: Server Version Policy and Table Lifecycle
Db2 introduced the `VECTOR` type and exact `VECTOR_DISTANCE` search in 12.1.2 and vector indexes in 12.1.5. Vector indexes are available on Linux on AMD64 only, and not in DPF or pureScale environments.

- **Detection**: `Db2IndexManager` reads `SYSIBMADM.ENV_INST_INFO.SERVICE_LEVEL` (for example `DB2 v12.1.5.0`) once per connection and parses `major.minor.mod`. An unparseable value is logged and treated as unknown; the adapter then relies on the SQL errors below instead of failing.
- **Before 12.1.2**: `create_index` raises a 400 `DocpipeException` stating the detected version and the minimum required version, before any DDL runs.
- **12.1.2 and later**: the table is created with a `VECTOR(<dimension>, FLOAT32)` column. Exact search works without an index.
- **Vector index** (12.1.5 and later, `create_vector_index=true`, run not micro-batched): the adapter builds the index in `refresh_index()` after the run's writes, not at table creation. A vector index is a graph built over the rows present at build time; rows inserted later go to an insert journal that gradually slows queries. Building it over loaded data gives a better graph than building it over an empty table. The statement is `CREATE VECTOR INDEX <name> ON <table> (<vector_column>) WITH DISTANCE <metric>` with default build settings. The index name is derived from the table name and kept within the identifier limit.
- **Only tables created by this run get an index.** The adapter never adds an index to, or alters, a table that already existed, so it never takes the table-wide lock (index creation is offline and holds a Z-lock) on data it did not create.
- **No index build under micro-batching.** `CREATE VECTOR INDEX` is offline and holds a table-wide Z-lock. `refresh_index()` runs after each micro-batch, while the same run's other micro-batches (up to `max_concurrent_batches`, default 10) may still be writing to the table. Those writers would wait on the lock until LOCKTIMEOUT (SQL0911N), and their batch and per-row retries would fail while the run reports success. `refresh_index()` therefore builds no index when the run is micro-batched, which the adapter learns from a run-level indicator that `VectorDBOperator` derives from the presence of `DocpipeConstants.BATCH_ID` in the operator config (set only for micro-batched runs) and passes to the adapter with the other operator-level settings such as `add_sparse_vector`. It logs one info message that says why. Without micro-batching, one operator call writes all rows before `refresh_index()` runs, so the index is built once over all the data. The table stays searchable with exact search. To get an index for a load that would be micro-batched, a user sets `global_config.enable_micro_batching` to `false`, or creates the index after the run. Building once after every micro-batch has finished would need a run-completion hook in the operator port and the orchestrators, which this change does not add.
- **Graceful degradation**: any failure to create the index (server older than 12.1.5, unsupported platform, DPF or pureScale, row size or page-size limits, an all-zero vector under `COSINE`, insufficient privilege) is logged as a warning and never fails the run. Data written without an index remains searchable with exact search.
- **Vector column nullability**: the vector column is declared `NOT NULL`, because the optimizer only chooses a vector index on a non-nullable column.
- **Known limitation**: vector index key size must fit a quarter of the table space page size, which bounds `FLOAT32` dimensions to 256 (4K pages), 512 (8K), 1024 (16K), or 2048 (32K). A 768-dimension embedding therefore needs a 16K or 32K page-size table space for the index; otherwise the index is skipped with a warning. The documentation task lists these limits.
- **Existing tables**: when the table already exists, `validate_existing_schema` checks that it has exactly one `VECTOR` column of the mapped vector name, that its dimension equals the runtime dimension, and that its coordinate type is `FLOAT32`; a mismatch raises a 400 `DocpipeException` before writing. If a vector index exists and its metric can be determined, a metric different from `distance_metric` is reported as a warning only, because the metric affects query-time index selection, not what is stored.
- **Concurrent creation**: micro-batching is on by default and up to `max_concurrent_batches` (default 10) batches run at once, so on a first run several batches can find the table missing and issue `CREATE TABLE` together. The losers get SQL0601N (SQLSTATE 42710). `Db2IndexManager` treats that error as "the table exists" and runs `validate_existing_schema` on the table the winner created, instead of raising. Any other error from `CREATE TABLE` is mapped as in D3.
- **Verification items for implementation**: the catalog columns that expose a `VECTOR` column's dimension and coordinate type and a vector index's metric are confirmed against the 12.1.5 test instance when `index_manager.py` is written; the spec fixes the behavior, not the catalog queries. Where the catalog does not expose a value, the adapter describes a zero-row result set (`SELECT <column> FROM <table> WHERE 1 = 0`) through the driver instead.

### D5: Table Layout and Type Mapping
One table per resource, one row per chunk. The table holds:
- `PK VARCHAR(256) NOT NULL PRIMARY KEY`: the positional chunk key from `generate_positional_pk`. The key column name is `OperatorConstants.VectorDB.DEFAULT_PRIMARY_KEY_FIELD` (`pk`).
- One `VECTOR(<dimension>, FLOAT32) NOT NULL` column for the mapped dense embedding feature.
- One column per other mapped scalar feature, with the type chosen from the feature's `type` in `available_features`:

| Feature type | Db2 column type |
|---|---|
| `text`, `string` | `CLOB(1M)` (the chunk content is typically long) |
| `keyword` | `VARCHAR(512)` |
| `integer`, `short`, `byte`, `int8`, `int16`, `int32` | `INTEGER` |
| `long`, `int64` | `BIGINT` (values above 2147483647, such as epoch milliseconds, file sizes, or large IDs, do not fit `INTEGER` and fail with SQL0413N) |
| `float`, `double`, `number` | `DOUBLE` |
| `boolean`, `bool` | `SMALLINT` (0 or 1) |
| `date`, `datetime` | `VARCHAR(64)` holding an ISO-8601 string |
| `object`, `nested`, `json`, lists | `CLOB(1M)` holding compact JSON |
| other or unknown | `CLOB(1M)` |

**Filter columns are never LOBs.** Db2 does not allow a LOB column in an `IN` or `=` predicate (SQLSTATE 42907), and the `name` feature arrives from ingest as a `string` that the table above would map to `CLOB(1M)`. The columns mapped from the `name`, `id`, and `doc_id_hash` features are therefore created as `VARCHAR(512)` whatever the feature's `type` is, like `keyword`. Today only the `name` column is used in a predicate (`query_by_doc_names`); stale lookup and deletion filter on the `PK` column. A value longer than 512 bytes fails only its own chunk, as described in D6.

Rows exceeding the table space record length are accepted through extended row size support. A mapped column name equal to `PK` (case-insensitive) or duplicated after upper-casing is reported by `validate_configuration`. Features with `available_for_vector_db=false`, `vector_sparse` features, and `bytes` values are not stored.

### D6: Batch Processing, Writes, and Failure Isolation
`Db2BatchProcessor.prepare_document()`:
1. Walks `feature_mappings` as the Weaviate processor does, skipping unmapped, `None`, bytes, and unavailable features.
2. Generates the positional primary key with `generate_positional_pk(file_id=file_id, chunk_index=chunk_index)`, yielding `{sha3_512(file_id)}_chunk_{chunk_index}`.
3. Serializes the dense vector as the text form Db2 accepts and binds it as a parameter inside `VECTOR(<param>, <dimension>, FLOAT32)`. The exact parameter-marker form is confirmed on the 12.1.5 test instance during implementation (verification item); only parameter markers are used for values, never string interpolation.

Writes run in batches of at most `batch_size` chunks with autocommit off. Each batch deletes any existing rows with the batch's primary keys and then inserts the new rows in one transaction, so re-ingesting a document replaces its chunks without duplicate-key errors. If the batch fails, it is rolled back and its rows are retried individually so one bad row (for example a non-finite float or an over-long keyword) fails only that chunk. Failed chunks are reported in the standard shape `{"index": {"_id": chunk_pk, "error": {"reason": <redacted_reason>}}}` so the operator can attribute them to parent documents. Reasons name the column or SQLSTATE, never the row values.

### D7: Stale Chunks, Deletion, Queries, and Counts
- **Stale lookup** `get_chunk_ids_for_documents(file_ids)` is keyed by the document identity that `VectorDBOperator` passes as `file_ids`: the `id` value when it is present and non-empty, and the document ID (`doc_id_hash` by default) otherwise, which is the same value that generates the chunk keys. Because chunk keys begin with `sha3_512(file_id)`, the adapter finds a file's chunks with a parameterized prefix match on the primary key, `PK LIKE ? ESCAPE '\'` with `\`, `_` and `%` escaped in the pattern (`\` first, then `_` and `%`, so the escape character itself is literal), in groups of file IDs. This needs no `id` column to be mapped. The result is `dict[file_id, set[chunk_pk]]`; file IDs with no chunks are omitted.
- **Deletion** `delete_documents_by_ids(chunk_pks)` deletes by primary key in batches of 500 and returns `(success_count, failed_count)`.
- **Count** `get_document_count()` returns the number of rows in the table (one row per chunk), as `COUNT_BIG(*)`.
- **Name query** `query_by_doc_names(doc_names, fields)` selects the requested mapped columns where the column mapped from the `name` feature is in the given names, using parameter markers, in groups. When no `name` feature is mapped it returns an empty list and logs a warning.
- **Visibility**: writes are committed per batch and are immediately visible, so `refresh_index()` has nothing to flush for the table itself; its only job is the one-time vector index build in D4.

### D8: Non-Applicable Features & Unsupported Upstream Vector Modes
**Non-applicable features:**
- **ACL (`allowed_users`)**: Db2 stores no document-level ACL here. Any upstream `allowed_users` mapping is dropped with a warning.
- **Schema templates (`schema_template_path`)**: A warning states that schema templates are OpenSearch-specific and ignored by Db2.

**Unsupported upstream vector modes** (the initial release writes exactly one dense `FLOAT32` vector per chunk). Each is rejected with `DocpipeException(status_code=400, error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID)` and a message naming the unsupported setting:
- **Binary vectors (`vector_binary`)**: `Db2Adapter.validate_vector_feature_types(*, feature_types)` rejects any upstream `vector_binary` feature at flow validation time, before the table is touched.
- **`add_sparse_vector=True`**: reported through `validate_configuration(errors=..., warnings=...)`, with a safety-net raise in `create_index` / `validate_existing_schema` for runs that skip validation.
- **More than one dense vector column**: `validate_configuration` lists the dense vector columns found, and `create_index` / `validate_existing_schema` raise when `dimension_mapping` has more than one entry. Exactly one is required.

### D9: Flow Enrichment & Resource Metadata (`Db2ResourceMetadata`)
- `Db2ResourceMetadata.fetch(...)` implements read-only discovery and introspection:
  - `available_resources`: tables in the configured schema that contain a `VECTOR` column.
  - `selected_resource_schema`: the selected table's vector dimension and column types.
  - `stored_resource_metadata`: the normalized shape (`vector_similarity`, `dimension_size`, `index_type`). `vector_similarity` is the existing vector index's metric lower-cased, or `null` when there is no index; `index_type` is `"vector"` when a vector index exists and `null` otherwise.
  - `is_docpipe_supported_resource`: `{"supported": True, "collection_name": table_name, "reason": None}` when the table has exactly one `VECTOR` column of type `FLOAT32` plus the primary key column, otherwise `supported: False` with a reason.
- `Db2ResourceMetadata.project_mappable_features(*, available_features, operator_config=None)` is a pure static projection with no I/O and no credential resolution that returns a copy of `available_features` without `vector_sparse` features, and never mutates its input.
- **Unreachable store**: when the server is unreachable or authentication fails during enrichment, `fetch` returns the empty fallback metadata structure and never raises or leaks the password.
- **Unconfigured provider values**: an absent, empty-object, null, or blank-string `provider_config`, or one missing a required connection field, makes enrichment succeed without opening a connection.
- `VectorDBMetadataFetcher` dispatches `OperatorConstants.VectorDB.DB2` to `Db2ResourceMetadata` for both `fetch_metadata` and `project_mappable_features`.

### D10: Packaging and Dependency Gate
- The `db2` extra pins `ibm_db` with `==` to the latest stable release at implementation time (3.4.0 when this change was written; PyPI lists the package under Apache License 2.0; the wheel is about 21 MB because it appears to bundle IBM's Db2 CLI driver, whose licence the gate confirms), in both `pyproject.toml` and `slim/pyproject.toml`, followed by `uv lock` and `uv pip install -e ".[dev]"`.
- **Platform coverage**: `ibm_db` 3.4.0 publishes wheels for Linux x86_64 (`manylinux_2_34`, so glibc 2.34 or later; the base images in use are checked against this during the dependency gate), macOS (x86_64 and arm64), and Windows. There is no Linux aarch64 or musl wheel, so those platforms would have to build from the source distribution (`ibm_db-3.4.0.tar.gz`); whether that build succeeds and how it obtains the CLI driver is confirmed during the dependency gate, not assumed here. The documentation states the outcome, and container images that include the extra are Linux x86_64 unless the gate shows otherwise.
- **Dependency gate** (a task, not an assumption): before pinning, run `uv lock` in the root and `slim/`, diff `uv.lock`, check the licence of the wheel and the bundled driver, and scan the version for published advisories.
- **Import isolation**: `ibm_db` is imported only inside `Db2Client` methods. A missing extra raises a 400 `DocpipeException` telling the user to install `docling-pipelines[db2]`; schema, metadata, and `config.py` never need it.

### D11: Testing Strategy
- Unit tests mock `ibm_db` and cover every requirement in `specs/backend/vectordb-db2/spec.md`. No unit test needs a Db2 server.
- Integration tests live in `tests/integration/db2/` and run only when the `DOCPIPE_TEST_DB2_HOST`, `DOCPIPE_TEST_DB2_PORT`, `DOCPIPE_TEST_DB2_DATABASE`, `DOCPIPE_TEST_DB2_USERNAME`, and `DOCPIPE_TEST_DB2_PASSWORD` environment variables are set (otherwise they skip). They create tables with a unique random suffix in the schema named by `DOCPIPE_TEST_DB2_SCHEMA`, and drop them in a `finally` block. They are run manually, never in CI, and no connection details are committed.

### D12: Architectural Rules Compliance
- All multi-parameter functions and methods (2+ params excluding `self`/`cls`) use keyword-only separators (`*`).
- Pure helpers (identifier quoting, version parsing, type mapping, vector serialization) are `@staticmethod`; instance methods only where state is read.
- Single-underscore (`_name`) naming for protected members; no `__name` mangling.
- Logging uses `get_logger()` with `%s` formatting, no f-strings, and no non-ASCII characters.
- The operator and adapter use `VectorStorePort` only; the operator never imports `Db2*` classes directly.

## Open Questions

These defaults were posted on [#925](https://github.com/docling-project/docling-pipelines/issues/925) for confirmation. Each is revisited during spec review if the answer differs.

1. **Supported targets**: Db2 LUW 12.1.2+ for the table and exact search, 12.1.5+ on Linux x86_64 for the vector index; Db2 for z/OS and Db2 for i out of scope.
2. **Driver and packaging**: `ibm_db` as an optional `db2` extra, including the licensing of the bundled CLI driver and the lack of Linux aarch64 wheels.
3. **Table model**: one table per resource with the layout in D5.
4. **First-release scope**: a single dense `FLOAT32` vector, no sparse, binary, or multi-vector; no ACL.
5. **Test instance**: ownership, schema, and permission to run the manual integration suite.
6. **UI contract**: the `provider_config` field names in D2, which the UI team may want to adjust before the spec is approved.
