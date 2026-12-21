# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Normalize a live Socket Mode envelope so the contract helpers find its workspace id.

The contract resolves ``team_id`` from ``envelope.team_id`` and then ``payload.team.id``. Live ``events_api`` envelopes
carry the workspace id in ``payload.team_id`` instead, so the bridge and the router build a shallow copy that holds it
at ``team_id`` before they call the contract helpers. The original envelope (and the bytes produced to ``slack.raw``)
are never modified.
"""

from collections.abc import Mapping
from typing import Any


def contract_envelope(envelope: Mapping[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of ``envelope`` whose top-level ``team_id`` is set when it can be found.

    Order: ``envelope.team_id`` (kept when present), ``payload.team_id`` (live ``events_api``), then the contract's own
    ``payload.team.id`` fallback, which the contract helpers apply when no top-level value is set.
    """
    normalized = dict(envelope)
    top_level = normalized.get("team_id")
    if isinstance(top_level, str) and top_level:
        return normalized
    payload = normalized.get("payload")
    live = payload.get("team_id") if isinstance(payload, Mapping) else None
    if isinstance(live, str) and live:
        normalized["team_id"] = live
    return normalized
