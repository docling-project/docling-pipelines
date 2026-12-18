# Tasks

## 1. Implementation

- [x] 1.1 Route: honour `delete_library()` result (404), pass `name`
  filter to `list_libraries()`, build `documents.size` instead of
  `size_bytes`.
- [x] 1.2 Dependencies: inject the document set service into
  `get_document_library_service()`.
- [x] 1.3 Service/domain: case-insensitive `name` filter before
  pagination; not-in-library removal raises 400 invalid-data.
- [x] 1.4 Repositories: DuckDB/Postgres `update()` name conflict raises
  `AssetAlreadyExistsException` (409); register `DocumentLibrary`
  error-code mappings.

## 2. Tests

- [x] 2.1 Route regression tests for all six deviations in
  `tests/unit/api/routes/test_document_libraries_routes.py`.
- [x] 2.2 Update service/repository/dependency tests that pinned the old
  404/400 behaviour.
- [x] 2.3 Run the narrow document-libraries test files.

## 3. Spec hand-off

- [x] 3.1 Run `openspec validate fix-document-libraries-spec-conformance
  --strict`.
- [ ] 3.2 After review and passing tests, run
  `openspec archive fix-document-libraries-spec-conformance`.
