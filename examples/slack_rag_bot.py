#!/usr/bin/env python3
# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""
Slack RAG Bot backed by Milvus Lite and DAM / IBM Bob (headless CLI).

Retrieves relevant Slack history chunks from a local Milvus Lite database using
local SentenceTransformers or Ollama embeddings and synthesizes grounded answers
via `dam run --json` (when `dam` + `DAM_TOKEN` are available) or `bob run --format json`.

Supports:
  - One-shot local query:
      python examples/slack_rag_bot.py --ask "What was decided about deployment?"
  - One-shot query + posting question & threaded answer to Slack:
      python examples/slack_rag_bot.py --ask "What was decided?" --post-to-slack
  - Polling Slack channel for @mentions, `!ask <question>`, `?` questions, and `!sync`:
      python examples/slack_rag_bot.py --channel read-history
  - Socket Mode (DEPRECATED; use the Slack Kafka services instead, see
    services/slack/docs/SLACK_KAFKA_SERVICES_GUIDE.md): live-ingest every message in channels the bot
    is invited to through the streaming orchestrator, and answer @mentions and DMs (needs
    SLACK_APP_TOKEN and the `slack` extra: uv pip install -e ".[dev,slack]"):
      python examples/slack_rag_bot.py --socket-mode
    The bot and the Kafka services use separate collections (this bot defaults to `slack_history`, the
    services to `slack_messages`) and must not share a Milvus Lite file while both run.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import queue
import re
import shutil
import subprocess  # nosec B404 - invokes trusted local `dam` / `bob` CLI binary
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import requests
from dotenv import load_dotenv
from pymilvus import DataType, MilvusClient
from slack_sdk.socket_mode import SocketModeClient
from slack_sdk.socket_mode.response import SocketModeResponse
from slack_sdk.web import WebClient

# Ensure src/ is importable when running directly from the repository root
_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT / "src"))

from docpipe.core.operators.vectordb.adapters.outbound.milvus.client import MILVUS_LITE_GRPC_OPTIONS  # noqa: E402
from docpipe.lib.docpipe_flow_manager import DocpipeFlowManager  # noqa: E402
from docpipe.utils.infrastructure.logging import get_logger, setup_logging  # noqa: E402

logger = get_logger()

SLACK_API_BASE_URL = "https://slack.com/api"
BOT_REPLY_FOOTER = "_Answered via Milvus Lite + IBM Bob_"
BOT_REPLY_FOOTER_DAM = "_Answered via Milvus Lite + DAM_"
_BOT_REPLY_FOOTERS = (BOT_REPLY_FOOTER, BOT_REPLY_FOOTER_DAM)
_MAX_RATE_LIMIT_RETRIES = 3

DEFAULT_EMBED_PROVIDER = "huggingface"
DEFAULT_EMBED_MODEL = "BAAI/bge-base-en-v1.5"
DEFAULT_LLM_PROVIDER = "auto"
DEFAULT_DAM_TIMEOUT = 120
DEFAULT_MIN_SCORE = 0.60
DEFAULT_HIGH_CONFIDENCE_SCORE = 0.72
DEFAULT_MAX_CHUNKS_PER_DOC = 2
DEFAULT_MAX_REFINED_QUERIES = 3
DEFAULT_MAX_FALLBACK_COLLECTIONS = 2
DEFAULT_SIBLING_EXPANSION_MAX_DOCS = 2
DEFAULT_SIBLING_EXPANSION_MAX_CHUNKS_PER_DOC = 6
DEFAULT_THREAD_CONTEXT_LIMIT = 6
DEFAULT_THREAD_CONTEXT_MAX_CHARS = 1500
_SENTENCE_TRANSFORMER_CACHE: dict[str, Any] = {}
_DAM_AGENT_CACHE: dict[tuple[str, str], str] = {}
_LEXICAL_BOOST_WEIGHT = 0.12
_TIER_RANK: dict[str, int] = {"low": 0, "medium": 1, "high": 2}
_RANK_TO_TIER: dict[int, Literal["low", "medium", "high"]] = {0: "low", 1: "medium", 2: "high"}
_PERMALINK_RE = re.compile(r"https?://[^\s)>|]*slack\.com/archives/[A-Z0-9]+/p[0-9]+", re.IGNORECASE)
_SLACK_THREAD_DOC_RE = re.compile(r"^(?P<channel>.+?)_(?:thread|msg)_(?P<ts_sec>\d+)_(?P<ts_frac>\d+)\.md$")
_SLACK_DAY_DOC_RE = re.compile(r"^(?P<channel>.+?)_(?P<day>\d{4}-\d{2}-\d{2})\.md$")
_TOPIC_TAG_RE = re.compile(r"\[([^\]\n]{3,60})\]")
_TOKEN_RE = re.compile(r"[a-z0-9_]+(?:-[a-z0-9_]+)*", re.IGNORECASE)
_STOPWORDS = frozenset(
    {
        "about",
        "after",
        "also",
        "and",
        "are",
        "can",
        "could",
        "did",
        "does",
        "for",
        "from",
        "have",
        "how",
        "into",
        "not",
        "our",
        "that",
        "the",
        "their",
        "there",
        "these",
        "they",
        "this",
        "use",
        "using",
        "was",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
    }
)
_BOT_REPLY_MARKERS = (
    "answered via milvus lite + ibm bob",
    "answered via milvus lite + dam",
    "sorry, i could not answer that question:",
    "i don't have enough reliable information in the indexed slack history",
)
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class ConfidenceAssessment:
    """Two-stage confidence result combining retrieval quality and LLM grounding."""

    level: Literal["high", "medium", "low"]
    score: float
    retrieval_score: float
    answerable: bool
    supporting_excerpts: tuple[int, ...]
    reason: str


_SYSTEM_SUBTYPES = frozenset(
    {
        "bot_message",
        "channel_archive",
        "channel_join",
        "channel_leave",
        "channel_name",
        "channel_purpose",
        "channel_topic",
        "channel_unarchive",
        "ekm_access_denied",
        "message_changed",
        "message_deleted",
        "message_replied",
        "pinned_item",
        "thread_broadcast",
        "tombstone",
        "unpinned_item",
    }
)

_VECTOR_DTYPE_NAMES = frozenset(
    {
        "FLOAT_VECTOR",
        "FLOAT16_VECTOR",
        "BFLOAT16_VECTOR",
        "BINARY_VECTOR",
    }
)
_VECTOR_DTYPES = frozenset(
    {
        DataType.FLOAT_VECTOR,
        DataType.FLOAT16_VECTOR,
        DataType.BFLOAT16_VECTOR,
        DataType.BINARY_VECTOR,
    }
)
_PREFERRED_SCALAR_FIELDS = (
    "text",
    "content",
    "doc_name",
    "document_name",
    "name",
    "doc_id",
    "document_id",
    "id",
)


def _load_environment() -> None:
    """Load environment variables from repository and working-directory .env files."""
    repo_env = _REPO_ROOT / ".env"
    if repo_env.exists():
        load_dotenv(dotenv_path=repo_env, override=False)
    load_dotenv(override=False)


def _resolve_slack_token() -> str:
    """Resolve the Slack API token from SLACK_API_TOKEN or SLACK_TOKEN without logging it."""
    token = (os.environ.get("SLACK_API_TOKEN") or os.environ.get("SLACK_TOKEN") or "").strip()
    if not token:
        raise RuntimeError("Missing Slack token: set SLACK_API_TOKEN or SLACK_TOKEN in the environment or .env file.")
    # Ensure flow JSON `${SLACK_TOKEN}` resolves during `!sync` even if only SLACK_API_TOKEN was provided.
    os.environ.setdefault("SLACK_TOKEN", token)
    return token


def _is_vector_field(*, field: dict[str, Any]) -> bool:
    """Return True if a Milvus collection field definition describes a dense/binary vector."""
    raw_dtype = field.get("type") if field.get("type") is not None else field.get("dtype")
    if raw_dtype in _VECTOR_DTYPES:
        return True
    dtype_name = (
        str(getattr(raw_dtype, "name", "")).upper()
        if raw_dtype is not None and hasattr(raw_dtype, "name")
        else str(raw_dtype or "").upper()
    )
    if any(vec_name in dtype_name for vec_name in _VECTOR_DTYPE_NAMES):
        return True
    return str(raw_dtype) in {str(int(dt)) for dt in _VECTOR_DTYPES}


def _inspect_collection_schema(*, client: MilvusClient, collection_name: str) -> tuple[str, list[str], str]:
    """Inspect a Milvus collection schema to discover vector field, scalar fields, and primary key."""
    if not client.has_collection(collection_name=collection_name):
        raise RuntimeError(
            f"Milvus collection '{collection_name}' does not exist. Run the ingestion flow or `!sync` first."
        )

    description = client.describe_collection(collection_name=collection_name)
    fields = description.get("fields", [])

    vector_fields: list[str] = []
    scalar_fields: list[str] = []
    primary_key_field = "pk"

    for field in fields:
        name = field.get("name")
        if not name:
            continue
        if field.get("is_primary"):
            primary_key_field = str(name)
        if _is_vector_field(field=field):
            vector_fields.append(str(name))
        else:
            scalar_fields.append(str(name))

    if not vector_fields:
        raise RuntimeError(f"No vector field found in Milvus collection '{collection_name}'.")

    # Prioritize canonical text/document metadata fields while retaining all available scalar fields.
    ordered_scalars: list[str] = []
    for preferred in _PREFERRED_SCALAR_FIELDS:
        if preferred in scalar_fields and preferred not in ordered_scalars:
            ordered_scalars.append(preferred)
    for field_name in scalar_fields:
        if field_name not in ordered_scalars:
            ordered_scalars.append(field_name)

    return vector_fields[0], ordered_scalars, primary_key_field


def _extract_permalink(*, text: str, metadata: dict[str, Any]) -> str | None:
    """Extract a Slack thread permalink from chunk metadata or Markdown header text."""
    for key in ("permalink", "source_url", "source", "url"):
        val = metadata.get(key)
        if isinstance(val, str) and _PERMALINK_RE.search(val):
            match = _PERMALINK_RE.search(val)
            return match.group(0) if match else None
    match = _PERMALINK_RE.search(text)
    return match.group(0) if match else None


def _is_bot_reply_chunk(*, text: str) -> bool:
    """Return True if a chunk appears to be a previously ingested RAG bot reply."""
    lowered = text.lower()
    return any(marker in lowered for marker in _BOT_REPLY_MARKERS)


def _compute_lexical_overlap(*, question: str, text: str) -> float:
    """Compute fraction of informative query tokens present in chunk text (0.0 to 1.0)."""
    query_tokens = {
        tok.lower() for tok in _TOKEN_RE.findall(question) if len(tok) >= 3 and tok.lower() not in _STOPWORDS
    }
    if not query_tokens:
        return 0.0
    text_tokens = {tok.lower() for tok in _TOKEN_RE.findall(text) if len(tok) >= 3}
    matched = query_tokens & text_tokens
    return len(matched) / len(query_tokens)


def _get_sentence_transformer(*, model_name: str) -> Any:
    """Load and cache a local SentenceTransformer model for query embeddings."""
    if model_name not in _SENTENCE_TRANSFORMER_CACHE:
        from sentence_transformers import SentenceTransformer

        logger.info("Loading local SentenceTransformer embedding model: %s", model_name)
        _SENTENCE_TRANSFORMER_CACHE[model_name] = SentenceTransformer(model_name)
    return _SENTENCE_TRANSFORMER_CACHE[model_name]


def _open_milvus_client(*, milvus_uri: str) -> MilvusClient:
    """Open Milvus standalone (http(s) URI, MILVUS_USER/MILVUS_USERNAME/MILVUS_PASSWORD) or Milvus Lite (local .db path)."""
    if milvus_uri.startswith(("http://", "https://")):
        user = (os.environ.get("MILVUS_USER") or os.environ.get("MILVUS_USERNAME") or "").strip()
        password = os.environ.get("MILVUS_PASSWORD", "")
        db_name = (os.environ.get("MILVUS_DATABASE") or "default").strip() or "default"
        os.environ.setdefault("MILVUS_DATABASE", db_name)
        return MilvusClient(
            uri=milvus_uri,
            token=f"{user}:{password}" if user and password else "",
            db_name=db_name,
        )
    Path(milvus_uri).parent.mkdir(parents=True, exist_ok=True)
    return MilvusClient(milvus_uri, grpc_options=MILVUS_LITE_GRPC_OPTIONS)


