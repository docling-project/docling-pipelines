# Spec Delta

## Purpose

How the data card of a document set (`add-document-set-data-card`) is resolved into the credential-free derivatives that in-process consumers use: the vector stores built from the document set, which cluster connection each one names, how each is paired with its embedding model, which index columns it uses, and whether the set must be treated as access-controlled. Resolution reads the card at request time and stores nothing. This capability defines no REST route.

## ADDED Requirements

### Requirement: Derivatives are resolved from the data card only
The system SHALL resolve the derivatives of a document set from its data card and SHALL NOT read the flow definition, `DocumentSet.metadata`, or any store to do so. A document set without a card, or with a card that has no flows, SHALL resolve to empty `vector_stores` and `conflicts`.

#### Scenario: Set without a card
- **WHEN** a document set has no data card
- **THEN** its derivatives have empty lists and `acl_state` `unknown`

#### Scenario: Metadata is ignored
- **WHEN** a document set's `metadata` holds keys named `derivatives` or `retrieval_derivatives`
- **THEN** the resolved derivatives are the same as without them

### Requirement: Latest run per flow, unioned and de-duplicated
For each flow in the card, the resolver SHALL use only the run with the greatest `executed_at` across all of the flow's jobs, treating an unparsable timestamp as the oldest. It SHALL return the union of the `vectordb` stores of those runs, once each, where a vector store is identified by provider, connection, and path. When a store appears in several flows, the occurrence from the newest run SHALL win.

#### Scenario: Older run of the same flow ignored
- **WHEN** one flow has two runs and only the older run lists a `vectordb` with index `docs_old`
- **THEN** `docs_old` is not in the derivatives

#### Scenario: Two flows write different stores
- **WHEN** two flows each list a different `vectordb` index
- **THEN** both stores are returned

#### Scenario: Same store written by two flows
- **WHEN** two flows list a `vectordb` with the same provider, connection, and index
- **THEN** one store is returned, taken from the newer run

#### Scenario: Same index name on two connections
- **WHEN** two flows list a `vectordb` with provider `opensearch` and index `docs`, one with connection `opensearch-a` and one with `opensearch-b`
- **THEN** both stores are returned, each carrying its own connection

### Requirement: Connection label is carried unchanged
A resolved vector store SHALL carry the card's `derivative_store.connection` as `connection`, or null when the card has none. The resolver SHALL NOT replace a null connection with a default name and SHALL NOT validate the label against any configuration.

#### Scenario: Named connection
- **WHEN** the card records connection `opensearch-prod`
- **THEN** the store's `connection` is `opensearch-prod`

#### Scenario: No connection recorded
- **WHEN** the card records no connection
- **THEN** the store's `connection` is null

### Requirement: Entries without a derivative store are skipped
The resolver SHALL skip a `vectordb` entry that has no `derivative_store`, and SHALL NOT return a store for it, whether the card omitted it (for example because its `connection` label was unusable) or never recorded one.

#### Scenario: Omitted store
- **WHEN** a run lists a `vectordb` entry with no `derivative_store`
- **THEN** no vector store is returned for that entry and no error is raised

### Requirement: Embedding conflicts are reported
When a vector store is recorded more than once in the latest runs, by several flows or by one, with different embedding `model_id` values or different `dimension_size` values, the resolver SHALL return the newest occurrence and SHALL add one conflict per differing property to `conflicts`, naming the provider and the kind (`embedding_model` or `embedding_dimension`) and not the model, index, or path.

#### Scenario: Model differs across flows
- **WHEN** two flows write the same index with embedding models `a` and `b`
- **THEN** the newest model is returned and one `embedding_model` conflict is reported

#### Scenario: Model differs inside one flow
- **WHEN** one flow has two `vectordb` nodes that write the same index with embedding models `a` and `b`
- **THEN** one `embedding_model` conflict is reported, because the index holds vectors of both models

