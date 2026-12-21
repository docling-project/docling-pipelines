# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Header defaults for ``slack.raw`` records."""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from slack_kafka_contracts.keys import resolve_team_id


def format_received_at(moment: datetime) -> str:
    """Format a timezone-aware instant as UTC ISO-8601 (``YYYY-MM-DDTHH:MM:SS.ffffffZ``).

    Args:
        moment: Timezone-aware :class:`datetime` representing when the envelope was received.

    Returns:
        UTC ISO-8601 timestamp string ending in ``Z``.

    Raises:
        ValueError: ``moment`` is naive (``tzinfo`` or ``utcoffset()`` is ``None``).
    """
    if moment.tzinfo is None or moment.utcoffset() is None:
        msg = "received_at must be timezone-aware"
        raise ValueError(msg)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def build_raw_headers(*, envelope: Mapping[str, Any], received_at: datetime) -> dict[str, str]:
    """Return the five mandatory ``slack.raw`` headers with the contract defaults applied.

    ``team_id`` follows the fallback chain ``envelope.team_id`` -> ``payload.team.id`` -> ``"unknown"``.
    ``retry_num`` is the stringified Socket Mode ``retry_attempt`` (``"0"`` when absent or not a non-negative
    integer) and ``retry_reason`` is the Socket Mode ``retry_reason`` (empty string when absent).

    Args:
        envelope: Raw Slack Socket Mode envelope mapping.
        received_at: Timezone-aware UTC (or offset) timestamp when the bridge received ``envelope``.

    Returns:
        Dictionary containing the five string headers ``envelope_id``, ``team_id``, ``received_at``, ``retry_num``,
        and ``retry_reason``.

    Raises:
        ValueError: ``received_at`` is not timezone-aware.
    """
    envelope_id = envelope.get("envelope_id")
    retry_reason = envelope.get("retry_reason")
    return {
        "envelope_id": envelope_id if isinstance(envelope_id, str) else "",
        "team_id": resolve_team_id(envelope),
        "received_at": format_received_at(received_at),
        "retry_num": str(_retry_attempt(envelope.get("retry_attempt"))),
        "retry_reason": retry_reason if isinstance(retry_reason, str) else "",
    }


def _retry_attempt(value: object) -> int:
    """Return a non-negative integer retry attempt, defaulting to 0."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(value, 0)
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return 0
