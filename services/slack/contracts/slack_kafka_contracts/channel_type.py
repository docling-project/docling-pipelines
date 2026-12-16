# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Channel-type derivation for question records.

``app_mention`` payloads carry no ``channel_type``, so the router fills it in. The envelope value wins when it is one
of the four allowed values. Otherwise a ``D`` prefix is ``im`` and a ``C`` prefix is ``channel``, both without a
Slack call. Any other prefix (``G`` and unknown) needs a lookup, which this package cannot perform because it has no
Slack client: the caller passes a callback and owns the cache. A failed lookup raises, so no direct-message content
is answered because of an outage.
"""

from collections.abc import Callable, MutableMapping
from typing import Any

from slack_kafka_contracts.constants import (
    CHANNEL_TYPE_CHANNEL,
    CHANNEL_TYPE_IM,
    CHANNEL_TYPES,
)


class ChannelTypeLookupError(RuntimeError):
    """Raised when a channel type cannot be determined, so the record must be retried instead of answered."""


def derive_channel_type(
    *,
    channel_id: str,
    envelope_channel_type: Any = None,
    lookup: Callable[[str], str],
    cache: MutableMapping[str, str] | None = None,
) -> str:
    """Return one of ``channel``, ``group``, ``im`` or ``mpim`` for a question record.

    Args:
        channel_id: Slack channel identifier of the message.
        envelope_channel_type: ``channel_type`` of the source envelope, if it has one.
        lookup: Callback that resolves ``channel_id`` through Slack (``conversations.info``) and returns one of the
            four values. It is only called for ``G`` and unknown prefixes that are not in ``cache``.
        cache: Optional mapping owned and bounded by the caller. Successful lookups are stored in it and read from
            it first, so a second record for the same channel makes no new call.

    Raises:
        ChannelTypeLookupError: The lookup failed or returned an unusable value. No value is guessed.
        ValueError: ``channel_id`` is empty.
    """
    if envelope_channel_type in CHANNEL_TYPES:
        return str(envelope_channel_type)
    if not channel_id:
        msg = "channel_id must be a non-empty string"
        raise ValueError(msg)
    prefix = channel_id[0]
    if prefix == "D":
        return CHANNEL_TYPE_IM
    if prefix == "C":
        return CHANNEL_TYPE_CHANNEL
    if cache is not None and channel_id in cache:
        return cache[channel_id]
    try:
        resolved = lookup(channel_id)
    except Exception as exc:
        msg = f"channel type lookup failed for {channel_id}"
        raise ChannelTypeLookupError(msg) from exc
    if resolved not in CHANNEL_TYPES:
        msg = f"channel type lookup returned an unsupported value for {channel_id}"
        raise ChannelTypeLookupError(msg)
    if cache is not None:
        cache[channel_id] = resolved
    return resolved
