# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Build ingest and question events with deterministic identity and the contract keys."""

import re
from datetime import datetime
from typing import Any

from slack_kafka_contracts import (
    QUESTION_SCHEMA_VERSION,
    derive_event_id,
    derived_record_key,
    format_received_at,
    routing_key_for_operation,
)

# Retrieval isolation (and the Slack reference parser) accept channels and private channels only.
RETRIEVAL_CHANNEL_RE = re.compile(r"^[CG][A-Z0-9]+$")
SLACK_TS_RE = re.compile(r"^\d+\.\d+$")


class InvalidIdentifierError(ValueError):
    """A channel id or timestamp does not have the Slack shape (the message never contains the value)."""


def validate_identifiers(*, channel_id: str, message_ts: str, thread_ts: str = "") -> None:
    """Raise :class:`InvalidIdentifierError` unless the channel id and timestamps are well formed."""
    if not RETRIEVAL_CHANNEL_RE.match(channel_id):
        msg = "channel_id is not a channel or private channel id"
        raise InvalidIdentifierError(msg)
    for name, value in (("message_ts", message_ts), ("thread_ts", thread_ts)):
        if value and not SLACK_TS_RE.match(value):
            msg = f"{name} is not a Slack timestamp"
            raise InvalidIdentifierError(msg)
    if not message_ts:
        msg = "message_ts is required"
        raise InvalidIdentifierError(msg)


def message_reference(*, channel_id: str, message_ts: str, thread_ts: str = "") -> str:
    """Return ``slack://<channel>/message/<ts>``, adding ``?thread_ts=<parent>`` for a reply."""
    reference = f"slack://{channel_id}/message/{message_ts}"
    if thread_ts and thread_ts != message_ts:
        reference += f"?thread_ts={thread_ts}"
    return reference


def build_ingest_event(
    *,
    team_id: str,
    channel_id: str,
    message_ts: str,
    thread_ts: str,
    edit_ts: str,
    operation: str,
    now: datetime,
) -> dict[str, Any]:
    """Return the ``InputEvent`` mapping for one message state (identity derived from the contract)."""
    validate_identifiers(channel_id=channel_id, message_ts=message_ts, thread_ts=thread_ts)
    return {
        "event_id": derive_event_id(
            team_id=team_id, channel_id=channel_id, message_ts=message_ts, edit_ts=edit_ts, operation=operation
        ),
        "event_timestamp": format_received_at(now),
        "routing_key": routing_key_for_operation(operation),
        "operation": operation,
        "file_reference": message_reference(channel_id=channel_id, message_ts=message_ts, thread_ts=thread_ts),
    }


def ingest_key(*, team_id: str, channel_id: str, message_ts: str) -> str:
    """Return the per-message key shared by every event of one message (and by the ``delete``/``update`` pair)."""
    return derived_record_key(team_id=team_id, channel_id=channel_id, message_ts=message_ts)


def build_question_event(
    *,
    team_id: str,
    channel_id: str,
    channel_type: str,
    user_id: str,
    message_ts: str,
    thread_ts: str,
    question_text: str,
) -> dict[str, Any]:
    """Return the ``slack.questions`` value; ``thread_ts`` equals ``message_ts`` outside a thread."""
    return {
        "schema_version": QUESTION_SCHEMA_VERSION,
        "team_id": team_id,
        "channel_id": channel_id,
        "channel_type": channel_type,
        "user_id": user_id,
        "message_ts": message_ts,
        "thread_ts": thread_ts or message_ts,
        "question_text": question_text,
    }
