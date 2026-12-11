#!/usr/bin/env python3
# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Seed the ``#read-history`` Slack channel with engineering Q&A threads for RAG testing.

Usage::

    .venv/bin/python scripts/seed_slack_demo.py
    .venv/bin/python scripts/seed_slack_demo.py --dry-run

Reads ``SLACK_API_TOKEN`` or ``SLACK_TOKEN`` from ``.env`` (via ``python-dotenv``)
without ever logging or printing the token value. Idempotently skips any thread
whose normalized root message text already exists in the target channel.
"""

from __future__ import annotations

import argparse
import html
import os
import re
import sys
import time
from dataclasses import dataclass
from typing import Any

import httpx
from dotenv import load_dotenv

from docpipe.utils.infrastructure.logging import get_logger, setup_logging

logger = get_logger()

DEFAULT_CHANNEL_NAME = "read-history"
DEFAULT_FALLBACK_CHANNEL_ID = "C0CNBG8A77C"
SLACK_API_BASE_URL = "https://slack.com/api"
HISTORY_LIMIT = 200
MAX_RATE_LIMIT_RETRIES = 3

_SLACK_LABELED_LINK_RE = re.compile(r"<(https?://[^|>]+)\|([^>]+)>")
_SLACK_BARE_LINK_RE = re.compile(r"<(https?://[^>]+)>")


@dataclass(frozen=True)
class DemoThread:
    """A Slack Q&A thread consisting of a root message and threaded replies."""

    topic: str
    root_message: str
    replies: tuple[str, ...]


@dataclass(frozen=True)
class SeedSummary:
    """Counts of threads and replies posted or skipped during a seed run."""

    channel_id: str
    posted_threads: int
    posted_replies: int
    skipped_threads: int
    skipped_replies: int


SEED_THREADS: tuple[DemoThread, ...] = (
    DemoThread(
        topic="Milvus Lite configuration & FLAT index requirement",
        root_message=(
            "[VectorDB / Milvus Lite] Hey team, why does VectorDBOperator fail during index creation "
            "when running locally with Milvus Lite (auth_type='lite' and a local .db path)? "
            "It works against remote Milvus, so I'm not sure what index_type is expected locally."
        ),
        replies=(
            (
                "VectorDBOperator defaults index_type to HNSW, which fails on Milvus Lite. "
                "The embedded Milvus Lite engine (when auth_type='lite' with a local .db file path) "
                "only supports dense vectors with the FLAT index type—MilvusIndexManager explicitly "
                "rejects HNSW, GPU index types, and binary vector indexes in Lite mode."
            ),
            (
                "Set index_type to 'FLAT' in your provider_config when using auth_type='lite', for example:\n"
                '{"auth_type": "lite", "uri": "./data/milvus_demo.db", '
                '"index_type": "FLAT", "metric_type": "COSINE"}.\n'
                "Reserve HNSW or IVF_* index types for standalone or remote Milvus deployments."
            ),
        ),
    ),
    DemoThread(
        topic="Micro-batching defaults & tuning",
        root_message=(
            "[Orchestration / Micro-batching] Quick check on global_config: do we need to set "
            "enable_micro_batching explicitly in flow JSONs, and what are the recommended "
            "micro_batch_size and max_concurrent_batches values for heavy PDF ingestion?"
        ),
        replies=(
            (
                "You don't need to set it unless you want to disable it. The CLI (docling-pipelines), "
                "REST API job runs, and DocpipeFlowManager all default enable_micro_batching to true "
                "when global_config omits it. If a flow explicitly sets global_config.enable_micro_batching "
                "(for example, false), that explicit value is respected."
            ),
            (
                "For tuning: micro_batch_size defaults to 100 and max_concurrent_batches defaults to 10. "
                "For standard text-heavy extraction, micro_batch_size=50..100 works well. For scanned "
                "PDFs with OCR or VLM enrichment, drop micro_batch_size to 10..25 and cap "
                "max_concurrent_batches at 2..4 so you don't overwhelm local CPU/RAM or downstream "
                "Ollama and VectorDB connections."
            ),
        ),
    ),
    DemoThread(
        topic="Deploying Docling Pipelines REST API",
        root_message=(
            "[Platform / API Deployment] What is the standard command and config for deploying "
            "the Docling Pipelines REST API in staging, including CORS_ORIGINS and choosing "
            "between DuckDB and Postgres?"
        ),
        replies=(
            (
                "Start the FastAPI app with:\n"
                "uvicorn docpipe.api.main:app --host 0.0.0.0 --port 8000\n"
                "Set CORS_ORIGINS as a comma-separated list of allowed frontend origins "
                "(it defaults to http://localhost:3000 if unset)."
            ),
            (
                "Storage backend guidance: DuckDB (defaulting to data/duckdb/job_stats.duckdb and "
                "data/duckdb/document_sets.duckdb) is great for single-process local development, "
                "but multi-worker API deployments or concurrent job runners will hit DuckDB file-lock "
                "contention. In staging/production, switch to Postgres via DOCPIPE_POSTGRES_HOST, "
                "DOCPIPE_POSTGRES_PORT, DOCPIPE_POSTGRES_DB, DOCPIPE_POSTGRES_USER, and "
                "DOCPIPE_POSTGRES_PASSWORD, and set DOCUMENTSET_REPOSITORY_TYPE=postgres and "
                "DOCUMENTLIBRARY_REPOSITORY_TYPE=postgres."
            ),
        ),
    ),
    DemoThread(
        topic="Q4 Release Freeze & Cutover Dates",
        root_message=(
            "[Release Engineering / Q4 Schedule] Can someone confirm the exact Q4 release freeze, "
            "RC, and production cutover dates, who the release manager is, and the hotfix branch rule?"
        ),
        replies=(
            (
                "Confirmed Q4 release milestones:\n"
                "- Code freeze: December 15 (18:00 UTC)\n"
                "- Release Candidate (rc1) cut: December 18\n"
                "- Production cutover: December 22 (09:00 UTC)\n"
                "Priya Nair is serving as the Q4 Release Manager for all sign-offs and cutover coordination."
            ),
            (
                "Hotfix policy during freeze: no feature PRs merge to main after Dec 15. Any critical fix "
                "must be developed on a branch matching release/q4-hotfix-* and requires at least "
                "2 maintainer approvals plus green CI and pre-commit checks before Priya Nair merges "
                "and cherry-picks it back to main."
            ),
        ),
    ),
    DemoThread(
        topic="Ollama embedding model standardization",
        root_message=(
            "[Embeddings / Ollama] Are we standardized on nomic-embed-text or all-MiniLM-L6-v2 "
            "for local Ollama pipelines, and is it safe to write embeddings from both models into "
            "the same Milvus collection during migration?"
        ),
        replies=(
            (
                "We standardized on nomic-embed-text (768 dimensions) served through Ollama at "
                "http://localhost:11434/v1 (controlled via OLLAMA_HOST=http://localhost:11434). "
                "By contrast, all-MiniLM-L6-v2 produces 384-dimensional vectors."
            ),
            (
                "Never mix embedding dimensions in the same Milvus collection. A Milvus collection "
                "locks the vector column dimension at creation time (768 vs 384), so writing mismatched "
                "vectors will fail schema validation—and even same-dimension vectors from different "
                "models live in incompatible vector spaces. Always provision a separate collection per "
                "embedding model and dimension."
            ),
        ),
    ),
    DemoThread(
        topic="OpenLineage tracing setup",
        root_message=(
            "[Observability / OpenLineage] How do we turn on OpenLineage tracing for Docling "
            "Pipelines runs, capture operator-level lineage events, and ship them to our Marquez server?"
        ),
        replies=(
            (
                "Install the lineage optional extra and set:\n"
                "- DOCPIPE_LINEAGE_ENABLED=true (disabled by default)\n"
                "- DOCPIPE_LINEAGE_MODE=operator (default is 'flow'; 'operator' emits per-node events)\n"
                "- DOCPIPE_LINEAGE_NAMESPACE=docpipe://prod (default is docpipe://local)\n"
                "You can also set DOCPIPE_LINEAGE_STRICT=true in CI if observer errors should raise."
            ),
            (
                "Transport configuration is read directly by the OpenLineage SDK via OPENLINEAGE__TRANSPORT__* "
                "environment variables (not parsed by docpipe). It defaults to console output; to send events "
                "to Marquez over HTTP, set OPENLINEAGE__TRANSPORT__TYPE=http and "
                "OPENLINEAGE__TRANSPORT__URL=http://marquez.internal:5000 (or use TYPE=file for local JSONL)."
            ),
        ),
    ),
    DemoThread(
        topic="Custom operator upload policy",
        root_message=(
            "[Security / Custom Operators] We uploaded a custom operator package in dev, "
            "but FlowValidator says the operator isn't registered. Why isn't it loading automatically?"
        ),
        replies=(
            (
                "Custom operators are disabled by default as a security precaution "
                "(DOCPIPE_ENABLE_CUSTOM_OPERATORS defaults to false). Uploaded custom operators and "
                "external package providers only load when DOCPIPE_ENABLE_CUSTOM_OPERATORS=true is set."
            ),
            (
                "For packaged extensions, also set DOCPIPE_CUSTOM_OPERATORS to a comma-separated list of "
                "Python package paths (for example, DOCPIPE_CUSTOM_OPERATORS=acme_ops.pii,acme_ops.ocr). "
                "They are injected via register_operator_provider() without mutating DOCPIPE_OPERATORS. "
                "Only enable custom operators in environments where uploaded code is reviewed and trusted."
            ),
        ),
    ),
    DemoThread(
        topic="Incident postmortem: PDF OCR memory spike",
        root_message=(
            "[Postmortem / INC-412] Sharing the summary thread for Tuesday's worker OOMKill during "
            "the 500-PDF OCR backfill—what was the root cause and which config knobs fixed it?"
        ),
        replies=(
            (
                "Root cause: the Docling converter pool scaled up to its default upper bound "
                "(min(2*cpu, 16) converters per process with a 600-second idle TTL) across concurrent "
                "micro-batches. Each converter kept heavy PDF OCR/layout models resident in memory, "
                "driving RSS above the container memory limit and triggering OOMKills."
            ),
            (
                "Fix & verification: we pinned DOCPIPE_DOCLING_CONVERTER_POOL_SIZE=4 and "
                "DOCPIPE_DOCLING_CONVERTER_IDLE_TTL_SECONDS=300 (which override docling.converter_pool.size "
                "and idle_ttl_seconds in docling-pipelines-config.yaml), and set max_concurrent_batches=4 "
                "on OCR flows. Replaying the 500-PDF batch held peak RSS under 60% of the pod limit with zero OOMs."
            ),
        ),
    ),
)


def _normalize_message_text(text: str) -> str:
    """Normalize message text so Slack link/entity encoding differences match cleanly."""
    unescaped = html.unescape(text)
    unescaped = _SLACK_LABELED_LINK_RE.sub(r"\2", unescaped)
    unescaped = _SLACK_BARE_LINK_RE.sub(r"\1", unescaped)
    return " ".join(unescaped.split())


def _load_slack_token() -> str:
    """Load Slack API token from .env without ever logging or exposing its value."""
    load_dotenv(".env", override=True)
    token = os.getenv("SLACK_API_TOKEN") or os.getenv("SLACK_TOKEN")
    if not token or not token.strip():
        raise RuntimeError("Missing SLACK_API_TOKEN or SLACK_TOKEN in environment or .env")
    return token.strip()


class SlackClient:
    """Minimal Slack Web API client built on httpx."""

    def __init__(self, *, token: str, base_url: str = SLACK_API_BASE_URL) -> None:
        self._client = httpx.Client(
            base_url=base_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=utf-8",
            },
            timeout=30.0,
        )

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()

    def _request(
        self,
        *,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute a Slack Web API request with basic rate-limit retry handling."""
        for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
            response = self._client.request(
                method=method,
                url=endpoint,
                params=params,
                json=json_body,
            )
            if response.status_code == 429 and attempt < MAX_RATE_LIMIT_RETRIES:
                retry_after = float(response.headers.get("Retry-After", "2"))
                logger.warning("Slack rate limit hit on %s; retrying in %s seconds", endpoint, retry_after)
                time.sleep(retry_after)
                continue

            response.raise_for_status()
            payload: dict[str, Any] = response.json()
            if not payload.get("ok"):
                error_code = payload.get("error", "unknown_error")
                raise RuntimeError(f"Slack API {endpoint} failed with error: {error_code}")
            return payload

        raise RuntimeError(f"Slack API {endpoint} exceeded rate-limit retries")

    def resolve_channel_id(
        self,
        *,
        channel_name: str,
        fallback_channel_id: str,
    ) -> str:
        """Resolve a public channel ID by name via conversations.list, with fallback ID."""
        target_name = channel_name.lstrip("#")
        cursor: str | None = None

        try:
            while True:
                params: dict[str, Any] = {
                    "types": "public_channel",
                    "exclude_archived": "true",
                    "limit": HISTORY_LIMIT,
                }
                if cursor:
                    params["cursor"] = cursor

                data = self._request(method="GET", endpoint="/conversations.list", params=params)
                for channel in data.get("channels", []):
                    if channel.get("name") == target_name and channel.get("id"):
                        resolved_id = str(channel["id"])
                        logger.info("Resolved #%s to channel ID %s via conversations.list", target_name, resolved_id)
                        return resolved_id

                next_cursor = data.get("response_metadata", {}).get("next_cursor")
                if not next_cursor:
                    break
                cursor = str(next_cursor)
        except Exception as exc:
            logger.warning(
                "Could not resolve #%s via conversations.list (%s); using fallback channel ID %s",
                target_name,
                exc,
                fallback_channel_id,
            )
            return fallback_channel_id

        logger.warning(
            "Channel #%s not found in conversations.list; using fallback channel ID %s",
            target_name,
            fallback_channel_id,
        )
        return fallback_channel_id

    def fetch_existing_root_texts(
        self,
        *,
        channel_id: str,
        limit: int = HISTORY_LIMIT,
    ) -> set[str]:
        """Fetch existing channel history and return normalized root message texts."""
        data = self._request(
            method="GET",
            endpoint="/conversations.history",
            params={"channel": channel_id, "limit": limit},
        )
        messages = data.get("messages", [])
        existing_texts = {_normalize_message_text(str(msg["text"])) for msg in messages if msg.get("text")}
        logger.info("Fetched %d existing messages from channel %s", len(messages), channel_id)
        return existing_texts

    def post_message(
        self,
        *,
        channel_id: str,
        text: str,
        thread_ts: str | None = None,
    ) -> str:
        """Post a root message or threaded reply via chat.postMessage and return its ts."""
        body: dict[str, Any] = {
            "channel": channel_id,
            "text": text,
        }
        if thread_ts is not None:
            body["thread_ts"] = thread_ts

        data = self._request(method="POST", endpoint="/chat.postMessage", json_body=body)
        ts = data.get("ts")
        if not ts:
            raise RuntimeError("Slack chat.postMessage response did not include message ts")
        return str(ts)


