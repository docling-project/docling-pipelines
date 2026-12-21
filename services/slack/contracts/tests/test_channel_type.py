# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 1.8: channel-type derivation."""

from collections.abc import Callable, Iterator, MutableMapping

import pytest

from slack_kafka_contracts import ChannelType, ChannelTypeLookupError, derive_channel_type


class FakeLookup:
    """Lookup callback that records its calls."""

    def __init__(self, result: str = "group") -> None:
        self.result = result
        self.calls: list[str] = []

    def __call__(self, channel_id: str) -> str:
        self.calls.append(channel_id)
        return self.result


def _must_not_be_called(channel_id: str) -> str:
    raise AssertionError(f"unexpected lookup for {channel_id}")


@pytest.mark.parametrize("value", ["channel", "group", "im", "mpim"])
def test_envelope_value_wins_without_lookup(value: str) -> None:
    assert derive_channel_type(channel_id="G1", envelope_channel_type=value, lookup=_must_not_be_called) == value


def test_d_prefix_is_im_without_lookup() -> None:
    assert derive_channel_type(channel_id="D123", lookup=_must_not_be_called) == "im"


def test_c_prefix_is_channel_without_lookup() -> None:
    assert derive_channel_type(channel_id="C123", lookup=_must_not_be_called) == "channel"


@pytest.mark.parametrize("envelope_value", [None, "", "app_home", 3])
def test_unusable_envelope_value_falls_back_to_prefix(envelope_value: object) -> None:
    assert (
        derive_channel_type(channel_id="D1", envelope_channel_type=envelope_value, lookup=_must_not_be_called) == "im"
    )


@pytest.mark.parametrize(("channel_id", "resolved"), [("G123", "mpim"), ("G123", "group"), ("X123", "channel")])
def test_g_and_unknown_prefixes_use_the_lookup(channel_id: str, resolved: str) -> None:
    lookup = FakeLookup(resolved)
    assert derive_channel_type(channel_id=channel_id, lookup=lookup) == resolved
    assert lookup.calls == [channel_id]


def test_cache_hit_makes_no_second_call() -> None:
    lookup = FakeLookup("mpim")
    cache: dict[str, str] = {}
    assert derive_channel_type(channel_id="G1", lookup=lookup, cache=cache) == "mpim"
    assert derive_channel_type(channel_id="G1", lookup=lookup, cache=cache) == "mpim"
    assert lookup.calls == ["G1"]
    assert cache == {"G1": "mpim"}


def test_cache_is_owned_by_the_caller() -> None:
    lookup = FakeLookup("group")
    first: dict[str, str] = {}
    second: dict[str, str] = {}
    derive_channel_type(channel_id="G1", lookup=lookup, cache=first)
    derive_channel_type(channel_id="G1", lookup=lookup, cache=second)
    assert lookup.calls == ["G1", "G1"]


def test_without_a_cache_every_call_looks_up() -> None:
    lookup = FakeLookup()
    derive_channel_type(channel_id="G1", lookup=lookup)
    derive_channel_type(channel_id="G1", lookup=lookup)
    assert lookup.calls == ["G1", "G1"]


def test_failing_lookup_raises_instead_of_returning_a_value() -> None:
    def failing(channel_id: str) -> str:
        raise TimeoutError("slack unavailable")

    cache: dict[str, str] = {}
    with pytest.raises(ChannelTypeLookupError) as excinfo:
        derive_channel_type(channel_id="G1", lookup=failing, cache=cache)
    assert isinstance(excinfo.value.__cause__, TimeoutError)
    assert cache == {}


@pytest.mark.parametrize("bad", ["", "app_home", "CHANNEL"])
def test_unusable_lookup_result_raises_and_is_not_cached(bad: str) -> None:
    cache: dict[str, str] = {}
    with pytest.raises(ChannelTypeLookupError):
        derive_channel_type(channel_id="G1", lookup=FakeLookup(bad), cache=cache)
    assert cache == {}


def test_empty_channel_id_is_rejected() -> None:
    lookup: Callable[[str], str] = _must_not_be_called
    with pytest.raises(ValueError, match="channel_id"):
        derive_channel_type(channel_id="", lookup=lookup)


def test_empty_channel_id_is_rejected_even_with_valid_envelope_channel_type() -> None:
    with pytest.raises(ValueError, match="channel_id"):
        derive_channel_type(channel_id="", envelope_channel_type="channel", lookup=_must_not_be_called)


def test_ttl_cache_expiry_between_contains_and_read_falls_through_to_lookup() -> None:
    class ExpiringMapping(MutableMapping[str, str]):
        """Simulates a TTL cache whose key expires between __contains__ and __getitem__."""

        def __init__(self) -> None:
            self._data: dict[str, str] = {}

        def __contains__(self, key: object) -> bool:
            return True

        def __getitem__(self, key: str) -> str:
            return self._data[key]

        def __setitem__(self, key: str, value: str) -> None:
            self._data[key] = value

        def __delitem__(self, key: str) -> None:
            del self._data[key]

        def __iter__(self) -> Iterator[str]:
            return iter(self._data)

        def __len__(self) -> int:
            return len(self._data)

    cache = ExpiringMapping()
    lookup = FakeLookup("group")
    assert derive_channel_type(channel_id="G1", lookup=lookup, cache=cache) == "group"
    assert lookup.calls == ["G1"]
    assert derive_channel_type(channel_id="G1", lookup=lookup, cache=cache) == "group"
    assert lookup.calls == ["G1"]


def test_corrupted_cache_entry_is_ignored_and_refreshed() -> None:
    cache: dict[str, str] = {"G1": "corrupted"}
    lookup = FakeLookup("mpim")
    assert derive_channel_type(channel_id="G1", lookup=lookup, cache=cache) == "mpim"
    assert lookup.calls == ["G1"]
    assert cache["G1"] == "mpim"


def test_typed_channel_type_cache_is_supported() -> None:
    cache: dict[str, ChannelType] = {}
    lookup = FakeLookup("group")
    result: ChannelType = derive_channel_type(channel_id="G1", lookup=lookup, cache=cache)
    assert result == "group"
    assert cache == {"G1": "group"}
