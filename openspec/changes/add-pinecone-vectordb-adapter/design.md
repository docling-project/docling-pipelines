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
3. `constants.py`: Constants for spec types (`serverless`, `pod`), supported cloud providers (`aws`, `gcp`, `azure`), metrics, index name pattern and max length, default dimensions, ready poll timeouts, and Pinecone service limits (`METADATA_MAX_BYTES = 40_960`, `UPSERT_REQUEST_MAX_BYTES`, `QUERY_TOP_K_MAX = 10_000`, `DELETE_BATCH_SIZE = 500`).
4. `client.py`: `PineconeClient` managing SDK client lifecycle, authentication, secret redaction, and connection closure.
5. `index_manager.py`: `PineconeIndexManager` managing index existence checking, creation (`ServerlessSpec` / `PodSpec`) with asynchronous readiness polling, and schema validation.
6. `batch_processor.py`: `PineconeBatchProcessor` handling document preparation, strict metadata serialization conforming to Pinecone types, metadata size enforcement, byte-aware batch splitting, upserting, deleting, and querying.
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
        description="Direct data-plane index host (optional). When set, the index must already exist; see D4.",
    )
    cloud: Literal["aws", "gcp", "azure"] = Field(
        default="aws",
        description="Cloud provider for serverless index (serverless only).",
    )
    region: str = Field(
        default="us-east-1",
        description="Cloud region for serverless index (serverless only).",
    )
    spec_type: Literal["serverless", "pod"] = Field(
        default="serverless",
        description="Specification type: serverless or pod.",
    )
    environment: str | None = Field(
        default=None,
        description="Pinecone environment for pod-based index, e.g. 'us-east1-gcp' (pod only; required by PodSpec).",
    )
    pod_type: str | None = Field(
        default=None,
        description="Pod type for pod-based index (e.g., 'p1.x1', 's1.x1') (pod only).",
    )
    replicas: int = Field(default=1, ge=1, description="Number of replicas for pod index (pod only).")
    pods: int = Field(default=1, ge=1, description="Number of pods for pod index (pod only).")
    metric: Literal["cosine", "dotproduct", "euclidean"] = Field(
        default="cosine",
        description="Vector distance metric.",
    )
    batch_size: int = Field(default=100, ge=1, le=1000, description="Maximum number of vectors per batch upsert.")
    timeout: int = Field(default=30, ge=1, description="Request timeout in seconds.")
    index_ready_timeout: int = Field(default=60, ge=5, description="Timeout in seconds when waiting for index readiness.")
```

**Field-level and cross-field validation** (Pydantic `field_validator` / `model_validator(mode="after")`, modelled on `WeaviateConfig._validate_collection_name` and `_validate_cross_field`; errors name the offending field and never include secret values):
- `index_name` MUST match `^[a-z0-9-]+$` and be at most 45 characters (Pinecone index naming rules).
- When `spec_type == "pod"` and `host` is not set, `pod_type` and `environment` are required. `PodSpec(environment=environment, pod_type=pod_type, pods=pods, replicas=replicas)` is the only creation path for pod indexes, and `pinecone>=5.0.0` rejects a `PodSpec` without `environment`. When `host` is set no index is created (D4), so these creation-only fields are not required.
- `cloud` and `region` apply only to `spec_type == "serverless"`; `environment`, `pod_type`, `replicas`, and `pods` apply only to `spec_type == "pod"`. Fields that do not apply to the selected `spec_type` are ignored and are not validated against the other spec type.
- `host`, when set, MUST be a bare hostname or an `https://` URL; `http://` is rejected so credentials are never sent over an unencrypted connection.

### D3: Secret Handling & Flow Validation Deferral
- **Sensitive marking**: API keys are declared in `SECRET_FIELDS` and marked with `json_schema_extra={"sensitive": True}`.
- **Reference resolution**: Values support environment variable syntax (`$PINECONE_API_KEY` or `${PINECONE_API_KEY}`) resolved via `resolve_env_var`.
- **Validation placeholder deferral**: When `validating_flow=True` and credentials equal `DocpipeConstants.VAULT_PLACEHOLDER` (`__vault_placeholder__`) or `DocpipeConstants.VALIDATION_SECRET_SENTINEL`, the adapter defers client initialization and skips network calls during offline flow validation.
- **Redaction**: All client exception logging and error bubbles sanitize secrets with a `redact_secrets(*, text, secrets)` helper. The only existing implementation is local to `adapters/outbound/weaviate/client.py`; it is not a shared utility. Decision: `pinecone/client.py` defines its own `redact_secrets` with the same signature and semantics, so the Weaviate adapter is left untouched and this change stays scoped to Pinecone. Extracting one shared helper (for example under `utils/`) and migrating both adapters is out of scope here and is recorded as a follow-up.

