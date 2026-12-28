# Proposal

## Why

A flow with `entity_store` writes its extracted entities to tables such as `entity_Invoice` and
`entity_Invoice_line_items`. They are derived from the documents of a set in the same way as a vector index, but the
data card only records the index. Nobody can see from a document set which entity tables belong to it.

`add-document-set-data-card` left this out because nothing used it. The document set page now shows the outputs.

## What Changes

- The entry of an `entity_store` node in the data card gets a `derivative_store`. Its `name` is the backend, and its new
  `entities` list holds the name and path of each table that the documents of this set are written to.
- An `entity_store` node after the `document_set` node is listed as well, as a `vectordb` node is today.

**Layers affected:** backend only. The document set page shows the tables as part of `add-document-library-pages`.

**Affected REST routes:** `GET` and `PATCH /api/v1/document-sets/{document_set_id}/data-card` return the new
`entities` list in `derivative_store`. The change is additive.

**Affected operators:** `document_set` records the tables. `entity_store` stores the same data as before.

**Affected storage adapters:** none. A card without the field loads with an empty list.

## Capabilities

### Modified Capabilities

- `backend/document-set-data-card`: entity tables of an `entity_store` node.

## Non-goals

- **No retrieval from these tables.** That is `add-retrieval-entity-tables`.
- **No entity tables in the derivatives of a library.** That list tells retrieval which vector indexes to search.
- **No connection settings.** The card names the backend, never a host or a file path.
