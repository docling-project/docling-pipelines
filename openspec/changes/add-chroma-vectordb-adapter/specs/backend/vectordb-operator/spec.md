# backend/vectordb-operator Specification Delta

## MODIFIED Requirements

### Requirement: Input table contract
The operator SHALL require the document ID column (`doc_id_column`, default `doc_id_hash`) in its input table. It SHALL write every dense vector column that `available_features` marks as `type: "vector"` and `available_for_vector_db: true`. A provider whose records hold a single vector SHALL reject a configuration with more than one such column before anything is written; it MUST NOT silently drop a column. Chunked rows SHALL be read from `chunked_content`, either as an in-memory list or as memory-mapped file references. The `id` and `name` columns are optional; `name` is used for attribution and `id` for document identity (next requirement).

#### Scenario: Missing document ID column
- **WHEN** the input table lacks the configured document ID column
- **THEN** no objects are written, the input table is returned unchanged, and `node_status` is `FAILED`

#### Scenario: No dense vector column
- **WHEN** `available_features` declares no dense vector column available for the vector database and `add_sparse_vector` is false
- **THEN** no objects are written and `node_status` is `FAILED`

#### Scenario: Chunked row expands to one object per chunk
- **WHEN** a row has N chunks in `chunked_content` and N embeddings in each vector column
- **THEN** N objects are written for that document, each carrying its chunk text and one vector per vector column

#### Scenario: Several dense vector columns with a single-vector provider
- **WHEN** `available_features` declares two dense vector columns and the provider stores one vector per record
- **THEN** validation reports an error that names both columns, and a run that skips validation writes nothing
