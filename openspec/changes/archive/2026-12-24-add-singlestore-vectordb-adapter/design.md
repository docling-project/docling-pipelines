# Design

## Context

See [proposal.md](proposal.md) for background, scope, and rollout. The requirements are detailed in [specs/backend/vectordb-operator/spec.md](specs/backend/vectordb-operator/spec.md), [specs/backend/vectordb-singlestore/spec.md](specs/backend/vectordb-singlestore/spec.md), and [specs/frontend/properties-panel/spec.md](specs/frontend/properties-panel/spec.md).

The `vectordb` operator uses hexagonal architecture:
- **Application:** `VectorDBOperator` (`core/operators/vectordb/vectordb_operator.py`) orchestrates table/resource validation, dimension discovery, batching, upserts, stale-chunk cleanup, and error recording.
- **Port:** `VectorStorePort` (`core/operators/vectordb/ports/outbound/vector_store.py`) defines the contract implemented by each provider adapter.
- **Adapters:** Each provider (`opensearch`, `milvus`, `weaviate`, and now `singlestore`) is contained within `adapters/outbound/<provider>/` with standardized modules: `adapter.py`, `client.py`, `config.py`, `index_manager.py`, `batch_processor.py`, and `resource_metadata.py`.
- **Factory:** `VectorStoreFactory` supports lazy adapter registration and instantiation.

## Decisions

### D1. Package Layout and Module Responsibilities

New package: `src/docpipe/core/operators/vectordb/adapters/outbound/singlestore/`

| Module | Responsibility |
|---|---|
| `config.py` | `SingleStoreConfig` Pydantic model with validation rules for host, port, database, table_name, credentials, `ssl_mode`, `ssl_ca`, and `SECRET_FIELDS = ("password",)`. |
| `client.py` | `SingleStoreClient` wrapping `singlestoredb` connections, pooling, parameterized query execution, SSL context, and secret-redacted error handling. |
| `index_manager.py` | `SingleStoreIndexManager` managing columnstore table creation with `VECTOR(N, F32)` columns, `VECTOR INDEX`, `FULLTEXT USING VERSION 2`, and schema/metric validation. |
| `batch_processor.py` | `SingleStoreBatchProcessor` handling batch upserts (`INSERT ... ON DUPLICATE KEY UPDATE`), chunked stale-chunk resolution (500 keys per query), chunk PK generation, and ID-based deletes. |
| `adapter.py` | `SingleStoreAdapter` implementing `VectorStorePort` by delegating to client, index manager, and batch processor. |
| `resource_metadata.py` | `SingleStoreResourceMetadata` inspecting database tables and columns from `information_schema` for flow enrichment. |

### D2. Configuration, Validation, and Secret Fields

`SingleStoreConfig` defines the following schema:
- `SECRET_FIELDS: ClassVar[tuple[str, ...]] = ("password",)` declaring secret capability for `vault://` and `$VAR` resolution.
- `database`: Required string, regex `^[a-zA-Z_][a-zA-Z0-9_]*$`.
- `table_name`: Required string, regex `^[a-zA-Z_][a-zA-Z0-9_]*$`.
- `host`: Default `localhost`.
- `port`: Default `3306`, range `1..65535`.
- `user`: Default `root`.
- `password`: String with `json_schema_extra={"sensitive": True}`.
- `ssl_mode`: Literal `["disable", "require", "verify_ca", "verify_identity"]`, default `"require"`.
- `ssl_ca`: Optional string specifying the filesystem path to a custom CA certificate bundle (when using `verify_ca` or `verify_identity`). If omitted, the driver relies on the system trust store.
- `index_type`: Literal `["hnsw_flat", "ivf_flat", "flat"]`, default `"hnsw_flat"`.
- `distance_metric`: Literal `["dot_product", "euclidean_distance"]`, default `"dot_product"`.
- `batch_size`: Default `100`, ge `1`.
- `timeout_connect`, `timeout_query`: Integer timeouts with sensible defaults.

**Security Guard:** When `password` is non-empty and `ssl_mode` is set to `"disable"`, validation rejects the configuration. Credentials must never be transmitted over unencrypted connections. For unauthenticated local development or testing, `ssl_mode: "disable"` is permitted only when `password` is absent or empty.

### D3. SingleStore DB Driver Selection and Client Management

The adapter commits to the official `singlestoredb` Python client (DB-API 2.0 compliant). It provides native vector serialization/deserialization, connection pooling, and SSL mapping:
- Connection params map `host`, `port`, `user`, `password`, `database`, `ssl_mode`, `ssl_ca`, and timeout parameters.
- Query execution uses parameterized SQL statements (`%s` placeholders) to prevent SQL injection.
- Passwords and connection string tokens are redacted from all exception messages and log output before errors propagate.

### D4. Table Schema and Vector Index Syntax

SingleStore 8.1+ natively supports vector indexing on columnstore tables (the default table type).

**Table Creation DDL Pattern:**
```sql
CREATE TABLE IF NOT EXISTS `<table_name>` (
    `pk` VARCHAR(255) NOT NULL,
    `document_id` VARCHAR(255) NOT NULL,
    `document_name` VARCHAR(255) NULL,
    `content` LONGTEXT NULL,
    `vector_embeddings` VECTOR(<dimension>, F32) NOT NULL,
    -- additional scalar columns from feature_mappings --
    PRIMARY KEY (`pk`),
    KEY (`document_id`)
);
```

