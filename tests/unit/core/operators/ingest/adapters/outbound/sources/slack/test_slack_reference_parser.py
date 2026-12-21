# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the shared Slack reference parser."""

import pytest

from docpipe.core.operators.ingest.adapters.outbound.sources.slack.reference_parser import (
    SlackReferenceParser as LegacySlackReferenceParser,
)
from docpipe.utils.operators.slack_reference import SlackReferenceParser


def test_parse_top_level_message_reference() -> None:
    ref = "slack://C0123/message/1700000000.000100"
    parsed = SlackReferenceParser.parse(reference=ref)
    assert parsed.channel_id == "C0123"
    assert parsed.kind == "message"
    assert parsed.key == "1700000000.000100"
    assert parsed.thread_ts is None
    assert parsed.source_id == "slack://C0123/message/1700000000.000100"


def test_legacy_reexport_matches_shared_parser() -> None:
    assert LegacySlackReferenceParser is SlackReferenceParser


def test_parse_reply_message_reference_with_thread_hint() -> None:
    ref = "slack://C0123/message/1700000000.000200?thread_ts=1700000000.000100"
    parsed = SlackReferenceParser.parse(reference=ref)
    assert parsed.channel_id == "C0123"
    assert parsed.kind == "message"
    assert parsed.key == "1700000000.000200"
    assert parsed.thread_ts == "1700000000.000100"
    assert parsed.source_id == "slack://C0123/message/1700000000.000200"
    assert "?thread_ts" not in parsed.source_id


def test_parse_file_reference() -> None:
    ref = "slack://C0123/file/F0456"
    parsed = SlackReferenceParser.parse(reference=ref)
    assert parsed.channel_id == "C0123"
    assert parsed.kind == "file"
    assert parsed.key == "F0456"
    assert parsed.thread_ts is None
    assert parsed.source_id == "slack://C0123/file/F0456"


def test_parse_thread_reference() -> None:
    ref = "slack://C0123/thread/1700000000.000100"
    parsed = SlackReferenceParser.parse(reference=ref)
    assert parsed.channel_id == "C0123"
    assert parsed.kind == "thread"
    assert parsed.key == "1700000000.000100"
    assert parsed.thread_ts is None
    assert parsed.source_id == "slack://C0123/thread/1700000000.000100"


def test_parse_group_channel() -> None:
    ref = "slack://G0999/message/1700000000.000100"
    parsed = SlackReferenceParser.parse(reference=ref)
    assert parsed.channel_id == "G0999"
    assert parsed.kind == "message"


def test_parse_unknown_kind() -> None:
    ref = "slack://C0123/unknown/1700000000.000100"
    with pytest.raises(ValueError, match="Invalid Slack reference kind 'unknown'"):
        SlackReferenceParser.parse(reference=ref)


def test_parse_bad_channel() -> None:
    for bad in [
        "slack://D0123/message/1700000000.000100",
        "slack://c0123/message/1700000000.000100",
        "slack://#general/message/1700000000.000100",
        "slack://C0123\n/message/1700000000.000100",
    ]:
        with pytest.raises(ValueError, match="Invalid Slack channel identifier"):
            SlackReferenceParser.parse(reference=bad)


def test_parse_malformed_timestamp() -> None:
    with pytest.raises(ValueError, match="Invalid Slack timestamp"):
        SlackReferenceParser.parse(reference="slack://C0123/message/not_a_ts")

    with pytest.raises(ValueError, match="Invalid thread_ts hint"):
        SlackReferenceParser.parse(reference="slack://C0123/message/1700000000.000200?thread_ts=not_a_ts")


def test_parse_rejects_trailing_newline_injection() -> None:
    """Regex anchors must use \\Z so embedded trailing newlines cannot bypass validation."""
    with pytest.raises(ValueError, match="Invalid Slack timestamp"):
        SlackReferenceParser.parse(reference="slack://C0123/message/1700000000.000100\n?thread_ts=1700000000.000050")

    with pytest.raises(ValueError, match="Invalid Slack file identifier"):
        SlackReferenceParser.parse(reference="slack://C0123/file/F0456\n?extra=1")

    with pytest.raises(ValueError, match="Invalid Slack channel identifier"):
        SlackReferenceParser.parse(reference="slack://C0123\n/file/F0456")


def test_parse_rejects_blank_thread_ts_query_param() -> None:
    """An empty ?thread_ts= must fail fast rather than silently falling back."""
    with pytest.raises(ValueError, match="Invalid thread_ts hint"):
        SlackReferenceParser.parse(reference="slack://C0123/message/1700000000.000200?thread_ts=")


def test_parse_malformed_structure() -> None:
    for malformed in ["not_slack://C0123/message/123.456", "slack://C0123/message", "slack://C0123", "", None]:
        with pytest.raises(ValueError):
            SlackReferenceParser.parse(reference=malformed)  # type: ignore[arg-type]


def test_errors_do_not_contain_credentials() -> None:
    fake_token = "xoxb-1234567890-abcdef"  # pragma: allowlist secret
    for ref in [
        f"slack://C0123/message/not_a_ts?token={fake_token}",
        f"slack://C0123/message?token={fake_token}",
        f"https://slack.com/?token={fake_token}",
    ]:
        with pytest.raises(ValueError) as exc_info:
            SlackReferenceParser.parse(reference=ref)
        assert fake_token not in str(exc_info.value)
