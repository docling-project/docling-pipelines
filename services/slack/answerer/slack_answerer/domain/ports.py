# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Domain port interfaces for the Slack answerer service."""

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any, Protocol

from slack_answerer.domain.models import (
    LeaseRecord,
    ReplyKind,
    RetrievedChunk,
    ThreadContext,
)
from slack_common.ports import MessagePort


class VectorReadPort(Protocol):
    """Port for channel-scoped dense vector retrieval from the shared vector store."""

    def search(
        self,
        *,
        collection: str,
        channel_id: str,
        vector: Sequence[float],
        top_k: int = 5,
        min_score: float = 0.0,
    ) -> list[RetrievedChunk]:
        """Search the collection for chunks matching vector, filtered strictly to channel_id.

        Args:
            collection: The vector collection name.
            channel_id: The Slack channel ID (must match ^[CG][A-Z0-9]+$).
            vector: The query embedding vector.
            top_k: Maximum number of chunks to return.
            min_score: Minimum similarity score threshold.

        Returns:
            A list of retrieved chunks meeting the criteria and passing post-check.
        """
        ...


class QuestionLeasePort(Protocol):
    """Port for durable lease management to ensure at-most-once answering."""

    def acquire(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
        holder: str,
        ttl_seconds: float,
    ) -> bool:
        """Attempt to acquire a new in_progress lease or reclaim an expired in_progress lease."""
        ...

    def heartbeat(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
        holder: str,
        ttl_seconds: float,
    ) -> bool:
        """Extend the expiry time of an active in_progress lease held by holder."""
        ...

    def complete(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
        holder: str,
    ) -> bool:
        """Mark an active in_progress lease as permanently completed."""
        ...

    def get(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
    ) -> LeaseRecord | None:
        """Retrieve the current lease record if one exists."""
        ...

    def release(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
    ) -> bool:
        """Release or delete a lease record (e.g. for manual DLQ replay)."""
        ...

    def prune_completed(
        self,
        *,
        cutoff: datetime,
        batch_size: int = 1000,
    ) -> int:
        """Delete completed leases older than cutoff in batches no larger than batch_size."""
        ...


class SlackClientPort(Protocol):
    """Port for Slack API interactions needed by the answerer."""

    def add_reaction(
        self,
        *,
        channel_id: str,
        timestamp: str,
        name: str = "eyes",
    ) -> None:
        """Add an emoji reaction to acknowledge a question (failures are non-fatal)."""
        ...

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
        """Fetch live thread messages including parent and window replies."""
        ...

    def post_reply(
        self,
        *,
        channel_id: str,
        thread_ts: str,
        text: str,
        question_ts: str,
        reply_kind: ReplyKind = ReplyKind.ANSWER,
    ) -> str:
        """Post a reply in thread with message metadata correlating to the question."""
        ...

    def has_correlated_reply(
        self,
        *,
        channel_id: str,
        thread_ts: str,
        question_ts: str,
    ) -> bool:
        """Check if a reply with matching question_message_ts metadata was already posted."""
        ...


class QueryEmbedderPort(Protocol):
    """Port for embedding question text into dense vectors."""

    def embed(self, *, text: str) -> list[float]:
        """Generate a dense embedding vector for the given text."""
        ...


class QuestionDLQPublisherPort(Protocol):
    """Port for publishing unanswerable questions to slack.questions.dlq."""

    def publish_dlq(
        self,
        *,
        message: MessagePort,
        error_class: str,
        error_message: str,
    ) -> None:
        """Publish the raw question record to slack.questions.dlq with mandatory x- headers."""
        ...


class LLMGeneratePort(Protocol):
    """Inference client exposing a keyword ``generate(prompt=...)`` method."""

    def generate(self, *, prompt: str) -> Any:
        """Generate an answer from a formatted prompt."""
        ...


class LLMChatPort(Protocol):
    """Inference client exposing a keyword ``chat(messages=...)`` method."""

    def chat(self, *, messages: list[dict[str, str]]) -> Any:
        """Generate an answer from chat messages."""
        ...


LLMClientPort = LLMGeneratePort | LLMChatPort | Callable[[str], Any]


class TopicPartitionPort(Protocol):
    """Structural type for Kafka TopicPartition objects used in rebalance callbacks."""

    topic: str
    partition: int
