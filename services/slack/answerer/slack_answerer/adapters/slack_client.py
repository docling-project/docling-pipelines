# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Slack API client adapter for live thread context and reply posting."""

import logging
from typing import Any, Protocol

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
DEFAULT_CORRELATED_REPLY_MAX_PAGES = 20


class SlackWebClientProtocol(Protocol):
    """Minimal Slack Web API client subset used by :class:`SlackThreadClient`."""

    def reactions_add(self, *, channel: str, timestamp: str, name: str) -> Any:
        """Add an emoji reaction."""
        ...

    def conversations_replies(self, *, channel: str, ts: str, **kwargs: Any) -> Any:
        """Fetch replies in a thread."""
        ...

    def chat_postMessage(  # noqa: N802
        self,
        *,
        channel: str,
        thread_ts: str | None = None,
        text: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Any:
        """Post a message to a channel or thread."""
        ...


class SlackThreadClient(SlackClientPort):
    """Slack API adapter handling reactions, live thread context fetching, and reply posting with metadata."""

    def __init__(
        self,
        *,
        client: SlackWebClientProtocol | None = None,
        token: str = "",
        metrics: MetricsRegistry | None = None,
    ) -> None:
        """Initialize with a WebClient instance or API token; HTTP 429 responses are counted in ``metrics``."""
        self._metrics = metrics or MetricsRegistry()
        self._client: SlackWebClientProtocol | None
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
        """Add an immediate emoji reaction to acknowledge question receipt.

        Args:
            channel_id: Channel containing the question message.
            timestamp: Message timestamp (``ts``) to react to.
            name: Slack emoji name without colons.
        """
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
        """Fetch live thread context (parent message and replies in the window prior to the question).

        Args:
            channel_id: Slack channel ID.
            thread_ts: Thread root timestamp.
            question_ts: Timestamp of the question message.
            window_seconds: Lookback window before ``question_ts`` in seconds.
            max_messages: Maximum number of replies to include.
            max_pages: Maximum number of Slack pagination calls.

        Returns:
            A :class:`ThreadContext` containing the parent, chronological replies, and truncation flag.
        """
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
        """Post a reply in the Slack thread with correlated message metadata and canonical footer.

        Args:
            channel_id: Channel where the reply is posted.
            thread_ts: Thread root timestamp (falls back to ``question_ts`` when empty).
            text: Answer, refusal, or apology body text.
            question_ts: Original question message timestamp stored in Slack metadata.
            reply_kind: Semantic kind of reply (answer, apology, or refusal).

        Returns:
            The posted Slack message timestamp, or ``""`` when no client is configured.

        Raises:
            SlackApiError: When ``chat.postMessage`` fails.
        """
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
        max_pages: int = DEFAULT_CORRELATED_REPLY_MAX_PAGES,
    ) -> bool:
        """Check if a reply naming ``question_ts`` in its ``docpipe_rag_reply`` metadata was already posted.

        Args:
            channel_id: Channel containing the thread.
            thread_ts: Thread root timestamp.
            question_ts: Question timestamp to match in reply metadata (also used as ``oldest`` bound).
            max_pages: Maximum pagination calls before failing closed.

        Returns:
            ``True`` if a correlated reply exists, ``False`` if all pages since ``question_ts`` were
            checked without finding one.

        Raises:
            Exception: Propagates Slack API/network failures or pagination-cap overflow so the caller
                retries instead of failing open and posting a duplicate reply.
        """
        if self._client is None or not thread_ts:
            return False

        cursor: str | None = None
        for _ in range(max(1, max_pages)):
            extra_kwargs: dict[str, Any] = {
                "oldest": question_ts,
                "inclusive": True,
                "include_all_metadata": True,
                "limit": 100,
            }
            if cursor:
                extra_kwargs["cursor"] = cursor

            try:
                response = self._client.conversations_replies(
                    channel=channel_id,
                    ts=thread_ts,
                    **extra_kwargs,
                )
            except Exception as exc:
                self._note_error(exc)
                logger.warning(
                    "Error checking correlated replies in channel %s thread %s: %s",
                    channel_id,
                    thread_ts,
                    type(exc).__name__,
                )
                raise

            messages = response.get("messages", [])
            for msg in messages:
                metadata = msg.get("metadata", {})
                if metadata.get("event_type") == DOCPIPE_REPLY_EVENT_TYPE:
                    payload = metadata.get("event_payload", {})
                    if payload.get("question_message_ts") == question_ts:
                        return True

            response_metadata = response.get("response_metadata", {})
            cursor = response_metadata.get("next_cursor") or None
            if not cursor:
                return False

        msg = f"Exceeded {max_pages} pages checking correlated replies in thread {thread_ts}"
        raise RuntimeError(msg)

    def _fetch_parent_message(self, *, channel_id: str, thread_ts: str) -> ThreadMessage | None:
        """Fetch the thread parent message."""
        assert self._client is not None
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
        assert self._client is not None
        q_time = self._parse_ts(question_ts) or 0.0

        oldest_ts = max(0.0, q_time - window_seconds) if q_time > 0.0 else 0.0
        oldest_str = f"{oldest_ts:.6f}"

        replies: list[ThreadMessage] = []
        more_in_page = False
        cursor: str | None = None
        page = 0

        while page < max_pages and len(replies) < max_messages:
            page += 1
            try:
                extra_kwargs: dict[str, Any] = {
                    "oldest": oldest_str,
                    "latest": question_ts,
                    "inclusive": False,
                    "limit": min(max_messages - len(replies), 100),
                }
                if cursor:
                    extra_kwargs["cursor"] = cursor

                response = self._client.conversations_replies(
                    channel=channel_id,
                    ts=thread_ts,
                    **extra_kwargs,
                )
                messages = response.get("messages", [])

                for msg in messages:
                    msg_ts = str(msg.get("ts", ""))
                    # Skip the parent if returned at the root of conversations.replies
                    if msg_ts == thread_ts:
                        continue
                    if self._is_at_or_after(msg_ts=msg_ts, bound_ts=question_ts):
                        continue
                    if len(replies) >= max_messages:
                        more_in_page = True
                        break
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

                response_metadata = response.get("response_metadata", {})
                cursor = response_metadata.get("next_cursor") or None
                if not cursor:
                    break

            except Exception as exc:
                self._note_error(exc)
                logger.debug("Failed fetching replies for thread %s page %d: %s", thread_ts, page, type(exc).__name__)
                break

        truncated = bool(cursor) or more_in_page
        return replies, truncated

    def _note_error(self, error: BaseException) -> None:
        """Count a Slack HTTP 429 response (every call site then handles or re-raises the error as before)."""
        if is_rate_limited(error):
            count_rate_limit(metrics=self._metrics, component="answerer")

    @staticmethod
    def _parse_ts(ts: str) -> float | None:
        """Parse a Slack message timestamp as a float, or return None if malformed."""
        try:
            return float(ts)
        except ValueError:
            return None

    @staticmethod
    def _is_at_or_after(*, msg_ts: str, bound_ts: str) -> bool:
        """Compare two Slack timestamps numerically, falling back to string order only if unparseable."""
        msg_num = SlackThreadClient._parse_ts(msg_ts)
        bound_num = SlackThreadClient._parse_ts(bound_ts)
        if msg_num is not None and bound_num is not None:
            return msg_num >= bound_num
        return msg_ts >= bound_ts

    @staticmethod
    def _ensure_footer(*, text: str) -> str:
        """Append the canonical reply footer if not already present."""
        clean = text.strip()
        if CANONICAL_BOT_REPLY_FOOTER in clean:
            return clean
        return f"{clean}\n\n{CANONICAL_BOT_REPLY_FOOTER}"
