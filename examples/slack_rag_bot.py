#!/usr/bin/env python3
# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""
Slack RAG Bot backed by Milvus Lite and IBM Bob (headless CLI).

Retrieves relevant Slack history chunks from a local Milvus Lite database using
Ollama embeddings and synthesizes grounded answers via `bob run --format json`.

Supports:
  - One-shot local query:
      python examples/slack_rag_bot.py --ask "What was decided about deployment?"
  - One-shot query + posting question & threaded answer to Slack:
      python examples/slack_rag_bot.py --ask "What was decided?" --post-to-slack
  - Polling Slack channel for @mentions, `!ask <question>`, `?` questions, and `!sync`:
      python examples/slack_rag_bot.py --channel read-history
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404 - invokes trusted local `bob` CLI binary
import sys
import time
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv
from pymilvus import DataType, MilvusClient

# Ensure src/ is importable when running directly from the repository root
_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT / "src"))

from docpipe.lib.docpipe_flow_manager import DocpipeFlowManager  # noqa: E402
from docpipe.utils.infrastructure.logging import get_logger, setup_logging  # noqa: E402

logger = get_logger()

SLACK_API_BASE_URL = "https://slack.com/api"
BOT_REPLY_FOOTER = "_Answered via Milvus Lite + IBM Bob_"
_MAX_RATE_LIMIT_RETRIES = 3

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


