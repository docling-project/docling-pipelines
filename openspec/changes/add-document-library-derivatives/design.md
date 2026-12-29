# Design

## Context

`add-document-set-data-card` makes `DocumentSet.data_card` the one system-maintained provenance record. A card has
`flows[] -> details.jobs[] -> runs[] -> operators[]`. For each run it lists the flow's upstream operators and its
downstream `vectordb` sinks, each with allowlisted, credential-free details:

- `embeddings[]` entries: `type` (`dense` or `binary`), `provider`, `model_id`, `feature` (the source table column),
  `dimension_size`.
- `vectordb` entries: `derivative_store` with `name` (provider), `path` (index or collection), `connection` (optional
  cluster label), `add_sparse_vector`, and `feature_mappings` (the explicit `{feature_name, mapped_column_name}` items,
  or null).
- `propagate_source_acls`: true, false, or null (null until a run is recorded from a flow definition with usable nodes, or a curator sets it).

Operators within a run are ordered upstream to downstream, so an `embeddings` entry that feeds a `vectordb` entry
precedes it. The card records no hosts, credentials, or table names.

This change reads that card and nothing else. It adds no writer and no REST route. The only consumer is retrieval
(`add-retrieval-service`), which depends on `DerivativeResolverPort`.

## Goals / Non-Goals

Goals: a deterministic, credential-free description of what was derived from a document set and where; a resolver port
for in-process consumers; `is_derivative_available` and `propagate_source_acls` on the library listing that tell the
truth.

Non-goals: see the proposal.

## DDD layers

```text
core/assets/derivatives/
  domain/
    models/derivative.py            DocumentSetDerivative (incl. document_set_id, updated_at), VectorStoreDerivative,
                                    EmbeddingSpec, ColumnMapping, DerivativeConflict, AclState (dataclasses, no framework imports)
    ports/derivative_resolver.py    DerivativeResolverPort (ABC)  -- consumed by retrieval
    ports/data_card_source.py       DataCardSourcePort (ABC): get_card, get_updated_at, list_document_set_ids
  application/
    services/derivative_resolution.py     DerivativeResolution (pure, staticmethods: card -> DocumentSetDerivative)
    services/derivative_query_service.py  DerivativeQueryService (implements DerivativeResolverPort)
  adapters/
    data_card_source_adapter.py     DataCardSourcePort over DataCardService, DocumentSetService, DocumentLibraryService
api/routes/document_libraries.py (listing fields only)
```

Rules respected: application never imports adapters; the factory in `dependencies.py` wires the adapter; pure helpers
are `@staticmethod`; multi-parameter functions are keyword-only. The derivatives bounded context depends on the
document sets context only through `DataCardSourcePort`, so the data card service can change without touching
resolution.

## Decisions

### D1. Compute at read time, store nothing

The card already persists everything needed. Resolving on each call costs one card read per document set and avoids a
second copy that could drift from the card, a second writer, and a migration.

**Alternative rejected: persist a derivative record at flow completion** (the earlier version of this change). It
duplicated the card, needed a composite lifecycle observer and its own flow walk, and wrote into user-owned
`DocumentSet.metadata`, which `PATCH` replaces.

### D2. Latest run per flow, union, de-duplicate

`DerivativeResolution.resolve(*, card)` works in four steps.

1. **Select runs.** For each flow in `card.flows`, take the run with the greatest `executed_at` across all of its jobs.
   A run whose timestamp does not parse sorts as the oldest. A flow with no runs contributes nothing.
2. **Collect stores.** From each selected run, collect `vectordb` entries that carry a `derivative_store` with a
   provider and path.
3. **De-duplicate.** Order the collected stores by their run's `executed_at`, newest first. Vector stores are keyed by
   `(provider, connection, path)`, with a null connection as its own value. The first (newest) occurrence wins.
4. **Report conflicts.** If the occurrences of a vector store key hold more than one known embedding `model_id` or
   `dimension_size`, add a `DerivativeConflict(provider, kind)` where `kind` is `embedding_model` or
   `embedding_dimension`. The conflict carries no model names, index, or path. Null values are left out: a null means
   "not recorded", so null against 768 is a gap in one card entry, not a disagreement. All occurrences are compared, not
   only each one with the winner, so a null in the newest run does not hide a disagreement between older flows.

Only the latest run per flow is used because earlier runs of the same flow describe the same flow definition at an
earlier time. Using all runs would resurrect stores that were later renamed or removed.

A downstream sink that was listed in the card but has not run yet is still returned. The resolver reports what the flow
declared, as the card does. Consumers must treat an unreachable store as unavailable.

### D3. Pairing a vector store with its embedding model

The card keeps `embeddings[]` and `derivative_store` in separate operator entries. For each selected `vectordb` entry
the resolver picks the embedding as follows.

1. If the entry's `feature_mappings` is non-empty, take the first `embeddings` entry of the same run whose `feature`
   equals the `feature_name` of a mapping item. That item's `mapped_column_name` is the vector column.
2. Otherwise (no mappings, or no mapping item matches an embedding feature), take the nearest `embeddings` entry that
   precedes the `vectordb` entry in the run's `operators` order, that is, the last `embeddings` entry before it. The vector column is then unknown.
