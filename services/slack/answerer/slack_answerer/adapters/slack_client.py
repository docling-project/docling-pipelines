# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Slack API client adapter for live thread context and reply posting."""

import logging
from typing import Any

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from slack_answerer.domain.models import (
    ReplyKind,
    ThreadContext,
    ThreadMessage,
)
from slack_answerer.domain.ports import SlackClientPort
from slack_common.metrics import MetricsRegistry
from slack_common.slack_errors import count_rate_limit, is_rate_limited
from slack_kafka_contracts.constants import CANONICAL_BOT_REPLY_FOOTER

logger = logging.getLogger(__name__)

DOCPIPE_REPLY_EVENT_TYPE = "docpipe_rag_reply"


class SlackThreadClient(SlackClientPort):
    """Slack API adapter handling reactions, live thread context fetching, and reply posting with metadata."""

    def __init__(self, *, client: Any | None = None, token: str = "", metrics: MetricsRegistry | None = None) -> None:
        """Initialize with a WebClient instance or API token; HTTP 429 responses are counted in ``metrics``."""
        self._metrics = metrics or MetricsRegistry()
        if client is not None:
            self._client = client
        elif token:
            self._client = WebClient(token=token)
        else:
            self._client = None

    def add_reaction(
        self,
        *,
        channel_id: str,
        timestamp: str,
        name: str = "eyes",
    ) -> None:
        """Add an immediate emoji reaction to acknowledge question receipt. Failures are non-fatal."""
        if self._client is None:
            return
        try:
            self._client.reactions_add(channel=channel_id, timestamp=timestamp, name=name)
        except Exception as exc:
            self._note_error(exc)
            logger.debug(
                "Failed adding reaction %s to message %s in channel %s: %s",
                name,
                timestamp,
                channel_id,
                type(exc).__name__,
            )

    def get_thread_context(
        self,
        *,
        channel_id: str,
        thread_ts: str,
        question_ts: str,
        window_seconds: float = 1800.0,
        max_messages: int = 50,
        max_pages: int = 5,
    ) -> ThreadContext:
        """Fetch live thread context (parent message + replies in the window prior to question)."""
        if self._client is None or not thread_ts or thread_ts == question_ts:
            return ThreadContext(parent=None, replies=[], truncated=False)

        parent = self._fetch_parent_message(channel_id=channel_id, thread_ts=thread_ts)
        replies, truncated = self._fetch_window_replies(
            channel_id=channel_id,
            thread_ts=thread_ts,
            question_ts=question_ts,
            window_seconds=window_seconds,
            max_messages=max_messages,
            max_pages=max_pages,
        )

        return ThreadContext(parent=parent, replies=replies, truncated=truncated)

    def post_reply(
        self,
        *,
        channel_id: str,
        thread_ts: str,
        text: str,
        question_ts: str,
        reply_kind: ReplyKind = ReplyKind.ANSWER,
    ) -> str:
        """Post a reply in the Slack thread with correlated message metadata and canonical footer."""
        if self._client is None:
            return ""

        formatted_text = self._ensure_footer(text=text)
        metadata = {
            "event_type": DOCPIPE_REPLY_EVENT_TYPE,
            "event_payload": {
                "question_message_ts": question_ts,
                "reply_kind": str(reply_kind),
            },
        }

        try:
            response = self._client.chat_postMessage(
                channel=channel_id,
                thread_ts=thread_ts or question_ts,
                text=formatted_text,
                metadata=metadata,
            )
            return str(response.get("ts", ""))
        except SlackApiError as exc:
            self._note_error(exc)
            logger.error("Slack chat_postMessage failed in channel %s: %s", channel_id, exc.response.get("error"))
            raise

    def has_correlated_reply(
        self,
        *,
        channel_id: str,
        thread_ts: str,
        question_ts: str,
    ) -> bool:
        """Check if a reply naming question_ts in its docpipe_rag_reply metadata was already posted."""
        if self._client is None or not thread_ts:
            return False

        try:
            response = self._client.conversations_replies(
                channel=channel_id,
                ts=thread_ts,
                include_all_metadata=True,
                limit=100,
            )
            messages = response.get("messages", [])
            for msg in messages:
                metadata = msg.get("metadata", {})
                if metadata.get("event_type") == DOCPIPE_REPLY_EVENT_TYPE:
                    payload = metadata.get("event_payload", {})
                    if payload.get("question_message_ts") == question_ts:
                        return True
        except Exception as exc:
            self._note_error(exc)
            logger.debug(
                "Error checking correlated replies in channel %s thread %s: %s",
                channel_id,
                thread_ts,
                type(exc).__name__,
            )

        return False

    def _fetch_parent_message(self, *, channel_id: str, thread_ts: str) -> ThreadMessage | None:
        """Fetch the thread parent message."""
        try:
            response = self._client.conversations_replies(
                channel=channel_id,
                ts=thread_ts,
                limit=1,
                inclusive=True,
            )
            messages = response.get("messages", [])
            if messages:
                raw = messages[0]
                return ThreadMessage(
                    user_id=str(raw.get("user", "")),
                    text=str(raw.get("text", "")),
                    ts=str(raw.get("ts", "")),
                    thread_ts=str(raw.get("thread_ts", "")),
                    is_bot=bool(raw.get("bot_id")),
                    metadata=dict(raw.get("metadata", {})),
                )
        except Exception as exc:
            self._note_error(exc)
            logger.debug("Failed fetching thread parent message %s: %s", thread_ts, type(exc).__name__)
        return None

    def _fetch_window_replies(
        self,
        *,
        channel_id: str,
        thread_ts: str,
        question_ts: str,
        window_seconds: float,
        max_messages: int,
        max_pages: int,
    ) -> tuple[list[ThreadMessage], bool]:
        """Fetch replies posted between (question_ts - window_seconds) and question_ts."""
        try:
            q_time = float(question_ts)
        except ValueError:
            q_time = 0.0

        oldest_ts = max(0.0, q_time - window_seconds) if q_time > 0.0 else 0.0
        oldest_str = f"{oldest_ts:.6f}"

        replies: list[ThreadMessage] = []
        truncated = False
        cursor: str | None = None
        page = 0

        while page < max_pages and len(replies) < max_messages:
            page += 1
            try:
                kwargs: dict[str, Any] = {
                    "channel": channel_id,
                    "ts": thread_ts,
                    "oldest": oldest_str,
                    "latest": question_ts,
                    "inclusive": False,
                    "limit": min(max_messages - len(replies), 100),
                }
                if cursor:
                    kwargs["cursor"] = cursor

                response = self._client.conversations_replies(**kwargs)
                messages = response.get("messages", [])

                for msg in messages:
                    msg_ts = str(msg.get("ts", ""))
                    # Skip the parent if returned at the root of conversations.replies
                    if msg_ts == thread_ts:
                        continue
                    if msg_ts >= question_ts:
                        continue
                    replies.append(
                        ThreadMessage(
                            user_id=str(msg.get("user", "")),
                            text=str(msg.get("text", "")),
                            ts=msg_ts,
                            thread_ts=str(msg.get("thread_ts", "")),
                            is_bot=bool(msg.get("bot_id")),
                            metadata=dict(msg.get("metadata", {})),
                        )
                    )
                    if len(replies) >= max_messages:
                        break

                response_metadata = response.get("response_metadata", {})
                cursor = response_metadata.get("next_cursor")
                if not cursor:
                    break

            except Exception as exc:
                self._note_error(exc)
                logger.debug("Failed fetching replies for thread %s page %d: %s", thread_ts, page, type(exc).__name__)
                break

        if cursor or len(replies) >= max_messages:
            truncated = True

        return replies, truncated

    def _note_error(self, error: BaseException) -> None:
        """Count a Slack HTTP 429 response (every call site then handles or re-raises the error as before)."""
        if is_rate_limited(error):
            count_rate_limit(metrics=self._metrics, component="answerer")

    @staticmethod
    def _ensure_footer(*, text: str) -> str:
        """Append the canonical reply footer if not already present."""
        clean = text.strip()
        if CANONICAL_BOT_REPLY_FOOTER in clean:
            return clean
        return f"{clean}\n\n{CANONICAL_BOT_REPLY_FOOTER}"