#### Scenario: Identical across flows
- **WHEN** two flows write the same index with the same model and dimension
- **THEN** no conflict is reported

### Requirement: Unknown embedding values are not conflicts
The resolver SHALL compare a `model_id` or `dimension_size` only when both occurrences hold a value. A null value, or an occurrence with no embedding, SHALL NOT produce a conflict.

#### Scenario: Dimension recorded by one flow only
- **WHEN** two flows write the same index with the same model, one with dimension 768 and one with a null dimension
- **THEN** no conflict is reported and the newest occurrence is returned unchanged

#### Scenario: Newest value unknown and older values differ
- **WHEN** three flows write the same index, the newest with a null dimension and the others with 768 and 1024
- **THEN** one `embedding_dimension` conflict is reported

#### Scenario: Embedding recorded by one flow only
- **WHEN** two flows write the same index and only one of them records an embedding
- **THEN** no conflict is reported

### Requirement: Vector store is paired with its embedding model
For each `vectordb` entry the resolver SHALL select an `embeddings` entry of the same run. When the entry's `feature_mappings` is non-empty, it SHALL take the first embeddings entry whose `feature` equals the `feature_name` of a mapping item. Otherwise it SHALL take the last `embeddings` entry that precedes the `vectordb` entry in the run's operator order. A store with no embeddings entry SHALL be returned with a null embedding.

#### Scenario: Mapped feature selects the embedding
- **WHEN** a run lists two embeddings entries with features `emb_a` and `emb_b` and the vectordb mapping names `emb_b`
- **THEN** the store's embedding is the one with feature `emb_b`

#### Scenario: Nearest preceding embedding
- **WHEN** the vectordb entry has no mappings and one embeddings entry precedes it
- **THEN** that entry supplies the embedding type, provider, `model_id`, and `dimension_size`

#### Scenario: Two embedding models behind one vectordb
- **WHEN** one `vectordb` maps both `embeddings` (written by model 1) and `embeddings_alt` (written by model 2), as in `sample_flows/advanced/branching_dual_embeddings_with_ingest_report.json`
- **THEN** the store is paired with the first listed embeddings entry whose feature is mapped, model 2's vectors in the same index are not represented, and retrieval searches only the paired model's vector column

#### Scenario: Document set between embeddings and vectordb
- **WHEN** the flow is embeddings, document set, then vectordb
- **THEN** the store is paired with the embeddings entry

#### Scenario: No embeddings entry
- **WHEN** a run lists a vectordb entry and no embeddings entry
- **THEN** the store has a null embedding

### Requirement: Column mapping from explicit feature mappings
The resolver SHALL set the store's `column_mapping` keys `document_id`, `document_name`, `text`, `vector`, `sparse`, and `allowed_users` to the `mapped_column_name` of the explicit mapping item whose `feature_name` is respectively `id`, `name`, `content`, the paired embedding's `feature`, `sparse_embeddings`, and `allowed_users`. A key without such an item SHALL be null. The resolver SHALL NOT compute default column names or use an embedding's `feature` as an index column.

#### Scenario: Explicit mappings
- **WHEN** a vectordb maps `id` to `doc_id`, `embeddings` to `vec`, and `allowed_users` to `acl`
- **THEN** the store reports `document_id` `doc_id`, `vector` `vec`, `allowed_users` `acl`, and null `text` and `sparse`

#### Scenario: No mappings recorded
- **WHEN** the card records `feature_mappings` as null for the vectordb
- **THEN** every `column_mapping` key is null and the store is correlatable

#### Scenario: Embedding feature is not an index column
- **WHEN** the paired embedding's `feature` is `embeddings` and no mapping names it
- **THEN** `column_mapping.vector` is null

### Requirement: Correlatable flag
A store SHALL be `correlatable` unless explicit feature mappings exist and none maps `id`.

#### Scenario: Mappings without id
- **WHEN** explicit mappings exist and none maps `id`
- **THEN** the store is not correlatable

