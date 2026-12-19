# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Channel-type resolution for the router: envelope value, then the contract's prefix rule, then a cached lookup."""

from collections import OrderedDict
from collections.abc import Iterator, MutableMapping
from typing import Any

from slack_common.metrics import MetricsRegistry
from slack_common.slack_errors import count_rate_limit, is_rate_limited
from slack_kafka_contracts import ChannelTypeLookupError, derive_channel_type
from slack_kafka_contracts.constants import (
    CHANNEL_TYPE_CHANNEL,
    CHANNEL_TYPE_GROUP,
    CHANNEL_TYPE_IM,
    CHANNEL_TYPE_MPIM,
)
from slack_router.slack_api import SlackApiPort


class BoundedCache(MutableMapping[str, str]):
    """A mapping that evicts its oldest entry beyond ``capacity`` (the contract helper only needs get and set)."""

    def __init__(self, *, capacity: int) -> None:
        self._capacity = capacity
        self._items: OrderedDict[str, str] = OrderedDict()

    def __getitem__(self, key: str) -> str:
        """Return the cached value."""
        return self._items[key]

    def __setitem__(self, key: str, value: str) -> None:
        """Store ``value`` and evict the oldest entries beyond the capacity."""
        self._items[key] = value
        self._items.move_to_end(key)
        while len(self._items) > self._capacity:
            self._items.popitem(last=False)

    def __delitem__(self, key: str) -> None:
        """Remove one entry."""
        del self._items[key]

    def __iter__(self) -> Iterator[str]:
        """Iterate keys, oldest first."""
        return iter(self._items)

    def __len__(self) -> int:
        """Return the number of entries."""
        return len(self._items)


class ChannelTypeResolver:
    """Resolve ``channel``, ``group``, ``im`` or ``mpim`` and raise on a failed lookup rather than guess."""

    def __init__(self, *, slack: SlackApiPort, metrics: MetricsRegistry, cache_size: int) -> None:
        self._slack = slack
        self._metrics = metrics
        self._cache = BoundedCache(capacity=cache_size)

    def resolve(self, *, channel_id: str, envelope_channel_type: str) -> str:
        """Return the channel type for ``channel_id``.

        Raises:
            ChannelTypeLookupError: A lookup was needed and failed; the caller must leave the record uncommitted.
        """
        return derive_channel_type(
            channel_id=channel_id,
            envelope_channel_type=envelope_channel_type,
            lookup=self._lookup,
            cache=self._cache,
        )

    def _lookup(self, channel_id: str) -> str:
        """Ask ``conversations.info`` for the channel type (counts the call)."""
        self._metrics.inc("slack_router_channel_lookups_total")
        try:
            info = self._slack.conversations_info(channel=channel_id)
        except Exception as error:
            if is_rate_limited(error):
                count_rate_limit(metrics=self._metrics, component="channel_type")
            raise
        channel: Any = info.get("channel") if hasattr(info, "get") else None
        if not isinstance(channel, dict):
            msg = "conversations.info returned no channel"
            raise ChannelTypeLookupError(msg)
        return channel_type_from_info(channel=channel)


def channel_type_from_info(*, channel: dict[str, Any]) -> str:
    """Map a ``conversations.info`` channel object to one of the four contract values."""
    if channel.get("is_im"):
        return CHANNEL_TYPE_IM
    if channel.get("is_mpim"):
        return CHANNEL_TYPE_MPIM
    if channel.get("is_group") or channel.get("is_private"):
        return CHANNEL_TYPE_GROUP
    return CHANNEL_TYPE_CHANNEL
