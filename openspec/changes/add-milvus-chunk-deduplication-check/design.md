# Design - Milvus Chunk Deduplication Check

## Technical Approach

### DDD Boundaries and Layer Alignment
The codebase employs a clean architecture with clear port-adapter boundaries:
- **Port**: `VectorStorePort` (`src/docpipe/core/operators/vectordb/ports/outbound/vector_store.py`) defines the outbound boundary interface.
- **Adapter**: `MilvusAdapter` (`src/docpipe/core/operators/vectordb/adapters/outbound/milvus/adapter.py`) implements this port, delegating database-specific operations to `MilvusClient` and `MilvusBatchProcessor`.
- **Operator**: `VectorDBOperator` (`src/docpipe/core/operators/vectordb/vectordb_operator.py`) orchestrates the pipeline, depending solely on the `VectorStorePort` abstraction.

To respect these boundaries, the deduplication check will be handled entirely within the **Milvus adapter layer**, avoiding changes to the `VectorStorePort` contract or the general operator logic.

### Duplicate Check Flow with Query Cache
To prevent redundant database round-trips:
1. **Initialize Cache**: Introduce an in-memory cache dictionary `self._cached_pks: dict[str, set[str]]` (mapping `file_id -> set of chunk PKs`) in `MilvusAdapter.__init__()`.
2. **Populate on Cleanup Pass**: When `VectorDBOperator` executes stale-PK cleanup, it invokes `adapter.get_chunk_ids_for_documents(file_ids)`. We will modify `MilvusAdapter.get_chunk_ids_for_documents()` to capture the returned existing PKs and populate `self._cached_pks`.
3. **Filter on Indexing Pass**: When `index_documents(documents)` is called:
   - Identify unique `file_ids` from incoming `documents`.
   - Ensure cache coverage by fetching existing PKs for any missing file IDs.
   - Flatten the cache entries into a quick lookup set of existing PKs.
   - Skip inserting any chunk whose composite PK already exists.
   - Return `success_count = inserted_count + skipped_count` to ensure metric consistency.

```
                  ┌───────────────────────────────┐
                  │      VectorDBOperator         │
                  └───────────────┬───────────────┘
                                  │
                       1. get_chunk_ids_for_documents(file_ids)
                                  │
                                  ▼
                  ┌───────────────────────────────┐
                  │        MilvusAdapter          │
                  │   - Cache existing PKs        │
                  │   - Filter duplicate PKs      │
                  └───────────────┬───────────────┘
                                  │
                       2. index_documents(filtered_docs)
                                  │
                                  ▼
                  ┌───────────────────────────────┐
                  │     MilvusBatchProcessor      │
                  └───────────────────────────────┘
```

## Risk Mitigations

- **Metric Discrepancy**: If we return only the newly inserted chunk count as successful, the operator-level processed count will mismatch the total input row count. We mitigate this by including `skipped_count` in the returned `success_count`.
- **Cache Drift**: Since flows execute in single process batches and do not run concurrent modifications of the same files, the cache remains perfectly synchronous for the scope of a single `transform()` run.
- **Changed Metadata / Embeddings**: If a chunk's text is identical but its metadata or vector representation has changed, the PK remains the same and will be skipped. This is accepted behavior: if schemas or vector spaces change, users must perform a clean ingestion rather than incremental update.

## Architectural Trade-Offs

- **Adapter-Specific Deduplication**: Keeping this within the Milvus adapter preserves maximum flexibility for adapters with different PK strategies (e.g., positional PKs in OpenSearch and Weaviate, which automatically update via in-place overwrites and do not suffer from Milvus's duplicate PK storage).
- **In-Memory Cache Size**: Caching primary key hashes (SHA3-512) for a single execution batch is highly space-efficient and poses no memory footprint risk (each key is 128 characters, occupying < 1 MB even for millions of chunks in a single batch).
