# backend/slack-rag-bot Specification

## Purpose
The reference Slack RAG bot ingests Slack channel history and live messages into Milvus (Milvus Lite or standalone Milvus) via `DocpipeFlowManager` and `StreamingOrchestrator`, routes per-channel collections, automatically backfills newly joined channels without blocking concurrent Q&A, synthesizes grounded answers via DAM or IBM Bob with two-stage confidence gating, and applies 2-tier bounded corrective RAG with same-thread sibling-chunk expansion.

## Requirements

### Requirement: Slack RAG bot execution modes and vector store backends
The Slack RAG bot SHALL support Socket Mode (`--socket-mode`), channel polling (`--channel`), and one-shot terminal/Slack querying (`--ask`, `--post-to-slack`), and SHALL connect to either local Milvus Lite (`.db` path) or standalone Milvus (`http(s)://` URI) using `BAAI/bge-base-en-v1.5` as the default embedding model.

#### Scenario: Socket Mode requires SLACK_APP_TOKEN
- **WHEN** the bot is started with `--socket-mode` without a valid `xapp-` `SLACK_APP_TOKEN` (`slack-sdk` is included in default dependencies)
- **THEN** startup fails fast with a clear configuration error explaining the missing token

#### Scenario: Standalone Milvus client defaults MILVUS_DATABASE
- **WHEN** the bot opens a standalone `http(s)://` Milvus URI without `MILVUS_DATABASE` set
- **THEN** it defaults `MILVUS_DATABASE` to `"default"` so downstream ingestion flows resolve `${MILVUS_DATABASE}` cleanly

### Requirement: Socket Mode live ingestion and per-channel collection routing
In Socket Mode, the bot SHALL acknowledge incoming `events_api` requests immediately, classify `message` and `app_mention` events to ingest non-mention channel threads via `StreamingOrchestrator` (`slack://<channel>/thread/<ts>`), answer explicit `@mention` and DM questions once (deduplicating `message` + `app_mention` pairs), and optionally route each channel to its own sanitized Milvus collection (`--per-channel-collections`).

#### Scenario: Duplicate message and app_mention events produce one answer
- **WHEN** Slack delivers both `message` and `app_mention` events for the same `@mention` message timestamp
- **THEN** the bot deduplicates by timestamp and posts exactly one threaded answer

#### Scenario: Per-channel collection routing maps channel names safely
- **WHEN** `--per-channel-collections` is enabled for channel `#engineering-incidents`
- **THEN** ingestion and retrieval target Milvus collection `engineering_incidents`, while DMs fall back to `--collection`

### Requirement: Automatic channel history backfill and concurrent Q&A
When `--auto-backfill` is enabled in Socket Mode, the bot SHALL trigger a background channel history backfill via `DocpipeFlowManager` when invited to a channel (`member_joined_channel`), catch up joined channels missing Milvus collections at startup when `--per-channel-collections` is enabled, run backfills on a dedicated sequential worker while dispatching `@mention`/DM answers concurrently (`--ask-workers`), and post start/completion status without chunk counts.

#### Scenario: Bot invite triggers background backfill without blocking Q&A
- **WHEN** the bot receives `member_joined_channel` for its own user ID
- **THEN** it queues a background backfill on the dedicated backfill thread, posts start and success messages mentioning successful message ingestion (without chunk counts), and continues answering `@mention` queries concurrently

#### Scenario: Other users joining a channel are ignored
- **WHEN** `member_joined_channel` is received for a user ID other than the bot's own user ID
- **THEN** no backfill is queued

### Requirement: Grounded answer synthesis with DAM or IBM Bob and confidence gating
The bot SHALL synthesize answers strictly from retrieved Slack excerpts via DAM (`dam run --json`, auto-selected when `dam` and `DAM_TOKEN` are available) or IBM Bob (`bob run --format json`), parse structured JSON output, cap final confidence at `min(retrieval_tier, llm_tier)`, and abstain safely when retrieval or LLM grounding is `low`.

#### Scenario: Low-confidence or empty retrieval abstains safely
- **WHEN** no chunks meet `min_score` or synthesis reports `answerable: false` / `confidence: "low"`
- **THEN** the bot returns the standard abstention message without fabricating facts or citations

### Requirement: Two-tier bounded corrective RAG with sibling-chunk expansion
When `--corrective-rag` is enabled, the bot SHALL finish `high`-confidence answers in a single LLM call; on 0 hits it SHALL perform at most one query-rewrite retrieval pass (including cross-channel fallback when `--per-channel-collections` is active), and on `low` or `medium` confidence it SHALL expand same-thread sibling chunks (`_expand_sibling_chunks`) and optionally retry retrieval once, grouping excerpts by Slack thread in the synthesis prompt to prevent cross-thread conflation.

#### Scenario: High-confidence first pass skips corrective retries
- **WHEN** pass-1 retrieval and synthesis yield `confidence: "high"` and `answerable: true`
- **THEN** the bot returns immediately with a single synthesis call and no sibling expansion or query rewrite

#### Scenario: Medium or low confidence expands same-thread sibling chunks
- **WHEN** pass-1 synthesis returns `medium` or `low` confidence for a truncated thread hit
- **THEN** the bot fetches sibling chunks for the top seed document(s), merges them, and performs at most one second synthesis call only if new chunks were added
