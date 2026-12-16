# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Routing keys for Slack events on the ingest input topic."""

from slack_kafka_contracts.constants import (
    OPERATION_CREATE,
    OPERATION_DELETE,
    OPERATION_UPDATE,
    ROUTING_KEY_DELETE,
    ROUTING_KEY_INGEST,
)

_ROUTING_KEY_BY_OPERATION = {
    OPERATION_CREATE: ROUTING_KEY_INGEST,
    OPERATION_UPDATE: ROUTING_KEY_INGEST,
    OPERATION_DELETE: ROUTING_KEY_DELETE,
}


def routing_key_for_operation(operation: str) -> str:
    """Return ``slack.ingest`` for ``create``/``update`` and ``slack.delete`` for ``delete``.

    Any other operation raises ``ValueError`` so no Slack event can carry another routing key.
    """
    try:
        return _ROUTING_KEY_BY_OPERATION[operation]
    except KeyError:
        msg = f"unsupported operation: {operation!r}"
        raise ValueError(msg) from None
