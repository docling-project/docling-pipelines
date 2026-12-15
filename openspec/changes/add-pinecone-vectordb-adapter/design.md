# Design: Pinecone Vector Database Adapter

## Architecture Overview

The Pinecone adapter integrates into `VectorDBOperator` via the hexagonal `VectorStorePort` interface, following the exact structure established by `OpenSearchAdapter`, `MilvusAdapter`, and `WeaviateAdapter`.

```mermaid
graph TD
    DAG[Flow Executor] --> Op[VectorDBOperator]
    Op --> Factory[VectorStoreFactory]
    Factory -. Lazy Load .-> Adapter[PineconeAdapter]
    Adapter --> IndexMgr[PineconeIndexManager]
    Adapter --> BatchProc[PineconeBatchProcessor]
    Adapter --> Client[PineconeClient]
    Client --> PineconeSDK[Pinecone SDK / API]
```

## Key Decisions & Implementation Details

### D1: Module Structure and Lazy Import Isolation
The adapter package `src/docpipe/core/operators/vectordb/adapters/outbound/pinecone/` is decomposed into modular components:
1. `__init__.py`: Clean package initializer.
2. `config.py`: `PineconeConfig` Pydantic model for configuration validation and secret declarations. **Crucial:** `config.py` MUST NOT import `pinecone` at module level, so that `VectorDBOperator` can introspect metadata schemas and secret fields without requiring the optional `pinecone` package.
3. `constants.py`: Constants for spec types (`serverless`, `pod`), supported cloud providers (`aws`, `gcp`, `azure`), metrics, default dimensions, ready poll timeouts, and limits.
4. `client.py`: `PineconeClient` managing SDK client lifecycle, authentication, secret redaction, and connection closure.
5. `index_manager.py`: `PineconeIndexManager` managing index existence checking, creation (`ServerlessSpec` / `PodSpec`) with asynchronous readiness polling, and schema validation.
6. `batch_processor.py`: `PineconeBatchProcessor` handling document preparation, strict metadata serialization conforming to Pinecone types, batch splitting, upserting, deleting, and querying.
7. `resource_metadata.py`: `PineconeResourceMetadata` for read-only flow enrichment and index schema introspection.
8. `adapter.py`: `PineconeAdapter` implementing `VectorStorePort` and registered with `@register_vector_store`.

### D2: Configuration Schema (`PineconeConfig`)
```python
class PineconeConfig(BaseModel):
    SECRET_FIELDS: ClassVar[tuple[str, ...]] = ("api_key",)
    model_config = ConfigDict(extra="ignore")

    index_name: str = Field(description="Name of the Pinecone index.")
    api_key: str = Field(
        json_schema_extra={"sensitive": True},
        description="Pinecone API key.",
    )
    namespace: str = Field(
        default="",
        description="Pinecone namespace to write vectors to.",
    )
    host: str | None = Field(
        default=None,
        description="Direct index host URL (optional).",
    )
    cloud: Literal["aws", "gcp", "azure"] = Field(
        default="aws",
        description="Cloud provider for serverless index.",
    )
    region: str = Field(
        default="us-east-1",
        description="Cloud region for serverless index.",
    )
    spec_type: Literal["serverless", "pod"] = Field(
        default="serverless",
        description="Specification type: serverless or pod.",
    )
    pod_type: str | None = Field(
        default=None,
        description="Pod type for pod-based index (e.g., 'p1.x1', 's1.x1').",
    )
    replicas: int = Field(default=1, ge=1, description="Number of replicas for pod index.")
    pods: int = Field(default=1, ge=1, description="Number of pods for pod index.")
    metric: Literal["cosine", "dotproduct", "euclidean"] = Field(
        default="cosine",
        description="Vector distance metric.",
    )
    batch_size: int = Field(default=100, ge=1, description="Number of vectors per batch upsert.")
    timeout: int = Field(default=30, ge=1, description="Request timeout in seconds.")
    index_ready_timeout: int = Field(default=60, ge=5, description="Timeout in seconds when waiting for index readiness.")
```