def embed_query(*, question: str, ollama_url: str, model: str) -> list[float]:
    """Generate a query embedding via Ollama's OpenAI-compatible /v1/embeddings endpoint."""
    endpoint = f"{ollama_url.rstrip('/')}/v1/embeddings"
    response = requests.post(
        endpoint,
        json={"model": model, "input": question},
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    data = payload.get("data") or []
    if not data or not isinstance(data[0], dict) or "embedding" not in data[0]:
        raise RuntimeError("Embedding response did not contain a valid 'data[0].embedding' vector.")
    return [float(val) for val in data[0]["embedding"]]


def retrieve_context(
    *,
    client: MilvusClient,
    collection: str,
    query_vector: list[float],
    top_k: int,
) -> list[dict[str, Any]]:
    """Search Milvus Lite for top-k matching chunks using dynamic schema inspection."""
    anns_field, output_fields, primary_key_field = _inspect_collection_schema(
        client=client,
        collection_name=collection,
    )
    client.load_collection(collection_name=collection)
    results = client.search(
        collection_name=collection,
        data=[query_vector],
        anns_field=anns_field,
        output_fields=output_fields,
        limit=top_k,
    )
    raw_hits = results[0] if results else []
    hits: list[dict[str, Any]] = []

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
        metadata = {
            key: value
            for key, value in entity.items()
            if key not in {"text", "content", "doc_name", "document_name", "doc_id", "document_id"}
        }

        hits.append(
            {
                "score": float(raw_score) if raw_score is not None else 0.0,
                "text": str(text),
                "doc_name": str(doc_name),
                "doc_id": str(doc_id),
                "metadata": metadata,
            }
        )

    return hits


def _build_bob_prompt(*, question: str, hits: list[dict[str, Any]]) -> str:
    """Build a strict grounding prompt for IBM Bob from retrieved Slack excerpts."""
    if hits:
        excerpt_blocks: list[str] = []
        for idx, hit in enumerate(hits, start=1):
            excerpt_blocks.append(
                f"[Excerpt {idx}] doc_name={hit['doc_name']} | doc_id={hit['doc_id']} | score={hit['score']:.4f}\n"
                f"{hit['text'].strip()}"
            )
        context_section = "\n\n---\n\n".join(excerpt_blocks)
    else:
        context_section = "(No matching excerpts were found in Milvus.)"

    return (
        "You are a helpful Slack assistant answering questions strictly from retrieved Slack channel history.\n"
        "Instructions:\n"
        "1. Use ONLY the retrieved excerpts below to answer the question.\n"
        "2. Keep the answer concise, accurate, and formatted cleanly for Slack.\n"
        "3. Cite the supporting source doc_name(s) or Slack permalinks/URLs present in the excerpts.\n"
        "4. If the excerpts do not contain enough information to answer the question, state clearly that "
        "the retrieved Slack context does not cover it. Do not invent facts.\n\n"
        f"Question:\n{question}\n\n"
        f"Retrieved Slack Excerpts:\n{context_section}\n"
    )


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


def synthesize_with_bob(
    *,
    question: str,
    hits: list[dict[str, Any]],
    timeout: int = 120,
) -> tuple[str, int | None]:
    """Synthesize a grounded answer using `bob run` headless JSON mode."""
    prompt = _build_bob_prompt(question=question, hits=hits)
    cmd = [
        "bob",
        "run",
        "--format",
        "json",
        "--disable-mcp",
        "--disable-subagents",
        "--max-turns",
        "1",
        "--log-level",
        "silent",
        prompt,
    ]
    completed = subprocess.run(  # nosec B603 - fixed argument list without shell=True
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
    )
    payload = _parse_bob_json_output(stdout=completed.stdout)
    answer = str(payload.get("last_message") or "").strip()
    if not answer:
        raise RuntimeError("`bob run` returned an empty 'last_message'.")
    raw_stats = payload.get("stats")
    stats: dict[str, Any] = raw_stats if isinstance(raw_stats, dict) else {}
    raw_duration = stats.get("duration_ms") if stats.get("duration_ms") is not None else payload.get("duration_ms")
    duration_ms = int(raw_duration) if raw_duration is not None else None
    return answer, duration_ms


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
    """Classify an incoming Slack message into ('sync', None), ('ask', question), or (None, None)."""
    subtype = msg.get("subtype")
    if subtype in _SYSTEM_SUBTYPES:
        return None, None
    msg_bot_id = str(msg.get("bot_id") or "")
    if msg_bot_id or (bot_id and msg_bot_id == bot_id):
        return None, None
    if bot_user_id and str(msg.get("user") or "") == bot_user_id:
        return None, None

    raw_text = str(msg.get("text") or "").strip()
    if not raw_text or BOT_REPLY_FOOTER in raw_text:
        return None, None

    cleaned_text = raw_text
    is_mentioned = False
    if bot_user_id:
        mention_tag = f"<@{bot_user_id}>"
        if mention_tag in cleaned_text:
            is_mentioned = True
            cleaned_text = cleaned_text.replace(mention_tag, "").strip()

    cleaned_text = _strip_slack_formatting(text=cleaned_text)
    if not cleaned_text:
        return None, None

    lowered = cleaned_text.lower()
    if lowered == "!sync" or lowered.startswith("!sync "):
        return "sync", None
    if lowered.startswith("!ask "):
        question = _strip_slack_formatting(text=cleaned_text[5:])
        return ("ask", question) if question else (None, None)
    if is_mentioned or "?" in cleaned_text:
        return "ask", cleaned_text
    words = lowered.split()
    first_word = words[0].strip(".,!?:;\"'`~*_") if words else ""
    if len(words) >= 2 and first_word in _QUESTION_STARTERS:
        return "ask", cleaned_text
    return None, None


def _answer_question(
    *,
    client: MilvusClient,
    collection: str,
    question: str,
    ollama_url: str,
    embed_model: str,
    top_k: int,
) -> tuple[str, int | None, list[dict[str, Any]]]:
    """Run embed -> retrieve -> Bob synthesis for one question."""
    query_vector = embed_query(question=question, ollama_url=ollama_url, model=embed_model)
    hits = retrieve_context(
        client=client,
        collection=collection,
        query_vector=query_vector,
        top_k=top_k,
    )
    answer, duration_ms = synthesize_with_bob(question=question, hits=hits)
    return answer, duration_ms, hits


def _handle_sync_command(
    *,
    client: MilvusClient,
    milvus_uri: str,
    collection: str,
    flow_file: str,
    token: str,
    channel_id: str,
    thread_ts: str,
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
        reopened_client = MilvusClient(milvus_uri)

    if sync_error is not None:
        status_text = f"Sync failed: `{sync_error}`\n\n{BOT_REPLY_FOOTER}"
    else:
        row_count_info = ""
        try:
            if reopened_client.has_collection(collection_name=collection):
                stats = reopened_client.get_collection_stats(collection_name=collection)
                row_count_info = f" Collection `{collection}` now has {stats.get('row_count', 0)} chunk(s)."
        except Exception as stats_exc:
            logger.warning("Could not read collection stats after sync: %s", stats_exc)
        status_text = f"Sync completed for `{flow_file}`.{row_count_info}\n\n{BOT_REPLY_FOOTER}"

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
) -> None:
    """Execute a single local RAG query and optionally post the Q&A thread to Slack."""
    client = MilvusClient(milvus_uri)
    try:
        answer, duration_ms, hits = _answer_question(
            client=client,
            collection=collection,
            question=question,
            ollama_url=ollama_url,
            embed_model=embed_model,
            top_k=top_k,
        )
    finally:
        client.close()

    print(f"Question: {question}")
    print(f"Retrieved chunks: {len(hits)}")
    if duration_ms is not None:
        print(f"Bob synthesis time: {duration_ms} ms")
    print("\nAnswer:\n" + answer)

    if post_to_slack:
        token = _resolve_slack_token()
        channel_id = _resolve_channel_id(token=token, channel_name=channel_name)
        parent_resp = _post_slack_message(
            token=token,
            channel_id=channel_id,
            text=f"*Question:* {question}",
        )
        parent_ts = str(parent_resp.get("ts") or "")
        _post_slack_message(
            token=token,
            channel_id=channel_id,
            text=f"{answer}\n\n{BOT_REPLY_FOOTER}",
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


def _fetch_messages_since(
    *,
    token: str,
    channel_id: str,
    oldest_ts: str,
) -> list[dict[str, Any]]:
    """Fetch all messages in chronological order strictly newer than oldest_ts across pages."""
    oldest_num = float(oldest_ts)
    collected: list[dict[str, Any]] = []
    cursor: str | None = None

    while True:
        params: dict[str, Any] = {"channel": channel_id, "oldest": oldest_ts, "limit": 200}
        if cursor:
            params["cursor"] = cursor
        history = _slack_api_call(
            token=token,
            method="GET",
            endpoint="conversations.history",
            params=params,
        )
        for msg in history.get("messages", []):
            if float(msg.get("ts") or 0) > oldest_num:
                collected.append(msg)

        cursor = (history.get("response_metadata") or {}).get("next_cursor") or None
        if not cursor:
            break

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
) -> tuple[str, list[str], MilvusClient]:
    """Poll Slack conversations.history once, process all missed/new triggers, and persist state."""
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

        if msg_ts in replied_set:
            last_seen_ts = msg_ts
            _save_channel_state(
                state_file=state_file,
                channel_id=channel_id,
                last_processed_ts=last_seen_ts,
                replied_ts=replied_ts,
            )
            continue

        if skip_replied_threads and int(msg.get("reply_count") or 0) > 0:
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
                thread_ts=msg_ts,
            )
            replied_ts.append(msg_ts)
            replied_set.add(msg_ts)
        elif command == "ask" and question:
            logger.info("Processing RAG query from Slack message ts=%s", msg_ts)
            try:
                answer, _duration_ms, _hits = _answer_question(
                    client=client,
                    collection=collection,
                    question=question,
                    ollama_url=ollama_url,
                    embed_model=embed_model,
                    top_k=top_k,
                )
                reply_text = f"{answer}\n\n{BOT_REPLY_FOOTER}"
            except Exception as exc:
                logger.error("Failed to answer Slack query ts=%s: %s", msg_ts, exc)
                reply_text = f"Sorry, I could not answer that question: `{exc}`\n\n{BOT_REPLY_FOOTER}"

            _post_slack_message(
                token=token,
                channel_id=channel_id,
                text=reply_text,
                thread_ts=msg_ts,
            )
            replied_ts.append(msg_ts)
            replied_set.add(msg_ts)
        elif not msg.get("bot_id") and msg.get("subtype") not in _SYSTEM_SUBTYPES:
            logger.info("Skipping non-question message ts=%s", msg_ts)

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
) -> None:
    """Poll the configured Slack channel and reply in-thread to RAG queries and `!sync`."""
    token = _resolve_slack_token()
    auth_info = _slack_api_call(token=token, method="POST", endpoint="auth.test")
    bot_user_id = str(auth_info.get("user_id") or "")
    bot_id = str(auth_info.get("bot_id") or "")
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

    client = MilvusClient(milvus_uri)
    try:
        while True:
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
            )
            is_cold_start = False
            if once:
                break
            time.sleep(poll_interval)
    except KeyboardInterrupt:
        logger.info("Stopping Slack RAG bot.")
    finally:
        client.close()


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the Slack RAG bot."""
    parser = argparse.ArgumentParser(
        description="Slack RAG Bot using Milvus Lite retrieval and IBM Bob headless synthesis.",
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
        "--ollama-url",
        default="http://localhost:11434",
        help="Ollama base URL for query embeddings (default: http://localhost:11434).",
    )
    parser.add_argument(
        "--embed-model",
        default="nomic-embed-text",
        help="Ollama embedding model name (default: nomic-embed-text).",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="Number of Milvus chunks to retrieve per query (default: 5).",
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
    return parser.parse_args(argv)


def main() -> None:
    """Entrypoint for the Slack RAG bot CLI."""
    setup_logging()
    _load_environment()
    args = _parse_args()

    if args.ask:
        _run_one_shot(
            question=args.ask,
            milvus_uri=args.milvus_uri,
            collection=args.collection,
            ollama_url=args.ollama_url,
            embed_model=args.embed_model,
            top_k=args.top_k,
            post_to_slack=args.post_to_slack,
            channel_name=args.channel,
        )
        return

    _run_slack_loop(
        channel_name=args.channel,
        milvus_uri=args.milvus_uri,
        collection=args.collection,
        ollama_url=args.ollama_url,
        embed_model=args.embed_model,
        top_k=args.top_k,
        poll_interval=args.poll_interval,
        flow_file=args.flow_file,
        state_file=Path(args.state_file),
        lookback_seconds=args.lookback_seconds,
        once=args.once,
    )


if __name__ == "__main__":
    main()
