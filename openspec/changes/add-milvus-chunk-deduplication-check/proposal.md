# Proposal - Add Milvus Chunk Deduplication Check

## Why

Duplicate chunks are currently eligible for insertion during bulk indexing operations in the `VectorDBOperator` when using the Milvus backend. Because Milvus permits duplicate primary keys under its standard schema configurations, re-ingesting a document (or its segments) multiple times without modifying the text leads to the accumulation of duplicate vector rows. This wastes memory and storage in the database, inflates indexing times, increases network overhead, and introduces redundant results during vector search.

Preventing duplicate chunks from being stored will make Milvus behavior highly efficient and consistent with other database adapters like OpenSearch/Weaviate (which natively update or overwrite records under identical positional keys).

## What Changes

- Modify `MilvusAdapter` (`src/docpipe/core/operators/vectordb/adapters/outbound/milvus/adapter.py`) to keep an in-memory cache of existing chunk primary keys (PKs) per file ID, initialized and updated during the operator's stale-PK cleanup phase.
- Update `MilvusAdapter.index_documents()` to perform a pre-insert duplicate check: filter out any prepared document chunks whose content-hash composite PK is already present in the retrieved set of existing PKs.
- Keep total success metrics accurate by including skipped/deduplicated chunks in the success count returned by the adapter to `VectorDBOperator`.

## Capabilities

### New Capabilities

*(none)*

### Modified Capabilities

- `backend/vectordb-operator`: Update the VectorDB operator capability to incorporate a Milvus-specific chunk deduplication requirement, preventing re-insertion of unchanged chunks under the same parent file.

## Affected Layers

This change is **backend-only**. It affects:
- Operators: `VectorDBOperator` (indirectly via adapter call)
- Adapters: `MilvusAdapter` / `MilvusBatchProcessor`

## Non-goals

- Changing upstream chunking behavior, embedding generation, or vector retrieval strategies.
- Implementing native server-side upserts for older versions of Milvus that do not support it.
- Modifying indexing/overwrite mechanics for Weaviate or OpenSearch adapters, which already perform in-place updates.
- Altering any frontend UI components or Canvas properties panels.
