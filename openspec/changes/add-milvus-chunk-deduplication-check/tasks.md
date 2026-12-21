# Tasks - Milvus Chunk Deduplication Check

- [x] Task 1.1: Inspect existing VectorStore abstraction and Milvus implementation details [backend] (1 hour)
- [x] Task 1.2: Identify the appropriate duplicate-check integration point (inside MilvusAdapter.index_documents) [backend] (1 hour)
- [ ] Task 2.1: Implement in-memory cache and chunk existence check logic in `MilvusAdapter` [backend] (2 hours)
- [ ] Task 2.2: Implement chunk filtering in `MilvusAdapter.index_documents()` before insertion [backend] (2 hours)
- [ ] Task 2.3: Preserve existing insertion behavior for new and modified chunks with aligned metric counts [backend] (2 hours)
- [ ] Task 3.1: Add unit tests verifying deduplication filtering and metric reporting in `tests/unit/operators/vectordb/test_milvus_adapter.py` [backend] (2 hours)
- [ ] Task 3.2: Add batch duplicate detection tests simulating partial duplication in a single batch [backend] (1.5 hours)
- [ ] Task 3.3: Add Milvus integration tests or verify via existing test integration scripts [backend] (2 hours)
- [ ] Task 4.1: Run full regression test suite (pytest) and verify linting/formatting with ruff [backend] (1 hour)
- [ ] Task 4.2: Validate and archive the OpenSpec change [backend] (0.5 hours)