**Sharding and Primary Key Alignment:**
SingleStore requires any explicit shard key to be a subset of the primary key columns. To avoid composite primary keys and align with Docling Pipelines' chunk-level identity model (where `pk` uniquely identifies each chunk), the table uses `PRIMARY KEY (pk)` with SingleStore's default sharding on the primary key, and an auxiliary index `KEY (document_id)` for document-level chunk queries.

**Vector Index DDL Pattern:**
```sql
ALTER TABLE `<table_name>` ADD VECTOR INDEX `idx_vector` (`vector_embeddings`)
INDEX_OPTIONS '{"index_type": "HNSW_FLAT", "metric_type": "DOT_PRODUCT"}';
```

**Sparse / Full-Text Index DDL Pattern:**
When `add_sparse_vector: true` is configured, a version 2 full-text search index is created:
```sql
ALTER TABLE `<table_name>` ADD FULLTEXT USING VERSION 2 `idx_fulltext` (`content`);
```

**Existing Schema & Metric Validation:**
When validating an existing table, `validate_existing_schema` verifies:
1. Column presence and types (including `VECTOR` dimension match).
2. Existing vector index distance metric matches `distance_metric` (SingleStore only utilizes ANN vector indexes when the query similarity metric matches the index definition).

### D5. Primary Keys and Upsert Idempotency

- Chunk primary keys (`pk`) are generated deterministically using `generate_positional_pk` from `docpipe.utils.operators.vectordb_utils`.
- Batch insertion uses `INSERT INTO <table_name> (...) VALUES (...) ON DUPLICATE KEY UPDATE col1 = VALUES(col1), ...` matching on `PRIMARY KEY (pk)` to guarantee idempotent writes when re-running flows.
- Multi-row inserts are batched according to `batch_size` (default 100).

### D6. Stale Chunk Cleanup with Query Chunking

During re-ingestion:
1. `get_chunk_ids_for_documents(doc_ids)` queries `SELECT document_id, pk FROM <table_name> WHERE document_id IN (...)`.
2. To avoid exceeding SQL statement size limits on large document batches, `doc_ids` are chunked into batches of 500.
3. `VectorDBOperator` calculates stale chunk PKs (keys present in the database but absent in the current run).
4. `delete_documents_by_ids(stale_pks)` deletes stale chunks via `DELETE FROM <table_name> WHERE pk IN (...)`, chunked in batches of 500 keys.

### D7. Flow Enrichment and Live Metadata

`SingleStoreResourceMetadata.fetch()` performs read-only database inspection:
- Queries `SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = :database`.
- For the selected table, queries `information_schema.COLUMNS` to identify column names, data types, and vector dimensions.
- Queries `information_schema.STATISTICS` / index metadata to extract the index type and distance metric.
- Returns `available_resources`, `selected_resource_schema`, default `feature_mappings`, and `stored_resource_metadata`.

### D8. Operator Wiring, Secret Fields, and Validation Lifecycle

- `SingleStoreConfig` is registered in `VectorDBOperator._get_secret_fields_by_provider()` and `_get_vectordb_provider_schemas()` in `vectordb_operator.py`.
- `VectorStorePort.validate_configuration(*, errors, warnings)` hook is implemented on `SingleStoreAdapter` to validate TLS settings and plaintext password restrictions.
- `VectorDBOperator.validate()` releases the adapter connection after flow validation completes when `validating_flow` is set.

### D9. Frontend UI Integration

In `frontend/src/components/PropertiesPanel/CustomPanels/VectorDB/`:
- Place SingleStore provider code in `providers/singlestore/`:
  - `SingleStoreConnectionFields.tsx`: Renders Host, Port, Database, Table Name, User, Password (with `VaultInput`), SSL mode dropdown, and CA bundle path input.
  - `vectordb-singlestore.ts`: Validation helpers for required fields and plaintext TLS guards.
  - `index.ts`: Provider export.
- Add `singlestore` provider definition in `constants.ts` with resource key `table_name` and distance metric options.
- Add localized UI strings to `VectorDB.messages.ts` and regenerate `messages_en.json` via `npm run extract:messages`.

### D10. Dependency Gate and Testing Strategy

- **Dependency Gate:** Add `singlestoredb` to `pyproject.toml` and `slim/pyproject.toml`, review transitive dependencies and licenses, run `uv lock`, and ensure no dependency conflicts or CVEs.
- **Testing Layers:**
  - **Unit Tests:** Mocked `singlestoredb` driver tests covering `config.py`, `client.py`, `index_manager.py`, `batch_processor.py`, `adapter.py`, and `resource_metadata.py`.
  - **Operator Tests:** Extended `test_vectordb_operator.py` asserting `singlestore` is listed in valid values, descriptions, secret masking, and failure handling.
  - **Real-Server Integration Tests:** Manual integration test suite (`tests/integration/singlestore/test_singlestore_with_container.py`) against a containerized SingleStore instance (`deployments/docker/docker-compose.singlestore.yml`).