def embed_query(
    *,
    question: str,
    ollama_url: str = "http://localhost:11434",
    model: str = DEFAULT_EMBED_MODEL,
    embed_prefix: str = "",
    embed_provider: str = DEFAULT_EMBED_PROVIDER,
) -> list[float]:
    """Generate a query embedding using local SentenceTransformers or Ollama /v1/embeddings."""
    input_text = f"{embed_prefix}{question}" if embed_prefix else question
    if embed_provider == "huggingface":
        encoder = _get_sentence_transformer(model_name=model)
        vector = encoder.encode(input_text, convert_to_numpy=True)
        return [float(val) for val in vector.tolist()]
    if embed_provider == "ollama":
        endpoint = f"{ollama_url.rstrip('/')}/v1/embeddings"
        response = requests.post(
            endpoint,
            json={"model": model, "input": input_text},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
        data = payload.get("data") or []
        if not data or not isinstance(data[0], dict) or "embedding" not in data[0]:
            raise RuntimeError("Embedding response did not contain a valid 'data[0].embedding' vector.")
        return [float(val) for val in data[0]["embedding"]]
    raise ValueError(f"Unsupported embed_provider '{embed_provider}'. Expected 'huggingface' or 'ollama'.")


def retrieve_context(
    *,
    client: MilvusClient,
    collection: str,
    query_vector: list[float],
    top_k: int,
    question: str = "",
    min_score: float = DEFAULT_MIN_SCORE,
    max_chunks_per_doc: int = DEFAULT_MAX_CHUNKS_PER_DOC,
    candidate_multiplier: int = 3,
) -> list[dict[str, Any]]:
    """Search Milvus Lite, filter bot-reply noise, apply hybrid lexical rerank, deduplicate, and threshold."""
    anns_field, output_fields, primary_key_field = _inspect_collection_schema(
        client=client,
        collection_name=collection,
    )
    client.load_collection(collection_name=collection)
    fetch_limit = max(top_k * max(candidate_multiplier, 1), top_k)
    results = client.search(
        collection_name=collection,
        data=[query_vector],
        anns_field=anns_field,
        output_fields=output_fields,
        limit=fetch_limit,
    )
    raw_hits = results[0] if results else []
    candidates: list[dict[str, Any]] = []

    for raw_hit in raw_hits:
        entity = raw_hit.get("entity") if isinstance(raw_hit.get("entity"), dict) else raw_hit
        text = entity.get("text") or entity.get("content") or ""
        if not text:
            for field_name in output_fields:
                if field_name == primary_key_field:
                    continue
                candidate = entity.get(field_name)
                if isinstance(candidate, str) and candidate.strip():
                    text = candidate
                    break

        text_str = str(text)
        if _is_bot_reply_chunk(text=text_str):
            continue

        doc_name = entity.get("doc_name") or entity.get("document_name") or entity.get("name") or "unknown"
        doc_id = (
            entity.get("doc_id")
            or entity.get("document_id")
            or entity.get("id")
            or raw_hit.get(primary_key_field)
            or raw_hit.get("id")
            or ""
        )
        raw_score = raw_hit.get("distance") if raw_hit.get("distance") is not None else raw_hit.get("score")
        dense_score = float(raw_score) if raw_score is not None else 0.0
        lexical_overlap = _compute_lexical_overlap(question=question, text=text_str) if question else 0.0
        hybrid_score = min(1.0, dense_score + (_LEXICAL_BOOST_WEIGHT * lexical_overlap))
        metadata = {
            key: value
            for key, value in entity.items()
            if key not in {"text", "content", "doc_name", "document_name", "doc_id", "document_id"}
        }
        permalink = _extract_permalink(text=text_str, metadata=metadata)

        candidates.append(
            {
                "score": dense_score,
                "hybrid_score": hybrid_score,
                "lexical_overlap": lexical_overlap,
                "text": text_str,
                "doc_name": str(doc_name),
                "doc_id": str(doc_id),
                "permalink": permalink,
                "metadata": metadata,
            }
        )

    candidates.sort(key=lambda item: item["hybrid_score"], reverse=True)

    filtered: list[dict[str, Any]] = []
    per_doc_counts: dict[str, int] = {}
    for hit in candidates:
        if hit["hybrid_score"] < min_score:
            continue
        dedup_key = hit["doc_id"] or hit["doc_name"]
        count = per_doc_counts.get(dedup_key, 0)
        if max_chunks_per_doc > 0 and count >= max_chunks_per_doc:
            continue
        per_doc_counts[dedup_key] = count + 1
        filtered.append(hit)
        if len(filtered) >= top_k:
            break

    return filtered


def _build_synthesis_prompt(
    *,
    question: str,
    hits: list[dict[str, Any]],
    thread_context: str = "",
    available_collections: list[str] | None = None,
    allow_refinement: bool = False,
) -> str:
    """Build a strict grounding prompt asking for a structured JSON confidence response."""
    if hits:
        thread_groups: dict[str, list[str]] = {}
        for idx, hit in enumerate(hits, start=1):
            thread_key = str(hit.get("doc_name") or hit.get("doc_id") or "unknown")
            permalink_part = f" | permalink={hit['permalink']}" if hit.get("permalink") else ""
            score_val = hit.get("hybrid_score", hit.get("score", 0.0))
            excerpt_text = (
                f"[Excerpt {idx}] doc_name={hit['doc_name']} | doc_id={hit['doc_id']}"
                f"{permalink_part} | score={score_val:.4f}\n"
                f"{hit['text'].strip()}"
            )
            thread_groups.setdefault(thread_key, []).append(excerpt_text)

        group_blocks: list[str] = []
        for thread_num, (thread_key, excerpts) in enumerate(thread_groups.items(), start=1):
            header = f"=== Slack Thread {thread_num} (doc_name={thread_key}) ==="
            group_blocks.append(f"{header}\n" + "\n\n---\n\n".join(excerpts))
        context_section = "\n\n".join(group_blocks)
    else:
        context_section = "(No matching excerpts were found in Milvus.)"

    include_collections = bool(allow_refinement and available_collections and len(available_collections) > 1)
    refinement_instructions = ""
    refinement_schema = ""
    collections_block = ""
    if allow_refinement:
        refinement_instructions = (
            '6. If `confidence` is "low" or "medium", or `answerable` is false, provide 1 to '
            f"{DEFAULT_MAX_REFINED_QUERIES} concise, keyword-rich alternative search queries in "
            '`"refined_queries"` (if `confidence` is "high", return `[]`).\n'
        )
        refinement_schema = ',\n  "refined_queries": []'
        if include_collections and available_collections:
            collections_list = ", ".join(available_collections)
            collections_block = f"Available Milvus Collections:\n{collections_list}\n\n"
            refinement_instructions += (
                '7. If `confidence` is "low" or "medium", or `answerable` is false, and the answer likely lives in another '
                f"channel's collection, include up to {DEFAULT_MAX_FALLBACK_COLLECTIONS} collection names from "
                'Available Milvus Collections in `"target_collections"` (if `confidence` is "high", return `[]`).\n'
            )
            refinement_schema += ',\n  "target_collections": []'
        return_step_num = "8" if include_collections else "7"
    else:
        return_step_num = "6"

    thread_block = f"Slack Thread Context:\n{thread_context.strip()}\n\n" if thread_context.strip() else ""

    return (
        "You are a helpful Slack assistant answering questions strictly from retrieved Slack channel history.\n"
        "Instructions:\n"
        "1. Use ONLY the retrieved excerpts below to answer the question. Do NOT invent facts, and do NOT "
        "call any tools, list directories, or read files from disk.\n"
        "2. Ignore excerpts that are merely unanswered questions with no factual answer.\n"
        "3. Excerpts are grouped by Slack thread (`=== Slack Thread N ... ===`). Different thread groups are "
        "separate conversations — do NOT merge or attribute items or facts from one thread into another "
        "thread's answer or list.\n"
        "4. Format `answer` cleanly in Slack mrkdwn (use *bold*, bullet points, inline `code`, and "
        "<url|label> links — not GitHub **bold**). Do NOT include raw `.md` filenames in `answer`; "
        "sources are attached automatically from `supporting_excerpts`.\n"
        "5. Set `confidence` strictly:\n"
        '   - "high": the excerpts directly and completely answer the question.\n'
        '   - "medium": the excerpts partially answer the question or require minor inference.\n'
        '   - "low": the excerpts do not contain enough information to answer reliably (also set `answerable` to false).\n'
        f"{refinement_instructions}"
        f"{return_step_num}. Return ONLY a single valid JSON object with these exact keys (no prose outside the JSON):\n"
        "{\n"
        '  "answerable": true,\n'
        '  "confidence": "high" | "medium" | "low",\n'
        '  "supporting_excerpts": [1, 2],\n'
        '  "answer": "Concise Slack mrkdwn answer here",\n'
        f'  "reason": "One short sentence explaining the confidence level"{refinement_schema}\n'
        "}\n\n"
        f"{collections_block}"
        f"{thread_block}"
        f"Question:\n{question}\n\n"
        f"Retrieved Slack Excerpts:\n{context_section}\n"
    )


def _bot_reply_footer(*, llm_provider: str = "bob") -> str:
    """Return the Slack reply footer corresponding to the active synthesis backend."""
    return BOT_REPLY_FOOTER_DAM if llm_provider == "dam" else BOT_REPLY_FOOTER


def _contains_bot_reply_footer(*, text: str) -> bool:
    """Return True if text contains any known RAG bot reply footer."""
    return any(footer in text for footer in _BOT_REPLY_FOOTERS)


def is_dam_available(*, dam_bin: str = "dam") -> bool:
    """Return True when the `dam` CLI is on PATH and `DAM_TOKEN` is configured."""
    return shutil.which(dam_bin) is not None and bool(os.environ.get("DAM_TOKEN", "").strip())


def resolve_llm_provider(*, llm_provider: str = DEFAULT_LLM_PROVIDER) -> Literal["dam", "bob"]:
    """Resolve `auto`/`dam`/`bob` into a concrete synthesis backend."""
    normalized = (llm_provider or DEFAULT_LLM_PROVIDER).strip().lower()
    if normalized == "auto":
        return "dam" if is_dam_available() else "bob"
    if normalized == "dam":
        if shutil.which("dam") is None:
            raise RuntimeError(
                "DAM CLI (`dam`) was not found on PATH. Install it with `npm install -g @dam-agents/cli`."
            )
        return "dam"
    if normalized == "bob":
        return "bob"
    raise ValueError(f"Unsupported llm_provider '{llm_provider}'. Expected 'auto', 'dam', or 'bob'.")


def _sanitize_string_list(
    *,
    raw_items: Any,
    limit: int,
    allowed: set[str] | None = None,
) -> tuple[str, ...]:
    """Deduplicate, strip, optionally filter, and cap a list of non-empty strings."""
    if not isinstance(raw_items, list):
        return ()
    result: list[str] = []
    for item in raw_items:
        if not isinstance(item, str):
            continue
        cleaned = item.strip()
        if not cleaned:
            continue
        if allowed is not None and cleaned not in allowed:
            continue
        if cleaned not in result:
            result.append(cleaned)
        if len(result) >= limit:
            break
    return tuple(result)


def _parse_synthesis_payload(
    *,
    raw_message: str,
    num_hits: int,
    available_collections: list[str] | None = None,
) -> dict[str, Any]:
    """Parse structured JSON answer + confidence metadata from LLM output with safe fallback."""
    cleaned = raw_message.strip()
    parsed: dict[str, Any] | None = None

    candidates: list[str] = [cleaned]
    fence_match = _JSON_FENCE_RE.search(cleaned)
    if fence_match:
        candidates.insert(0, fence_match.group(1).strip())
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(cleaned[first_brace : last_brace + 1].strip())

    for candidate in candidates:
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict) and ("answer" in obj or "confidence" in obj or "answerable" in obj):
                parsed = obj
                break
        except json.JSONDecodeError:
            continue

    if parsed is None:
        logger.warning("Synthesis output was not valid JSON; failing closed to abstain.")
        return {
            "answerable": False,
            "confidence": "low",
            "supporting_excerpts": (),
            "answer": "",
            "reason": "Structured JSON was not returned by synthesis.",
            "refined_queries": (),
            "target_collections": (),
        }

    raw_confidence = str(parsed.get("confidence") or "low").strip().lower()
    confidence: Literal["high", "medium", "low"] = (
        raw_confidence if raw_confidence in ("high", "medium", "low") else "low"  # type: ignore[assignment]
    )
    answerable = bool(parsed.get("answerable", confidence != "low"))
    raw_excerpts = parsed.get("supporting_excerpts")
    valid_excerpts: list[int] = []
    if isinstance(raw_excerpts, list):
        for item in raw_excerpts:
            if isinstance(item, int) and 1 <= item <= num_hits and item not in valid_excerpts:
                valid_excerpts.append(item)

    allowed_collections = set(available_collections) if available_collections is not None else None
    refined_queries = _sanitize_string_list(
        raw_items=parsed.get("refined_queries"),
        limit=DEFAULT_MAX_REFINED_QUERIES,
    )
    target_collections = _sanitize_string_list(
        raw_items=parsed.get("target_collections"),
        limit=DEFAULT_MAX_FALLBACK_COLLECTIONS,
        allowed=allowed_collections,
    )

    answer = str(parsed.get("answer") or "").strip()
    reason = str(parsed.get("reason") or "").strip()
    return {
        "answerable": answerable,
        "confidence": confidence,
        "supporting_excerpts": tuple(valid_excerpts),
        "answer": answer,
        "reason": reason,
        "refined_queries": refined_queries,
        "target_collections": target_collections,
    }


def assess_confidence(
    *,
    hits: list[dict[str, Any]],
    synthesis: dict[str, Any],
    min_score: float = DEFAULT_MIN_SCORE,
    high_confidence_score: float = DEFAULT_HIGH_CONFIDENCE_SCORE,
) -> ConfidenceAssessment:
    """Combine retrieval similarity with LLM grounding; cap final tier at min(retrieval, llm)."""
    if not hits:
        return ConfidenceAssessment(
            level="low",
            score=0.0,
            retrieval_score=0.0,
            answerable=False,
            supporting_excerpts=(),
            reason="No retrieved Slack excerpts met the minimum similarity threshold.",
        )

    top_score = max(float(h.get("hybrid_score", h.get("score", 0.0))) for h in hits)
    if top_score >= high_confidence_score:
        retrieval_tier = "high"
    elif top_score >= min_score:
        retrieval_tier = "medium"
    else:
        retrieval_tier = "low"

    answerable = bool(synthesis.get("answerable", False))
    supporting = tuple(synthesis.get("supporting_excerpts") or ())
    llm_tier = str(synthesis.get("confidence") or "low").lower()
    if llm_tier not in _TIER_RANK:
        llm_tier = "low"
    if not answerable or not supporting:
        llm_tier = "low" if not answerable else ("medium" if llm_tier == "high" else llm_tier)

    final_rank = min(_TIER_RANK[retrieval_tier], _TIER_RANK[llm_tier])
    final_level = _RANK_TO_TIER[final_rank]

    # Calibrate displayed numeric score so it aligns with the capped tier.
    if final_level == "high":
        combined_score = min(1.0, max(high_confidence_score, top_score))
    elif final_level == "medium":
        combined_score = min(high_confidence_score - 0.01, max(min_score, top_score * 0.90))
    else:
        combined_score = min(min_score - 0.01, max(0.0, top_score * 0.50))

    reason = str(synthesis.get("reason") or "").strip()
    if not reason:
        reason = f"Retrieval score={top_score:.2f}, LLM grounding={llm_tier}."

    return ConfidenceAssessment(
        level=final_level,
        score=round(combined_score, 4),
        retrieval_score=round(top_score, 4),
        answerable=answerable and final_level != "low",
        supporting_excerpts=supporting,
        reason=reason,
    )


def _format_source_label(*, doc_name: str, text: str = "") -> str:
    """Convert an internal Slack .md filename into a human-readable channel/topic/date label."""
    cleaned = (doc_name or "").strip()
    topic_match = _TOPIC_TAG_RE.search(text) if text else None
    topic = topic_match.group(1).strip() if topic_match else ""
    if topic.lower().startswith("excerpt "):
        topic = ""

    thread_match = _SLACK_THREAD_DOC_RE.match(cleaned)
    if thread_match:
        channel = thread_match.group("channel").lstrip("#")
        ts_val = float(f"{thread_match.group('ts_sec')}.{thread_match.group('ts_frac')}")
        date_label = datetime.fromtimestamp(ts_val, tz=UTC).strftime("%b %d, %Y").replace(" 0", " ")
        if topic:
            return f"#{channel} — {topic} ({date_label})"
        return f"#{channel} thread ({date_label})"

    day_match = _SLACK_DAY_DOC_RE.match(cleaned)
    if day_match:
        channel = day_match.group("channel").lstrip("#")
        dt = datetime.strptime(day_match.group("day"), "%Y-%m-%d").replace(tzinfo=UTC)
        date_label = dt.strftime("%b %d, %Y").replace(" 0", " ")
        if topic:
            return f"#{channel} — {topic} ({date_label})"
        return f"#{channel} ({date_label})"

    if cleaned.lower().endswith(".md"):
        cleaned = cleaned[:-3]
    return cleaned or "Slack thread"


def _resolve_hit_permalink(*, hit: dict[str, Any], team_url: str = "", channel_id: str = "") -> str | None:
    """Return a Slack thread permalink from the hit or reconstruct it from doc_name + workspace info."""
    existing = hit.get("permalink")
    if isinstance(existing, str) and existing.strip():
        return existing.strip()

    if team_url and channel_id:
        doc_name = str(hit.get("doc_name") or "").strip()
        thread_match = _SLACK_THREAD_DOC_RE.match(doc_name)
        if thread_match:
            ts_compact = f"{thread_match.group('ts_sec')}{thread_match.group('ts_frac')}"
            return f"{team_url.rstrip('/')}/archives/{channel_id}/p{ts_compact}"
    return None


