# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the SlackThreadClient adapter."""

from unittest.mock import MagicMock

from slack_answerer.adapters.slack_client import SlackThreadClient
from slack_answerer.domain.models import ReplyKind


def test_slack_thread_client_fetch_thread_context() -> None:
    mock_web = MagicMock()
    mock_web.conversations_replies.return_value = {
        "ok": True,
        "messages": [
            {"ts": "100.0", "user": "U1", "text": "Parent message"},
            {"ts": "101.0", "user": "U2", "text": "Reply 1"},
        ],
    }

    client = SlackThreadClient(client=mock_web)
    ctx = client.get_thread_context(channel_id="C1", thread_ts="100.0", question_ts="105.0", max_messages=10)
    assert ctx is not None
    assert ctx.parent is not None
    assert ctx.parent.text == "Parent message"
    assert len(ctx.replies) == 1
    assert ctx.replies[0].text == "Reply 1"


def test_slack_thread_client_fetch_thread_context_pagination_and_truncation() -> None:
    mock_web = MagicMock()
    mock_web.conversations_replies.side_effect = [
        # Page 0: parent message fetch
        {"ok": True, "messages": [{"ts": "100.0", "user": "U1", "text": "Parent"}]},
        # Page 1: replies
        {
            "ok": True,
            "messages": [{"ts": "101.0", "user": "U2", "text": "Reply 1"}],
            "response_metadata": {"next_cursor": "cursor-2"},
        },
        # Page 2: replies
        {
            "ok": True,
            "messages": [{"ts": "102.0", "user": "U3", "text": "Reply 2"}],
            "response_metadata": {},
        },
    ]

    client = SlackThreadClient(client=mock_web)
    ctx = client.get_thread_context(
        channel_id="C1", thread_ts="100.0", question_ts="105.0", max_messages=5, max_pages=3
    )
    assert ctx.parent is not None
    assert len(ctx.replies) == 2


def test_slack_thread_client_fetch_thread_context_error() -> None:
    mock_web = MagicMock()
    mock_web.conversations_replies.side_effect = RuntimeError("Slack API down")

    client = SlackThreadClient(client=mock_web)
    ctx = client.get_thread_context(channel_id="C1", thread_ts="100.0", question_ts="105.0")
    assert ctx.parent is None
    assert ctx.replies == []


def test_slack_thread_client_add_reaction() -> None:
    mock_web = MagicMock()
    client = SlackThreadClient(client=mock_web)

    client.add_reaction(channel_id="C1", timestamp="100.0", name="eyes")
    mock_web.reactions_add.assert_called_once_with(channel="C1", timestamp="100.0", name="eyes")

    # Handles already_reacted gracefully
    mock_web.reactions_add.side_effect = Exception("already_reacted")
    client.add_reaction(channel_id="C1", timestamp="100.0", name="eyes")


def test_slack_thread_client_post_reply() -> None:
    mock_web = MagicMock()
    mock_web.chat_postMessage.return_value = {"ok": True, "ts": "102.0"}

    client = SlackThreadClient(client=mock_web)
    ts = client.post_reply(
        channel_id="C1",
        thread_ts="100.0",
        question_ts="100.0",
        text="Here is the answer",
        reply_kind=ReplyKind.ANSWER,
    )
    assert ts == "102.0"
    mock_web.chat_postMessage.assert_called_once()
    call_kwargs = mock_web.chat_postMessage.call_args.kwargs
    assert call_kwargs["metadata"]["event_type"] == "docpipe_rag_reply"
    assert call_kwargs["metadata"]["event_payload"]["question_message_ts"] == "100.0"


def test_slack_thread_client_has_correlated_reply() -> None:
    mock_web = MagicMock()
    mock_web.conversations_replies.return_value = {
        "ok": True,
        "messages": [
            {
                "ts": "102.0",
                "metadata": {
                    "event_type": "docpipe_rag_reply",
                    "event_payload": {"question_message_ts": "100.0"},
                },
            }
        ],
    }

    client = SlackThreadClient(client=mock_web)
    assert client.has_correlated_reply(channel_id="C1", thread_ts="100.0", question_ts="100.0") is True
    assert client.has_correlated_reply(channel_id="C1", thread_ts="100.0", question_ts="999.0") is False


def test_slack_thread_client_post_apology() -> None:
    mock_web = MagicMock()
    mock_web.chat_postMessage.return_value = {"ok": True, "ts": "103.0"}

    client = SlackThreadClient(client=mock_web)
    ts = client.post_reply(
        channel_id="C1",
        thread_ts="100.0",
        question_ts="100.0",
        text="Sorry! Error with correlation ID: corr-123",
        reply_kind=ReplyKind.APOLOGY,
    )
    assert ts == "103.0"
    call_kwargs = mock_web.chat_postMessage.call_args.kwargs
    assert "corr-123" in call_kwargs["text"]
