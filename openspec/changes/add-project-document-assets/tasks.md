# Tasks

## 1. Libraries

- [x] 1.1 [backend] Add `container_id` to the library model, its service, the DTOs and the mapper. Verify: a library created with a project returns it, and one without a project can be moved into one.
- [x] 1.2 [backend] Add the `container_id` filter to the list. Verify: route tests with two projects, with a page, and with a malformed ID.

## 2. Document sets

- [x] 2.1 [backend] Add the `flow_ids` filter to `DocumentSetService.list_document_sets`. Verify: a unit test with a set of two flows, one of another flow, and one without a data card.
- [x] 2.2 [backend] Add the `container_id` filter to the route. Verify: a route test that the flows of the project are passed on.

## 3. Validation

- [x] 3.1 [backend] `ruff check`, `mypy`, the unit tests of the changed folders, and `pre-commit` on the branch.
- [x] 3.2 [backend] `openspec validate add-project-document-assets --strict`