3. If the run has no `embeddings` entry, the store has no embedding and is returned with `embedding: null`. Retrieval
   cannot route a store without an embedding model, so it skips it.

When two embedding branches merge before a single `vectordb`, rule 1 picks the first listed embeddings entry whose feature the node maps, and rule 2 picks the
last listed. The other embedding is not represented. This is a documented limitation of one vector field per store.
`sample_flows/advanced/branching_dual_embeddings_with_ingest_report.json` is such a flow: two models write
`embeddings` and `embeddings_alt` into one index, and the store is paired with the model behind `embeddings`. Retrieval
searches that one vector column only. Pairing by the DAG edge that feeds the store is not done, because the card does not
record edges between nodes.

### D4. Column mapping and correlation flag

`column_mapping` is derived only from explicit `feature_mappings`, and each key is `null` when it cannot be identified.
The resolver never invents index column names. Consumers apply the `vectordb` operator defaults for nulls, except
`allowed_users`, which has no default.

| Key | Taken from the mapping item whose `feature_name` is |
|---|---|
| `document_id` | `id` |
| `document_name` | `name` |
| `text` | `content` |
| `vector` | the paired embedding's `feature` |
| `sparse` | `sparse_embeddings` |
| `allowed_users` | `allowed_users` |

`correlatable` is false when explicit mappings exist and none maps `id`, and true otherwise. With no mappings the
default `id` to `document_id` applies, so the store is correlatable and `document_id` is `null` in the mapping (a
consumer uses the default). Correlation between vector hits and SQL rows is performed by the consumer through the
document id, so no correlation record is built here.

### D5. ACL state

`acl_state` is `protected` when the card's `propagate_source_acls` is true, `unprotected` when it is false, and
`unknown` when it is null or when the document set has no card. `acl_protected` is `acl_state != unprotected`, so it is
true for unknown. This is the fail-closed reading a consumer needs: a set whose provenance was never recorded is not
assumed to be open. A curator can state the truth by `PATCH`ing `propagate_source_acls` on the data card.

### D6. Port shape and bounds

`DerivativeResolverPort.list_for_library(*, library_id)` returns every document set's derivatives in the library's
`document_set_ids` order, with no paging, because the one consumer fans out over the whole library and bounds that fan-out
itself (see `add-retrieval-service`). A paged variant can be added if a REST view returns later. Unknown IDs raise the
existing `DocpipeException` with status 404 and `ErrorCode.DOCUMENT_SET_NOT_FOUND` / `ErrorCode.DOCUMENT_LIBRARY_NOT_FOUND`.
Each `DocumentSetDerivative` carries `document_set_id` and `updated_at` (populated via `DataCardSourcePort`) so downstream
consumers (e.g. retrieval result cache) remain strictly behind `DerivativeResolverPort`.

`updated_at` is read before the card (or with it, in one read). The retrieval cache key contains `updated_at`. Reading the
card first could pair an old card with a new timestamp, and that entry would be served until its TTL expires. The opposite
mismatch, a new card with an old timestamp, only costs one cache miss.

Deleting a document set does not remove its id from the libraries that list it. `list_for_library` therefore omits ids
that no longer resolve and logs them, so one deleted set does not make a whole library unsearchable.
`get_for_document_set` still raises 404. The library listing route is not changed here: it already returns 404 for such a
library today, and unlinking on delete is a separate fix.

### D7. Library listing

`GET /document-libraries/{id}/document-sets` already builds a dict per document set. It changes two fields only:
`is_derivative_available` is true when the resolved derivative has at least one vector store, and
`propagate_source_acls` is the card's value. Both ignore `metadata`. The card value is null when no run was recorded,
and the listing reports that null rather than a metadata value. A metadata fallback would let the listing show
`false` for a set that retrieval still treats as protected, so the listing and the retrieval decision stay the same
function of the card. The response shape does not change. The cost is one card read per listed set.

## Risks / Trade-offs

| Risk | Mitigation |
|---|---|
| The card lacks a store (sibling-branch `vectordb`, a failed recording) | Retrieval sees only what the card holds, with `acl_state` `unknown` when nothing was recorded. The gap is owned by the data card change. |
| A run that failed after `document_set` still lists its downstream sink | Documented (D2). A consumer treats an unreachable store as unavailable. |
| Two flows write one store with different embedding models | `conflicts` on the derivative, newest wins. |
| `updated_at` is the card's last write, not the time a downstream store finished writing | A consumer that caches by `updated_at` can serve data that is slightly old. Documented (D2). The consumer bounds it with a TTL. |
| Several embedding branches feed one `vectordb` | Only one is represented (D3). Documented limitation. |
| Large library makes `list_for_library` slow | One card read per set. The consumer caps how many sets it fans out over. |
| Clients set `is_derivative_available` or `propagate_source_acls` in `metadata` by hand | They now read as the card says. Called out under breaking changes in the proposal and in release notes. |

## Migration

None. Existing document sets have no card, or an empty one, and resolve to empty derivatives with `acl_state`
`unknown`. Rollback is a revert; nothing is stored.

## Open questions

None blocking. Assumed: D2 latest-run-per-flow selection and D3 pairing rules.
