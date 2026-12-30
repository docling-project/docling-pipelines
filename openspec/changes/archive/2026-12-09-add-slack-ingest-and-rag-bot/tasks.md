# Tasks

## 1. Slack Ingest Source Adapter & Lineage

- [x] 1.1 [backend] Add `slack` optional extra (`slack-sdk`) in `pyproject.toml` and `uv.lock`, and register `PROVIDER_SLACK` / `NAMESPACE_SLACK` constants in `src/docpipe/core/constants/constants.py`; verify `uv lock --check` and constant imports succeed.
- [x] 1.2 [backend] Implement `SlackSourceConfig` (`api_token` in `SECRET_FIELDS`) and `SlackSourceAdapter` (channel resolution, `thread`/`channel_day`/`message` grouping, shared-file extraction, and `slack://<channel_id>/thread/<thread_ts>` streaming refs) in `src/docpipe/core/operators/ingest/adapters/outbound/sources/slack/`, and wire into `IngestSourceOperator` and `dataset_naming.py`; verify unit tests in `tests/unit/core/operators/ingest/adapters/outbound/sources/slack/test_slack_adapter.py` pass.

## 2. Milvus & Streaming Orchestrator Fixes

- [x] 2.1 [backend] Resolve `${VAR}` for `database` in `MilvusAdapter`, add `init_torch_openmp_before_milvus_lite` and `MILVUS_LITE_GRPC_OPTIONS` in `MilvusClient`, and call `load_collection()` before stale-chunk lookup in `MilvusIndexManager`; verify `pytest tests/unit/operators/vectordb/test_milvus_*.py` passes.
- [x] 2.2 [backend] Propagate non-sensitive `ingest_source` facts and `flow_definition` in `StreamingOrchestrator` `FlowBuilder`; verify `pytest tests/unit/core/orchestration/streaming/test_streaming_orchestrator_corner_cases.py` passes.

## 3. Reference Slack RAG Bot, Sample Flows & Docs

- [x] 3.1 [backend] Implement `examples/slack_rag_bot.py` with Socket Mode (`--socket-mode`), polling (`--channel`), one-shot (`--ask`), per-channel Milvus collection routing (`--per-channel-collections`), DAM/IBM Bob synthesis, `BAAI/bge-base-en-v1.5` defaults, auto-backfill (`member_joined_channel` + startup catch-up), concurrent Q&A (`--ask-workers`), and 2-tier bounded corrective RAG with sibling-chunk expansion; verify `pytest tests/unit/examples/test_slack_rag_bot.py` passes.
- [x] 3.2 [backend] Add sample flows (`sample_flows/use_cases/slack_rag_milvus_{lite,standalone}.json`), supervisor script (`scripts/slack_bot.sh`), demo seeder (`scripts/seed_slack_demo.py`), Docker Compose helper (`deployments/docker/docker-compose.milvus-embed.yml`), and user guide (`docs/guides/SLACK_RAG_DEMO.md`) with `member_joined_channel` manifest and public DAM setup docs; verify flows compile via `DocpipeFlowManager` and docs contain no internal/testing channel names.

## 4. End-to-End Verification

- [x] 4.1 [backend] Run `ruff check`, `mypy`, `pre-commit run --from-ref origin/main --to-ref HEAD`, and `openspec validate add-slack-ingest-and-rag-bot --strict` and confirm zero errors.

## Workflow follow-up

- Since the implementation is already present on `feat/slack-ingest-rag`, run `/openspec-sync-specs` (or `/openspec-archive-change` once tasks are checked off) to merge the delta specs into `openspec/specs/backend/`.