def _format_source_citations(
    *,
    hits: list[dict[str, Any]],
    excerpt_indices: tuple[int, ...],
    team_url: str = "",
    channel_id: str = "",
) -> str:
    """Format supporting Slack sources as human-readable clickable Slack mrkdwn links."""
    selected_hits: list[dict[str, Any]] = []
    if excerpt_indices:
        for idx in excerpt_indices:
            if 1 <= idx <= len(hits):
                selected_hits.append(hits[idx - 1])
    else:
        selected_hits = hits[:2]

    seen_keys: set[str] = set()
    formatted: list[str] = []
    for hit in selected_hits:
        doc_name = str(hit.get("doc_name") or "")
        text = str(hit.get("text") or "")
        label = _format_source_label(doc_name=doc_name, text=text)
        permalink = _resolve_hit_permalink(hit=hit, team_url=team_url, channel_id=channel_id)
        key = str(permalink or doc_name or label)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        if permalink:
            formatted.append(f"<{permalink}|{label}>")
        else:
            formatted.append(label)
    return ", ".join(formatted)


def format_rag_reply(
    *,
    answer: str,
    assessment: ConfidenceAssessment,
    hits: list[dict[str, Any]],
    include_footer: bool = True,
    team_url: str = "",
    channel_id: str = "",
    footer: str = BOT_REPLY_FOOTER,
) -> str:
    """Render the final Slack mrkdwn reply with citations and safe abstention (confidence stays internal)."""
    parts: list[str] = []
    if assessment.level == "low":
        parts.append(
            "I don't have enough reliable information in the indexed Slack history to answer that confidently."
        )
    else:
        parts.append(answer.strip())
        if assessment.level == "medium":
            parts.append("_Note: Partially supported by Slack history — please verify._")
        citations = _format_source_citations(
            hits=hits,
            excerpt_indices=assessment.supporting_excerpts,
            team_url=team_url,
            channel_id=channel_id,
        )
        if citations:
            parts.append(f"*Sources:* {citations}")

    if include_footer:
        parts.append(footer)
    return "\n\n".join(parts)


def _extract_subprocess_error(*, completed: subprocess.CompletedProcess[str]) -> str:
    """Extract a concise, safe error message from a failed subprocess without leaking prompts."""
    raw = (completed.stderr or "").strip() or (completed.stdout or "").strip()
    if not raw:
        return f"exit code {completed.returncode}"
    first_lines = " ".join(line.strip() for line in raw.splitlines() if line.strip())
    if len(first_lines) > 300:
        return first_lines[:297] + "..."
    return first_lines


