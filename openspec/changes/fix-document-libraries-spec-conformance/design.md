# Design

## Context

Each deviation was reproduced with route tests against the production
`DocumentLibraryService` on a real DuckDB file (issues #291/#296). The
live spec already requires the correct status codes, so this change is a
conformance fix; only the name-filter semantics (case-insensitive,
before pagination) and the `documents.size` field are clarified in the
delta.

## Decisions

- Delete: keep `DocumentLibraryService.delete_library()` returning a
  boolean (its documented contract, covered by service tests) and raise
  the documented 404 in the route when it returns `False`.
- Name filter: filter in `DocumentLibraryService.list_libraries()` on the
  full list, then paginate, matching the flows/projects `name_filter`
  precedent (case-insensitive substring). Repository-level pagination is
  unchanged when no filter is given.
- Unknown sets: inject `get_document_set_service()` into
  `get_document_library_service()` so the existing existence check in
  `add_document_sets_bulk` runs in production wiring.
- Not-in-library removal: the domain model raises 400
  `DOCUMENT_LIBRARY_INVALID_DATA`; the bulk-remove generic wrap uses the
  same code/status instead of 404 `document_set_not_found`.
- Rename conflict: raise `AssetAlreadyExistsException` from the DuckDB
  and Postgres repository `update()` name checks (mirroring `save()`),
  and register the `DocumentLibrary` error-code mappings that were left
  as TODO comments.
