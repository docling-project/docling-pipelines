# Proposal

## Why

The `/document-libraries` routes deviate from
`openspec/specs/backend/document-libraries-api/spec.md` in six places
(issues #291 and #296): deleting an unknown library returns 204 instead of
404, the `name` list filter is ignored, adding an unknown document set
returns 204 instead of 404, removing a set that is not in the library
returns 404 instead of 400, renaming a library to an existing name returns
400 instead of 409, and `documents.size` is always null when listing a
library's document sets.

## What Changes

- `DELETE /document-libraries/{id}` returns 404
  (`document_library_not_found`) when nothing was deleted. The storage
  cause was already fixed by the DuckDB key-value `DELETE ... RETURNING`
  change; the route now honours the service result.
- `GET /document-libraries?name=...` applies a case-insensitive partial
  name filter before pagination instead of ignoring the parameter.
- `PUT /document-libraries/{id}/document-sets` with an unknown document
  set returns 404: `get_document_library_service()` now injects the
  document set service so the existence check runs.
- `DELETE /document-libraries/{id}/document-sets` for a set that is not in
  the library returns 400 (`document_library_invalid_data`).
- `PATCH /document-libraries/{id}` rename to an existing name returns 409:
  the DuckDB and Postgres asset repositories raise
  `AssetAlreadyExistsException` (delete/update name conflict) instead of
  `AssetInvalidDataException`.
- `GET /document-libraries/{id}/document-sets` populates `documents.size`
  (was built as `size_bytes`, which the `Document` DTO drops).

## Impact

- Capabilities: `backend/document-libraries-api`.
- Behavior changes restore the status codes and fields the live spec
  already requires; no request/response schemas change.
- The rename-conflict exception change also affects other asset types
  using the DuckDB/Postgres repositories: a name conflict on `update()`
  is now 409 instead of 400, consistent with `save()`. The document-sets
  spec does not expose rename (`name` is not mutable there), so no
  document-sets behavior changes.
