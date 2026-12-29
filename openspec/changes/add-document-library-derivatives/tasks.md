# Tasks

Prerequisite: `add-document-set-data-card` is implemented, so the card records `derivative_store` (including
`connection`), `feature_mappings`, `embeddings[].type`, `embeddings[].provider`, `add_sparse_vector`, and the three-state
`propagate_source_acls`.

## 1. Domain

- [x] 1.1 [backend] Add derivative dataclasses in `core/assets/derivatives/domain/models/derivative.py` (`DocumentSetDerivative` including `document_set_id` and `updated_at`, `VectorStoreDerivative` incl. `connection` and `correlatable`, `EmbeddingSpec` (`embedding_type`, `provider`, `model_id`, `dimension_size`), `ColumnMapping`, `DerivativeConflict`, `AclState`) with no framework imports. Verify: `uv run python -c "import docpipe.core.assets.derivatives.domain.models.derivative"` succeeds.
- [x] 1.2 [backend] Add `DerivativeResolverPort` (`list_for_library`, `get_for_document_set`) and `DataCardSourcePort` (`get_card`, `get_updated_at`, `list_document_set_ids`) ABCs in `domain/ports/`. Verify: `uv run mypy src/docpipe/core/assets/derivatives` passes.

## 2. Resolution

- [x] 2.1 [backend] Implement `DerivativeResolution` as `@staticmethod`, keyword-only functions: latest run per flow, union and de-duplication keyed by provider, connection, and path, newest wins, connection carried unchanged. Verify: unit tests for older run ignored, two flows, same store twice, same index on two connections.
- [x] 2.2 [backend] Implement conflict detection (`embedding_model`, `embedding_dimension`) carrying provider and kind only. Compare only values that are both known. Verify: unit tests for differing model, differing dimension, identical, null against a known dimension, a null newest value with differing older ones, and an embedding on one side only.
- [x] 2.3 [backend] Implement embedding pairing (by `feature_mappings`, else nearest preceding `embeddings` entry, else null). Verify: unit tests for each rule, an embedding after the document set, and no embeddings entry.
- [x] 2.4 [backend] Implement `column_mapping` from explicit mapping items only (no defaults, no embedding `feature` fallback) and `correlatable`. Verify: unit tests for explicit mappings, null mappings, embedding feature not used as a column, and mappings without `id`.
- [x] 2.5 [backend] Implement `acl_state` and fail-closed `acl_protected`, and pass `purpose`, `summary`, `language` through. Verify: unit tests for the three ACL states and a set without a card.
- [x] 2.6 [backend] Add an enterprise-shaped card test (null `provider`, null `add_sparse_vector`, null `connection`, missing fields) and a test that `metadata` keys are ignored. Verify: `uv run pytest tests/unit/core/assets/derivatives -q` passes.

## 3. Query service and adapter

- [x] 3.1 [backend] Implement `DerivativeQueryService` (implements `DerivativeResolverPort`; raises `DocpipeException` with status 404 and `ErrorCode.DOCUMENT_SET_NOT_FOUND` / `ErrorCode.DOCUMENT_LIBRARY_NOT_FOUND`; populates `document_set_id` and `updated_at`, which is never newer than the card; keeps library order; omits deleted sets). Verify: unit tests with a fake `DataCardSourcePort` for order, unknown set, unknown library, a set without a card, a card written between the two reads, and a deleted set in a library.
- [x] 3.2 [backend] Implement the `DataCardSourcePort` adapter over `DataCardService`, `DocumentSetService`, and `DocumentLibraryService`. Verify: an adapter test against the local asset repositories.
- [x] 3.3 [backend] Wire the resolver provider in `api/dependencies.py`; the application layer imports no adapter. Verify: `grep -rn "adapters" src/docpipe/core/assets/derivatives/application` returns nothing.

## 4. Library listing

- [x] 4.1 [backend] Change `GET /document-libraries/{library_id}/document-sets` in `api/routes/document_libraries.py` so `is_derivative_available` comes from the resolver and `propagate_source_acls` from the card, both ignoring `metadata`, without changing the response shape. Verify: `uv run pytest tests/unit/api/routes -k document_libraries -q` passes.
- [x] 4.2 [backend] Add API tests for the five listing scenarios: derivative availability from the card, metadata not deciding availability, ACL value from the card, a null card value ignoring the metadata value, and a set without a card. Verify: the new tests pass.

## 5. Docs

- [x] 5.1 [backend] Update the two `is_derivative_available` examples in `docs/guides/USER_GUIDE_DOCUMENT_LIBRARIES.md` and add a short note on the listing behaviour change. Verify: links are relative and code fences have language tags.
- [x] 5.2 [backend] Add a section to `docs/guides/DOCUMENT_SET_DATA_CARD.md` on how the card is resolved into derivatives (latest run, connection label, ACL state). Verify: the section links to nothing outside `docs/`.

## 5a. Similarity

- [x] 5a.1 [backend] Carry `similarity` from the card to `VectorStoreDerivative`. Verify: resolver tests for a recorded and a null value.

## 6. Validation

- [x] 6.1 [backend] `uv run ruff check --fix .`
- [x] 6.2 [backend] `uv run mypy .`
- [x] 6.3 [backend] `uv run pytest tests/unit -m "unit and not integration"`
- [x] 6.4 [backend] `openspec validate add-document-library-derivatives --strict`
