# Design

## D1: Take the table names from the documents

`entity_store` makes one table per key of the curated entities, so the flow definition does not contain the names. The
`document_set` operator receives the same documents with the same column. `EntityStoreOperator` gets one static method
that returns the table names for a table of documents, and `transform()` uses the same helpers. The rule for names
exists once.

The names are the tables that these documents are written to. When writing one of them fails, the node of the run
reports that error; the card still lists the table.

When `entity_curation` runs after the `document_set` node, the set does not receive the entities. The entry is then
listed without tables.

## D2: Batches of one run

A run in micro batches records the card once per batch, and each batch replaces the run entry. One batch can hold
invoices and the next one contracts. The tables of the earlier batches are therefore kept, per node.

## D3: Inside `derivative_store`

One `vectordb` node writes one index, but one `entity_store` node writes several tables. Both are data derived from the
documents, so both are in `derivative_store`, and the tables are a list in it with a name and a path each. `entities` is
null for a vector index.

Library derivatives only read `vectordb` entries, so retrieval does not mistake an entity table for an index.