### D3: Secret Handling & Flow Validation Deferral
- **Sensitive marking**: API keys are declared in `SECRET_FIELDS` and marked with `json_schema_extra={"sensitive": True}`.
- **Reference resolution**: Values support environment variable syntax (`$PINECONE_API_KEY` or `${PINECONE_API_KEY}`) resolved via `resolve_env_var`.
- **Validation placeholder deferral**: When `validating_flow=True` and credentials equal `DocpipeConstants.VAULT_PLACEHOLDER` (`__vault_placeholder__`) or `DocpipeConstants.VALIDATION_SECRET_SENTINEL`, the adapter defers client initialization and skips network calls during offline flow validation.
- **Redaction**: All client exception logging and error bubbles sanitize secrets using `redact_secrets()`.

### D4: Asynchronous Index Lifecycle & Schema Validation
- **Existence check**: `pc.has_index(index_name)` or checking against `pc.list_indexes().names()`.
- **Index creation & readiness polling**: When creating an index via `pc.create_index(...)`, Pinecone provisions the index asynchronously. `PineconeIndexManager` polls `pc.describe_index(index_name).status['ready']` with periodic sleeping and exponential backoff up to `index_ready_timeout` (default 60s) until the index status is `Ready` before allowing any upsert or query operations.
- **Schema validation**: When existing, describes index via `pc.describe_index(index_name)` and validates:
  - `index.dimension == detected_dimension`
  - `index.metric == configured_metric`
  If incompatible, raises a descriptive `DocpipeException(..., status_code=400, error_code=OPERATOR_CONFIGURATION_INVALID)`.

### D5: Strict Metadata Serialization & Batch Processing
Pinecone metadata strictly allows only primitive values: `str`, `int`, `float`, `bool`, and `list[str]`.
`PineconeBatchProcessor.prepare_document()`:
1. Strips `None` / empty values (null fields cause Pinecone API errors).
2. Converts nested dictionaries, complex objects, or lists containing non-string items into compact JSON strings (`json.dumps(...)`).
3. Generates positional primary key with shared helper `generate_positional_pk(file_id=file_id, chunk_index=chunk_index)` yielding `{sha3_512(file_id)}_chunk_{chunk_index}`.
4. Ensures payload metadata remains under Pinecone's 40KB per-vector size limit.
5. Performs upserts: `index.upsert(vectors=[{"id": pk, "values": dense_vector, "metadata": metadata}], namespace=namespace)`.
6. Formats failed items using the standard OpenSearch/Weaviate shape: `{"index": {"_id": chunk_pk, "error": {"reason": <redacted_reason>}}}` for document-level failure attribution.

### D6: Stale Chunks & Document Deletion
- `get_chunk_ids_for_documents(doc_ids)`:
  Retrieves existing chunk IDs using `index.list(prefix=f"{hashlib.sha3_512(doc_id.encode()).hexdigest()}_chunk_", namespace=namespace)` / `index.list_paginated(...)` or metadata filter query `{"doc_id_hash": {"$in": doc_ids}}` within the target namespace.
- `delete_documents_by_ids(chunk_pks)`:
  Invokes `index.delete(ids=chunk_pks, namespace=namespace)` in batches of 500.

### D7: Non-Applicable Feature Warnings
- **ACL (`allowed_users`)**: Pinecone does not enforce document-level ACLs. Any upstream `allowed_users` mapping is dropped with a clear warning notification.
- **Schema templates (`schema_template_path`)**: Emits a warning that schema templates are OpenSearch-specific and ignored by Pinecone.

### D8: Flow Enrichment & Resource Metadata (`PineconeResourceMetadata`)
- `PineconeResourceMetadata.fetch(...)` implements read-only resource discovery and schema introspection for the UI:
  - `available_resources`: Lists existing Pinecone index names via `pc.list_indexes().names()`.
  - `selected_resource_schema`: Returns index vector dimension, metric, and mapped property types for the selected index.
  - `stored_resource_metadata`: Returns `vector_similarity` (`cosine`, `dotproduct`, `euclidean`) and `dimension_size`.
  - `is_docpipe_supported_resource`: Returns `{"supported": True, "collection_name": index_name, "reason": None}` or error detail.
- `VectorDBMetadataFetcher` in `metadata_fetcher.py` dispatches `OperatorConstants.VectorDB.PINECONE` to `PineconeResourceMetadata`.

### D9: Architectural Rules Compliance
- All multi-parameter functions/methods (2+ params excluding `self`/`cls`) enforce keyword-only separators (`*`).
- Instance methods only where instance state is accessed; pure helper functions use `@staticmethod`.
- Clean single-underscore private method naming convention (`_name`).