### Requirement: Sparse mode and provider from the card
A resolved vector store SHALL carry `add_sparse_vector` and `similarity` from the card's derivative store, and its embedding SHALL carry `embedding_type`, `provider`, `model_id`, and `dimension_size` from the paired embeddings entry. A value the card holds as null SHALL stay null in the derivative and SHALL NOT be replaced by a default.

#### Scenario: Provider recorded
- **WHEN** the paired embeddings entry has type `dense`, provider `watsonx`, model `m1`, and dimension 768
- **THEN** the store's embedding shows type `dense`, provider `watsonx`, model `m1`, and dimension 768

#### Scenario: Enterprise-shaped card
- **WHEN** a card has embeddings without `provider` and a derivative store without `add_sparse_vector` and `similarity`
- **THEN** all three are null in the derivative

#### Scenario: Similarity recorded
- **WHEN** the card records `similarity` `cosine` for a store
- **THEN** the resolved vector store shows `similarity` `cosine`

### Requirement: ACL state fails closed
The resolver SHALL set `acl_state` to `protected` when the card's `propagate_source_acls` is true, `unprotected` when it is false, and `unknown` when it is null or the set has no card. It SHALL set `acl_protected` to true for `protected` and `unknown`, and to false only for `unprotected`.

#### Scenario: Card says true
- **WHEN** `propagate_source_acls` is true
- **THEN** `acl_state` is `protected` and `acl_protected` is true

#### Scenario: Card says false
- **WHEN** `propagate_source_acls` is false
- **THEN** `acl_state` is `unprotected` and `acl_protected` is false

#### Scenario: Never recorded
- **WHEN** `propagate_source_acls` is null
- **THEN** `acl_state` is `unknown` and `acl_protected` is true

### Requirement: Descriptive hints are passed through
The resolver SHALL return the card's `purpose`, `summary`, and `language` unchanged, or null when absent.

#### Scenario: Hints available
- **WHEN** the card has a `purpose` and a `summary`
- **THEN** the derivative carries both

### Requirement: Timestamp is never newer than the card
Each derivative SHALL carry the document set's `updated_at`. That value SHALL NOT be newer than the card the derivative was resolved from, so a consumer that caches by `updated_at` cannot keep an old card under a new timestamp.

#### Scenario: Card written during resolution
- **WHEN** a run is recorded on the card while the derivatives are being resolved
- **THEN** the derivative does not combine the earlier card with the later `updated_at`

### Requirement: Deleted document sets are omitted from a library
`list_for_library` SHALL omit an associated document set that no longer exists and SHALL return the derivatives of the others in library order. Any other error SHALL be raised.

#### Scenario: One associated set was deleted
- **WHEN** a library lists three document sets and the second one was deleted
- **THEN** the derivatives of the first and third are returned, in that order, and no error is raised

### Requirement: Derivative resolver port
The domain SHALL define `DerivativeResolverPort` with `list_for_library(*, library_id)` and `get_for_document_set(*, document_set_id)`. The library call SHALL return the derivatives of the library's document sets in the library's `document_set_ids` order. Consumers MUST depend on the port and MUST NOT depend on the data card service, document set repositories, or adapters. The port SHALL NOT be exposed over REST by this capability.

#### Scenario: Library resolved in order
- **WHEN** a consumer calls `list_for_library` for a library with three document sets
- **THEN** it receives three derivatives in the library's `document_set_ids` order

#### Scenario: Unknown document set
- **WHEN** `get_for_document_set` is called with an id that does not exist
- **THEN** it raises `DocpipeException` with status 404 and error code `DOCUMENT_SET_NOT_FOUND`

#### Scenario: Unknown library
- **WHEN** `list_for_library` is called with an id that does not exist
- **THEN** it raises `DocpipeException` with status 404 and error code `DOCUMENT_LIBRARY_NOT_FOUND`
