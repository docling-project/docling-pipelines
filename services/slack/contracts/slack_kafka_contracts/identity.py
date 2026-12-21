# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Deterministic event identity for Slack ingest events.

The router derives ``event_id`` as a UUIDv5 over ``{team_id}|{channel_id}|{message_ts}|{edit_ts}|{operation}`` in a
pinned namespace, so independent implementations and replays agree on the id and a repeated raw event reproduces the
same id.
"""

from uuid import NAMESPACE_URL, UUID, uuid5

from slack_kafka_contracts.constants import OPERATIONS

SLACK_INGEST_NAMESPACE_URL = "urn:docpipe:slack-ingest-event:v1"
SLACK_INGEST_NAMESPACE = uuid5(NAMESPACE_URL, SLACK_INGEST_NAMESPACE_URL)

# Pinned reference vector. Any drift in the namespace or the name template breaks it.
REFERENCE_EVENT_NAME = "T1|C1|1700000000.000100||create"
REFERENCE_EVENT_ID = UUID("ab143469-af75-559c-a896-741ca877c519")


def event_name(*, team_id: str, channel_id: str, message_ts: str, edit_ts: str = "", operation: str) -> str:
    """Return the UUIDv5 name ``{team_id}|{channel_id}|{message_ts}|{edit_ts}|{operation}``.

    ``edit_ts`` is the empty string when the message has not been edited.

    Args:
        team_id: Non-empty Slack workspace identifier (must not contain ``|``).
        channel_id: Non-empty Slack channel identifier (must not contain ``|``).
        message_ts: Non-empty Slack message timestamp (must not contain ``|``).
        edit_ts: Slack edit timestamp, or ``""`` when the message has not been edited (must not contain ``|``).
        operation: Ingest operation, one of ``create``, ``update``, or ``delete``.

    Returns:
        Pipe-delimited name string fed into UUIDv5 derivation.

    Raises:
        ValueError: Any required part is empty, any part contains ``|``, or ``operation`` is not supported.
    """
    for field_name, value in (("team_id", team_id), ("channel_id", channel_id), ("message_ts", message_ts)):
        if not value:
            msg = f"{field_name} must be a non-empty string"
            raise ValueError(msg)
    for field_name, value in (
        ("team_id", team_id),
        ("channel_id", channel_id),
        ("message_ts", message_ts),
        ("edit_ts", edit_ts),
    ):
        if "|" in value:
            msg = f"{field_name} must not contain '|'"
            raise ValueError(msg)
    if operation not in OPERATIONS:
        msg = f"operation must be one of {', '.join(OPERATIONS)}"
        raise ValueError(msg)
    return f"{team_id}|{channel_id}|{message_ts}|{edit_ts}|{operation}"


def derive_event_id(*, team_id: str, channel_id: str, message_ts: str, edit_ts: str = "", operation: str) -> str:
    """Return the deterministic ``event_id`` (UUIDv5, canonical lowercase string) for one Slack ingest event.

    Args:
        team_id: Non-empty Slack workspace identifier (must not contain ``|``).
        channel_id: Non-empty Slack channel identifier (must not contain ``|``).
        message_ts: Non-empty Slack message timestamp (must not contain ``|``).
        edit_ts: Slack edit timestamp, or ``""`` when the message has not been edited (must not contain ``|``).
        operation: Ingest operation, one of ``create``, ``update``, or ``delete``.

    Returns:
        Canonical lowercase UUIDv5 string derived in :data:`SLACK_INGEST_NAMESPACE`.

    Raises:
        ValueError: Any required part is empty, any part contains ``|``, or ``operation`` is not supported.
    """
    name = event_name(
        team_id=team_id, channel_id=channel_id, message_ts=message_ts, edit_ts=edit_ts, operation=operation
    )
    return str(uuid5(SLACK_INGEST_NAMESPACE, name))