def _parse_bob_json_output(*, stdout: str) -> dict[str, Any]:
    """Parse IBM Bob `--format json` output robustly from stdout."""
    for line in reversed(stdout.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            candidate = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(candidate, dict) and "last_message" in candidate:
            return candidate

    try:
        whole = json.loads(stdout.strip())
        if isinstance(whole, dict) and "last_message" in whole:
            return whole
    except json.JSONDecodeError:
        pass

    raise RuntimeError("Failed to parse JSON containing 'last_message' from `bob run` output.")


def _invoke_bob_prompt(*, prompt: str, timeout: int = 120) -> tuple[str, int | None]:
    """Run `bob run --format json` in an isolated temp workspace with tools disabled."""
    with tempfile.TemporaryDirectory(prefix="bob-rag-sandbox-") as sandbox_dir:
        cmd = [
            "bob",
            "run",
            "--format",
            "json",
            "--workspace",
            sandbox_dir,
            "--disable-mcp",
            "--disable-subagents",
            "--disable-tool-groups",
            "read,edit,command,browser,mcp,subagent",
            "--max-turns",
            "1",
            "--log-level",
            "silent",
            prompt,
        ]
        completed = subprocess.run(  # nosec B603 - fixed argument list without shell=True
            cmd,
            cwd=sandbox_dir,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    if completed.returncode != 0:
        detail = _extract_subprocess_error(completed=completed)
        raise RuntimeError(f"IBM Bob CLI failed (exit {completed.returncode}): {detail}")

    payload = _parse_bob_json_output(stdout=completed.stdout)
    raw_message = str(payload.get("last_message") or "").strip()
    if not raw_message:
        raise RuntimeError("`bob run` returned an empty 'last_message'.")
    raw_stats = payload.get("stats")
    stats: dict[str, Any] = raw_stats if isinstance(raw_stats, dict) else {}
    raw_duration = stats.get("duration_ms") if stats.get("duration_ms") is not None else payload.get("duration_ms")
    duration_ms = int(raw_duration) if raw_duration is not None else None
    return raw_message, duration_ms


def synthesize_with_bob(
    *,
    question: str,
    hits: list[dict[str, Any]],
    thread_context: str = "",
    available_collections: list[str] | None = None,
    allow_refinement: bool = False,
    timeout: int = 120,
) -> tuple[dict[str, Any], int | None]:
    """Synthesize a grounded structured answer + confidence payload using `bob run` headless JSON mode."""
    prompt = _build_synthesis_prompt(
        question=question,
        hits=hits,
        thread_context=thread_context,
        available_collections=available_collections,
        allow_refinement=allow_refinement,
    )
    raw_message, duration_ms = _invoke_bob_prompt(prompt=prompt, timeout=timeout)
    synthesis = _parse_synthesis_payload(
        raw_message=raw_message,
        num_hits=len(hits),
        available_collections=available_collections,
    )
    return synthesis, duration_ms


def _parse_dam_json_output(*, stdout: str) -> dict[str, Any]:
    """Parse `dam run --json` output robustly from stdout."""
    for line in reversed(stdout.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            candidate = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(candidate, dict) and any(key in candidate for key in ("text", "last_message", "status", "error")):
            return candidate

    try:
        whole = json.loads(stdout.strip())
        if isinstance(whole, dict):
            return whole
    except json.JSONDecodeError:
        pass

    raise RuntimeError("Failed to parse JSON response from `dam run` output.")


def _resolve_dam_agent(
    *,
    dam_agent: str | None = None,
    dam_server: str | None = None,
    timeout: int = 30,
) -> str:
    """Resolve the target DAM agent name/ID from CLI arg, DAM_AGENT env, or `dam agent list --json`."""
    if dam_agent and dam_agent.strip():
        return dam_agent.strip()
    env_agent = os.environ.get("DAM_AGENT", "").strip()
    if env_agent:
        return env_agent

    effective_server = (dam_server or os.environ.get("DAM_SERVER", "")).strip()
    cache_key = (effective_server, os.environ.get("DAM_TOKEN", "").strip())
    cached = _DAM_AGENT_CACHE.get(cache_key)
    if cached:
        return cached

    cmd = ["dam", "agent", "list", "--json"]
    if dam_server and dam_server.strip():
        cmd.extend(["--server", dam_server.strip()])

    completed = subprocess.run(  # nosec B603 - fixed argument list without shell=True
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if completed.returncode != 0:
        detail = _extract_subprocess_error(completed=completed)
        raise RuntimeError(f"DAM CLI failed listing agents (exit {completed.returncode}): {detail}")

    agents: list[dict[str, Any]] | None = None
    stdout_stripped = completed.stdout.strip()
    if stdout_stripped:
        try:
            parsed = json.loads(stdout_stripped)
            if isinstance(parsed, list):
                agents = parsed
        except json.JSONDecodeError:
            for line in reversed(completed.stdout.splitlines()):
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    candidate = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                if isinstance(candidate, list):
                    agents = candidate
                    break

    if not agents:
        raise RuntimeError("No DAM agents found for the configured credentials. Set DAM_AGENT or pass --dam-agent.")

    if len(agents) == 1:
        agent_entry = agents[0]
        agent_ref = str(agent_entry.get("id") or agent_entry.get("name") or "").strip()
        if not agent_ref:
            raise RuntimeError("DAM agent list returned an entry without an 'id' or 'name'.")
        agent_name = str(agent_entry.get("name") or agent_ref)
        logger.info("Auto-resolved DAM agent: %s (%s)", agent_name, agent_ref)
        _DAM_AGENT_CACHE[cache_key] = agent_ref
        return agent_ref

    names = [str(item.get("name") or item.get("id") or "unknown") for item in agents]
    raise RuntimeError(
        f"Multiple DAM agents available ({', '.join(names)}). Set DAM_AGENT or pass --dam-agent to choose one."
    )


def _invoke_dam_prompt(
    *,
    prompt: str,
    dam_agent: str | None = None,
    dam_server: str | None = None,
    timeout: int = DEFAULT_DAM_TIMEOUT,
) -> tuple[str, int | None]:
    """Run `dam run <agent> --prompt-file - --json` and return `(raw_message, duration_ms)`."""
    agent_ref = _resolve_dam_agent(dam_agent=dam_agent, dam_server=dam_server)
    cmd = [
        "dam",
        "run",
        agent_ref,
        "--prompt-file",
        "-",
        "--json",
        "--timeout",
        str(timeout),
    ]
    if dam_server and dam_server.strip():
        cmd.extend(["--server", dam_server.strip()])

    started = time.monotonic()
    completed = subprocess.run(  # nosec B603 - fixed argument list without shell=True
        cmd,
        input=prompt,
        capture_output=True,
        text=True,
        timeout=timeout + 10,
        check=False,
    )
    elapsed_ms = round((time.monotonic() - started) * 1000)

    if completed.returncode != 0:
        detail = _extract_subprocess_error(completed=completed)
        raise RuntimeError(f"DAM CLI failed (exit {completed.returncode}): {detail}")

    payload = _parse_dam_json_output(stdout=completed.stdout)
    raw_status = payload.get("status")
    if raw_status is not None and str(raw_status).strip().lower() not in ("done", "completed", "ok"):
        detail = str(
            payload.get("error") or payload.get("message") or payload.get("stopReason") or f"status={raw_status}"
        )
        raise RuntimeError(f"DAM run did not complete cleanly: {detail}")

    raw_message = str(payload.get("text") or payload.get("last_message") or "").strip()
    if not raw_message:
        raise RuntimeError("`dam run` returned an empty 'text' response.")

    raw_duration = payload.get("duration_ms") if payload.get("duration_ms") is not None else payload.get("durationMs")
    duration_ms = int(raw_duration) if isinstance(raw_duration, (int, float)) else elapsed_ms
    return raw_message, duration_ms


def _invoke_llm_prompt(
    *,
    prompt: str,
    llm_provider: str = DEFAULT_LLM_PROVIDER,
    dam_agent: str | None = None,
    dam_server: str | None = None,
    timeout: int = 120,
) -> tuple[str, int | None, Literal["dam", "bob"]]:
    """Invoke the resolved LLM backend (`dam` or `bob`) with a raw prompt."""
    resolved = resolve_llm_provider(llm_provider=llm_provider)
    if resolved == "dam":
        raw_message, duration_ms = _invoke_dam_prompt(
            prompt=prompt,
            dam_agent=dam_agent,
            dam_server=dam_server,
            timeout=timeout,
        )
        return raw_message, duration_ms, "dam"

    raw_message, duration_ms = _invoke_bob_prompt(prompt=prompt, timeout=timeout)
    return raw_message, duration_ms, "bob"


def synthesize_with_dam(
    *,
    question: str,
    hits: list[dict[str, Any]],
    thread_context: str = "",
    available_collections: list[str] | None = None,
    allow_refinement: bool = False,
    dam_agent: str | None = None,
    dam_server: str | None = None,
    timeout: int = DEFAULT_DAM_TIMEOUT,
) -> tuple[dict[str, Any], int | None]:
    """Synthesize a grounded structured answer + confidence payload using `dam run --json`."""
    prompt = _build_synthesis_prompt(
        question=question,
        hits=hits,
        thread_context=thread_context,
        available_collections=available_collections,
        allow_refinement=allow_refinement,
    )
    raw_message, duration_ms = _invoke_dam_prompt(
        prompt=prompt,
        dam_agent=dam_agent,
        dam_server=dam_server,
        timeout=timeout,
    )
    synthesis = _parse_synthesis_payload(
        raw_message=raw_message,
        num_hits=len(hits),
        available_collections=available_collections,
    )
    return synthesis, duration_ms


def synthesize_answer(
    *,
    question: str,
    hits: list[dict[str, Any]],
    thread_context: str = "",
    available_collections: list[str] | None = None,
    allow_refinement: bool = False,
    llm_provider: str = DEFAULT_LLM_PROVIDER,
    dam_agent: str | None = None,
    dam_server: str | None = None,
    timeout: int = 120,
) -> tuple[dict[str, Any], int | None, Literal["dam", "bob"]]:
    """Synthesize a grounded answer using the resolved backend (`dam` or `bob`)."""
    resolved = resolve_llm_provider(llm_provider=llm_provider)
    if resolved == "dam":
        synthesis, duration_ms = synthesize_with_dam(
            question=question,
            hits=hits,
            thread_context=thread_context,
            available_collections=available_collections,
            allow_refinement=allow_refinement,
            dam_agent=dam_agent,
            dam_server=dam_server,
            timeout=timeout,
        )
        return synthesis, duration_ms, "dam"

    synthesis, duration_ms = synthesize_with_bob(
        question=question,
        hits=hits,
        thread_context=thread_context,
        available_collections=available_collections,
        allow_refinement=allow_refinement,
        timeout=timeout,
    )
    return synthesis, duration_ms, "bob"


def _build_rewrite_prompt(
    *,
    question: str,
    thread_context: str = "",
    current_collection: str = "",
    available_collections: list[str] | None = None,
) -> str:
    """Build a prompt asking the LLM to rewrite a zero-hit query into concise search queries."""
    include_collections = bool(available_collections and len(available_collections) > 1)
    collection_block = ""
    collection_instruction = ""
    collection_schema = ""
    if include_collections and available_collections:
        collection_block = f"Available Milvus Collections:\n{', '.join(available_collections)}\n\n"
        collection_instruction = (
            f"3. Optionally pick up to {DEFAULT_MAX_FALLBACK_COLLECTIONS} collection names from "
            'Available Milvus Collections in `"target_collections"` where the answer is likely to live '
            "(otherwise `[]`).\n"
        )
        collection_schema = ',\n  "target_collections": []'
        json_step = "4"
    else:
        json_step = "3"

    current_col_line = f"Current Collection: {current_collection}\n\n" if current_collection else ""
    thread_block = f"Slack Thread Context:\n{thread_context.strip()}\n\n" if thread_context.strip() else ""

    return (
        "You are a search query rewriter for a Slack knowledge base.\n"
        "No matching excerpts were found for the initial search. Do NOT call any tools or read any files.\n"
        "Instructions:\n"
        f"1. Rewrite or decompose the question into 1 to {DEFAULT_MAX_REFINED_QUERIES} concise, keyword-rich "
        'search queries in `"queries"` (resolve pronouns using thread context if present).\n'
        "2. Keep each query short and focused on key entities, error codes, or concepts.\n"
        f"{collection_instruction}"
        f"{json_step}. Return ONLY a single valid JSON object (no prose outside the JSON):\n"
        "{\n"
        '  "queries": ["query one", "query two"]'
        f"{collection_schema}\n"
        "}\n\n"
        f"{current_col_line}"
        f"{collection_block}"
        f"{thread_block}"
        f"Question:\n{question}\n"
    )


def _parse_rewrite_payload(
    *,
    raw_message: str,
    available_collections: list[str] | None = None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Parse JSON `queries` and optional `target_collections` from a rewrite response, failing closed."""
    cleaned = raw_message.strip()
    parsed: dict[str, Any] | None = None

    candidates: list[str] = [cleaned]
    fence_match = _JSON_FENCE_RE.search(cleaned)
    if fence_match:
        candidates.insert(0, fence_match.group(1).strip())
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(cleaned[first_brace : last_brace + 1].strip())

    for candidate in candidates:
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict) and ("queries" in obj or "target_collections" in obj):
                parsed = obj
                break
        except json.JSONDecodeError:
            continue

    if parsed is None:
        return (), ()

    queries = _sanitize_string_list(
        raw_items=parsed.get("queries"),
        limit=DEFAULT_MAX_REFINED_QUERIES,
    )
    allowed_collections = set(available_collections) if available_collections is not None else None
    target_collections = _sanitize_string_list(
        raw_items=parsed.get("target_collections"),
        limit=DEFAULT_MAX_FALLBACK_COLLECTIONS,
        allowed=allowed_collections,
    )
    return queries, target_collections


def rewrite_query_for_retrieval(
    *,
    question: str,
    thread_context: str = "",
    current_collection: str = "",
    available_collections: list[str] | None = None,
    llm_provider: str = DEFAULT_LLM_PROVIDER,
    dam_agent: str | None = None,
    dam_server: str | None = None,
    timeout: int = 120,
) -> tuple[tuple[str, ...], tuple[str, ...], int | None]:
    """Ask the LLM to rewrite a zero-hit question into better search queries and target collections."""
    prompt = _build_rewrite_prompt(
        question=question,
        thread_context=thread_context,
        current_collection=current_collection,
        available_collections=available_collections,
    )
    try:
        raw_message, duration_ms, _resolved = _invoke_llm_prompt(
            prompt=prompt,
            llm_provider=llm_provider,
            dam_agent=dam_agent,
            dam_server=dam_server,
            timeout=timeout,
        )
        queries, target_collections = _parse_rewrite_payload(
            raw_message=raw_message,
            available_collections=available_collections,
        )
        return queries, target_collections, duration_ms
    except Exception as exc:
        logger.warning("Query rewrite failed; falling back to abstain: %s", exc)
        return (), (), None


def _list_available_collections(*, client: MilvusClient, fallback_collection: str) -> list[str]:
    """Safely list available Milvus collections, falling back to `[fallback_collection]` on error."""
    try:
        raw = client.list_collections()
        if isinstance(raw, (list, tuple, set)):
            names = sorted({str(item).strip() for item in raw if isinstance(item, str) and item.strip()})
            if names:
                return names
    except Exception as exc:
        logger.warning("Could not list Milvus collections; using fallback collection: %s", exc)
    return [fallback_collection] if fallback_collection else []


def _hit_dedup_key(*, hit: dict[str, Any]) -> tuple[str, str]:
    """Build a stable deduplication key `(doc_key, text_prefix)` for a retrieved hit."""
    return (
        str(hit.get("doc_id") or hit.get("doc_name") or ""),
        str(hit.get("text") or "").strip()[:120],
    )


def _escape_milvus_string_literal(*, value: str) -> str:
    """Escape backslashes and double quotes for Milvus filter string literals."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _expand_sibling_chunks(
    *,
    client: MilvusClient,
    collection: str,
    seed_hits: list[dict[str, Any]],
    max_docs: int = DEFAULT_SIBLING_EXPANSION_MAX_DOCS,
    max_chunks_per_doc: int = DEFAULT_SIBLING_EXPANSION_MAX_CHUNKS_PER_DOC,
) -> list[dict[str, Any]]:
    """Fetch sibling chunks from the same document/thread for top seed hits."""
    if not seed_hits or max_docs <= 0 or max_chunks_per_doc <= 0:
        return []

    try:
        _anns_field, output_fields, primary_key_field = _inspect_collection_schema(
            client=client,
            collection_name=collection,
        )
    except Exception as exc:
        logger.warning("Could not inspect collection '%s' for sibling expansion: %s", collection, exc)
        return []

    sorted_seeds = sorted(
        seed_hits,
        key=lambda item: float(item.get("hybrid_score", item.get("score", 0.0))),
        reverse=True,
    )
    selected_seeds: list[dict[str, Any]] = []
    seen_doc_keys: set[str] = set()
    for seed in sorted_seeds:
        doc_key = str(seed.get("doc_id") or seed.get("doc_name") or "").strip()
        if not doc_key or doc_key in seen_doc_keys:
            continue
        seen_doc_keys.add(doc_key)
        selected_seeds.append(seed)
        if len(selected_seeds) >= max_docs:
            break

    expanded_hits: list[dict[str, Any]] = []
    for seed in selected_seeds:
        seed_doc_id = str(seed.get("doc_id") or "").strip()
        seed_doc_name = str(seed.get("doc_name") or "").strip()

        filter_field = ""
        filter_value = ""
        if seed_doc_id:
            for candidate_field in ("doc_id", "document_id"):
                if candidate_field in output_fields:
                    filter_field = candidate_field
                    filter_value = seed_doc_id
                    break
        if not filter_field and seed_doc_name:
            for candidate_field in ("doc_name", "document_name"):
                if candidate_field in output_fields:
                    filter_field = candidate_field
                    filter_value = seed_doc_name
                    break
        if not filter_field or not filter_value:
            continue

        escaped_value = _escape_milvus_string_literal(value=filter_value)
        try:
            rows = client.query(
                collection_name=collection,
                filter=f'{filter_field} == "{escaped_value}"',
                output_fields=output_fields,
                limit=max_chunks_per_doc,
            )
        except Exception as exc:
            logger.warning("Sibling chunk query failed for collection '%s': %s", collection, exc)
            continue
        if not isinstance(rows, list):
            continue

        seed_score = float(seed.get("hybrid_score", seed.get("score", 0.0)))
        sibling_score = round(min(1.0, seed_score * 0.95), 4)
        raw_seed_permalink = seed.get("permalink")
        doc_permalink: str | None = (
            raw_seed_permalink if isinstance(raw_seed_permalink, str) and raw_seed_permalink else None
        )
        doc_siblings: list[dict[str, Any]] = []

        for row in rows:
            if not isinstance(row, dict):
                continue
            entity = row.get("entity") if isinstance(row.get("entity"), dict) else row
            text = entity.get("text") or entity.get("content") or ""
            if not text:
                for field_name in output_fields:
                    if field_name == primary_key_field:
                        continue
                    candidate = entity.get(field_name)
                    if isinstance(candidate, str) and candidate.strip():
                        text = candidate
                        break

            text_str = str(text)
            if not text_str.strip() or _is_bot_reply_chunk(text=text_str):
                continue

            doc_name = (
                entity.get("doc_name")
                or entity.get("document_name")
                or entity.get("name")
                or seed_doc_name
                or "unknown"
            )
            doc_id = (
                entity.get("doc_id")
                or entity.get("document_id")
                or entity.get("id")
                or row.get(primary_key_field)
                or row.get("id")
                or seed_doc_id
                or ""
            )
            metadata = {
                key: value
                for key, value in entity.items()
                if key not in {"text", "content", "doc_name", "document_name", "doc_id", "document_id"}
            }
            permalink = _extract_permalink(text=text_str, metadata=metadata)
            if permalink and not doc_permalink:
                doc_permalink = permalink

            doc_siblings.append(
                {
                    "score": sibling_score,
                    "hybrid_score": sibling_score,
                    "lexical_overlap": 0.0,
                    "text": text_str,
                    "doc_name": str(doc_name),
                    "doc_id": str(doc_id),
                    "permalink": permalink,
                    "metadata": metadata,
                    "collection": collection,
                }
            )

        if doc_permalink:
            for sibling in doc_siblings:
                if not sibling.get("permalink"):
                    sibling["permalink"] = doc_permalink

        expanded_hits.extend(doc_siblings)

    return expanded_hits


def _merge_hits(
    *,
    hit_lists: list[list[dict[str, Any]]],
    top_k: int,
    max_chunks_per_doc: int = DEFAULT_MAX_CHUNKS_PER_DOC,
) -> list[dict[str, Any]]:
    """Merge hits across queries/collections, deduplicating and enforcing per-doc and top_k limits."""
    best_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for hit_list in hit_lists:
        for hit in hit_list:
            key = _hit_dedup_key(hit=hit)
            score = float(hit.get("hybrid_score", hit.get("score", 0.0)))
            existing = best_by_key.get(key)
            if existing is None or score > float(existing.get("hybrid_score", existing.get("score", 0.0))):
                best_by_key[key] = dict(hit)

    sorted_hits = sorted(
        best_by_key.values(),
        key=lambda item: float(item.get("hybrid_score", item.get("score", 0.0))),
        reverse=True,
    )

    merged: list[dict[str, Any]] = []
    per_doc_counts: dict[str, int] = {}
    for hit in sorted_hits:
        doc_key = str(hit.get("doc_id") or hit.get("doc_name") or "")
        count = per_doc_counts.get(doc_key, 0)
        if max_chunks_per_doc > 0 and count >= max_chunks_per_doc:
            continue
        per_doc_counts[doc_key] = count + 1
        merged.append(hit)
        if len(merged) >= top_k:
            break
    return merged


def _retrieve_multi_query(
    *,
    client: MilvusClient,
    collections: list[str],
    queries: list[str],
    ollama_url: str,
    embed_model: str,
    top_k: int,
    min_score: float = DEFAULT_MIN_SCORE,
    embed_prefix: str = "",
    embed_provider: str = DEFAULT_EMBED_PROVIDER,
    max_chunks_per_doc: int = DEFAULT_MAX_CHUNKS_PER_DOC,
    existing_hits: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Embed each query and search each collection, merging and deduplicating hits."""
    unique_collections = list(dict.fromkeys(c.strip() for c in collections if c and c.strip()))
    unique_queries = list(dict.fromkeys(q.strip() for q in queries if q and q.strip()))
    hit_lists: list[list[dict[str, Any]]] = [list(existing_hits)] if existing_hits else []

    for query in unique_queries:
        query_vector = embed_query(
            question=query,
            ollama_url=ollama_url,
            model=embed_model,
            embed_prefix=embed_prefix,
            embed_provider=embed_provider,
        )
        for coll in unique_collections:
            try:
                coll_hits = retrieve_context(
                    client=client,
                    collection=coll,
                    query_vector=query_vector,
                    top_k=top_k,
                    question=query,
                    min_score=min_score,
                    max_chunks_per_doc=max_chunks_per_doc,
                )
            except Exception as exc:
                logger.warning("Skipping collection '%s' during multi-query retrieval: %s", coll, exc)
                continue
            tagged_hits: list[dict[str, Any]] = []
            for hit in coll_hits:
                tagged = dict(hit)
                tagged.setdefault("collection", coll)
                tagged_hits.append(tagged)
            if tagged_hits:
                hit_lists.append(tagged_hits)

    return _merge_hits(hit_lists=hit_lists, top_k=top_k, max_chunks_per_doc=max_chunks_per_doc)


def _slack_api_call(
    *,
    token: str,
    method: str,
    endpoint: str,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    timeout: int = 30,
) -> dict[str, Any]:
    """Invoke a Slack Web API endpoint with rate-limit retries (never logs tokens)."""
    url = f"{SLACK_API_BASE_URL}/{endpoint.lstrip('/')}"
    headers = {"Authorization": f"Bearer {token}"}

    for attempt in range(_MAX_RATE_LIMIT_RETRIES + 1):
        if method.upper() == "POST":
            if json_body is not None:
                response = requests.post(url, headers=headers, json=json_body, timeout=timeout)
            else:
                response = requests.post(url, headers=headers, data=params or {}, timeout=timeout)
        else:
            response = requests.get(url, headers=headers, params=params or {}, timeout=timeout)

        if response.status_code == 429 and attempt < _MAX_RATE_LIMIT_RETRIES:
            retry_after = int(response.headers.get("Retry-After", "1") or "1")
            logger.warning("Slack API rate limited on %s; retrying after %ss", endpoint, retry_after)
            time.sleep(max(retry_after, 1))
            continue

        response.raise_for_status()
        payload = response.json()
        if not payload.get("ok"):
            error_code = payload.get("error", "unknown_error")
            needed = payload.get("needed")
            detail = f"{error_code} (needed={needed})" if needed else str(error_code)
            raise RuntimeError(f"Slack API error on {endpoint}: {detail}")
        return payload

    raise RuntimeError(f"Slack API rate limit retries exceeded on {endpoint}")


def _resolve_channel_id(*, token: str, channel_name: str) -> str:
    """Resolve a Slack channel name (or ID) to its Slack channel ID."""
    target = channel_name.strip().lstrip("#").lower()
    channel_type_candidates = ["public_channel,private_channel", "public_channel"]

    for idx, channel_types in enumerate(channel_type_candidates):
        cursor: str | None = None
        try:
            while True:
                params: dict[str, Any] = {
                    "types": channel_types,
                    "exclude_archived": "true",
                    "limit": 200,
                }
                if cursor:
                    params["cursor"] = cursor
                payload = _slack_api_call(
                    token=token,
                    method="GET",
                    endpoint="conversations.list",
                    params=params,
                )
                for channel in payload.get("channels", []):
                    cid = str(channel.get("id") or "")
                    cname = str(channel.get("name") or "").lower()
                    if cname == target or cid.lower() == target:
                        return cid
                cursor = (payload.get("response_metadata") or {}).get("next_cursor") or None
                if not cursor:
                    break
            break
        except RuntimeError as exc:
            if idx == 0 and "missing_scope" in str(exc):
                logger.warning("Private channel listing scope unavailable; falling back to public channels.")
                continue
            raise

    raise RuntimeError(f"Slack channel '#{channel_name.lstrip('#')}' was not found or is not accessible.")


def _post_slack_message(
    *,
    token: str,
    channel_id: str,
    text: str,
    thread_ts: str | None = None,
) -> dict[str, Any]:
    """Post a Slack message, optionally inside a thread."""
    body: dict[str, Any] = {"channel": channel_id, "text": text}
    if thread_ts:
        body["thread_ts"] = thread_ts
    return _slack_api_call(
        token=token,
        method="POST",
        endpoint="chat.postMessage",
        json_body=body,
    )


def _strip_slack_formatting(*, text: str) -> str:
    """Strip matching outer Slack formatting wrappers and quotes without altering inner text."""
    stripped = text.strip()
    if stripped.startswith("```") and stripped.endswith("```") and len(stripped) >= 6:
        stripped = stripped[3:-3].strip()
    wrappers = ("`", "*", "_", "~", '"', "'")
    changed = True
    while changed and len(stripped) >= 2:
        changed = False
        for wrapper in wrappers:
            if stripped.startswith(wrapper) and stripped.endswith(wrapper) and len(stripped) > 2:
                stripped = stripped[1:-1].strip()
                changed = True
                break
    return stripped


_QUESTION_STARTERS = frozenset(
    {
        "what",
        "what's",
        "whats",
        "when",
        "where",
        "who",
        "whom",
        "whose",
        "why",
        "how",
        "which",
        "can",
        "could",
        "would",
        "should",
        "is",
        "are",
        "do",
        "does",
        "did",
        "will",
        "explain",
        "tell",
        "show",
        "help",
    }
)


def _extract_trigger(
    *,
    msg: dict[str, Any],
    bot_user_id: str,
    bot_id: str,
) -> tuple[str | None, str | None]:
    """Classify an incoming Slack message; only responds when this bot is explicitly @mentioned."""
    subtype = msg.get("subtype")
    if subtype in _SYSTEM_SUBTYPES:
        return None, None
    msg_bot_id = str(msg.get("bot_id") or "")
    if msg_bot_id or (bot_id and msg_bot_id == bot_id):
        return None, None
    if bot_user_id and str(msg.get("user") or "") == bot_user_id:
        return None, None

    raw_text = str(msg.get("text") or "").strip()
    if not raw_text or _contains_bot_reply_footer(text=raw_text) or not bot_user_id:
        return None, None

    mention_re = re.compile(rf"<@{re.escape(bot_user_id)}(?:\|[^>]*)?>")
    if not mention_re.search(raw_text):
        return None, None

    cleaned_text = mention_re.sub("", raw_text).strip()
    cleaned_text = _strip_slack_formatting(text=cleaned_text)
    if not cleaned_text:
        return None, None

    lowered = cleaned_text.lower()
    if lowered == "!sync" or lowered.startswith("!sync "):
        return "sync", None
    if lowered.startswith("!ask "):
        question = _strip_slack_formatting(text=cleaned_text[5:])
        return ("ask", question) if question else (None, None)
    return "ask", cleaned_text


def _fetch_thread_context(
    *,
    token: str,
    channel_id: str,
    thread_ts: str,
    current_ts: str,
    limit: int = DEFAULT_THREAD_CONTEXT_LIMIT,
    max_chars: int = DEFAULT_THREAD_CONTEXT_MAX_CHARS,
) -> str:
    """Fetch recent Slack thread messages for context, skipping the current message and bot footers."""
    if not thread_ts or thread_ts == current_ts:
        return ""
    try:
        resp = _slack_api_call(
            token=token,
            method="GET",
            endpoint="conversations.replies",
            params={"channel": channel_id, "ts": thread_ts, "limit": 50},
        )
        messages = resp.get("messages") or []
        lines: list[str] = []
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            if str(msg.get("ts") or "") == current_ts:
                continue
            raw_text = str(msg.get("text") or "").strip()
            if not raw_text or _contains_bot_reply_footer(text=raw_text):
                continue
            cleaned = _strip_slack_formatting(text=raw_text)
            if not cleaned:
                continue
            speaker = str(msg.get("user") or msg.get("bot_id") or "user")
            lines.append(f"{speaker}: {cleaned}")

        if limit > 0:
            lines = lines[-limit:]
        joined = "\n".join(lines)
        if max_chars > 0 and len(joined) > max_chars:
            joined = joined[:max_chars].rstrip()
        return joined
    except Exception as exc:
        logger.warning("Could not fetch Slack thread context: %s", exc)
        return ""


def _sum_durations(*, durations: list[int | None]) -> int | None:
    """Sum non-None duration_ms values, returning None when all are None."""
    valid = [d for d in durations if d is not None]
    return sum(valid) if valid else None


def _answer_question(
    *,
    client: MilvusClient,
    collection: str,
    question: str,
    ollama_url: str = "http://localhost:11434",
    embed_model: str = DEFAULT_EMBED_MODEL,
    top_k: int,
    min_score: float = DEFAULT_MIN_SCORE,
    high_confidence_score: float = DEFAULT_HIGH_CONFIDENCE_SCORE,
    embed_prefix: str = "",
    embed_provider: str = DEFAULT_EMBED_PROVIDER,
    llm_provider: str = DEFAULT_LLM_PROVIDER,
    dam_agent: str | None = None,
    dam_server: str | None = None,
    enable_corrective_rag: bool = False,
    thread_context: str = "",
    allow_cross_channel: bool = False,
) -> tuple[str, int | None, list[dict[str, Any]], ConfidenceAssessment]:
    """Run embed -> retrieve -> LLM synthesis (with optional 1-retry corrective RAG) -> confidence assessment."""
    query_vector = embed_query(
        question=question,
        ollama_url=ollama_url,
        model=embed_model,
        embed_prefix=embed_prefix,
        embed_provider=embed_provider,
    )
    hits = retrieve_context(
        client=client,
        collection=collection,
        query_vector=query_vector,
        top_k=top_k,
        question=question,
        min_score=min_score,
    )

    available_collections = (
        _list_available_collections(client=client, fallback_collection=collection)
        if enable_corrective_rag and allow_cross_channel
        else None
    )

    if not hits:
        if not enable_corrective_rag:
            logger.info("Abstaining early for query: no chunks met min_score=%.2f", min_score)
            assessment = assess_confidence(
                hits=[],
                synthesis={"answerable": False, "confidence": "low"},
                min_score=min_score,
                high_confidence_score=high_confidence_score,
            )
            return "", 0, hits, assessment

        rewritten_queries, target_collections, rewrite_ms = rewrite_query_for_retrieval(
            question=question,
            thread_context=thread_context,
            current_collection=collection,
            available_collections=available_collections,
            llm_provider=llm_provider,
            dam_agent=dam_agent,
            dam_server=dam_server,
        )
        if not rewritten_queries and not target_collections:
            logger.info("Abstaining after empty query rewrite: no chunks met min_score=%.2f", min_score)
            assessment = assess_confidence(
                hits=[],
                synthesis={"answerable": False, "confidence": "low"},
                min_score=min_score,
                high_confidence_score=high_confidence_score,
            )
            return "", rewrite_ms if rewrite_ms is not None else 0, [], assessment

        search_collections = list(dict.fromkeys([collection, *target_collections]))
        search_queries = list(rewritten_queries) if rewritten_queries else [question]
        logger.info(
            "Corrective RAG Trigger A: searching %d collection(s) with %d rewritten query/queries",
            len(search_collections),
            len(search_queries),
        )
        hits = _retrieve_multi_query(
            client=client,
            collections=search_collections,
            queries=search_queries,
            ollama_url=ollama_url,
            embed_model=embed_model,
            top_k=top_k,
            min_score=min_score,
            embed_prefix=embed_prefix,
            embed_provider=embed_provider,
        )
        if not hits:
            logger.info("Abstaining after corrective retry: no chunks met min_score=%.2f", min_score)
            assessment = assess_confidence(
                hits=[],
                synthesis={"answerable": False, "confidence": "low"},
                min_score=min_score,
                high_confidence_score=high_confidence_score,
            )
            return "", rewrite_ms if rewrite_ms is not None else 0, [], assessment

        synthesis, synth_ms, _resolved_provider = synthesize_answer(
            question=question,
            hits=hits,
            thread_context=thread_context,
            allow_refinement=False,
            llm_provider=llm_provider,
            dam_agent=dam_agent,
            dam_server=dam_server,
        )
        assessment = assess_confidence(
            hits=hits,
            synthesis=synthesis,
            min_score=min_score,
            high_confidence_score=high_confidence_score,
        )
        total_ms = _sum_durations(durations=[rewrite_ms, synth_ms])
        logger.info(
            "Confidence assessment (after Trigger A): level=%s score=%.4f retrieval_score=%.4f answerable=%s",
            assessment.level,
            assessment.score,
            assessment.retrieval_score,
            assessment.answerable,
        )
        return str(synthesis.get("answer") or ""), total_ms, hits, assessment

    synthesis, duration_ms, _resolved_provider = synthesize_answer(
        question=question,
        hits=hits,
        thread_context=thread_context,
        available_collections=available_collections,
        allow_refinement=enable_corrective_rag,
        llm_provider=llm_provider,
        dam_agent=dam_agent,
        dam_server=dam_server,
    )
    assessment = assess_confidence(
        hits=hits,
        synthesis=synthesis,
        min_score=min_score,
        high_confidence_score=high_confidence_score,
    )

    if enable_corrective_rag and not (assessment.level == "high" and assessment.answerable):
        refined_queries = list(synthesis.get("refined_queries") or ())
        target_collections = list(synthesis.get("target_collections") or ())
        sibling_hits = _expand_sibling_chunks(
            client=client,
            collection=collection,
            seed_hits=hits,
        )
        multi_hits: list[dict[str, Any]] = []
        if refined_queries or target_collections:
            search_collections = list(dict.fromkeys([collection, *target_collections]))
            search_queries = refined_queries if refined_queries else [question]
            logger.info(
                "Corrective RAG Trigger B: retrying %d collection(s) with %d refined query/queries",
                len(search_collections),
                len(search_queries),
            )
            multi_hits = _retrieve_multi_query(
                client=client,
                collections=search_collections,
                queries=search_queries,
                ollama_url=ollama_url,
                embed_model=embed_model,
                top_k=top_k,
                min_score=min_score,
                embed_prefix=embed_prefix,
                embed_provider=embed_provider,
            )
        if sibling_hits or refined_queries or target_collections:
            if sibling_hits:
                logger.info(
                    "Corrective RAG Trigger B: expanded %d sibling chunk(s) from same-thread documents",
                    len(sibling_hits),
                )
            merged_hits = _merge_hits(
                hit_lists=[hits, sibling_hits, multi_hits],
                top_k=max(top_k, DEFAULT_SIBLING_EXPANSION_MAX_CHUNKS_PER_DOC + 2),
                max_chunks_per_doc=max(DEFAULT_MAX_CHUNKS_PER_DOC, DEFAULT_SIBLING_EXPANSION_MAX_CHUNKS_PER_DOC),
            )
            pass1_keys = {_hit_dedup_key(hit=hit) for hit in hits}
            merged_keys = {_hit_dedup_key(hit=hit) for hit in merged_hits}
            if merged_keys - pass1_keys:
                hits = merged_hits
                synthesis, retry_ms, _resolved_provider = synthesize_answer(
                    question=question,
                    hits=hits,
                    thread_context=thread_context,
                    allow_refinement=False,
                    llm_provider=llm_provider,
                    dam_agent=dam_agent,
                    dam_server=dam_server,
                )
                assessment = assess_confidence(
                    hits=hits,
                    synthesis=synthesis,
                    min_score=min_score,
                    high_confidence_score=high_confidence_score,
                )
                duration_ms = _sum_durations(durations=[duration_ms, retry_ms])
            else:
                logger.info("Corrective RAG Trigger B yielded no new chunks; skipping second synthesis.")

    logger.info(
        "Confidence assessment: level=%s score=%.4f retrieval_score=%.4f answerable=%s",
        assessment.level,
        assessment.score,
        assessment.retrieval_score,
        assessment.answerable,
    )
    return str(synthesis.get("answer") or ""), duration_ms, hits, assessment


def _handle_sync_command(
    *,
    client: MilvusClient,
    milvus_uri: str,
    collection: str,
    flow_file: str,
    token: str,
    channel_id: str,
    thread_ts: str,
    footer: str = BOT_REPLY_FOOTER,
) -> MilvusClient:
    """Close MilvusClient, execute the docpipe sync flow, reopen MilvusClient, and post status."""
    logger.info("Executing sync flow '%s' in response to !sync", flow_file)
    client.close()
    sync_error: Exception | None = None
    try:
        manager = DocpipeFlowManager(flow_file=flow_file, configure_logging=False)
        manager.execute()
    except Exception as exc:
        sync_error = exc
        logger.error("Slack sync flow failed: %s", exc)
    finally:
        reopened_client = _open_milvus_client(milvus_uri=milvus_uri)

    if sync_error is not None:
        status_text = f"Sync failed: `{sync_error}`\n\n{footer}"
    else:
        row_count_info = ""
        try:
            if reopened_client.has_collection(collection_name=collection):
                stats = reopened_client.get_collection_stats(collection_name=collection)
                row_count_info = f" Collection `{collection}` now has {stats.get('row_count', 0)} chunk(s)."
        except Exception as stats_exc:
            logger.warning("Could not read collection stats after sync: %s", stats_exc)
        status_text = f"Sync completed for `{flow_file}`.{row_count_info}\n\n{footer}"

    _post_slack_message(
        token=token,
        channel_id=channel_id,
        text=status_text,
        thread_ts=thread_ts,
    )
    return reopened_client


def _run_one_shot(
    *,
    question: str,
    milvus_uri: str,
    collection: str,
    ollama_url: str,
    embed_model: str,
    top_k: int,
    post_to_slack: bool,
    channel_name: str,
    min_score: float = DEFAULT_MIN_SCORE,
    high_confidence_score: float = DEFAULT_HIGH_CONFIDENCE_SCORE,
    embed_prefix: str = "",
    embed_provider: str = DEFAULT_EMBED_PROVIDER,
    llm_provider: str = DEFAULT_LLM_PROVIDER,
    dam_agent: str | None = None,
    dam_server: str | None = None,
    enable_corrective_rag: bool = False,
    allow_cross_channel: bool = False,
) -> None:
    """Execute a single local RAG query and optionally post the Q&A thread to Slack."""
    resolved_provider = resolve_llm_provider(llm_provider=llm_provider)
    reply_footer = _bot_reply_footer(llm_provider=resolved_provider)
    client = _open_milvus_client(milvus_uri=milvus_uri)
    try:
        answer, duration_ms, hits, assessment = _answer_question(
            client=client,
            collection=collection,
            question=question,
            ollama_url=ollama_url,
            embed_model=embed_model,
            top_k=top_k,
            min_score=min_score,
            high_confidence_score=high_confidence_score,
            embed_prefix=embed_prefix,
            embed_provider=embed_provider,
            llm_provider=resolved_provider,
            dam_agent=dam_agent,
            dam_server=dam_server,
            enable_corrective_rag=enable_corrective_rag,
            allow_cross_channel=allow_cross_channel,
        )
    finally:
        client.close()

    formatted_reply = format_rag_reply(
        answer=answer,
        assessment=assessment,
        hits=hits,
        include_footer=False,
    )
    print(f"Question: {question}")
    print(f"Retrieved chunks: {len(hits)}")
    print(
        f"Confidence: {assessment.level.upper()} ({assessment.score:.2f} | retrieval={assessment.retrieval_score:.2f})"
    )
    if assessment.reason:
        print(f"Confidence reason: {assessment.reason}")
    if duration_ms is not None:
        provider_label = "DAM" if resolved_provider == "dam" else "Bob"
        print(f"{provider_label} synthesis time: {duration_ms} ms")
    print("\nAnswer:\n" + formatted_reply)

    if post_to_slack:
        token = _resolve_slack_token()
        auth_info = _slack_api_call(token=token, method="POST", endpoint="auth.test")
        team_url = str(auth_info.get("url") or "").rstrip("/")
        channel_id = _resolve_channel_id(token=token, channel_name=channel_name)
        parent_resp = _post_slack_message(
            token=token,
            channel_id=channel_id,
            text=f"*Question:* {question}",
        )
        parent_ts = str(parent_resp.get("ts") or "")
        slack_reply = format_rag_reply(
            answer=answer,
            assessment=assessment,
            hits=hits,
            include_footer=True,
            team_url=team_url,
            channel_id=channel_id,
            footer=reply_footer,
        )
        _post_slack_message(
            token=token,
            channel_id=channel_id,
            text=slack_reply,
            thread_ts=parent_ts or None,
        )
        logger.info("Posted question and threaded RAG reply to #%s", channel_name.lstrip("#"))


_MAX_REPLIED_TS_HISTORY = 500


def _load_channel_state(*, state_file: Path, channel_id: str) -> tuple[str | None, list[str]]:
    """Load persisted checkpoint timestamp and replied message IDs for a Slack channel."""
    if not state_file.exists():
        return None, []
    try:
        raw_data = json.loads(state_file.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Failed to read state file %s (starting fresh): %s", state_file, exc)
        return None, []

    if not isinstance(raw_data, dict):
        return None, []
    channel_state = raw_data.get(channel_id)
    if not isinstance(channel_state, dict):
        return None, []

    last_ts = channel_state.get("last_processed_ts")
    replied = channel_state.get("replied_ts")
    replied_list = [str(item) for item in replied] if isinstance(replied, list) else []
    return (str(last_ts) if last_ts else None), replied_list[-_MAX_REPLIED_TS_HISTORY:]


def _save_channel_state(
    *,
    state_file: Path,
    channel_id: str,
    last_processed_ts: str,
    replied_ts: list[str],
) -> None:
    """Atomically persist the per-channel checkpoint timestamp and replied message IDs."""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    all_state: dict[str, Any] = {}
    if state_file.exists():
        try:
            loaded = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                all_state = loaded
        except Exception:
            all_state = {}

    all_state[channel_id] = {
        "last_processed_ts": last_processed_ts,
        "replied_ts": replied_ts[-_MAX_REPLIED_TS_HISTORY:],
    }
    tmp_file = state_file.with_suffix(".tmp")
    tmp_file.write_text(json.dumps(all_state, indent=2) + "\n", encoding="utf-8")
    tmp_file.replace(state_file)


def _fetch_thread_replies_since(
    *,
    token: str,
    channel_id: str,
    parent_ts: str,
    oldest_ts: str,
) -> list[dict[str, Any]]:
    """Fetch replies in a thread strictly newer than oldest_ts (excluding the parent message)."""
    oldest_num = float(oldest_ts)
    replies: list[dict[str, Any]] = []
    cursor: str | None = None

    while True:
        params: dict[str, Any] = {
            "channel": channel_id,
            "ts": parent_ts,
            "oldest": oldest_ts,
            "limit": 200,
        }
        if cursor:
            params["cursor"] = cursor
        payload = _slack_api_call(
            token=token,
            method="GET",
            endpoint="conversations.replies",
            params=params,
        )
        for reply in payload.get("messages", []):
            reply_ts = str(reply.get("ts") or "")
            if not reply_ts or reply_ts == parent_ts:
                continue
            if float(reply_ts) > oldest_num:
                if not reply.get("thread_ts"):
                    reply = {**reply, "thread_ts": parent_ts}
                replies.append(reply)

        cursor = (payload.get("response_metadata") or {}).get("next_cursor") or None
        if not cursor:
            break

    return replies


def _fetch_messages_since(
    *,
    token: str,
    channel_id: str,
    oldest_ts: str,
    recent_thread_scan_limit: int = 100,
) -> list[dict[str, Any]]:
    """Fetch new top-level messages AND new replies inside recently active threads."""
    oldest_num = float(oldest_ts)
    collected_by_ts: dict[str, dict[str, Any]] = {}
    active_thread_parents: list[str] = []
    cursor: str | None = None

    while True:
        params: dict[str, Any] = {"channel": channel_id, "limit": recent_thread_scan_limit}
        if cursor:
            params["cursor"] = cursor
        history = _slack_api_call(
            token=token,
            method="GET",
            endpoint="conversations.history",
            params=params,
        )
        page_messages = history.get("messages", [])
        oldest_in_page: float | None = None

        for msg in page_messages:
            msg_ts_str = str(msg.get("ts") or "")
            if not msg_ts_str:
                continue
            msg_ts_num = float(msg_ts_str)
            if oldest_in_page is None or msg_ts_num < oldest_in_page:
                oldest_in_page = msg_ts_num

            if msg_ts_num > oldest_num:
                collected_by_ts[msg_ts_str] = msg

            reply_count = int(msg.get("reply_count") or 0)
            latest_reply_num = float(msg.get("latest_reply") or 0)
            if reply_count > 0 and latest_reply_num > oldest_num:
                active_thread_parents.append(msg_ts_str)

        cursor = (history.get("response_metadata") or {}).get("next_cursor") or None
        # Stop paging once we've scanned past oldest_num (after inspecting the recent thread window).
        if not cursor or oldest_in_page is None or oldest_in_page <= oldest_num:
            break

    for parent_ts in active_thread_parents:
        thread_replies = _fetch_thread_replies_since(
            token=token,
            channel_id=channel_id,
            parent_ts=parent_ts,
            oldest_ts=oldest_ts,
        )
        for reply in thread_replies:
            reply_ts = str(reply.get("ts") or "")
            if reply_ts:
                collected_by_ts[reply_ts] = reply

    collected = list(collected_by_ts.values())
    collected.sort(key=lambda item: float(item.get("ts") or 0))
    return collected


def _poll_channel_once(
    *,
    token: str,
    channel_id: str,
    bot_user_id: str,
    bot_id: str,
    last_seen_ts: str,
    replied_ts: list[str],
    state_file: Path,
    skip_replied_threads: bool,
    client: MilvusClient,
    milvus_uri: str,
    collection: str,
    ollama_url: str,
    embed_model: str,
    top_k: int,
    flow_file: str,
    min_score: float = DEFAULT_MIN_SCORE,
    high_confidence_score: float = DEFAULT_HIGH_CONFIDENCE_SCORE,
    embed_prefix: str = "",
    team_url: str = "",
    embed_provider: str = DEFAULT_EMBED_PROVIDER,
    llm_provider: str = DEFAULT_LLM_PROVIDER,
    dam_agent: str | None = None,
    dam_server: str | None = None,
    enable_corrective_rag: bool = False,
    allow_cross_channel: bool = False,
) -> tuple[str, list[str], MilvusClient]:
    """Poll Slack conversations.history once, process all missed/new triggers, and persist state."""
    resolved_provider = resolve_llm_provider(llm_provider=llm_provider)
    reply_footer = _bot_reply_footer(llm_provider=resolved_provider)
    new_messages = _fetch_messages_since(
        token=token,
        channel_id=channel_id,
        oldest_ts=last_seen_ts,
    )
    replied_set = set(replied_ts)

    for msg in new_messages:
        msg_ts = str(msg.get("ts") or "")
        if not msg_ts:
            continue

        reply_thread_ts = str(msg.get("thread_ts") or msg_ts)
        is_thread_reply = reply_thread_ts != msg_ts

        if msg_ts in replied_set:
            if float(msg_ts) > float(last_seen_ts):
                last_seen_ts = msg_ts
            _save_channel_state(
                state_file=state_file,
                channel_id=channel_id,
                last_processed_ts=last_seen_ts,
                replied_ts=replied_ts,
            )
            continue

        if skip_replied_threads and not is_thread_reply and int(msg.get("reply_count") or 0) > 0:
            if float(msg_ts) > float(last_seen_ts):
                last_seen_ts = msg_ts
            _save_channel_state(
                state_file=state_file,
                channel_id=channel_id,
                last_processed_ts=last_seen_ts,
                replied_ts=replied_ts,
            )
            continue

        command, question = _extract_trigger(
            msg=msg,
            bot_user_id=bot_user_id,
            bot_id=bot_id,
        )
        if command == "sync":
            client = _handle_sync_command(
                client=client,
                milvus_uri=milvus_uri,
                collection=collection,
                flow_file=flow_file,
                token=token,
                channel_id=channel_id,
                thread_ts=reply_thread_ts,
                footer=reply_footer,
            )
            replied_ts.append(msg_ts)
            replied_set.add(msg_ts)
        elif command == "ask" and question:
            logger.info("Processing RAG query from Slack message ts=%s (thread_ts=%s)", msg_ts, reply_thread_ts)
            try:
                thread_context = (
                    _fetch_thread_context(
                        token=token,
                        channel_id=channel_id,
                        thread_ts=reply_thread_ts,
                        current_ts=msg_ts,
                    )
                    if is_thread_reply
                    else ""
                )
                answer, _duration_ms, hits, assessment = _answer_question(
                    client=client,
                    collection=collection,
                    question=question,
                    ollama_url=ollama_url,
                    embed_model=embed_model,
                    top_k=top_k,
                    min_score=min_score,
                    high_confidence_score=high_confidence_score,
                    embed_prefix=embed_prefix,
                    embed_provider=embed_provider,
                    llm_provider=resolved_provider,
                    dam_agent=dam_agent,
                    dam_server=dam_server,
                    enable_corrective_rag=enable_corrective_rag,
                    thread_context=thread_context,
                    allow_cross_channel=allow_cross_channel,
                )
                reply_text = format_rag_reply(
                    answer=answer,
                    assessment=assessment,
                    hits=hits,
                    include_footer=True,
                    team_url=team_url,
                    channel_id=channel_id,
                    footer=reply_footer,
                )
            except Exception as exc:
                logger.error("Failed to answer Slack query ts=%s: %s", msg_ts, exc)
                reply_text = f"Sorry, I could not answer that question: `{exc}`\n\n{reply_footer}"

            _post_slack_message(
                token=token,
                channel_id=channel_id,
                text=reply_text,
                thread_ts=reply_thread_ts,
            )
            replied_ts.append(msg_ts)
            replied_set.add(msg_ts)
        elif not msg.get("bot_id") and msg.get("subtype") not in _SYSTEM_SUBTYPES:
            logger.info("Skipping non-mention message ts=%s", msg_ts)

        if float(msg_ts) > float(last_seen_ts):
            last_seen_ts = msg_ts
        replied_ts = replied_ts[-_MAX_REPLIED_TS_HISTORY:]
        _save_channel_state(
            state_file=state_file,
            channel_id=channel_id,
            last_processed_ts=last_seen_ts,
            replied_ts=replied_ts,
        )

    return last_seen_ts, replied_ts, client


def _run_slack_loop(
    *,
    channel_name: str,
    milvus_uri: str,
    collection: str,
    ollama_url: str,
    embed_model: str,
    top_k: int,
    poll_interval: float,
    flow_file: str,
    state_file: Path,
    lookback_seconds: float,
    once: bool,
    min_score: float = DEFAULT_MIN_SCORE,
    high_confidence_score: float = DEFAULT_HIGH_CONFIDENCE_SCORE,
    embed_prefix: str = "",
    embed_provider: str = DEFAULT_EMBED_PROVIDER,
    llm_provider: str = DEFAULT_LLM_PROVIDER,
    dam_agent: str | None = None,
    dam_server: str | None = None,
    enable_corrective_rag: bool = False,
    allow_cross_channel: bool = False,
) -> None:
    """Poll the configured Slack channel and reply in-thread to RAG queries and `!sync`."""
    resolved_provider = resolve_llm_provider(llm_provider=llm_provider)
    logger.info("Slack RAG bot synthesis backend: %s", resolved_provider)
    if resolved_provider == "dam":
        # Fail at startup, not on every question, when the DAM agent cannot be resolved.
        _resolve_dam_agent(dam_agent=dam_agent, dam_server=dam_server)
    token = _resolve_slack_token()
    auth_info = _slack_api_call(token=token, method="POST", endpoint="auth.test")
    bot_user_id = str(auth_info.get("user_id") or "")
    bot_id = str(auth_info.get("bot_id") or "")
    team_url = str(auth_info.get("url") or "").rstrip("/")
    channel_id = _resolve_channel_id(token=token, channel_name=channel_name)

    saved_ts, replied_ts = _load_channel_state(state_file=state_file, channel_id=channel_id)
    is_cold_start = saved_ts is None
    if saved_ts is not None:
        last_seen_ts = saved_ts
        logger.info(
            "Resuming Slack RAG bot on #%s (channel_id=%s) from checkpoint last_seen_ts=%s",
            channel_name.lstrip("#"),
            channel_id,
            last_seen_ts,
        )
    else:
        lookback_ts = max(0.0, time.time() - max(lookback_seconds, 0.0))
        last_seen_ts = f"{lookback_ts:.6f}"
        _save_channel_state(
            state_file=state_file,
            channel_id=channel_id,
            last_processed_ts=last_seen_ts,
            replied_ts=replied_ts,
        )
        logger.info(
            "Cold-starting Slack RAG bot on #%s (channel_id=%s) with %.0fs lookback (last_seen_ts=%s)",
            channel_name.lstrip("#"),
            channel_id,
            lookback_seconds,
            last_seen_ts,
        )

    client = _open_milvus_client(milvus_uri=milvus_uri)
    try:
        while True:
            try:
                last_seen_ts, replied_ts, client = _poll_channel_once(
                    token=token,
                    channel_id=channel_id,
                    bot_user_id=bot_user_id,
                    bot_id=bot_id,
                    last_seen_ts=last_seen_ts,
                    replied_ts=replied_ts,
                    state_file=state_file,
                    skip_replied_threads=is_cold_start,
                    client=client,
                    milvus_uri=milvus_uri,
                    collection=collection,
                    ollama_url=ollama_url,
                    embed_model=embed_model,
                    top_k=top_k,
                    flow_file=flow_file,
                    min_score=min_score,
                    high_confidence_score=high_confidence_score,
                    embed_prefix=embed_prefix,
                    team_url=team_url,
                    embed_provider=embed_provider,
                    llm_provider=resolved_provider,
                    dam_agent=dam_agent,
                    dam_server=dam_server,
                    enable_corrective_rag=enable_corrective_rag,
                    allow_cross_channel=allow_cross_channel,
                )
                is_cold_start = False
            except requests.RequestException as exc:
                if once:
                    raise
                logger.warning("Transient Slack poll error (retrying in %.1fs): %s", poll_interval, exc)
            if once:
                break
            time.sleep(poll_interval)
    except KeyboardInterrupt:
        logger.info("Stopping Slack RAG bot.")
    finally:
        client.close()


# ---------------------------------------------------------------------------
# Socket Mode (--socket-mode): live ingest of every message plus answers
# ---------------------------------------------------------------------------

_SOCKET_ROUTING_KEY = "slack"
_SOCKET_INGESTED_SUBTYPES = frozenset({None, "thread_broadcast", "file_share", "message_changed"})
_SOCKET_SEEN_LIMIT = 1000
_MILVUS_COLLECTION_UNSAFE_RE = re.compile(r"[^a-zA-Z0-9_]")
_SLACK_THREAD_REF_RE = re.compile(r"^slack://([^/]+)/")


def _env_flag(*, name: str, default: bool = False) -> bool:
    """Parse a boolean environment variable."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


def _channel_name_to_collection(*, channel_name: str) -> str:
    """Convert a Slack channel name into a valid Milvus collection name (letters, digits, underscores)."""
    cleaned = channel_name.strip().lstrip("#").lower()
    sanitized = _MILVUS_COLLECTION_UNSAFE_RE.sub("_", cleaned)
    if not sanitized:
        raise ValueError(f"Cannot derive Milvus collection name from empty channel name '{channel_name}'.")
    if sanitized[0].isdigit():
        sanitized = f"_{sanitized}"
    return sanitized


def _extract_channel_id_from_ref(*, file_reference: str) -> str:
    """Extract the Slack channel ID from a 'slack://<channel_id>/...' reference."""
    match = _SLACK_THREAD_REF_RE.match((file_reference or "").strip())
    return match.group(1) if match else ""


def _with_runtime_flow_collection(*, runtime_flow: dict[str, Any], collection_name: str) -> dict[str, Any]:
    """Return a deep copy of a compiled runtime flow with vectordb collection_name overridden."""
    updated = copy.deepcopy(runtime_flow)
    for node in updated.get("dag") or []:
        if node.get("operator") == "vectordb":
            config = node.setdefault("config", {})
            provider_config = config.setdefault("provider_config", {})
            provider_config["collection_name"] = collection_name
    return updated


def _is_standalone_milvus(*, milvus_uri: str) -> bool:
    """Return True when milvus_uri points to a standalone Milvus server over HTTP(S)."""
    return bool(milvus_uri and milvus_uri.startswith(("http://", "https://")))


def _build_channel_backfill_flow(
    *,
    authoring_flow: dict[str, Any],
    channel_id: str,
    channel_type: str = "",
    collection_name: str | None = None,
) -> dict[str, Any]:
    """Return a deep copy of an authoring flow configured to backfill one Slack channel."""
    updated = copy.deepcopy(authoring_flow)
    for node in updated.get("flow") or []:
        if node.get("type") == "ingest_source":
            provider_config = node.setdefault("config", {}).setdefault("provider_config", {})
            provider_config["channel_ids"] = [channel_id]
            provider_config["channel_names"] = []
            provider_config.pop("thread_ref", None)
            if channel_type == "G":
                provider_config["include_private_channels"] = True
        elif node.get("type") == "vectordb" and collection_name:
            provider_config = node.setdefault("config", {}).setdefault("provider_config", {})
            provider_config["collection_name"] = collection_name
    return updated


def _list_bot_channels(*, token: str) -> list[dict[str, Any]]:
    """List Slack channels the bot is a member of via users.conversations."""
    channels: list[dict[str, Any]] = []
    channel_types = "public_channel,private_channel"
    cursor = ""
    while True:
        params: dict[str, Any] = {
            "types": channel_types,
            "exclude_archived": "true",
            "limit": 200,
        }
        if cursor:
            params["cursor"] = cursor
        try:
            payload = _slack_api_call(
                token=token,
                method="GET",
                endpoint="users.conversations",
                params=params,
            )
        except RuntimeError as exc:
            if not cursor and not channels and channel_types != "public_channel" and "missing_scope" in str(exc):
                logger.warning("users.conversations missing scope for private channels; falling back to public_channel")
                channel_types = "public_channel"
                continue
            raise
        channels.extend(payload.get("channels") or [])
        cursor = str((payload.get("response_metadata") or {}).get("next_cursor") or "").strip()
        if not cursor:
            break
    return channels


def _classify_socket_message(*, event: dict[str, Any], bot_user_id: str, bot_id: str) -> tuple[bool, str | None]:
    """Return (ingest, question): whether to ingest the message's thread, and the question to answer if any.

    Questions come from `_extract_trigger` (only when the bot is @mentioned) or from a DM; both are
    only answered. Every other channel message is conversation and is ingested.
    """
    subtype = event.get("subtype")
    if subtype not in _SOCKET_INGESTED_SUBTYPES:
        return False, None
    message = (event.get("message") or {}) if subtype == "message_changed" else event
    text = str(message.get("text") or "").strip()
    is_own = str(message.get("user") or "") == bot_user_id or (bot_id and message.get("bot_id") == bot_id)
    if is_own or _contains_bot_reply_footer(text=text):
        return False, None
    if subtype == "message_changed":
        # Reply counts, unfurls and similar metadata also arrive as message_changed; edits are not answered.
        return text != str((event.get("previous_message") or {}).get("text") or "").strip(), None
    if event.get("channel_type") == "im":
        question = _strip_slack_formatting(text=text.replace(f"<@{bot_user_id}>", "").strip())
        return False, question or None
    command, question = _extract_trigger(msg=message, bot_user_id=bot_user_id, bot_id=bot_id)
    if command == "sync":
        return False, None
    return f"<@{bot_user_id}>" not in text, question if command == "ask" else None


class _SlackSocketBot:
    """Ack Slack events immediately and process ingests and answers on one worker thread."""

    def __init__(self, *, args: argparse.Namespace, bot_token: str, app_token: str) -> None:
        from docpipe.core.assets.flows.application.services import AuthoringCompiler
        from docpipe.core.assets.flows.domain.models.authoring_flow import AuthoringFlow

        self._args = args
        self._bot_token = bot_token
        self._per_channel_collections = bool(getattr(args, "per_channel_collections", False))
        self._auto_backfill = bool(getattr(args, "auto_backfill", True))
        self._ask_workers = max(1, int(getattr(args, "ask_workers", 4) or 4))
        self._channel_name_cache: dict[str, str] = {}
        self._llm_provider = resolve_llm_provider(llm_provider=getattr(args, "llm_provider", DEFAULT_LLM_PROVIDER))
        if self._llm_provider == "dam":
            # Fail at startup, not on every question, when the DAM agent cannot be resolved.
            _resolve_dam_agent(dam_agent=getattr(args, "dam_agent", None), dam_server=getattr(args, "dam_server", None))
        web_client = WebClient(token=bot_token)
        auth = web_client.auth_test()
        self._bot_user_id = str(auth["user_id"])
        self._bot_id = str(auth.get("bot_id") or "")
        self._team_url = str(auth.get("url") or "")
        flow = json.loads(Path(args.flow_file).read_text(encoding="utf-8"))
        self._authoring_flow = copy.deepcopy(flow)
        self._runtime_flow = AuthoringCompiler().compile(authoring_flow=AuthoringFlow.from_dict(data=flow))
        # One search client for the process; the ingest flow opens its own vectordb client.
        self._milvus = _open_milvus_client(milvus_uri=args.milvus_uri)
        self._jobs: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()
        self._backfill_jobs: queue.Queue[dict[str, Any]] = queue.Queue()
        self._pending_refs: set[str] = set()
        self._pending_backfills: set[str] = set()
        self._seen_keys: list[str] = []
        self._lock = threading.Lock()
        self._milvus_lock = threading.Lock()
        self._ask_executor = ThreadPoolExecutor(max_workers=self._ask_workers, thread_name_prefix="slack-ask")
        self._socket = SocketModeClient(
            app_token=app_token,
            web_client=web_client,
            on_message_listeners=[self._on_ws_message],
            on_error_listeners=[
                lambda err: logger.error("Slack Socket Mode WebSocket error: %s", err),
            ],
            on_close_listeners=[
                lambda code, reason=None: logger.warning(
                    "Slack Socket Mode WebSocket closed: code=%s reason=%s", code, reason or ""
                ),
            ],
        )
        self._socket.socket_mode_request_listeners.append(self._on_request)
        logger.info(
            "Slack socket bot ready as user=%s flow=%s llm=%s per_channel_collections=%s auto_backfill=%s ask_workers=%s",
            self._bot_user_id,
            args.flow_file,
            self._llm_provider,
            self._per_channel_collections,
            self._auto_backfill,
            self._ask_workers,
        )

    def _resolve_channel_collection(self, *, channel_id: str, channel_type: str = "") -> str:
        """Resolve the Milvus collection for a Slack channel ID when per-channel routing is enabled."""
        default_collection = str(self._args.collection)
        if not self._per_channel_collections or not channel_id:
            return default_collection
        if channel_type == "im" or channel_id.startswith("D"):
            return default_collection
        channel_name = self._channel_name_cache.get(channel_id)
        if not channel_name:
            try:
                payload = _slack_api_call(
                    token=self._bot_token,
                    method="GET",
                    endpoint="conversations.info",
                    params={"channel": channel_id},
                )
                channel_name = str((payload.get("channel") or {}).get("name") or "").strip()
                if channel_name:
                    self._channel_name_cache[channel_id] = channel_name
            except Exception as exc:
                logger.warning(
                    "Could not resolve channel name for %s; falling back to collection %s: %s",
                    channel_id,
                    default_collection,
                    exc,
                )
                return default_collection
        if not channel_name:
            return default_collection
        return _channel_name_to_collection(channel_name=channel_name)

    @staticmethod
    def _on_ws_message(raw_message: str) -> None:
        """Log Socket Mode control frames (hello, disconnect) for connection observability."""
        try:
            payload = json.loads(raw_message)
        except json.JSONDecodeError:
            return
        frame_type = payload.get("type")
        if frame_type in ("hello", "disconnect"):
            logger.info(
                "Slack Socket Mode frame received: type=%s reason=%s",
                frame_type,
                payload.get("reason") or "",
            )

    def _enqueue_backfill(
        self,
        *,
        channel_id: str,
        channel_type: str = "",
        reason: str = "member_joined_channel",
    ) -> bool:
        """Queue a channel backfill job unless that channel already has one pending."""
        with self._lock:
            if not hasattr(self, "_pending_backfills"):
                self._pending_backfills = set()
            if not hasattr(self, "_backfill_jobs"):
                self._backfill_jobs = queue.Queue()
            if not channel_id or channel_id in self._pending_backfills:
                return False
            self._pending_backfills.add(channel_id)
            self._backfill_jobs.put({"channel": channel_id, "channel_type": channel_type, "reason": reason})
            logger.info(
                "Queuing channel backfill: channel=%s channel_type=%s reason=%s",
                channel_id,
                channel_type,
                reason,
            )
            return True

    def _backfill_worker_loop(self) -> None:
        """Process queued channel backfill jobs sequentially on a background daemon thread."""
        while True:
            job = self._backfill_jobs.get()
            try:
                self._backfill(**job)
            except Exception:
                logger.exception("Slack backfill job failed: %s", job)

    def _safe_answer(self, **job: Any) -> None:
        """Execute an ask job inside the worker pool, logging any unhandled exception."""
        try:
            self._answer(**job)
        except Exception:
            logger.exception("Slack ask job failed: %s", job)

    def _enqueue_missing_channel_backfills(self) -> int:
        """Enqueue backfills for joined channels that do not yet have a Milvus collection."""
        count = 0
        try:
            channels = _list_bot_channels(token=self._bot_token)
            for ch in channels:
                cid = str(ch.get("id") or "").strip()
                cname = str(ch.get("name") or "").strip()
                if not cid or not cname:
                    continue
                self._channel_name_cache[cid] = cname
                collection_name = _channel_name_to_collection(channel_name=cname)
                if not self._milvus.has_collection(collection_name=collection_name):
                    channel_type = "G" if ch.get("is_private") else "C"
                    if self._enqueue_backfill(
                        channel_id=cid,
                        channel_type=channel_type,
                        reason="startup_missing_collection",
                    ):
                        count += 1
        except Exception as exc:
            logger.warning("Failed to check missing channel collections at startup: %s", exc)
        return count

    def run(self) -> None:
        """Connect to Slack and process jobs until interrupted."""
        threading.Thread(target=self._backfill_worker_loop, name="slack-backfill", daemon=True).start()
        self._socket.connect()
        if self._auto_backfill and self._per_channel_collections:
            self._enqueue_missing_channel_backfills()
        logger.info("Connected to Slack Socket Mode; waiting for messages")
        try:
            while True:
                kind, job = self._jobs.get()
                try:
                    if kind == "ask":
                        self._ask_executor.submit(self._safe_answer, **job)
                    else:
                        self._ingest(**job)
                except Exception:
                    logger.exception("Slack %s job failed: %s", kind, job)
        finally:
            self._ask_executor.shutdown(wait=False, cancel_futures=False)

    def _on_request(self, client: Any, req: Any) -> None:
        client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))
        event = (req.payload or {}).get("event") or {}
        event_type = event.get("type")
        if req.type == "events_api" and event_type == "member_joined_channel":
            if str(event.get("user") or "") == self._bot_user_id and bool(getattr(self, "_auto_backfill", True)):
                channel_id = str(event.get("channel") or "").strip()
                channel_type = str(event.get("channel_type") or "").strip()
                event_ts = str(event.get("event_ts") or "").strip()
                seen_key = f"join:{channel_id}:{event_ts}"
                with self._lock:
                    if event_ts and seen_key in self._seen_keys:
                        logger.debug("Socket Mode member_joined_channel deduplicated: seen_key=%s", seen_key)
                        return
                    if event_ts:
                        self._seen_keys = [*self._seen_keys[-_SOCKET_SEEN_LIMIT:], seen_key]
                self._enqueue_backfill(
                    channel_id=channel_id,
                    channel_type=channel_type,
                    reason="member_joined_channel",
                )
            return
        message = event.get("message") or event
        ts = str(message.get("ts") or "")
        logger.debug(
            "Socket Mode request: req_type=%s event_type=%s channel=%s subtype=%s ts=%s user=%s bot_id=%s",
            req.type,
            event_type,
            event.get("channel") or "",
            event.get("subtype") or "",
            ts,
            message.get("user") or "",
            message.get("bot_id") or "",
        )
        if req.type != "events_api" or event_type not in ("message", "app_mention"):
            return
        ingest, question = _classify_socket_message(event=event, bot_user_id=self._bot_user_id, bot_id=self._bot_id)
        if not (ingest or question) or not ts:
            logger.debug(
                "Socket Mode event ignored by classifier: event_type=%s subtype=%s ts=%s",
                event_type,
                event.get("subtype") or "",
                ts,
            )
            return
        thread_ts = str(message.get("thread_ts") or ts)
        with self._lock:
            # Slack redelivers events after reconnects; ingest once per message version.
            seen_key = f"{ts}:{event.get('subtype') or ''}:{message.get('edited', {}).get('ts', '')}"
            # app_mention repeats the message without its subtype (e.g. file_share), so answer once per ts.
            ask_key = f"ask:{ts}"
            ingest = ingest and seen_key not in self._seen_keys
            question = question if ask_key not in self._seen_keys else None
            if not (ingest or question):
                logger.debug("Socket Mode event deduplicated: seen_key=%s", seen_key)
                return
            self._seen_keys = [*self._seen_keys[-_SOCKET_SEEN_LIMIT:], seen_key, *([ask_key] if question else [])]
            if question:
                logger.info("Queuing Socket Mode ask job: channel=%s thread_ts=%s", event["channel"], thread_ts)
                self._jobs.put(
                    (
                        "ask",
                        {
                            "channel": event["channel"],
                            "thread_ts": thread_ts,
                            "msg_ts": ts,
                            "question": question,
                            "channel_type": str(event.get("channel_type") or ""),
                        },
                    )
                )
            ref = f"slack://{event['channel']}/thread/{thread_ts}"
            # A queued ingest of this thread will already pick up this message.
            if ingest and ref not in self._pending_refs:
                self._pending_refs.add(ref)
                operation = "create" if thread_ts == ts else "update"
                logger.info("Queuing Socket Mode ingest job: ref=%s operation=%s", ref, operation)
                self._jobs.put(
                    (
                        "ingest",
                        {
                            "file_reference": ref,
                            "operation": operation,
                            "channel": event["channel"],
                        },
                    )
                )

    def _ingest(self, *, file_reference: str, operation: str, channel: str = "") -> None:
        from docpipe.core.event_streaming.models import InputEvent
        from docpipe.core.orchestration.streaming.streaming_orchestrator import StreamingOrchestrator

        with self._lock:
            self._pending_refs.discard(file_reference)
        channel_id = channel or _extract_channel_id_from_ref(file_reference=file_reference)
        collection_name = self._resolve_channel_collection(channel_id=channel_id)
        target_flow = (
            _with_runtime_flow_collection(runtime_flow=self._runtime_flow, collection_name=collection_name)
            if self._per_channel_collections
            else self._runtime_flow
        )
        event = InputEvent.model_validate(
            {
                "event_id": uuid.uuid4(),
                "event_timestamp": datetime.now(UTC),
                "routing_key": _SOCKET_ROUTING_KEY,
                "operation": operation,
                "file_reference": file_reference,
            }
        )
        logger.info("Ingesting %s (%s) into collection=%s", file_reference, operation, collection_name)
        StreamingOrchestrator.execute(flow=target_flow, params={"input_event": event.model_dump(mode="json")})
        logger.info("Ingested %s into collection=%s", file_reference, collection_name)

    def _backfill(self, *, channel: str, channel_type: str = "", reason: str = "member_joined_channel") -> None:
        """Backfill full channel history for a channel the bot joined."""
        collection_name = self._resolve_channel_collection(channel_id=channel, channel_type=channel_type)
        reply_footer = _bot_reply_footer(llm_provider=self._llm_provider)
        backfill_flow = _build_channel_backfill_flow(
            authoring_flow=self._authoring_flow,
            channel_id=channel,
            channel_type=channel_type,
            collection_name=collection_name if self._per_channel_collections else None,
        )
        logger.info(
            "Starting channel backfill: channel=%s collection=%s reason=%s",
            channel,
            collection_name,
            reason,
        )
        try:
            _post_slack_message(
                token=self._bot_token,
                channel_id=channel,
                text=f"Started ingesting channel history. I'll post an update once it's ready.\n\n{reply_footer}",
            )
        except Exception as exc:
            logger.warning("Failed to post backfill start message to %s: %s", channel, exc)

        try:
            if _is_standalone_milvus(milvus_uri=self._args.milvus_uri):
                DocpipeFlowManager(flow_def=backfill_flow, configure_logging=False).execute()
            else:
                with self._milvus_lock:
                    self._milvus.close()
                    try:
                        DocpipeFlowManager(flow_def=backfill_flow, configure_logging=False).execute()
                    finally:
                        self._milvus = _open_milvus_client(milvus_uri=self._args.milvus_uri)
            _post_slack_message(
                token=self._bot_token,
                channel_id=channel,
                text=(
                    "Channel history messages have been successfully ingested. "
                    f"Mention me anytime to ask questions!\n\n{reply_footer}"
                ),
            )
            logger.info("Completed channel backfill: channel=%s collection=%s", channel, collection_name)
        except Exception as exc:
            logger.exception("Channel backfill failed: channel=%s collection=%s", channel, collection_name)
            try:
                _post_slack_message(
                    token=self._bot_token,
                    channel_id=channel,
                    text=f"Failed to ingest channel history: `{exc}`\n\n{reply_footer}",
                )
            except Exception as post_exc:
                logger.warning("Failed to post backfill failure message to %s: %s", channel, post_exc)
        finally:
            with self._lock:
                self._pending_backfills.discard(channel)

    def _answer(
        self,
        *,
        channel: str,
        thread_ts: str,
        question: str,
        channel_type: str = "",
        msg_ts: str = "",
    ) -> None:
        collection_name = self._resolve_channel_collection(channel_id=channel, channel_type=channel_type)
        logger.info("Answering question in channel=%s thread=%s collection=%s", channel, thread_ts, collection_name)
        reply_footer = _bot_reply_footer(llm_provider=self._llm_provider)
        enable_corrective_rag = bool(getattr(self._args, "corrective_rag", True))
        try:
            thread_context = (
                _fetch_thread_context(
                    token=self._bot_token,
                    channel_id=channel,
                    thread_ts=thread_ts,
                    current_ts=msg_ts,
                )
                if msg_ts and thread_ts != msg_ts
                else ""
            )
            answer, _duration_ms, hits, assessment = _answer_question(
                client=self._milvus,
                collection=collection_name,
                question=question,
                ollama_url=self._args.ollama_url,
                embed_model=self._args.embed_model,
                top_k=self._args.top_k,
                min_score=self._args.min_score,
                high_confidence_score=self._args.high_confidence_threshold,
                embed_prefix=self._args.embed_prefix,
                embed_provider=self._args.embed_provider,
                llm_provider=self._llm_provider,
                dam_agent=getattr(self._args, "dam_agent", None),
                dam_server=getattr(self._args, "dam_server", None),
                enable_corrective_rag=enable_corrective_rag,
                thread_context=thread_context,
                allow_cross_channel=self._per_channel_collections,
            )
            text = format_rag_reply(
                answer=answer,
                assessment=assessment,
                hits=hits,
                team_url=self._team_url,
                channel_id=channel,
                footer=reply_footer,
            )
        except Exception as exc:
            logger.error("RAG answer failed: %s", exc)
            text = f"Sorry, I could not answer that question: `{exc}`\n\n{reply_footer}"
        _post_slack_message(token=self._bot_token, channel_id=channel, text=text, thread_ts=thread_ts)


_SOCKET_MODE_DEPRECATION = (
    "--socket-mode is deprecated and will be removed: the Slack Kafka services (slack-bridge, slack-router, "
    "slack-answerer) replace it with a durable, replayable pipeline. See "
    "services/slack/docs/SLACK_KAFKA_SERVICES_GUIDE.md and services/slack/docs/SLACK_OPERATIONS_RUNBOOK.md. "
    "The services use their own collection (slack_messages), separate from this bot's."
)


def _run_socket_mode(*, args: argparse.Namespace) -> None:
    """Run the deprecated Socket Mode bot: live-ingest channel messages and answer @mentions and DMs.

    Superseded by the Slack Kafka services; kept running during the staged rollout so the two can be compared.
    """
    logger.warning(_SOCKET_MODE_DEPRECATION)
    app_token = os.environ.get("SLACK_APP_TOKEN", "").strip()
    if not app_token.startswith("xapp-"):
        raise SystemExit(
            "--socket-mode needs SLACK_APP_TOKEN (xapp-..., scope connections:write) in the environment or .env"
        )
    bot = _SlackSocketBot(args=args, bot_token=_resolve_slack_token(), app_token=app_token)
    try:
        bot.run()
    except KeyboardInterrupt:
        logger.info("Slack socket bot stopped")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the Slack RAG bot."""
    parser = argparse.ArgumentParser(
        description="Slack RAG Bot using Milvus Lite retrieval and DAM or IBM Bob headless synthesis.",
    )
    parser.add_argument(
        "--channel",
        default="read-history",
        help="Slack channel name to monitor or post to (default: read-history).",
    )
    parser.add_argument(
        "--milvus-uri",
        default="./data/milvus/slack_rag.db",
        help="Path to the Milvus Lite .db file (default: ./data/milvus/slack_rag.db).",
    )
    parser.add_argument(
        "--collection",
        default="slack_history",
        help="Milvus collection name (default: slack_history).",
    )
    parser.add_argument(
        "--embed-provider",
        choices=("huggingface", "ollama"),
        default=DEFAULT_EMBED_PROVIDER,
        help=f"Embedding backend for query vectors (default: {DEFAULT_EMBED_PROVIDER}).",
    )
    default_llm_provider = os.environ.get("LLM_PROVIDER", DEFAULT_LLM_PROVIDER).strip().lower() or DEFAULT_LLM_PROVIDER
    parser.add_argument(
        "--llm-provider",
        choices=("auto", "dam", "bob"),
        default=default_llm_provider,
        help=(
            "Answer synthesis backend: 'auto' uses DAM when `dam` and DAM_TOKEN are available, "
            "otherwise IBM Bob (default: auto, or LLM_PROVIDER env var)."
        ),
    )
    parser.add_argument(
        "--dam-agent",
        default=None,
        help="DAM agent name or ID (default: DAM_AGENT env var, or auto-detected if you have a single agent).",
    )
    parser.add_argument(
        "--dam-server",
        default=None,
        help="Override DAM server URL (default: DAM_SERVER env var or `dam` CLI config).",
    )
    parser.add_argument(
        "--ollama-url",
        default="http://localhost:11434",
        help="Ollama base URL when --embed-provider=ollama (default: http://localhost:11434).",
    )
    parser.add_argument(
        "--embed-model",
        default=DEFAULT_EMBED_MODEL,
        help=f"Embedding model name/ID (default: {DEFAULT_EMBED_MODEL}).",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="Number of Milvus chunks to retrieve per query (default: 5).",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=DEFAULT_MIN_SCORE,
        help=f"Minimum similarity score required to use a chunk; below this the bot abstains (default: {DEFAULT_MIN_SCORE}).",
    )
    parser.add_argument(
        "--high-confidence-threshold",
        type=float,
        default=DEFAULT_HIGH_CONFIDENCE_SCORE,
        help=f"Minimum similarity score required for High confidence (default: {DEFAULT_HIGH_CONFIDENCE_SCORE}).",
    )
    parser.add_argument(
        "--embed-prefix",
        default="",
        help="Optional prefix prepended to query text before embedding (e.g. 'search_query: ' for nomic-embed-text).",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=3.0,
        help="Polling interval in seconds for Slack conversations.history (default: 3.0).",
    )
    parser.add_argument(
        "--flow-file",
        default="sample_flows/use_cases/slack_rag_milvus_lite.json",
        help="Docpipe flow JSON executed by `!sync` (default: sample_flows/use_cases/slack_rag_milvus_lite.json).",
    )
    parser.add_argument(
        "--state-file",
        default="./data/slack_bot_state.json",
        help="Path to persistent per-channel checkpoint file (default: ./data/slack_bot_state.json).",
    )
    parser.add_argument(
        "--lookback-seconds",
        type=float,
        default=300.0,
        help="On cold start with no saved checkpoint, catch up unanswered questions from this many seconds ago (default: 300.0).",
    )
    parser.add_argument(
        "--ask",
        default=None,
        help="Run a one-shot local RAG query and exit.",
    )
    parser.add_argument(
        "--post-to-slack",
        action="store_true",
        help="When used with --ask, post the question and threaded RAG reply to Slack.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Poll Slack once and exit.",
    )
    parser.add_argument(
        "--socket-mode",
        action="store_true",
        help=(
            "DEPRECATED (replaced by the Slack Kafka services, see services/slack/docs/SLACK_KAFKA_SERVICES_GUIDE.md). "
            "Use Slack Socket Mode instead of polling: live-ingest every message in channels the bot is "
            "invited to (via --flow-file and the streaming orchestrator) and answer @mentions and DMs. "
            "Needs SLACK_APP_TOKEN and the slack extra; --channel, --poll-interval and --once are ignored."
        ),
    )
    parser.add_argument(
        "--per-channel-collections",
        action="store_true",
        default=_env_flag(name="SLACK_PER_CHANNEL_COLLECTIONS", default=False),
        help=(
            "Route each Slack channel to its own Milvus collection derived from the channel name "
            "(e.g. #engineering-incidents -> engineering_incidents). Defaults to SLACK_PER_CHANNEL_COLLECTIONS env var."
        ),
    )
    parser.add_argument(
        "--corrective-rag",
        action=argparse.BooleanOptionalAction,
        default=_env_flag(name="SLACK_CORRECTIVE_RAG", default=True),
        help=(
            "Enable 2-tier bounded corrective RAG (query rewriting on 0 hits, one low-confidence retry, "
            "thread context, and cross-channel fallback when per-channel collections are enabled). "
            "Defaults to SLACK_CORRECTIVE_RAG env var (true)."
        ),
    )
    parser.add_argument(
        "--auto-backfill",
        action=argparse.BooleanOptionalAction,
        default=_env_flag(name="SLACK_AUTO_BACKFILL", default=True),
        help=(
            "Auto-backfill full channel history when the bot joins a channel (and on startup for joined "
            "channels missing a Milvus collection when --per-channel-collections is enabled). "
            "Defaults to SLACK_AUTO_BACKFILL env var (true)."
        ),
    )
    parser.add_argument(
        "--ask-workers",
        type=int,
        default=max(1, int(os.environ.get("SLACK_ASK_WORKERS", "4") or "4")),
        help="Max concurrent worker threads for answering Slack questions in Socket Mode (default: 4).",
    )
    return parser.parse_args(argv)


def main() -> None:
    """Entrypoint for the Slack RAG bot CLI."""
    setup_logging()
    _load_environment()
    args = _parse_args()
    # Every mode opens Milvus Lite before Docling may extract a PDF (`!sync`, live ingest).
    from docpipe.core.operators.vectordb.adapters.outbound.milvus.client import init_torch_openmp_before_milvus_lite

    init_torch_openmp_before_milvus_lite()

    if args.socket_mode:
        _run_socket_mode(args=args)
        return

    if args.per_channel_collections and not args.ask:
        # Polling `!sync` runs the flow file as-is, so it would write to the flow's collection, not the channel's.
        raise SystemExit("--per-channel-collections (SLACK_PER_CHANNEL_COLLECTIONS) needs --socket-mode or --ask.")

    effective_collection = (
        _channel_name_to_collection(channel_name=args.channel) if args.per_channel_collections else args.collection
    )

    if args.ask:
        _run_one_shot(
            question=args.ask,
            milvus_uri=args.milvus_uri,
            collection=effective_collection,
            ollama_url=args.ollama_url,
            embed_model=args.embed_model,
            top_k=args.top_k,
            post_to_slack=args.post_to_slack,
            channel_name=args.channel,
            min_score=args.min_score,
            high_confidence_score=args.high_confidence_threshold,
            embed_prefix=args.embed_prefix,
            embed_provider=args.embed_provider,
            llm_provider=args.llm_provider,
            dam_agent=args.dam_agent,
            dam_server=args.dam_server,
            enable_corrective_rag=args.corrective_rag,
            allow_cross_channel=args.per_channel_collections,
        )
        return

    _run_slack_loop(
        channel_name=args.channel,
        milvus_uri=args.milvus_uri,
        collection=effective_collection,
        ollama_url=args.ollama_url,
        embed_model=args.embed_model,
        top_k=args.top_k,
        poll_interval=args.poll_interval,
        flow_file=args.flow_file,
        state_file=Path(args.state_file),
        lookback_seconds=args.lookback_seconds,
        once=args.once,
        min_score=args.min_score,
        high_confidence_score=args.high_confidence_threshold,
        embed_prefix=args.embed_prefix,
        embed_provider=args.embed_provider,
        llm_provider=args.llm_provider,
        dam_agent=args.dam_agent,
        dam_server=args.dam_server,
        enable_corrective_rag=args.corrective_rag,
    )


if __name__ == "__main__":
    main()
