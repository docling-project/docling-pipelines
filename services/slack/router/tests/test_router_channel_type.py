"""Task 3.2: the router's channel-type cache and lookup mapping."""

import pytest

from slack_common.metrics import MetricsRegistry
from slack_kafka_contracts import ChannelTypeLookupError
from slack_router.channel_type import BoundedCache, ChannelTypeResolver, channel_type_from_info
from slack_router.testing import FakeSlack


def test_cache_evicts_the_oldest_entry_and_behaves_like_a_mapping() -> None:
    cache = BoundedCache(capacity=2)
    cache["a"] = "channel"
    cache["b"] = "group"
    cache["c"] = "im"
    assert list(cache) == ["b", "c"]
    assert len(cache) == 2
    assert cache["c"] == "im"
    del cache["b"]
    assert "b" not in cache


@pytest.mark.parametrize(
    ("channel", "expected"),
    [
        ({"is_im": True}, "im"),
        ({"is_mpim": True, "is_group": True}, "mpim"),
        ({"is_group": True}, "group"),
        ({"is_private": True}, "group"),
        ({"is_channel": True}, "channel"),
        ({}, "channel"),
    ],
)
def test_lookup_result_maps_to_a_contract_channel_type(channel: dict[str, bool], expected: str) -> None:
    assert channel_type_from_info(channel=channel) == expected


def test_a_lookup_without_a_channel_object_fails_instead_of_guessing() -> None:
    class NoChannel(FakeSlack):
        def conversations_info(self, *, channel: str) -> dict[str, object]:
            return {"ok": True}

    metrics = MetricsRegistry()
    resolver = ChannelTypeResolver(slack=NoChannel(), metrics=metrics, cache_size=5)
    with pytest.raises(ChannelTypeLookupError):
        resolver.resolve(channel_id="G1", envelope_channel_type="")
    assert metrics.value("slack_router_channel_lookups_total") == 1