### D4: Asynchronous Index Lifecycle, Direct Host, & Schema Validation
- **Existence check**: `pc.has_index(index_name)` or checking against `pc.list_indexes().names()`.
- **Index creation & readiness polling**: When creating an index via `pc.create_index(...)`, Pinecone provisions the index asynchronously. `PineconeIndexManager` polls `pc.describe_index(index_name).status['ready']` with periodic sleeping and exponential backoff up to `index_ready_timeout` (default 60s) until the index status is `Ready` before allowing any upsert or query operations.
- **Schema validation**: When existing, describes index via `pc.describe_index(index_name)` and validates:
  - `index.dimension == detected_dimension`
  - `index.metric == configured_metric`
  If incompatible, raises a descriptive `DocpipeException(..., status_code=400, error_code=OPERATOR_CONFIGURATION_INVALID)`.
- **Direct `host` mode**: When `host` is configured, the data-plane handle is opened with `pc.Index(host=host)` instead of `pc.Index(index_name)`, which skips the control-plane host lookup (`describe_index`) the SDK would otherwise perform. In this mode the control-plane calls `has_index`, `create_index`, and the `describe_index` readiness/schema check are **bypassed**: the adapter treats the index as pre-existing (`index_exists()` returns `True`) and never creates it. Schema validation is reduced to the checks the data plane can answer: `index.describe_index_stats().dimension` is compared with the detected dimension (mismatch raises the same 400 error); the metric cannot be read from the data plane, so it is not validated and a warning notes this. `index_name` remains required (it is used in logs, enrichment, and error messages). `create_index` readiness polling does not run. Resource enrichment (D8) still uses control-plane calls to list indexes when the control plane is reachable.

### D5: Strict Metadata Serialization, Size Limits & Batch Processing
Pinecone metadata strictly allows only primitive values: `str`, `int`, `float`, `bool`, and `list[str]`.
`PineconeBatchProcessor.prepare_document()`:
1. Strips `None` / empty values (null fields cause Pinecone API errors).
2. Converts nested dictionaries, complex objects, or lists containing non-string items into compact JSON strings (`json.dumps(...)`).
3. Generates positional primary key with shared helper `generate_positional_pk(file_id=file_id, chunk_index=chunk_index)` yielding `{sha3_512(file_id)}_chunk_{chunk_index}`.
4. Enforces the per-vector metadata limit (`METADATA_MAX_BYTES = 40_960`, measured as the UTF-8 byte length of the compact JSON-serialized metadata object, after steps 1-2).
5. Splits vectors into upsert batches (see below) and performs upserts: `index.upsert(vectors=[{"id": pk, "values": dense_vector, "metadata": metadata}], namespace=namespace)`.
6. Formats failed items using the standard OpenSearch/Weaviate shape: `{"index": {"_id": chunk_pk, "error": {"reason": <redacted_reason>}}}` for document-level failure attribution.

**Metadata overflow policy (per-chunk rejection, no truncation):** a chunk whose metadata exceeds `METADATA_MAX_BYTES` is rejected **before** any upsert request is built. It is recorded in `failed_items` with a reason naming the byte size and the limit (for example `metadata size 52311 bytes exceeds Pinecone limit of 40960 bytes`), its parent document is counted as failed, and every other chunk in the batch is still upserted. This isolates the failure to the offending chunk in the same way Milvus isolates over-limit VARCHAR values per row, and never silently drops data via truncation and never fails the whole batch. The log entry reports only the chunk ID, size, and limit, not metadata values.