def seed_channel(
    *,
    client: SlackClient,
    channel_id: str,
    threads: tuple[DemoThread, ...],
    dry_run: bool = False,
) -> SeedSummary:
    """Idempotently seed Slack threads and replies into the target channel."""
    existing_roots = client.fetch_existing_root_texts(channel_id=channel_id, limit=HISTORY_LIMIT)

    posted_threads = 0
    posted_replies = 0
    skipped_threads = 0
    skipped_replies = 0

    for index, thread in enumerate(threads, start=1):
        normalized_root = _normalize_message_text(thread.root_message)
        if normalized_root in existing_roots:
            skipped_threads += 1
            skipped_replies += len(thread.replies)
            logger.info(
                "Skipping thread %d/%d (%s): root message already exists in %s",
                index,
                len(threads),
                thread.topic,
                channel_id,
            )
            continue

        if dry_run:
            logger.info(
                "[DRY RUN] Would post thread %d/%d (%s) with %d replies to %s",
                index,
                len(threads),
                thread.topic,
                len(thread.replies),
                channel_id,
            )
            posted_threads += 1
            posted_replies += len(thread.replies)
            existing_roots.add(normalized_root)
            continue

        root_ts = client.post_message(channel_id=channel_id, text=thread.root_message)
        posted_threads += 1
        existing_roots.add(normalized_root)
        logger.info(
            "Posted thread %d/%d (%s) root ts=%s",
            index,
            len(threads),
            thread.topic,
            root_ts,
        )

        for reply_index, reply_text in enumerate(thread.replies, start=1):
            reply_ts = client.post_message(
                channel_id=channel_id,
                text=reply_text,
                thread_ts=root_ts,
            )
            posted_replies += 1
            logger.info(
                "Posted reply %d/%d for thread %d (%s) ts=%s",
                reply_index,
                len(thread.replies),
                index,
                thread.topic,
                reply_ts,
            )

    return SeedSummary(
        channel_id=channel_id,
        posted_threads=posted_threads,
        posted_replies=posted_replies,
        skipped_threads=skipped_threads,
        skipped_replies=skipped_replies,
    )


