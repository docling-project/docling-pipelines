# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for live thread context fetching and prompt budget assembly."""

from typing import Any

from slack_sdk.errors import SlackApiError

from slack_answerer.adapters.slack_client import DOCPIPE_REPLY_EVENT_TYPE, SlackThreadClient
from slack_answerer.application.prompt_builder import TRUNCATION_NOTE, PromptBudgetBuilder
from slack_answerer.domain.models import (
    ReplyKind,
    RetrievedChunk,
    ThreadContext,
    ThreadMessage,
)
from slack_kafka_contracts.constants import CANONICAL_BOT_REPLY_FOOTER


class FakeWebClient:
    """Fake Slack WebClient for thread context and message posting."""

    def __init__(
        self,
        *,
        replies_response: dict[str, Any] | None = None,
        chat_post_response: dict[str, Any] | None = None,
        raise_on_post: SlackApiError | None = None,
    ) -> None:
        self.replies_response = replies_response or {"messages": []}
        self.chat_post_response = chat_post_response or {"ok": True, "ts": "1700000050.000100"}
        self.raise_on_post = raise_on_post
        self.reactions: list[dict[str, Any]] = []
        self.posted_messages: list[dict[str, Any]] = []
        self.replies_calls: list[dict[str, Any]] = []

    def reactions_add(self, *, channel: str, timestamp: str, name: str) -> dict[str, Any]:
        """Record reaction addition."""
        self.reactions.append({"channel": channel, "timestamp": timestamp, "name": name})
        return {"ok": True}

    def conversations_replies(self, **kwargs: Any) -> dict[str, Any]:
        """Record replies request and return scripted messages."""
        self.replies_calls.append(kwargs)
        return self.replies_response

    def chat_postMessage(self, **kwargs: Any) -> dict[str, Any]:  # noqa: N802
        """Record chat post and return scripted response or raise."""
        if self.raise_on_post:
            raise self.raise_on_post
        self.posted_messages.append(kwargs)
        return self.chat_post_response


def test_get_thread_context_window_and_truncation() -> None:
    # 1. Parent message at ts 1700000000.000000
    # 2. Old reply at ts 1700000100.000000 (outside 1800s window if question is at 1700002000.000000)
    # 3. Window reply at ts 1700001000.000000
    # 4. Question at ts 1700002000.000000
    fake_client = FakeWebClient(
        replies_response={
            "messages": [
                {
                    "user": "U_PARENT",
                    "text": "Parent question/topic",
                    "ts": "1700000000.000000",
                    "thread_ts": "1700000000.000000",
                },
                {
                    "user": "U_REPLY_1",
                    "text": "Reply inside window",
                    "ts": "1700001000.000000",
                    "thread_ts": "1700000000.000000",
                },
            ],
            "response_metadata": {"next_cursor": ""},
        }
    )
    client = SlackThreadClient(client=fake_client)

    ctx = client.get_thread_context(
        channel_id="C0123ABC",
        thread_ts="1700000000.000000",
        question_ts="1700002000.000000",
        window_seconds=1800.0,
        max_messages=10,
    )

    assert ctx.parent is not None
    assert ctx.parent.user_id == "U_PARENT"
    assert len(ctx.replies) == 1
    assert ctx.replies[0].user_id == "U_REPLY_1"
    assert ctx.truncated is False


def test_post_reply_includes_metadata_and_footer() -> None:
    fake_client = FakeWebClient()
    client = SlackThreadClient(client=fake_client)

    ts = client.post_reply(
        channel_id="C0123ABC",
        thread_ts="1700000000.000000",
        text="Here is the synthesized answer.",
        question_ts="1700002000.000000",
        reply_kind=ReplyKind.ANSWER,
    )

    assert ts == "1700000050.000100"
    assert len(fake_client.posted_messages) == 1
    posted = fake_client.posted_messages[0]
    assert posted["channel"] == "C0123ABC"
    assert posted["thread_ts"] == "1700000000.000000"
    assert CANONICAL_BOT_REPLY_FOOTER in posted["text"]
    assert posted["metadata"]["event_type"] == DOCPIPE_REPLY_EVENT_TYPE
    assert posted["metadata"]["event_payload"]["question_message_ts"] == "1700002000.000000"
    assert posted["metadata"]["event_payload"]["reply_kind"] == "answer"


def test_has_correlated_reply_checks_metadata() -> None:
    fake_client = FakeWebClient(
        replies_response={
            "messages": [
                {
                    "user": "U_BOT",
                    "text": "Prior answer\n\n" + CANONICAL_BOT_REPLY_FOOTER,
                    "ts": "1700002010.000000",
                    "metadata": {
                        "event_type": DOCPIPE_REPLY_EVENT_TYPE,
                        "event_payload": {
                            "question_message_ts": "1700002000.000000",
                            "reply_kind": "answer",
                        },
                    },
                }
            ]
        }
    )
    client = SlackThreadClient(client=fake_client)

    # Correlated question ts found
    assert (
        client.has_correlated_reply(
            channel_id="C0123ABC",
            thread_ts="1700000000.000000",
            question_ts="1700002000.000000",
        )
        is True
    )

    # Different question ts in same thread not suppressed
    assert (
        client.has_correlated_reply(
            channel_id="C0123ABC",
            thread_ts="1700000000.000000",
            question_ts="1700003000.000000",
        )
        is False
    )


def test_prompt_builder_drops_lowest_ranked_chunks_first_to_fit_budget() -> None:
    # Set a tight budget of 200 tokens (~800 characters)
    builder = PromptBudgetBuilder(max_prompt_tokens=200)

    chunk_high = RetrievedChunk(
        pk="pk1",
        channel_id="C0123ABC",
        message_ts="1700000000.000100",
        thread_ts="1700000000.000100",
        content="High-rank chunk with critical info: Python >= 3.12 is required.",
        permalink="https://slack.com/archives/C0123ABC/p1700000000000100",
        score=0.95,
    )
    chunk_low_huge = RetrievedChunk(
        pk="pk2",
        channel_id="C0123ABC",
        message_ts="1700000000.000200",
        thread_ts="1700000000.000200",
        content="Low-rank huge chunk " + ("filler text " * 100),
        permalink="https://slack.com/archives/C0123ABC/p1700000000000200",
        score=0.55,
    )

    prompt = builder.build_prompt(
        question="What Python version is required?",
        retrieved_chunks=[chunk_low_huge, chunk_high],
    )

    # High-rank chunk is preserved while low-rank oversized chunk was dropped
    assert "High-rank chunk with critical info" in prompt
    assert "Low-rank huge chunk" not in prompt


def test_prompt_builder_truncates_oldest_replies_when_thread_oversized() -> None:
    builder = PromptBudgetBuilder(max_prompt_tokens=230)

    ctx = ThreadContext(
        parent=ThreadMessage(user_id="U1", text="Parent question", ts="1700000000.000000"),
        replies=[
            ThreadMessage(user_id="U2", text="Very old reply " + ("A" * 400), ts="1700000100.000000"),
            ThreadMessage(user_id="U3", text="Recent reply", ts="1700000200.000000"),
        ],
        truncated=False,
    )

    prompt = builder.build_prompt(
        question="Summary?",
        retrieved_chunks=[],
        thread_context=ctx,
    )

    assert "Recent reply" in prompt
    assert TRUNCATION_NOTE in prompt
