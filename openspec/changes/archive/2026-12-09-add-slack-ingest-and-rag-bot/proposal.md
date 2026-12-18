# Proposal

## Why

Organizations using Slack accumulate critical engineering decisions, incident postmortems, and shared documents across channels and threads that are difficult to search or synthesize. Docling Pipelines lacks a native Slack ingest source provider—along with the streaming context propagation and Milvus stability fixes needed for live ingestion—and an end-to-end reference Slack RAG bot demonstrating live channel ingestion, automatic channel backfill, and grounded Q&A.

## What Changes

- **Layer(s) affected:** **backend-only** (core operators, streaming orchestrator, lineage naming, and a reference CLI/Socket Mode example bot with sample flows and documentation; no frontend UI, routing, BFF proxy, or Redux slice changes).
- **Slack ingest source provider (`IngestSourceOperator`):**
  - Add `provider: "slack"` (`SlackSourceConfig`, `SlackSourceAdapter`) supporting public and private channel history ingestion, `thread` / `channel_day` / `message` grouping, bot-message and regex exclusion filters, shared-file extraction via Docling, and single-thread streaming references (`slack://<channel_id>/thread/<thread_ts>`).
  - Register `api_token` in `SECRET_FIELDS`, add the `slack` optional extra (`slack-sdk`) in `pyproject.toml`, and add Slack OpenLineage dataset naming in `dataset_naming.py`.
- **Milvus VectorDB adapter & client fixes (`VectorDBOperator`):**
  - Resolve `${VAR}` environment variable references in `MilvusAdapter` `database` configuration (matching `host`, `uri`, `token`, `username`, `password`).
  - Add `init_torch_openmp_before_milvus_lite()` and `MILVUS_LITE_GRPC_OPTIONS` (`grpc.keepalive_permit_without_calls: False`) in `MilvusClient` to prevent macOS OpenMP segfaults and idle gRPC GOAWAY disconnects.
  - Ensure `MilvusIndexManager` calls `load_collection()` before stale-chunk lookup on existing collections.
- **Streaming orchestrator context propagation (`StreamingOrchestrator`):**
  - Update `FlowBuilder` to inject non-secret `ingest_source` facts and the unresolved `flow_definition` into downstream node configurations so `extract_operator` can lazily fetch cloud/Slack attachments during streaming runs.
- **Reference Slack RAG bot (`examples/slack_rag_bot.py`):**
  - Provide Socket Mode (`--socket-mode`), polling (`--channel`), and one-shot (`--ask`) execution backed by Milvus Lite or standalone Milvus, `BAAI/bge-base-en-v1.5` default embeddings, and DAM (`@dam-agents/cli`) or IBM Bob CLI synthesis.
  - Add per-channel Milvus collection routing (`--per-channel-collections`), automatic channel backfill on `member_joined_channel` and startup catch-up (`--auto-backfill`), concurrent Q&A workers (`--ask-workers`), and 2-tier bounded corrective RAG with same-thread sibling-chunk expansion (`--corrective-rag`).

## Capabilities

### New Capabilities
- `backend/slack-rag-bot`: Reference Slack RAG bot supporting Socket Mode live ingestion, automatic channel history backfill, per-channel Milvus routing, DAM/IBM Bob grounded synthesis, concurrent Q&A, and 2-tier bounded corrective RAG with sibling-chunk expansion.

### Modified Capabilities
- `backend/ingest-source-operator`: Add the `slack` source provider (`SlackSourceConfig`, `SlackSourceAdapter`), thread/day/message grouping, shared-file extraction, `slack://` single-thread streaming refs, and Slack OpenLineage dataset naming.
- `backend/vectordb-operator`: Resolve `${VAR}` references for Milvus `database`, harden Milvus Lite OpenMP/gRPC lifecycle, and load existing collections before stale-chunk lookup.
- `backend/streaming-orchestrator`: Propagate non-secret `ingest_source` facts and unresolved `flow_definition` to downstream nodes in `FlowBuilder` for lazy attachment fetching.

## Non-goals

- Frontend UI components, Carbon Design System panels, Elyra Canvas nodes, `/ui` routing, BFF proxy routes, or Redux state slices.
- REST API endpoints (`/api/v1/*`) for managing Slack bot processes or Slack OAuth tokens.
- Multi-node distributed Slack bot clustering or persistent cross-process backfill queues.

## Impact

- **Affected operators & core modules:** `IngestSourceOperator` (`src/docpipe/core/operators/ingest/ingest_source.py`, `adapters/outbound/sources/slack/`), `VectorDBOperator` (`src/docpipe/core/operators/vectordb/adapters/outbound/milvus/{adapter,client,index_manager}.py`), `StreamingOrchestrator` (`src/docpipe/core/orchestration/streaming/graph/flow_builder.py`), `src/docpipe/core/constants/constants.py`, `src/docpipe/core/lineage/dataset_naming.py`.
- **Dependencies:** Adds optional `slack` extra (`slack-sdk`) in `pyproject.toml` and `uv.lock`.
- **Examples, scripts & docs:** `examples/slack_rag_bot.py`, `scripts/slack_bot.sh`, `scripts/seed_slack_demo.py`, `sample_flows/use_cases/slack_rag_milvus_{lite,standalone}.json`, `deployments/docker/docker-compose.milvus-embed.yml`, `docs/guides/SLACK_RAG_DEMO.md`, and unit tests.