def _parse_args(*, argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the Slack demo seeding script."""
    parser = argparse.ArgumentParser(description="Seed #read-history with engineering Q&A threads for RAG testing.")
    parser.add_argument(
        "--channel-name",
        default=DEFAULT_CHANNEL_NAME,
        help=f"Slack public channel name without # (default: {DEFAULT_CHANNEL_NAME})",
    )
    parser.add_argument(
        "--fallback-channel-id",
        default=DEFAULT_FALLBACK_CHANNEL_ID,
        help=f"Fallback channel ID if name resolution fails (default: {DEFAULT_FALLBACK_CHANNEL_ID})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Check existing channel history and log actions without posting messages.",
    )
    return parser.parse_args(argv)


def main() -> int:
    """Entrypoint for seeding #read-history."""
    setup_logging()
    args = _parse_args()

    token = _load_slack_token()
    client = SlackClient(token=token)
    try:
        channel_id = client.resolve_channel_id(
            channel_name=args.channel_name,
            fallback_channel_id=args.fallback_channel_id,
        )
        summary = seed_channel(
            client=client,
            channel_id=channel_id,
            threads=SEED_THREADS,
            dry_run=args.dry_run,
        )
    finally:
        client.close()

    logger.info(
        "Seeding complete for channel %s: posted_threads=%d, posted_replies=%d, skipped_threads=%d, skipped_replies=%d",
        summary.channel_id,
        summary.posted_threads,
        summary.posted_replies,
        summary.skipped_threads,
        summary.skipped_replies,
    )
    print(
        f"Channel: {summary.channel_id} | "
        f"Posted threads: {summary.posted_threads} | Posted replies: {summary.posted_replies} | "
        f"Skipped threads: {summary.skipped_threads} | Skipped replies: {summary.skipped_replies}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
