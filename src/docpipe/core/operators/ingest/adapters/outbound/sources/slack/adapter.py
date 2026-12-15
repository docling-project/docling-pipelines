# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Slack source adapter for ingesting channel history and threaded conversations."""

import re
import time
from collections import defaultdict
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from docpipe.core.operators.ingest.adapters.outbound.sources.factories.source_factory import register_source_adapter
from docpipe.core.operators.ingest.adapters.outbound.sources.slack.config import SlackSourceConfig
from docpipe.core.operators.ingest.domain.models import Document
from docpipe.core.operators.ingest.ports.outbound.document_source import DocumentSourcePort
from docpipe.core.operators.operator_utils import resolve_env_var
from docpipe.integrations.secrets.registry import cache_key_digest
from docpipe.integrations.secrets.secret_value import reveal_value
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

SLACK_API_BASE_URL = "https://slack.com/api"
_MAX_RATE_LIMIT_RETRIES = 3
_DOWNLOAD_CHUNK_BYTES = 1024 * 1024
# Shared files Slack cannot hand us: links to external storage, plan-limited, or deleted.
_UNAVAILABLE_FILE_MODES = frozenset({"external", "hidden_by_limit", "tombstone"})
_MENTION_PATTERN = re.compile(r"<@([A-Z0-9]+)(?:\|[^>]*)?>")
_SKIPPED_SUBTYPES = frozenset(
    {
        "channel_join",
        "channel_leave",
        "channel_topic",
        "channel_purpose",
        "channel_name",
        "channel_archive",
        "channel_unarchive",
    }
)