**Byte-aware batch splitting:** Pinecone caps a single upsert request at 2 MB. With `batch_size=100` and up to 40 KB of metadata per vector, a count-based batch can reach about 4 MB plus vector payloads. `PineconeBatchProcessor` therefore builds batches that are bounded by both `batch_size` (vector count) and `UPSERT_REQUEST_MAX_BYTES` (conservatively below 2 MB, leaving headroom for request framing). The size of each prepared vector is estimated as the byte length of its JSON serialization (id, values, metadata). When adding the next vector would exceed either bound, the current batch is flushed first. A single vector whose own estimated size exceeds the request limit is rejected per chunk like a metadata overflow. A failed batch request attributes failure to the chunks of that batch only.

### D6: Stale Chunks, Document Deletion, Queries & Counts
`VectorDBOperator` calls `get_chunk_ids_for_documents(list(file_ids))` with the values of the **`id` feature** (the mapped `id` column, `document_id` by default or any column chosen through `feature_mappings`), **not** `doc_id_hash`. Chunk primary keys are `{sha3_512(file_id)}_chunk_{chunk_index}`, so the lookup is keyed by `file_id`. The result is `dict[file_id, set[chunk_pk]]`; file IDs with no chunks are omitted. The lookup path depends on `spec_type`:

- **Serverless indexes**: for each `file_id`, `index.list(prefix=f"{hashlib.sha3_512(file_id.encode()).hexdigest()}_chunk_", namespace=namespace)` (iterating pages via `list_paginated` where needed) returns the matching chunk IDs. ID listing is a serverless-only API.
- **Pod indexes**: `index.list(...)` / `list_paginated(...)` are not supported on pod-based indexes, so the pod path uses a metadata-filter query against the namespace. `index.query(...)` requires a vector, so the adapter sends a constant non-zero dummy vector of the index dimension (for example `1.0` at position 0 and `0.0` elsewhere; an all-zero vector is invalid for the `cosine` metric), with `top_k = QUERY_TOP_K_MAX` (10,000, the Pinecone maximum), `include_values=False`, `include_metadata=False`, and the filter `{<id_column>: {"$in": [file_ids...]}}`. `<id_column>` is the column mapped from the `id` feature in `feature_mappings` (default `document_id`), because that is the metadata key written for the document identity. Results are grouped back to `file_id` by recomputing each file's PK prefix. File IDs are queried in small groups so one query is unlikely to hit the cap. If a query returns exactly `QUERY_TOP_K_MAX` matches, the lookup may be truncated; the adapter logs a warning that stale-chunk cleanup may be incomplete for that group and continues (remaining stale chunks are picked up on a later run).
- **Prerequisite for the pod path**: the `id` feature MUST be mapped to a stored metadata column. `validate_configuration` reports an error for `spec_type="pod"` when no `id` feature mapping exists, instead of silently finding no stale chunks.
- Eventual consistency: Pinecone `list`/`query` may lag recent upserts; stale-chunk detection reflects the committed state at call time, which is the same assumption the other adapters make for their stores.

`delete_documents_by_ids(chunk_pks)` invokes `index.delete(ids=chunk_pks, namespace=namespace)` in batches of `DELETE_BATCH_SIZE` (500) and returns `(success_count, failed_count)`.

`query_by_doc_names(doc_names, fields)` uses the same metadata-filter query mechanism (dummy vector, `top_k=QUERY_TOP_K_MAX`, `include_metadata=True`) with the filter `{<name_column>: {"$in": doc_names_group}}`, where `<name_column>` is the column mapped from the `name` feature. `doc_names` are queried in groups, results are projected client-side to the requested `fields`, and a warning is logged when a group returns exactly `QUERY_TOP_K_MAX` matches (possible truncation).

`get_document_count()` calls `index.describe_index_stats()` and returns `namespaces[namespace].vector_count` for the **configured namespace** (the default namespace is addressed by the empty string key). It returns `0` when the namespace has no entry. `total_vector_count` is NOT used because it aggregates every namespace in the index.

### D7: Non-Applicable Features & Unsupported Upstream Vector Modes
**Non-applicable features:**
- **ACL (`allowed_users`)**: Pinecone does not enforce document-level ACLs. Any upstream `allowed_users` mapping is dropped with a clear warning notification.
- **Schema templates (`schema_template_path`)**: Emits a warning that schema templates are OpenSearch-specific and ignored by Pinecone.

