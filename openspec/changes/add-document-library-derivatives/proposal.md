# Proposal

## Why

`add-document-set-data-card` gives every document set a provenance record: which flows and runs wrote it, which
embedding model and vector index its chunks went to, and which cluster connection that index lives on. The card is a log
of *runs*. It is nested by flow, job, and run, it can hold several flows that disagree, and each vector store's embedding
model sits in a different operator entry than the store itself. Nobody can read "where is this document set's searchable
data" straight off the card.

The planned retrieval service (`add-retrieval-service`) needs a resolved, credential-free answer per document set
without walking cards itself. Separately, the `is_derivative_available` field on the document sets of a library is read
from user-owned `metadata`, so it is always `null` unless someone set it by hand.

This change turns the data card into that answer behind a domain port, and fixes the two library listing fields. It is
phase 2 of the four-change stack. It builds on the data card only: it records nothing, it adds no operator or
orchestrator hook, and it stores no second copy of the facts.

**Layer:** backend-only. No frontend, routing, BFF, or Redux changes.

**Depends on:** `add-document-set-data-card` (the card model, its recording, and the facts this change reads:
`derivative_store` including `connection`, `feature_mappings`, `embeddings[].provider`, `add_sparse_vector`, and the
three-state `propagate_source_acls`). **Used by:** `add-retrieval-service`, through `DerivativeResolverPort`.

## What Changes

- **Derivative domain model** (pure Python, no framework imports): `DocumentSetDerivative` with `document_set_id`,
  `updated_at`, `vector_stores`, `acl_state`, `acl_protected`, descriptive hints (`purpose`, `summary`, `language`), and `conflicts`. It is computed from
  a document set's card and record at read time. Nothing is persisted.
- **`DerivativeResolverPort`** (domain port) and **`DerivativeQueryService`** (application). The service reads the card
  through a small `DataCardSourcePort`, so the derivatives code never imports document set internals or adapters. The
  retrieval service depends on the resolver port only.
- **Resolution rules**, one deterministic function from card to derivatives:
  - take the latest run of each flow, union their `vectordb` entries, and return each store once, keyed by provider,
    connection, and path;
  - carry the card's `connection` label unchanged, so two clusters of one provider stay distinct;
  - pair each vector store with its embedding model by the recorded `feature_mappings`, or, with no mappings, by the
    nearest preceding `embeddings` entry;
  - turn `feature_mappings` into a `column_mapping` (document id, text, vector, sparse, `allowed_users` columns) and a
    `correlatable` flag;
  - report `conflicts` when one store is recorded with different embedding models or dimensions;
  - map the three-state `propagate_source_acls` to `acl_state` (`protected`, `unprotected`, `unknown`) and a fail-closed
    `acl_protected` (true unless the card says false).
- **Document library listing.** `GET /api/v1/document-libraries/{library_id}/document-sets` now reports
  `is_derivative_available` computed from the derivatives and `propagate_source_acls` from the card, both ignoring
  `metadata`. The response shape does not change.

**Breaking behaviour (listing only).** A client that set `is_derivative_available` or `propagate_source_acls` in a
document set's `metadata` by hand now sees the card-derived value (`false` and `null` when no run was recorded). Mention
this in the release notes. No other route changes.

Document sets without a card, and libraries created before the data card existed, return empty derivatives,
`acl_state` `unknown`, and `is_derivative_available` false.

## Capabilities

### New Capabilities

- `backend/derivative-resolution`: how a data card becomes derivatives (latest run per flow, union and de-duplication,
  connection labels, embedding pairing, column mapping, conflicts, ACL state), plus the `DerivativeResolverPort`
  contract.

### Modified Capabilities

- `backend/document-libraries-api`: the document sets listed for a library report `is_derivative_available` and
  `propagate_source_acls` from the card.

## Non-goals

- **No recording.** The card is written by `add-document-set-data-card`. This change adds no recorder, no composite
  lifecycle observer, no change to the orchestrator, and no `DocumentSet.metadata` key. A derivative missing from the
  card (for example a `vectordb` on a sibling branch) is a gap in the card, not something this change patches.
- **No REST routes for derivatives.** A `GET .../derivatives` view for a document set or a library, with pagination
  bookmarks and a redacted DTO, is deferred. Nothing needs it yet, and without it the resolver output never leaves the
  process, so no redaction layer is required. It can be added later as an additive change on top of the same port.
- **No entity tables or correlation records.** `entity_store` nodes are not recorded in the card (see the data card
  change), so there is nothing to resolve. Correlation of vector hits with SQL rows is done by the consumer through the
  document id.
- **No write or delete API** for derivatives, and no backfill for document sets without a card.
- **No retrieval, search, or SQL execution** (see `add-retrieval-service`).
- **No `include=derivatives` expansion** on existing document set or library responses.
- **No frontend** page or Redux slice.
- **No new tables, migrations, error codes, or dependencies.**

## Impact

- New: `src/docpipe/core/assets/derivatives/{domain,application,adapters}/`.
- Changed: `src/docpipe/api/dependencies.py` (resolver provider), `src/docpipe/api/routes/document_libraries.py`
  (the document-sets listing fields).
- Dependencies: none.
- Docs: `docs/guides/USER_GUIDE_DOCUMENT_LIBRARIES.md` (the two listing examples) and a short section in
  `docs/guides/DOCUMENT_SET_DATA_CARD.md` that explains how the card is read.
