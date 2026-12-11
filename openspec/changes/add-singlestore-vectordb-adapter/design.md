# Design

## Context

See [proposal.md](proposal.md) for background, scope, and rollout. The requirements are detailed in [specs/backend/vectordb-singlestore/spec.md](specs/backend/vectordb-singlestore/spec.md) and [specs/frontend/properties-panel/spec.md](specs/frontend/properties-panel/spec.md).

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
| `config.py` | `SingleStoreConfig` Pydantic model with validation rules for host, port, database, table_name, credentials, and SSL settings. |
| `client.py` | `SingleStoreClient` wrapping DB-API / `singlestoredb` connections, pooling, query execution, SSL context, and secret-redacted error handling. |
| `index_manager.py` | `SingleStoreIndexManager` managing table creation with `VECTOR(N, F32)` columns, `VECTOR INDEX`, `FULLTEXT INDEX`, and schema validation. |
| `batch_processor.py` | `SingleStoreBatchProcessor` handling batch upserts (`INSERT ... ON DUPLICATE KEY UPDATE`), stale-chunk resolution, chunk PK generation, and ID-based deletes. |
| `adapter.py` | `SingleStoreAdapter` implementing `VectorStorePort` by delegating to client, index manager, and batch processor. |
| `resource_metadata.py` | `SingleStoreResourceMetadata` inspecting database tables and columns from `information_schema` for flow enrichment. |

### D2. Configuration and Validation

`SingleStoreConfig` defines the following schema:
- `database`: Required string, regex `^[a-zA-Z_][a-zA-Z0-9_]*$`.
- `table_name`: Required string, regex `^[a-zA-Z_][a-zA-Z0-9_]*$`.
- `host`: Default `localhost`.
- `port`: Default `3306`, range `1..65535`.
- `user`: Default `root`.
- `password`: String with `json_schema_extra={"sensitive": True}`.
- `ssl_mode`: Literal `["disable", "require", "verify_ca", "verify_identity"]`, default `"require"`.
- `index_type`: Literal `["hnsw_flat", "ivf_flat", "flat"]`, default `"hnsw_flat"`.
- `distance_metric`: Literal `["dot_product", "euclidean_distance"]`, default `"dot_product"`.
- `batch_size`: Default `100`, ge `1`.
- `timeout_connect`, `timeout_query`: Integer timeouts with sensible defaults.

### D3. SingleStore DB Client and Connection Pooling

The adapter connects to SingleStore using the official `singlestoredb` client or standard MySQL DB-API driver with SingleStore vector extensions. Connections are managed via a client wrapper that:
- Establishes TLS/SSL connection according to `ssl_mode`.
- Executes parameterized queries to prevent SQL injection.
- Redacts passwords and connection string tokens from any exception or log message before propagating errors.

### D4. Table Schema and Vector Index Syntax

SingleStore 8.1+ natively supports the `VECTOR` data type and `VECTOR INDEX`.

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
    SHARD KEY (`document_id`),
    KEY (`document_id`)
);
```

**Vector Index DDL Pattern:**
```sql
ALTER TABLE `<table_name>` ADD VECTOR INDEX `idx_vector` (`vector_embeddings`)
INDEX_OPTIONS '{"index_type": "HNSW_FLAT", "metric_type": "DOT_PRODUCT"}';
```

When `add_sparse_vector: true` is configured, a full-text search index is created:
```sql
ALTER TABLE `<table_name>` ADD FULLTEXT `idx_fulltext` (`content`);
```

### D5. Primary Keys and Upsert Idempotency

- Chunk primary keys (`pk`) are generated deterministically using `generate_positional_pk` from `docpipe.utils.operators.vectordb_utils`.
- Batch insertion uses `INSERT INTO <table_name> (...) VALUES (...) ON DUPLICATE KEY UPDATE col1 = VALUES(col1), ...` to guarantee idempotent writes when re-running flows.
- Multi-row inserts are batched according to `batch_size` (default 100).

### D6. Stale Chunk Cleanup

During re-ingestion:
1. `get_chunk_ids_for_documents(doc_ids)` queries `SELECT document_id, pk FROM <table_name> WHERE document_id IN (...)`.
2. `VectorDBOperator` calculates stale chunk PKs (keys present in the database but absent in the current run).
3. `delete_documents_by_ids(stale_pks)` deletes stale chunks via `DELETE FROM <table_name> WHERE pk IN (...)`.

### D7. Flow Enrichment and Live Metadata

`SingleStoreResourceMetadata.fetch()` performs read-only database inspection:
- Queries `SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = :database`.
- For the selected table, queries `information_schema.COLUMNS` to identify column names, data types, and vector dimensions.
- Returns `available_resources`, `selected_resource_schema`, default `feature_mappings`, and `stored_resource_metadata`.

### D8. Frontend Integration

In `frontend/src/components/PropertiesPanel/CustomPanels/VectorDB/`:
- Add `singlestore` provider definition in `constants.ts` with resource key `table_name` and distance metric options.
- Create `vectordb-singlestore.ts` validation helpers for connection and index parameters.
- Render SingleStore connection inputs in `VectorDB.tsx`.
- Gating logic blocks opening feature mapping tearsheets if connection parameters are invalid.

### D9. Error Handling and Secret Hygiene

- Any exception raised from DB driver operations is caught and wrapped into `DocpipeException` with sanitized messages.
- Connection strings and credentials are sanitized using `sanitize_exception` and secret redaction regexes before logging or surfacing to API callers.
