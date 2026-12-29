# Tasks

- [x] 1. [backend] Return the entity table names of a table of documents from `EntityStoreOperator`, with the helpers of `transform()`. Verify: a unit test that compares them with the tables that `transform()` creates.
- [x] 2. [backend] Add `entities` to the derivative store of the card and its response DTO. Verify: model tests for a round trip, an old card, and invalid values.
- [x] 3. [backend] Record the tables, list a downstream `entity_store` node, and keep the tables of earlier batches. Verify: unit tests of the builder and the service.
- [x] 4. [backend] Update the `document_set` README.
- [x] 5. [backend] `ruff check`, `mypy`, the unit tests of the changed folders, `pre-commit`, and `openspec validate record-entity-tables --strict`.
