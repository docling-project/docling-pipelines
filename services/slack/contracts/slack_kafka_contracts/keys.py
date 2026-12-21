# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Record-key derivation for the raw Slack topic and the derived topics.

A ``slack.raw`` key is ``<team_id>:<channel>:<anchor_ts>``. The anchor timestamp is the thread root, so every event of
one thread maps to one partition. Envelopes that are not message-shaped use ``<team_id>:system``. The input topic and
``slack.questions`` use the per-message key ``<team_id>:<channel_id>:<message_ts>``.
"""

from collections.abc import Mapping
from typing import Any

from slack_kafka_contracts.constants import SYSTEM_KEY_SEGMENT, TEAM_ID_UNKNOWN

# Event types that carry a channel and a message timestamp and are therefore keyed by thread.
_MESSAGE_EVENT_TYPES = frozenset({"message", "app_mention"})


def resolve_team_id(envelope: Mapping[str, Any]) -> str:
    """Return the team id: ``envelope.team_id``, then ``payload.team.id``, then ``"unknown"``.

    Args:
        envelope: Raw Slack Socket Mode envelope mapping.

    Returns:
        Resolved team identifier, or ``"unknown"`` when neither source carries a non-empty string.
    """
    top_level = _non_empty_str(envelope.get("team_id"))
    if top_level is not None:
        return top_level
    payload = _mapping(envelope.get("payload"))
    team = _mapping(payload.get("team"))
    nested = _non_empty_str(team.get("id"))
    if nested is not None:
        return nested
    return TEAM_ID_UNKNOWN


def raw_record_key(envelope: Mapping[str, Any]) -> str:
    """Return the ``slack.raw`` partition key for a Socket Mode envelope.

    Message, ``file_share`` and ``thread_broadcast`` events anchor on ``event.thread_ts`` or ``event.ts``.
    ``message_changed`` anchors on the nested ``message`` (never ``event.ts``) and ``message_deleted`` on
    ``previous_message.thread_ts`` or ``event.deleted_ts``, so an edit or delete lands on the partition of the
    message it refers to. Anything without a channel and an anchor timestamp, including every non-message event,
    gets ``<team_id>:system`` (``unknown:system`` when no team can be determined).

    Args:
        envelope: Raw Slack Socket Mode envelope mapping.

    Returns:
        Thread-anchored key ``<team_id>:<channel>:<anchor_ts>`` or ``<team_id>:system``.
    """
    team_id = resolve_team_id(envelope)
    event = _mapping(_mapping(envelope.get("payload")).get("event"))
    channel = _non_empty_str(event.get("channel"))
    event_type = _non_empty_str(event.get("type"))
    anchor_ts = _anchor_ts(event) if event_type in _MESSAGE_EVENT_TYPES else None
    if channel is None or anchor_ts is None:
        return f"{team_id}:{SYSTEM_KEY_SEGMENT}"
    return f"{team_id}:{channel}:{anchor_ts}"


def derived_record_key(*, team_id: str, channel_id: str, message_ts: str) -> str:
    """Return the per-message key ``<team_id>:<channel_id>:<message_ts>``.

    The same key is used for the ingest input topic and ``slack.questions``, and for both events (``delete`` then
    ``update``) the router emits for one edit, so they stay ordered on one partition.

    Args:
        team_id: Non-empty Slack workspace identifier (must not contain ``:``).
        channel_id: Non-empty Slack channel identifier (must not contain ``:``).
        message_ts: Non-empty Slack message timestamp (must not contain ``:``).

    Returns:
        Colon-delimited per-message key ``<team_id>:<channel_id>:<message_ts>``.

    Raises:
        ValueError: Any part is empty or contains ``:``.
    """
    for name, value in (("team_id", team_id), ("channel_id", channel_id), ("message_ts", message_ts)):
        if not value:
            msg = f"{name} must be a non-empty string"
            raise ValueError(msg)
        if ":" in value:
            msg = f"{name} must not contain ':'"
            raise ValueError(msg)
    return f"{team_id}:{channel_id}:{message_ts}"


def _anchor_ts(event: Mapping[str, Any]) -> str | None:
    """Return the thread anchor timestamp for one message-shaped event, or None when it cannot be determined."""
    subtype = event.get("subtype")
    if subtype == "message_changed":
        message = _mapping(event.get("message"))
        return _non_empty_str(message.get("thread_ts")) or _non_empty_str(message.get("ts"))
    if subtype == "message_deleted":
        previous = _mapping(event.get("previous_message"))
        return _non_empty_str(previous.get("thread_ts")) or _non_empty_str(event.get("deleted_ts"))
    return _non_empty_str(event.get("thread_ts")) or _non_empty_str(event.get("ts"))


def _mapping(value: object) -> Mapping[str, Any]:
    """Return ``value`` when it is a mapping, otherwise an empty mapping."""
    return value if isinstance(value, Mapping) else {}


def _non_empty_str(value: object) -> str | None:
    """Return ``value`` when it is a non-empty string, otherwise None."""
    return value if isinstance(value, str) and value else None
