# Spec Delta

## Purpose

The `vectordb` operator persists chunked documents and their dense embeddings, and optionally enables sparse retrieval, into a configured vector database. This change modifies the indexing behavior specifically for the Milvus provider to perform a chunk deduplication check prior to insertion. This prevents identical, unmodified chunks from being redundantly stored, reducing database row bloat and network traffic.

## ADDED Requirements

### Requirement: Milvus database operations and duplicate prevention
The Milvus provider SHALL prevent duplicate chunk insertion by performing a deduplication check on incoming chunk primary keys (PKs) against existing chunk PKs currently in the collection. Chunks with identical content-hash composite PKs that already exist in the collection SHALL be filtered out and skipped from indexing, while the success count returned to the operator SHALL include both newly inserted and skipped chunks to maintain accurate operator metrics.

#### Scenario: Insert a new chunk
- **WHEN** a new document chunk is processed that does not already exist in the Milvus collection
- **THEN** the chunk is forwarded to the batch processor for database insertion

#### Scenario: Insert an existing chunk
- **WHEN** an identical document chunk that already exists in the Milvus collection is processed again
- **THEN** the chunk is skipped during indexing and is not written to the database

#### Scenario: Insert multiple chunks
- **WHEN** a batch of document chunks containing both existing and new chunks is processed
- **THEN** only the new chunks are inserted into the Milvus collection
- **AND** the existing chunks are safely skipped and recorded as successful in the output count