@register_source_adapter
class SlackSourceAdapter(DocumentSourcePort[SlackSourceConfig]):
    """Adapter for ingesting Slack channel history and threaded conversations as Markdown documents."""

    SOURCE_NAME = "slack"
    SOURCE_DISPLAY_NAME = "Slack"
    SOURCE_DESCRIPTION = "Ingest channel message history and threaded conversations from Slack"
    SOURCE_VERSION = "1.0.0"
    CONFIG_CLASS = SlackSourceConfig

    def __init__(self) -> None:
        self._user_cache: dict[str, dict[str, str]] = {}
        self._channel_cache: dict[str, dict[str, dict[str, Any]]] = {}
        self._team_cache: dict[str, dict[str, str]] = {}

    @classmethod
    def bind_file_reference(cls, *, provider_config: dict[str, Any], file_reference: str) -> None:
        """Pin ingestion to one thread given as 'slack://<channel_id>/thread/<thread_ts>'.

        A thread reference is used even for messages without replies: the parent message
        is the first entry of conversations.replies, so re-ingesting the same reference after
        new replies replaces the document's chunks instead of adding a second document.
        """
        channel_id, kind, thread_ts = cls._parse_source_id(source_id=file_reference)
        if kind != "thread":
            raise ValueError(f"Slack file events must reference a thread, got '{file_reference}'")
        cls._ts_to_datetime(ts=thread_ts)  # rejects non-numeric timestamps early
        provider_config["thread_ref"] = file_reference.strip()
        provider_config["channel_ids"] = [channel_id]
        provider_config["channel_names"] = []

    # ------------------------------------------------------------------
    # Slack Web API helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _token_cache_key(*, token: str) -> str:
        """Build a non-reversible cache key for a Slack API token."""
        return cache_key_digest(namespace="slack_client", parts=[token])

    @staticmethod
    def _slack_request(
        *,
        token: str,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        timeout: int = 30,
    ) -> dict[str, Any]:
        """Execute a Slack Web API request with rate-limit retry handling."""
        url = f"{SLACK_API_BASE_URL}/{endpoint.lstrip('/')}"
        headers = {"Authorization": f"Bearer {token}"}

        for attempt in range(_MAX_RATE_LIMIT_RETRIES + 1):
            if method.upper() == "POST":
                response = requests.post(url, headers=headers, data=params or {}, timeout=timeout)
            else:
                response = requests.get(url, headers=headers, params=params or {}, timeout=timeout)

            if response.status_code == 429 and attempt < _MAX_RATE_LIMIT_RETRIES:
                retry_after = int(response.headers.get("Retry-After", "1") or "1")
                logger.warning("Slack API rate limited on %s, retrying after %ss", endpoint, retry_after)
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

    def _get_team_info(self, *, config: SlackSourceConfig) -> dict[str, str]:
        """Fetch and cache workspace metadata via auth.test."""
        key = self._token_cache_key(token=config.api_token)
        if key not in self._team_cache:
            payload = self._slack_request(
                token=config.api_token,
                method="POST",
                endpoint="auth.test",
                timeout=config.timeout,
            )
            self._team_cache[key] = {
                "team_id": str(payload.get("team_id") or ""),
                "team": str(payload.get("team") or ""),
                "team_url": str(payload.get("url") or "https://slack.com/").rstrip("/"),
                "bot_user_id": str(payload.get("user_id") or ""),
            }
        return self._team_cache[key]

    def _get_user_map(self, *, config: SlackSourceConfig) -> dict[str, str]:
        """Fetch and cache a mapping of Slack user_id -> display name."""
        key = self._token_cache_key(token=config.api_token)
        if key in self._user_cache:
            return self._user_cache[key]

        user_map: dict[str, str] = {}
        cursor: str | None = None
        try:
            while True:
                params: dict[str, Any] = {"limit": 200}
                if cursor:
                    params["cursor"] = cursor
                payload = self._slack_request(
                    token=config.api_token,
                    method="GET",
                    endpoint="users.list",
                    params=params,
                    timeout=config.timeout,
                )
                for member in payload.get("members", []):
                    uid = member.get("id")
                    if not uid:
                        continue
                    profile = member.get("profile") or {}
                    display_name = (
                        profile.get("display_name")
                        or profile.get("real_name")
                        or member.get("real_name")
                        or member.get("name")
                        or uid
                    )
                    user_map[uid] = str(display_name)
                cursor = (payload.get("response_metadata") or {}).get("next_cursor") or None
                if not cursor:
                    break
        except Exception as exc:
            logger.warning("Could not list Slack users (falling back to user IDs): %s", exc)

        self._user_cache[key] = user_map
        return user_map

    def _list_accessible_channels(self, *, config: SlackSourceConfig) -> dict[str, dict[str, Any]]:
        """List accessible Slack channels and cache them by channel ID."""
        key = self._token_cache_key(token=config.api_token)
        cache_scope = f"{key}:priv={config.include_private_channels}"
        if cache_scope in self._channel_cache:
            return self._channel_cache[cache_scope]

        channel_types = "public_channel,private_channel" if config.include_private_channels else "public_channel"
        channels_by_id: dict[str, dict[str, Any]] = {}
        cursor: str | None = None
        while True:
            params: dict[str, Any] = {
                "types": channel_types,
                "exclude_archived": "true",
                "limit": 200,
            }
            if cursor:
                params["cursor"] = cursor
            payload = self._slack_request(
                token=config.api_token,
                method="GET",
                endpoint="conversations.list",
                params=params,
                timeout=config.timeout,
            )
            for channel in payload.get("channels", []):
                cid = channel.get("id")
                if cid:
                    channels_by_id[cid] = channel
            cursor = (payload.get("response_metadata") or {}).get("next_cursor") or None
            if not cursor:
                break

        self._channel_cache[cache_scope] = channels_by_id
        return channels_by_id

    def _resolve_channels(self, *, config: SlackSourceConfig) -> list[dict[str, Any]]:
        """Resolve configured channel_ids / channel_names (or all joined channels when omitted)."""
        channels_by_id = self._list_accessible_channels(config=config)

        if not config.channel_ids and not config.channel_names:
            return [ch for ch in channels_by_id.values() if ch.get("is_member")]

        selected: dict[str, dict[str, Any]] = {}
        name_lookup = {str(ch.get("name", "")).lower(): ch for ch in channels_by_id.values() if ch.get("name")}

        for cid in config.channel_ids:
            if cid in channels_by_id:
                selected[cid] = channels_by_id[cid]
                continue
            payload = self._slack_request(
                token=config.api_token,
                method="GET",
                endpoint="conversations.info",
                params={"channel": cid},
                timeout=config.timeout,
            )
            channel = payload.get("channel")
            if channel and channel.get("id"):
                selected[channel["id"]] = channel
                channels_by_id[channel["id"]] = channel

        for cname in config.channel_names:
            channel = name_lookup.get(cname.lower())
            if not channel:
                raise ValueError(f"Slack channel '#{cname}' was not found or is not accessible")
            selected[channel["id"]] = channel

        return list(selected.values())

    @staticmethod
    def _compile_exclude_patterns(*, patterns: list[str]) -> tuple[re.Pattern[str], ...]:
        """Compile case-insensitive exclusion regexes from config."""
        return tuple(re.compile(pattern, re.IGNORECASE) for pattern in patterns if pattern)

    @staticmethod
    def _is_ingestible_message(
        *,
        message: dict[str, Any],
        include_bot_messages: bool,
        exclude_patterns: tuple[re.Pattern[str], ...] = (),
    ) -> bool:
        """Filter out system join/leave notices, excluded patterns, and optionally bot-authored messages."""
        subtype = message.get("subtype")
        if subtype in _SKIPPED_SUBTYPES:
            return False
        if not include_bot_messages and (message.get("bot_id") or subtype == "bot_message"):
            return False
        text = (message.get("text") or "").strip()
        if text and exclude_patterns and any(pattern.search(text) for pattern in exclude_patterns):
            return False
        return bool(text or message.get("files") or message.get("attachments"))

    def _fetch_channel_messages(
        self,
        *,
        config: SlackSourceConfig,
        channel_id: str,
        oldest: str | None = None,
        latest: str | None = None,
        inclusive: bool = False,
        apply_channel_limit: bool = True,
    ) -> list[dict[str, Any]]:
        """Fetch top-level messages from a channel in chronological order."""
        collected: list[dict[str, Any]] = []
        cursor: str | None = None
        effective_oldest = oldest if oldest is not None else config.oldest
        effective_latest = latest if latest is not None else config.latest
        exclude_patterns = self._compile_exclude_patterns(patterns=config.exclude_text_patterns)

        while True:
            params: dict[str, Any] = {"channel": channel_id, "limit": 200}
            if effective_oldest:
                params["oldest"] = effective_oldest
            if effective_latest:
                params["latest"] = effective_latest
            if inclusive:
                params["inclusive"] = "true"
            if cursor:
                params["cursor"] = cursor

            payload = self._slack_request(
                token=config.api_token,
                method="GET",
                endpoint="conversations.history",
                params=params,
                timeout=config.timeout,
            )
            for msg in payload.get("messages", []):
                if self._is_ingestible_message(
                    message=msg,
                    include_bot_messages=config.include_bot_messages,
                    exclude_patterns=exclude_patterns,
                ):
                    collected.append(msg)
                    if (
                        apply_channel_limit
                        and config.max_messages_per_channel is not None
                        and len(collected) >= config.max_messages_per_channel
                    ):
                        break

            if (
                apply_channel_limit
                and config.max_messages_per_channel is not None
                and len(collected) >= config.max_messages_per_channel
            ):
                break
            cursor = (payload.get("response_metadata") or {}).get("next_cursor") or None
            if not cursor:
                break

        collected.sort(key=lambda item: float(item.get("ts") or 0))
        return collected

    def _fetch_thread_replies(
        self,
        *,
        config: SlackSourceConfig,
        channel_id: str,
        thread_ts: str,
    ) -> list[dict[str, Any]]:
        """Fetch all messages in a Slack thread in chronological order."""
        replies: list[dict[str, Any]] = []
        cursor: str | None = None
        exclude_patterns = self._compile_exclude_patterns(patterns=config.exclude_text_patterns)
        while True:
            params: dict[str, Any] = {"channel": channel_id, "ts": thread_ts, "limit": 200}
            if cursor:
                params["cursor"] = cursor
            payload = self._slack_request(
                token=config.api_token,
                method="GET",
                endpoint="conversations.replies",
                params=params,
                timeout=config.timeout,
            )
            for msg in payload.get("messages", []):
                if self._is_ingestible_message(
                    message=msg,
                    include_bot_messages=config.include_bot_messages,
                    exclude_patterns=exclude_patterns,
                ):
                    replies.append(msg)
            cursor = (payload.get("response_metadata") or {}).get("next_cursor") or None
            if not cursor:
                break

        replies.sort(key=lambda item: float(item.get("ts") or 0))
        return replies

    # ------------------------------------------------------------------
    # Formatting & ID helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _ts_to_datetime(*, ts: str) -> datetime:
        """Convert a Slack timestamp string to a UTC datetime."""
        return datetime.fromtimestamp(float(ts), tz=UTC)

    @staticmethod
    def _build_permalink(*, team_url: str, channel_id: str, ts: str) -> str:
        """Build a Slack message permalink URL."""
        ts_compact = ts.replace(".", "")
        base = team_url.rstrip("/") if team_url else "https://slack.com"
        return f"{base}/archives/{channel_id}/p{ts_compact}"

    @staticmethod
    def _resolve_mentions(*, text: str, user_map: dict[str, str]) -> str:
        """Replace Slack <@USER_ID> mentions with human-readable @DisplayName."""
        if not text:
            return ""

        def _replace(match: re.Match[str]) -> str:
            uid = match.group(1)
            return f"@{user_map.get(uid, uid)}"

        return _MENTION_PATTERN.sub(_replace, text)

    @staticmethod
    def _author_name(*, message: dict[str, Any], user_map: dict[str, str]) -> str:
        """Resolve display name for a Slack message author."""
        uid = message.get("user")
        if uid:
            return user_map.get(uid, str(uid))
        username = message.get("username")
        if username:
            return str(username)
        bot_id = message.get("bot_id")
        if bot_id:
            return f"bot:{bot_id}"
        return "unknown"

    @staticmethod
    def _format_messages_as_markdown(
        *,
        channel_name: str,
        channel_id: str,
        title: str,
        messages: list[dict[str, Any]],
        user_map: dict[str, str],
        team_url: str,
    ) -> str:
        """Render a list of Slack messages into a structured Markdown document."""
        if not messages:
            return ""

        participants: list[str] = []
        seen_participants: set[str] = set()
        for msg in messages:
            author = SlackSourceAdapter._author_name(message=msg, user_map=user_map)
            if author not in seen_participants:
                seen_participants.add(author)
                participants.append(author)

        first_ts = str(messages[0].get("ts") or "0")
        first_dt = SlackSourceAdapter._ts_to_datetime(ts=first_ts)
        permalink = SlackSourceAdapter._build_permalink(team_url=team_url, channel_id=channel_id, ts=first_ts)

        lines = [
            f"# #{channel_name} - {title}",
            "",
            f"- **Channel**: #{channel_name} (`{channel_id}`)",
            f"- **Date**: {first_dt.strftime('%Y-%m-%d')}",
            f"- **Permalink**: {permalink}",
            f"- **Participants**: {', '.join(participants)}",
            f"- **Messages**: {len(messages)}",
            "",
        ]

        for msg in messages:
            ts_str = str(msg.get("ts") or "0")
            dt = SlackSourceAdapter._ts_to_datetime(ts=ts_str)
            author = SlackSourceAdapter._author_name(message=msg, user_map=user_map)
            body = SlackSourceAdapter._resolve_mentions(text=str(msg.get("text") or "").strip(), user_map=user_map)
            lines.append(f"### {author} ({dt.strftime('%Y-%m-%d %H:%M UTC')})")
            if body:
                lines.append(body)
            for attachment in msg.get("attachments", []) or []:
                att_text = (attachment.get("text") or attachment.get("fallback") or "").strip()
                if att_text:
                    lines.append(f"> {att_text}")
            for shared_file in msg.get("files", []) or []:
                if shared_file.get("name"):
                    lines.append(f"Shared file: {shared_file['name']}")
            lines.append("")

        return "\n".join(lines).strip() + "\n"

    @staticmethod
    def _parse_source_id(*, source_id: str) -> tuple[str, str, str]:
        """Parse 'slack://<channel_id>/<kind>/<key>' into (channel_id, kind, key)."""
        cleaned = (source_id or "").strip()
        if not cleaned.startswith("slack://"):
            raise ValueError(f"Unsupported Slack source_id format: '{source_id}'")
        parts = cleaned[len("slack://") :].split("/", 2)
        if len(parts) != 3 or not all(parts):
            raise ValueError(f"Invalid Slack source_id format: '{source_id}'")
        return parts[0], parts[1], parts[2]

    def _build_document(
        self,
        *,
        source_id: str,
        name: str,
        channel_id: str,
        channel_name: str,
        team_id: str,
        team_url: str,
        anchor_ts: str,
        modified_ts: str,
        grouping_mode: str,
        message_count: int,
        thread_ts: str | None = None,
    ) -> Document:
        """Build a lazy-loaded domain Document for a Slack thread, day, or message."""
        permalink = self._build_permalink(team_url=team_url, channel_id=channel_id, ts=anchor_ts)
        created_dt = self._ts_to_datetime(ts=anchor_ts)
        modified_dt = self._ts_to_datetime(ts=modified_ts)

        metadata: dict[str, Any] = {
            "source": permalink,
            "source_id": source_id,
            "channel_id": channel_id,
            "channel_name": channel_name,
            "team_id": team_id,
            "permalink": permalink,
            "grouping_mode": grouping_mode,
            "message_count": message_count,
        }
        if thread_ts:
            metadata["thread_ts"] = thread_ts

        return Document(
            id=source_id,
            name=name,
            content=b"",
            source_url=permalink,
            created_time=created_dt,
            modified_time=modified_dt,
            mimetype="text/markdown",
            extension=".md",
            metadata=metadata,
        )

    # ------------------------------------------------------------------
    # Port implementation
    # ------------------------------------------------------------------

    async def fetch_documents(self, config: SlackSourceConfig) -> AsyncGenerator[Document, None]:  # type: ignore[override]
        """Discover Slack threads/messages and yield lazy-loaded Markdown Document descriptors."""
        try:
            team_info = self._get_team_info(config=config)
            team_id = team_info["team_id"]
            team_url = team_info["team_url"]
            channels = [] if config.thread_ref else self._resolve_channels(config=config)
        except Exception as exc:
            logger.error("Failed to initialize Slack ingestion: %s", exc)
            raise ValueError(f"Failed to fetch documents from Slack: {exc!s}") from exc

        if config.thread_ref:
            for document in self._fetch_thread_documents(config=config, team_id=team_id, team_url=team_url):
                yield document
            return

        doc_count = 0
        for channel in channels:
            channel_id = str(channel["id"])
            channel_name = str(channel.get("name") or channel_id)
            messages = self._fetch_channel_messages(config=config, channel_id=channel_id)
            if not messages:
                continue

            for document in self._discover_file_documents(
                config=config,
                messages=messages,
                channel_id=channel_id,
                channel_name=channel_name,
                team_id=team_id,
                team_url=team_url,
            ):
                if config.max_files is not None and doc_count >= config.max_files:
                    return
                yield document
                doc_count += 1

            if config.grouping_mode == "message":
                for msg in messages:
                    if config.max_files is not None and doc_count >= config.max_files:
                        return
                    ts = str(msg["ts"])
                    latest_ts = str(msg.get("latest_reply") or ts)
                    reply_count = int(msg.get("reply_count") or 0)
                    source_id = f"slack://{channel_id}/message/{ts}"
                    yield self._build_document(
                        source_id=source_id,
                        name=f"{channel_name}_msg_{ts.replace('.', '_')}.md",
                        channel_id=channel_id,
                        channel_name=channel_name,
                        team_id=team_id,
                        team_url=team_url,
                        anchor_ts=ts,
                        modified_ts=latest_ts,
                        grouping_mode=config.grouping_mode,
                        message_count=1 + reply_count,
                        thread_ts=ts if reply_count > 0 else None,
                    )
                    doc_count += 1
                continue

            if config.grouping_mode == "channel_day":
                by_day: dict[str, list[dict[str, Any]]] = defaultdict(list)
                for msg in messages:
                    day_str = self._ts_to_datetime(ts=str(msg["ts"])).strftime("%Y-%m-%d")
                    by_day[day_str].append(msg)

                for day_str in sorted(by_day):
                    if config.max_files is not None and doc_count >= config.max_files:
                        return
                    day_msgs = by_day[day_str]
                    anchor_ts = str(day_msgs[0]["ts"])
                    latest_ts = str(max(float(m.get("latest_reply") or m["ts"]) for m in day_msgs))
                    total_count = sum(1 + int(m.get("reply_count") or 0) for m in day_msgs)
                    source_id = f"slack://{channel_id}/day/{day_str}"
                    yield self._build_document(
                        source_id=source_id,
                        name=f"{channel_name}_{day_str}.md",
                        channel_id=channel_id,
                        channel_name=channel_name,
                        team_id=team_id,
                        team_url=team_url,
                        anchor_ts=anchor_ts,
                        modified_ts=latest_ts,
                        grouping_mode=config.grouping_mode,
                        message_count=total_count,
                    )
                    doc_count += 1
                continue

            # Default grouping_mode == "thread":
            # Threaded conversations become individual documents; standalone messages group by UTC day.
            standalone_by_day: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for msg in messages:
                ts = str(msg["ts"])
                reply_count = int(msg.get("reply_count") or 0)
                if config.include_threads and reply_count > 0:
                    if config.max_files is not None and doc_count >= config.max_files:
                        return
                    latest_ts = str(msg.get("latest_reply") or ts)
                    source_id = f"slack://{channel_id}/thread/{ts}"
                    yield self._build_document(
                        source_id=source_id,
                        name=f"{channel_name}_thread_{ts.replace('.', '_')}.md",
                        channel_id=channel_id,
                        channel_name=channel_name,
                        team_id=team_id,
                        team_url=team_url,
                        anchor_ts=ts,
                        modified_ts=latest_ts,
                        grouping_mode=config.grouping_mode,
                        message_count=1 + reply_count,
                        thread_ts=ts,
                    )
                    doc_count += 1
                else:
                    day_str = self._ts_to_datetime(ts=ts).strftime("%Y-%m-%d")
                    standalone_by_day[day_str].append(msg)

            for day_str in sorted(standalone_by_day):
                if config.max_files is not None and doc_count >= config.max_files:
                    return
                day_msgs = standalone_by_day[day_str]
                anchor_ts = str(day_msgs[0]["ts"])
                latest_ts = str(max(float(m["ts"]) for m in day_msgs))
                source_id = f"slack://{channel_id}/day/{day_str}"
                yield self._build_document(
                    source_id=source_id,
                    name=f"{channel_name}_{day_str}.md",
                    channel_id=channel_id,
                    channel_name=channel_name,
                    team_id=team_id,
                    team_url=team_url,
                    anchor_ts=anchor_ts,
                    modified_ts=latest_ts,
                    grouping_mode=config.grouping_mode,
                    message_count=len(day_msgs),
                )
                doc_count += 1

    def _fetch_thread_documents(self, *, config: SlackSourceConfig, team_id: str, team_url: str) -> list[Document]:
        """Build the conversation Document for config.thread_ref plus one Document per file shared in it.

        shortcut: every re-ingest of a thread re-downloads and re-extracts its files; fine for demo-sized
        threads, upgrade to per-file events if threads with large files get many replies.
        """
        channel_id, _, thread_ts = self._parse_source_id(source_id=str(config.thread_ref))
        messages = self._fetch_thread_replies(config=config, channel_id=channel_id, thread_ts=thread_ts)
        if not messages:
            logger.warning("No ingestible messages in Slack thread %s", config.thread_ref)
            return []
        info_payload = self._slack_request(
            token=config.api_token,
            method="GET",
            endpoint="conversations.info",
            params={"channel": channel_id},
            timeout=config.timeout,
        )
        channel_name = str((info_payload.get("channel") or {}).get("name") or channel_id)
        thread_document = self._build_document(
            source_id=f"slack://{channel_id}/thread/{thread_ts}",
            name=f"{channel_name}_thread_{thread_ts.replace('.', '_')}.md",
            channel_id=channel_id,
            channel_name=channel_name,
            team_id=team_id,
            team_url=team_url,
            anchor_ts=thread_ts,
            modified_ts=str(max(float(m["ts"]) for m in messages)),
            grouping_mode="thread",
            message_count=len(messages),
            thread_ts=thread_ts,
        )
        file_documents = self._file_documents(
            config=config,
            messages=messages,
            channel_id=channel_id,
            channel_name=channel_name,
            team_id=team_id,
            team_url=team_url,
        )
        return [thread_document, *file_documents]

    def _discover_file_documents(
        self,
        *,
        config: SlackSourceConfig,
        messages: list[dict[str, Any]],
        channel_id: str,
        channel_name: str,
        team_id: str,
        team_url: str,
    ) -> list[Document]:
        """Return file Documents for files shared in top-level messages and, with include_threads, their replies."""
        if not config.include_files:
            return []
        with_replies = list(messages)
        if config.include_threads:
            for msg in messages:
                if int(msg.get("reply_count") or 0) > 0:
                    replies = self._fetch_thread_replies(config=config, channel_id=channel_id, thread_ts=str(msg["ts"]))
                    with_replies.extend(reply for reply in replies if reply.get("ts") != msg.get("ts"))
        return self._file_documents(
            config=config,
            messages=with_replies,
            channel_id=channel_id,
            channel_name=channel_name,
            team_id=team_id,
            team_url=team_url,
        )

    def _file_documents(
        self,
        *,
        config: SlackSourceConfig,
        messages: list[dict[str, Any]],
        channel_id: str,
        channel_name: str,
        team_id: str,
        team_url: str,
    ) -> list[Document]:
        """Build lazy Documents for the ingestible files shared in these messages, one per file ID."""
        if not config.include_files:
            return []
        documents: dict[str, Document] = {}
        for msg in messages:
            for shared_file in msg.get("files", []) or []:
                document = self._file_document(
                    config=config,
                    shared_file=shared_file,
                    message=msg,
                    channel_id=channel_id,
                    channel_name=channel_name,
                    team_id=team_id,
                    team_url=team_url,
                )
                if document is not None:
                    documents.setdefault(document.id, document)
        return list(documents.values())

    def _file_document(
        self,
        *,
        config: SlackSourceConfig,
        shared_file: dict[str, Any],
        message: dict[str, Any],
        channel_id: str,
        channel_name: str,
        team_id: str,
        team_url: str,
    ) -> Document | None:
        """Build a lazy Document for one shared file, or None when it cannot or should not be ingested."""
        file_id = str(shared_file.get("id") or "")
        name = str(shared_file.get("name") or "")
        if not file_id or not name:
            return None
        if shared_file.get("mode") in _UNAVAILABLE_FILE_MODES or not shared_file.get("url_private_download"):
            logger.info("Skipping Slack file %s: not downloadable (mode=%s)", file_id, shared_file.get("mode"))
            return None
        extension = Path(name).suffix.lower()
        if config.file_extensions and extension not in config.file_extensions:
            logger.info("Skipping Slack file %s: extension '%s' is not supported", file_id, extension)
            return None
        size = int(shared_file.get("size") or 0)
        if size > config.max_file_size_mb * 1024 * 1024:
            logger.info("Skipping Slack file %s: %s bytes exceeds max_file_size_mb", file_id, size)
            return None

        message_ts = str(message.get("ts") or "0")
        thread_ts = str(message.get("thread_ts") or message_ts)
        permalink = self._build_permalink(team_url=team_url, channel_id=channel_id, ts=message_ts)
        created = shared_file.get("created")
        created_dt = datetime.fromtimestamp(float(created), tz=UTC) if created else self._ts_to_datetime(ts=message_ts)
        source_id = f"slack://{channel_id}/file/{file_id}"
        return Document(
            id=source_id,
            name=name,
            content=b"",
            source_url=permalink,
            created_time=created_dt,
            modified_time=created_dt,
            mimetype=shared_file.get("mimetype"),
            size=size or None,
            extension=extension,
            metadata={
                "source": permalink,
                "source_id": source_id,
                "channel_id": channel_id,
                "channel_name": channel_name,
                "team_id": team_id,
                "permalink": permalink,
                "thread_ts": thread_ts,
                "file_id": file_id,
                "file_permalink": shared_file.get("permalink"),
            },
        )

    def _download_file(self, *, config: SlackSourceConfig, file_id: str) -> bytes | None:
        """Download a shared file's bytes via files.info and its private download URL (needs files:read)."""
        shared_file = (
            self._slack_request(
                token=config.api_token,
                method="GET",
                endpoint="files.info",
                params={"file": file_id},
                timeout=config.timeout,
            ).get("file")
            or {}
        )
        url = shared_file.get("url_private_download")
        if not url:
            logger.warning("Slack file %s has no download URL", file_id)
            return None
        if int(shared_file.get("size") or 0) > config.max_file_size_mb * 1024 * 1024:
            logger.warning("Slack file %s exceeds max_file_size_mb, not downloading", file_id)
            return None
        max_bytes = config.max_file_size_mb * 1024 * 1024
        response = requests.get(
            url,
            headers={"Authorization": f"Bearer {config.api_token}"},
            timeout=config.timeout,
            stream=True,
        )
        try:
            response.raise_for_status()
            # Without a valid token Slack serves its HTML login page instead of the file.
            if "text/html" in response.headers.get("Content-Type", "") and shared_file.get("filetype") != "html":
                raise RuntimeError(f"Slack returned an HTML page instead of file {file_id}; check the files:read scope")
            # Read in chunks and stop at the size cap, so a wrong or missing files.info size cannot exhaust memory.
            buffer = bytearray()
            for chunk in response.iter_content(chunk_size=_DOWNLOAD_CHUNK_BYTES):
                buffer.extend(chunk)
                if len(buffer) > max_bytes:
                    logger.warning("Slack file %s exceeds max_file_size_mb while downloading, aborting", file_id)
                    return None
            return bytes(buffer)
        finally:
            response.close()

    async def test_connection(self, config: SlackSourceConfig) -> tuple[bool, str]:
        """Validate the Slack token via auth.test and check configured channel access."""
        try:
            team_info = self._get_team_info(config=config)
            channels = self._resolve_channels(config=config)
            if not channels:
                return (
                    True,
                    f"Connected to Slack workspace '{team_info['team']}', but no matching channels were found",
                )
            channel_list = ", ".join(f"#{ch.get('name', ch['id'])}" for ch in channels[:5])
            return (
                True,
                f"Connected to Slack workspace '{team_info['team']}' ({len(channels)} channel(s): {channel_list})",
            )
        except Exception as exc:  # Connection test must never raise
            return False, f"Slack connection test failed: {exc!s}"

    def get_config_schema(self) -> type[SlackSourceConfig]:
        """Return the Pydantic configuration schema for Slack."""
        return SlackSourceConfig

    def build_config_from_operator_params(
        self,
        *,
        provider_config: dict,
        included_extensions: list[str] | None = None,
        max_files: int | None = None,
    ) -> SlackSourceConfig:
        """Build SlackSourceConfig from operator parameters and resolved env vars."""
        provider_config = reveal_value(provider_config)
        params = dict(provider_config)

        raw_channel_ids = params.get("channel_ids") or []
        raw_channel_names = params.get("channel_names") or []

        config_dict: dict[str, Any] = {
            "api_token": resolve_env_var(params.get("api_token")),
            "channel_ids": [str(resolve_env_var(cid)) for cid in raw_channel_ids if cid],
            "channel_names": [str(resolve_env_var(name)) for name in raw_channel_names if name],
            "include_private_channels": params.get("include_private_channels", False),
            "include_threads": params.get("include_threads", True),
            "include_bot_messages": params.get("include_bot_messages", False),
            "exclude_text_patterns": list(params.get("exclude_text_patterns") or []),
            "grouping_mode": params.get("grouping_mode", "thread"),
            "oldest": resolve_env_var(params.get("oldest")) if params.get("oldest") else None,
            "latest": resolve_env_var(params.get("latest")) if params.get("latest") else None,
            "max_messages_per_channel": params.get("max_messages_per_channel"),
            "timeout": params.get("timeout", 30),
            "thread_ref": params.get("thread_ref"),
            "include_files": params.get("include_files", True),
            "file_extensions": [
                ext.lower() if ext.startswith(".") else f".{ext.lower()}" for ext in (included_extensions or [])
            ],
            "max_file_size_mb": params.get("max_file_size_mb", 100),
        }
        if max_files is not None:
            config_dict["max_files"] = max_files
        elif params.get("max_files") is not None:
            config_dict["max_files"] = params.get("max_files")

        return SlackSourceConfig(**config_dict)

    def fetch_binary_content(
        self,
        *,
        source_id: str,
        provider_config: dict[str, Any],
    ) -> bytes | None:
        """Download a shared file, or fetch a Slack thread/day/message rendered as Markdown UTF-8 bytes."""
        provider_config = reveal_value(provider_config)
        if not source_id:
            raise ValueError("Missing source_id for Slack binary content fetch")

        config = self.build_config_from_operator_params(provider_config=provider_config)
        channel_id, kind, key = self._parse_source_id(source_id=source_id)
        if kind == "file":
            try:
                return self._download_file(config=config, file_id=key)
            except Exception as exc:
                logger.error("Failed to download Slack file %s: %s", source_id, exc)
                return None

        try:
            team_info = self._get_team_info(config=config)
            user_map = self._get_user_map(config=config)
            channels_by_id = self._list_accessible_channels(config=config)
            channel_info = channels_by_id.get(channel_id)
            if not channel_info:
                info_payload = self._slack_request(
                    token=config.api_token,
                    method="GET",
                    endpoint="conversations.info",
                    params={"channel": channel_id},
                    timeout=config.timeout,
                )
                channel_info = info_payload.get("channel") or {}
            channel_name = str(channel_info.get("name") or channel_id)

            messages: list[dict[str, Any]] = []
            title = ""

            if kind == "thread":
                messages = self._fetch_thread_replies(config=config, channel_id=channel_id, thread_ts=key)
                title = f"Thread {key}"
            elif kind == "day":
                day_start = datetime.strptime(key, "%Y-%m-%d").replace(tzinfo=UTC)
                day_end = day_start + timedelta(days=1) - timedelta(microseconds=1)
                day_messages = self._fetch_channel_messages(
                    config=config,
                    channel_id=channel_id,
                    oldest=f"{day_start.timestamp():.6f}",
                    latest=f"{day_end.timestamp():.6f}",
                    inclusive=True,
                    apply_channel_limit=False,
                )
                if config.grouping_mode == "channel_day":
                    for msg in day_messages:
                        reply_count = int(msg.get("reply_count") or 0)
                        if config.include_threads and reply_count > 0:
                            messages.extend(
                                self._fetch_thread_replies(
                                    config=config,
                                    channel_id=channel_id,
                                    thread_ts=str(msg["ts"]),
                                )
                            )
                        else:
                            messages.append(msg)
                else:
                    # Standalone messages only when grouping_mode == "thread"
                    messages = [
                        msg
                        for msg in day_messages
                        if not (config.include_threads and int(msg.get("reply_count") or 0) > 0)
                    ]
                title = f"Daily Messages ({key})"
            elif kind == "message":
                if config.include_threads:
                    messages = self._fetch_thread_replies(config=config, channel_id=channel_id, thread_ts=key)
                else:
                    raw = self._fetch_channel_messages(
                        config=config,
                        channel_id=channel_id,
                        oldest=key,
                        latest=key,
                        inclusive=True,
                        apply_channel_limit=False,
                    )
                    messages = [msg for msg in raw if str(msg.get("ts")) == key]
                title = f"Message {key}"
            else:
                raise ValueError(f"Unsupported Slack source_id kind '{kind}' in '{source_id}'")

            if not messages:
                logger.warning("No messages found for Slack source_id: %s", source_id)
                return None

            markdown = self._format_messages_as_markdown(
                channel_name=channel_name,
                channel_id=channel_id,
                title=title,
                messages=messages,
                user_map=user_map,
                team_url=team_info["team_url"],
            )
            return markdown.encode("utf-8")
        except Exception as exc:
            logger.error("Failed to fetch Slack content for %s: %s", source_id, exc)
            return None
