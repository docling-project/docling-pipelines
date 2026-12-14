# Design

## Context

Docling Pipelines ingests documents into `pa.Table` batches via `IngestSourceOperator` and executes both batch flows (`DocpipeFlowManager`) and single-event flows (`StreamingOrchestrator`). Supporting Slack as a live RAG knowledge source requires:
1. A Slack source adapter under `IngestSourceOperator` that works in both batch channel-history mode and single-thread streaming mode.
2. Context propagation in `StreamingOrchestrator`'s `FlowBuilder` so `extract_operator` can lazily download Slack file attachments (`files:read`) just as in batch orchestration.
3. Milvus connection/lifecycle fixes (`resolve_env_var` for `database`, OpenMP/gRPC hardening for Milvus Lite, and `load_collection()` before stale-chunk cleanup).
4. A reference Socket Mode / polling / one-shot RAG bot (`examples/slack_rag_bot.py`) that handles multi-channel concurrency, auto-backfill on invite, and bounded corrective RAG.

## Goals / Non-Goals

**Goals:**
- Provide a reusable `slack` ingest source provider conforming to `IngestSourceOperator` and `SECRET_FIELDS`.
- Support both local Milvus Lite (zero-infra demo) and standalone Milvus (shared/production).
- Keep Socket Mode responsive across multiple active channels by decoupling heavy backfills from concurrent Q&A workers.
- Improve recall on terse or truncated Slack threads without penalizing high-confidence fast-path latency.

**Non-Goals:**
- Frontend UI/canvas components, REST API endpoints, or Redux state slices.
- Distributed multi-pod Slack Socket Mode coordination or persistent backfill job queues.
- Adding `trust_remote_code=True` or `einops` dependencies for custom HuggingFace embedding architectures.

## Decisions

### 1. Adapter & Orchestrator Layering (Backend Boundaries)
- **Ingest adapter (`src/docpipe/core/operators/ingest/adapters/outbound/sources/slack/`):** `SlackSourceConfig` (Pydantic model with `SECRET_FIELDS = ("api_token",)`) and `SlackSourceAdapter` implement the outbound source port consumed by `IngestSourceOperator` (`ADAPTER_MANAGED_PROVIDERS`).
- **Lineage (`src/docpipe/core/lineage/dataset_naming.py`):** `_slack_info` maps `slack` provider configs to `LineageConstants.NAMESPACE_SLACK` and normalized channel names/IDs.
- **Streaming context (`src/docpipe/core/orchestration/streaming/graph/flow_builder.py`):** `FlowBuilder` injects non-secret `ingest_source` facts (`AbstractOrchestrator._ingest_source_facts`) and `FLOW_DEFINITION` into downstream node configs, matching `PythonOrchestrator` without leaking resolved secrets.
- **VectorDB (`src/docpipe/core/operators/vectordb/adapters/outbound/milvus/`):** `MilvusAdapter` resolves `database` via `resolve_env_var`; `MilvusClient` initializes PyTorch OpenMP before Milvus Lite `faiss` and sets `MILVUS_LITE_GRPC_OPTIONS`; `MilvusIndexManager` loads existing collections before stale-chunk lookup.

### 2. Thread Grouping & Single-Thread Streaming Ref
- **Decision:** Group Slack messages by `thread` (`slack://<channel_id>/thread/<thread_ts>`) by default, and also support `channel_day` and `message` modes plus shared-file documents.
- **Rationale:** Slack conversations split context across parent messages and replies. Grouping by thread keeps Q&A context intact, while `slack://<channel_id>/thread/<thread_ts>` lets Socket Mode re-ingest just the active thread through `StreamingOrchestrator` with `force_ingest=true` and `MilvusIndexManager` stale-chunk cleanup.

### 3. Dedicated Backfill Thread + Concurrent Q&A Pool
- **Decision:** `_SlackSocketBot` runs channel backfills (`_backfill` via `DocpipeFlowManager`) sequentially on a single daemon thread (`slack-backfill`) while dispatching `ask` jobs to a `ThreadPoolExecutor` (`--ask-workers`, default `4`).
- **Rationale:** Running Docling extraction and embeddings for 2–3 large channels concurrently would contend on CPU/RAM and block `@mention` replies. Serializing backfills while parallelizing Q&A keeps latency predictable. For standalone Milvus (`http(s)://`), `self._milvus` stays open concurrently; for local Milvus Lite, `self._milvus_lock` serializes closing/reopening the `.db` file around `DocpipeFlowManager.execute()`.

### 4. Embedding Model (`BAAI/bge-base-en-v1.5`) & 2-Tier Corrective RAG with Sibling Expansion
- **Decision:** Default to `BAAI/bge-base-en-v1.5` (512 tokens, 768-dim) with `chunk_size: 512` in `HybridChunker`, and gate corrective RAG (`--corrective-rag`) behind 0-hit (Trigger A) or `medium`/`low`-confidence (Trigger B) results.
- **Rationale:** `all-MiniLM-L6-v2` silently truncates at 256 tokens (cutting 512-token chunks in half), whereas `BAAI/bge-base-en-v1.5` matches 512 tokens natively on CPU without `trust_remote_code`. Keeping chunks at 512 tokens and expanding up to 6 same-thread sibling chunks on Trigger B ("small-to-big" retrieval) preserves sharp vector matches while recovering full thread context, and grouping excerpts by `=== Slack Thread N ===` in `_build_synthesis_prompt` prevents cross-thread conflation.

## Risks / Trade-offs

- **Missing `groups:history` OAuth scope:** Private channel listing (`groups:read`) works without `groups:history`, so `_list_bot_channels` falls back cleanly on `missing_scope` errors, while private channel history ingestion requires `groups:history` to be granted in Slack.
- **Prompt injection via Slack messages:** Retrieved Slack text is untrusted user input. Prompts instruct DAM/Bob not to call tools or read files, Bob runs in an isolated temp workspace with tool groups disabled (`--disable-tool-groups`), and DAM docs recommend an agent without write/action tools.
- **Re-indexing requirement on embedding model upgrade:** Switching from 384-dim `all-MiniLM-L6-v2` to 768-dim `BAAI/bge-base-en-v1.5` requires dropping old collections and clearing local DuckDB incremental metadata so startup auto-backfill re-indexes cleanly.