**Unsupported upstream vector modes** (the initial release writes exactly one dense vector per chunk; see Non-goals in `proposal.md`). Each is rejected with a `DocpipeException(status_code=400, error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID)` and a message that names the unsupported setting:
- **Binary vectors (`vector_binary`)**: `PineconeAdapter.validate_vector_feature_types(*, feature_types)` overrides the port default (as `WeaviateAdapter` does, using `is_binary_vector_feature`) and rejects any upstream feature of type `vector_binary` at flow validation time, before the index is touched. The message tells the user to remove `quantization` from the embeddings operator or use a provider that supports binary vectors (for example Milvus).
- **`add_sparse_vector=True`**: rejected, not warn-and-ignore. Ignoring the flag would make a sparse-only flow (no dense column) fail later at runtime with a confusing "no dense vector" error, and would silently drop the intended hybrid behavior for sparse-plus-dense flows. The adapter reports the problem through `validate_configuration(errors=..., warnings=...)` at validation time, and a safety-net check in `create_index` / `validate_existing_schema` raises the same `DocpipeException` for runs that skip validation, mirroring `WeaviateAdapter._raise_on_mapping_errors`.
- **More than one dense vector column (`type="vector"`)**: a Pinecone index holds a single dense vector per record, so multiple dense columns cannot be stored. `validate_configuration` reports a clear configuration error listing the dense vector columns found, and `create_index` / `validate_existing_schema` raise the same error when `dimension_mapping` contains more than one entry. Exactly one dense vector column is required.

### D8: Flow Enrichment & Resource Metadata (`PineconeResourceMetadata`)
- `PineconeResourceMetadata.fetch(...)` implements read-only resource discovery and schema introspection for the UI:
  - `available_resources`: Lists existing Pinecone index names via `pc.list_indexes().names()`.
  - `selected_resource_schema`: Returns index vector dimension, metric, and mapped property types for the selected index.
  - `stored_resource_metadata`: Returns the normalized shape used by the other adapters: `vector_similarity` (`cosine`, `dotproduct`, `euclidean`), `dimension_size`, and `index_type`. Pinecone has no user-selectable index algorithm, so `index_type` is always `null`.
  - `is_docpipe_supported_resource`: Returns `{"supported": True, "collection_name": index_name, "reason": None}` or error detail.
- `PineconeResourceMetadata.project_mappable_features(*, available_features, operator_config=None)` is a pure static projection with no credential resolution and no I/O (like `WeaviateResourceMetadata.project_mappable_features`). It returns a copy of `available_features` with every feature of type `vector_sparse` removed, because Pinecone stores no sparse vector; `available_features` is never mutated. Binary vector features are not filtered here; they are rejected by `validate_vector_feature_types` (D7).
- **Unreachable store**: when the control plane is unreachable or authentication fails during enrichment, `fetch` returns the empty fallback metadata structure and never raises.
- **Unconfigured provider values**: an absent, empty-object, null, or blank-string `provider_config` (or one missing `index_name` / `api_key`) makes enrichment succeed without opening a connection; live resource metadata is omitted while `project_mappable_features` output stays projected and `input_features` retains the upstream feature set.
- `VectorDBMetadataFetcher` in `metadata_fetcher.py` dispatches `OperatorConstants.VectorDB.PINECONE` to `PineconeResourceMetadata`, both for `fetch_metadata` and for `project_mappable_features`.

### D9: Architectural Rules Compliance
- All multi-parameter functions/methods (2+ params excluding `self`/`cls`) enforce keyword-only separators (`*`).
- Instance methods only where instance state is accessed; pure helper functions use `@staticmethod`.
- Clean single-underscore private method naming convention (`_name`).

### D10: Packaging Convention
Existing `[project.optional-dependencies]` entries (`confluent-kafka`, `openlineage-python`, `presidio-analyzer`) use exact `==` pins. The `pinecone` extra follows that convention: it is pinned with `==` to the latest stable release that is `>=5.0.0` (the first release with the `PodSpec(environment=...)` and `has_index` / `list` APIs this design relies on), selected and checked for active maintenance at implementation time, followed by `uv lock` and `uv pip install -e ".[dev]"`.
