# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Domain models for the Slack answerer service."""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from slack_kafka_contracts.constants import CANONICAL_BOT_REPLY_FOOTER, CHANNEL_TYPE_CHANNEL, CHANNEL_TYPE_GROUP

# A channel id is only placed in a retrieval filter after it matches this pattern (public and private channels only).
CHANNEL_ID_PATTERN = re.compile(r"^[CG][A-Z0-9]+$")
# Channel types the answerer answers in; every other value, including an empty or unknown one, is refused.
ANSWERABLE_CHANNEL_TYPES = frozenset({CHANNEL_TYPE_CHANNEL, CHANNEL_TYPE_GROUP})
# Any conversation id the answerer may post a refusal into (adds direct-message ids).
REPLYABLE_CONVERSATION_ID_PATTERN = re.compile(r"^[CDG][A-Z0-9]+$")


class LeaseState(StrEnum):
    """Lifecycle states of an answer lease."""

    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class ReplyKind(StrEnum):
    """The kind of reply posted to Slack, recorded in message metadata."""

    ANSWER = "answer"
    APOLOGY = "apology"
    REFUSAL = "refusal"


@dataclass(frozen=True)
class QuestionEvent:
    """A validated Slack question consumed from ``slack.questions``."""

    schema_version: int
    team_id: str
    channel_id: str
    channel_type: str
    user_id: str
    message_ts: str
    thread_ts: str
    question_text: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "QuestionEvent":
        """Construct and validate a QuestionEvent from a dictionary."""
        schema_version = int(data.get("schema_version", 1))
        team_id = str(data.get("team_id", "")).strip()
        channel_id = str(data.get("channel_id", "")).strip()
        channel_type_raw = str(data.get("channel_type", "")).strip()
        user_id = str(data.get("user_id", "")).strip()
        message_ts = str(data.get("message_ts", "")).strip()
        thread_ts = str(data.get("thread_ts", "")).strip()
        question_text = str(data.get("question_text", "")).strip()

        return cls(
            schema_version=schema_version,
            team_id=team_id,
            channel_id=channel_id,
            channel_type=channel_type_raw,
            user_id=user_id,
            message_ts=message_ts,
            thread_ts=thread_ts,
            question_text=question_text,
        )


@dataclass(frozen=True)
class RetrievedChunk:
    """A search hit returned by the vector store read port."""

    pk: str
    channel_id: str
    message_ts: str
    thread_ts: str
    content: str
    permalink: str
    score: float
    author_id: str = ""
    source_id: str = ""


@dataclass(frozen=True)
class ThreadMessage:
    """One message retrieved from Slack live thread context."""

    user_id: str
    text: str
    ts: str
    thread_ts: str = ""
    is_bot: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ThreadContext:
    """Live thread context surrounding a question."""

    parent: ThreadMessage | None
    replies: list[ThreadMessage]
    truncated: bool = False


@dataclass(frozen=True)
class LeaseRecord:
    """A lease record stored in Postgres or in memory."""

    team_id: str
    channel_id: str
    message_ts: str
    state: LeaseState
    holder: str
    expires_at: datetime
    completed_at: datetime | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(tz=UTC))


@dataclass(frozen=True)
class AnswerResult:
    """Outcome of answering a question."""

    reply_text: str
    reply_kind: ReplyKind
    citations: list[str] = field(default_factory=list)
    footer: str = CANONICAL_BOT_REPLY_FOOTER
    delivered: bool = False
